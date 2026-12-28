"""server.py — PinPilot 本地 Web 控制台

设计取舍：
    只用 Python 标准库（http.server + ThreadingHTTPServer），不引入 FastAPI/Flask。
    评审拿到的仓库 `pip install -r requirements.txt` 之后就能起，不额外装框架；
    这也和项目"本地、离线、可复现"的定位一致。

接口（全部只监听 127.0.0.1）：
    GET  /                          单页控制台
    GET  /api/ports                 可用串口列表
    GET  /api/parse?project=|netlist=&chip=
                                    读工程/网表 → 解析 → 生成 pinmap.html
    GET  /api/advise?chip=          引脚冲突整改建议（Pin Advisor，无需模型/板子）
    GET  /api/generate?model=&goal= 用上一步的解析结果调模型生成固件（SSE 进度）
    GET  /api/verify?port=          静态→编译→烧录→串口四阶段（SSE 逐阶段进度）
    GET  /api/repair?model=&rounds= 结构化错误回灌自动改版（SSE 逐轮展示失败→回灌→重试）
    GET  /api/serial?port=&seconds= 实时串口日志（SSE，逐行推送）
    GET  /api/artifact?kind=pinmap|report
                                    返回已生成的单文件 HTML（供 iframe 预览）
    GET  /api/matrix                多厂商 × 三案例实测矩阵（离线单文件 HTML）
    GET  /api/replay?id=            复用存档 parsed.json 开一次新运行

状态放在进程内 STATE 里，由 _STATE_LOCK 保护；同一时刻只允许一个长任务占用
生成/验证/修复/串口通道（_begin_job / _end_job），避免并发串台。
"""

from __future__ import annotations

import json
import os
import shutil
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Dict, Optional
from urllib.parse import parse_qs, urlparse

from . import advisor
from .codegen import CodeGenerator
from .eda_bridge import EDABridge, EDABridgeError
from .matrix import build_html as build_matrix_html
from .netlist_parser import NetlistParser
from .report import render_report
from .repair import build_repair_prompt, guard_repair, guard_retry_block, parse_stage_logs
from .runs import Run, list_runs, read_env, runs_root, summarize, verify_run
from .safety import is_safe_artifact_name
from .jobs import JobAbort, JobCancelled, JobTimeout, JobControl
from .verifier import Verifier
from .viz import render_pinmap

STATE: Dict[str, Any] = {}
_STATE_LOCK = threading.RLock()
_JOB: Optional[JobControl] = None
DEFAULT_GOAL = "根据引脚复用表生成外设驱动，并打印 PINPilot_OK 验证标记"
ALLOWED_EXTS = (".json", ".eprj", ".eprj2", ".eprj3", ".elib", ".net")


# ---------------------------------------------------------------------------
# 工具函数
# ---------------------------------------------------------------------------

def _one(qs: Dict[str, list], key: str, default: str = "") -> str:
    values = qs.get(key) or []
    if not values:
        return default
    return (values[0] or default).strip()


def _check_path(path: str) -> str:
    """只接受本地存在的工程/网表文件，挡住明显的乱传。"""
    if not path:
        raise ValueError("缺少 project 或 netlist 参数")
    if not path.lower().endswith(ALLOWED_EXTS):
        raise ValueError(f"只接受 {'/'.join(ALLOWED_EXTS)} 结尾的工程或网表文件")
    if not os.path.exists(path):
        raise ValueError(f"路径不存在: {path}")
    return path


def _tmpdir() -> str:
    with _STATE_LOCK:
        if not STATE.get("tmpdir") or not os.path.isdir(STATE["tmpdir"]):
            STATE["tmpdir"] = tempfile.mkdtemp(prefix="pinpilot_web_")
        return STATE["tmpdir"]


def _job_timeout(qs: Optional[Dict[str, list]] = None) -> Optional[float]:
    """从 query 的 timeout 参数解析长任务总超时（秒）；缺省/非法/非正数返回 None。"""
    try:
        raw = ((qs or {}).get("timeout") or [""])[0]
        val = float(raw) if raw not in ("", None) else None
        return val if (val is not None and val > 0) else None
    except (TypeError, ValueError):
        return None


def _begin_job(name: str, timeout: Optional[float] = None) -> bool:
    """同一时刻只允许一个长任务占用全局 STATE（生成/验证/修复/串口）；可带超时。"""
    global _JOB
    with _STATE_LOCK:
        if STATE.get("busy"):
            return False
        STATE["busy"] = name
        _JOB = JobControl(name, timeout)
        return True


def _check_job() -> None:
    """任务边界/循环内调用：已取消或超时抛 JobAbort（由上层 finally 释放锁）。"""
    if _JOB is not None:
        _JOB.check()


def _end_job(status: Optional[str] = None) -> None:
    """释放全局锁并记录最近一次任务状态（done/cancelled/timeout/error + 诊断码）。"""
    global _JOB
    with _STATE_LOCK:
        job = _JOB
        if job is not None:
            if status:
                job.status = status
            summary = job.finish()
            STATE["last_job"] = summary
        STATE["busy"] = None
        _JOB = None


def _commit_parsed(parsed: Dict[str, Any], netlist_data: Dict[str, Any],
                   source: str, entry: str = "web") -> Dict[str, Any]:
    """把一次解析结果落图、落存档、写入当前状态（解析/复跑共用）。"""
    pinmap_path = os.path.join(_tmpdir(), "pinmap.html")
    stats = render_pinmap(parsed, pinmap_path, {"source": source}, netlist=netlist_data)

    # 每次重新解析＝开一次新运行，全过程落 runs/<id>/，供事后回看与复现
    run = Run.create(
        chip=str(parsed.get("chip") or ""), provider="", model="",
        goal=STATE.get("goal") or DEFAULT_GOAL, source=source, entry=entry,
    )
    run.write("parsed.json", parsed)
    try:
        with open(pinmap_path, encoding="utf-8") as fh:
            run.write("pinmap.html", fh.read())
    except OSError:
        pass
    run.stage("parse", "pass",
              f"芯片 {parsed.get('chip')} / 引脚 {len(parsed.get('pinmux') or [])} 条 / {source}"
              + ("（复用存档）" if entry == "replay" else ""))

    with _STATE_LOCK:
        STATE.update({
            "parsed": parsed,
            "netlist": netlist_data,
            "source": source,
            "pinmap": pinmap_path,
            "pinmap_stats": stats,
            "report": None,
            "code": None,
            "code_path": None,
            "verify": None,
            "run": run,
        })
    return parsed


def _load_parsed(project: str = "", netlist: str = "", chip: Optional[str] = None) -> Dict[str, Any]:
    """读工程或网表并解析；两个都没给就复用上一次结果。"""
    if not project and not netlist:
        if STATE.get("parsed"):
            return STATE["parsed"]
        raise ValueError("请先解析网表，或在 URL 里给 project / netlist")

    bridge = EDABridge()
    if project:
        netlist_data = bridge.export_netlist(_check_path(project))
        source = project
    else:
        netlist_data = bridge.load_netlist(_check_path(netlist))
        source = netlist

    parsed = NetlistParser().parse(netlist_data, chip or None)
    return _commit_parsed(parsed, netlist_data, source)


# ---------------------------------------------------------------------------
# HTTP 处理
# ---------------------------------------------------------------------------

class Handler(BaseHTTPRequestHandler):
    server_version = "PinPilotConsole/0.1"

    # -- 基础输出 ---------------------------------------------------------
    def log_message(self, fmt: str, *args) -> None:  # 静音默认访问日志
        return

    def _json(self, payload: Dict[str, Any], status: int = 200) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _html(self, doc: str, status: int = 200) -> None:
        body = doc.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _sse_start(self) -> None:
        # SSE 流式响应：结束时直接断开连接，客户端（EventSource）随之收尾，
        # 避免 keep-alive 让连接一直挂着。
        self.close_connection = True
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.send_header("X-Accel-Buffering", "no")
        self.end_headers()

    def _sse(self, event: str, payload: Any) -> None:
        data = json.dumps(payload, ensure_ascii=False)
        chunk = f"event: {event}\ndata: {data}\n\n".encode("utf-8")
        self.wfile.write(chunk)
        self.wfile.flush()
        if event == "done":
            # 流结束：让连接在本次响应后关闭
            self.close_connection = True

    # -- 路由 -------------------------------------------------------------
    def do_GET(self) -> None:  # noqa: N802
        parsed_url = urlparse(self.path)
        path = parsed_url.path
        qs = parse_qs(parsed_url.query)
        try:
            if path in ("/", "/index.html"):
                self._html(UI_HTML)
            elif path == "/api/ports":
                self._api_ports()
            elif path == "/api/parse":
                self._api_parse(qs)
            elif path == "/api/advise":
                self._api_advise(qs)
            elif path == "/api/generate":
                self._api_generate(qs)
            elif path == "/api/verify":
                self._api_verify(qs)
            elif path == "/api/repair":
                self._api_repair(qs)
            elif path == "/api/serial":
                self._api_serial(qs)
            elif path == "/api/artifact":
                self._api_artifact(qs)
            elif path == "/api/state":
                self._api_state()
            elif path == "/api/matrix":
                self._html(build_matrix_html())
            elif path == "/api/replay":
                self._api_replay(qs)
            elif path == "/api/runs":
                self._api_runs()
            elif path == "/api/run":
                self._api_run(qs)
            elif path == "/api/run_verify":
                self._api_run_verify(qs)
            elif path == "/api/run/file":
                self._api_run_file(qs)
            else:
                self._json({"error": "not found"}, 404)
        except (ValueError, EDABridgeError) as exc:
            self._json({"error": str(exc)}, 400)
        except Exception as exc:  # noqa: BLE001
            try:
                self._json({"error": f"{type(exc).__name__}: {exc}"}, 500)
            except Exception:  # 连接已断，忽略
                pass

    def do_POST(self) -> None:  # noqa: N802
        """仅支持 POST /api/cancel（请求取消当前长任务）；其余 POST 404。"""
        parsed_url = urlparse(self.path)
        path = parsed_url.path
        qs = parse_qs(parsed_url.query)
        try:
            if path == "/api/cancel":
                self._api_cancel(qs)
            else:
                self._json({"error": "not found"}, 404)
        except Exception as exc:  # noqa: BLE001
            try:
                self._json({"error": f"{type(exc).__name__}: {exc}"}, 500)
            except Exception:  # 连接已断，忽略
                pass

    # -- 各接口 -----------------------------------------------------------
    def _api_ports(self) -> None:
        ports = []
        try:
            from serial.tools import list_ports  # type: ignore
            ports = [{"device": p.device, "desc": p.description} for p in list_ports.comports()]
        except Exception:  # noqa: BLE001
            ports = []
        self._json({"ports": ports})

    def _api_state(self) -> None:
        parsed = STATE.get("parsed") or {}
        run = STATE.get("run")
        self._json({
            "parsed": parsed,
            "source": STATE.get("source"),
            "has_code": bool(STATE.get("code")),
            "verify": STATE.get("verify"),
            "busy": STATE.get("busy"),
            "cancel_requested": bool(_JOB is not None and _JOB.cancel_event.is_set()),
            "last_job": STATE.get("last_job"),
            "run": run.id if run else None,
            "run_dir": run.dir if run else None,
        })

    def _api_cancel(self, qs: Optional[Dict[str, list]] = None) -> None:
        """请求取消当前长任务（POST /api/cancel）：置取消事件，任务在下一个检查点中止并释放锁。"""
        with _STATE_LOCK:
            job = _JOB
            if job is None or not STATE.get("busy"):
                self._json({"ok": True, "cancelled": False, "status": "idle",
                            "job": None, "error_code": "",
                            "last_job": STATE.get("last_job")}, 200)
                return
            ok = job.cancel()
            info = {"ok": True, "cancelled": ok,
                    "status": "cancelling" if ok else "finishing",
                    "job": job.name,
                    "error_code": JobCancelled.code if ok else "",
                    "last_job": STATE.get("last_job")}
        self._json(info, 200)

    def _api_parse(self, qs: Dict[str, list]) -> None:
        project = _one(qs, "project")
        netlist = _one(qs, "netlist")
        chip = _one(qs, "chip") or None
        parsed = _load_parsed(project, netlist, chip)
        run = STATE.get("run")
        self._json({
            "chip": parsed.get("chip"),
            "pins": len(parsed.get("pinmux", [])),
            "pinmux": parsed.get("pinmux", []),
            "stats": STATE.get("pinmap_stats"),
            "source": STATE.get("source"),
            "run": run.id if run else None,
        })

    def _api_advise(self, qs: Dict[str, list]) -> None:
        """引脚冲突整改建议：默认取当前状态里最近一次 parse 的网表与芯片。"""
        with _STATE_LOCK:
            parsed = STATE.get("parsed")
            netlist = STATE.get("netlist") or parsed
        if not parsed or not netlist:
            self._json({"error": "还没有解析网表，请先调用 /api/parse（或点击「1 · 解析网表」）"}, 400)
            return
        chip = _one(qs, "chip") or parsed.get("chip") or ""
        result = {"schema_version": "1", **advisor.advise(netlist, chip or None)}
        result["verification"] = advisor.verify_advice(netlist, chip or None)
        self._json(result)

    def _api_generate(self, qs: Dict[str, list]) -> None:
        if not _begin_job("generate", _job_timeout(qs)):
            self._json({"error": f"已有任务运行中：{STATE.get('busy')}，请稍候"}, 409)
            return
        try:
            self._generate_impl(qs)
        finally:
            _end_job()

    def _generate_impl(self, qs: Dict[str, list]) -> None:
        model = _one(qs, "model") or "deepseek"
        goal = _one(qs, "goal") or DEFAULT_GOAL
        try:
            parsed = _load_parsed(_one(qs, "project"), _one(qs, "netlist"), _one(qs, "chip") or None)
        except ValueError:
            parsed = STATE.get("parsed") or {}
        if not parsed:
            self._json({"error": "请先解析网表（/api/parse）"}, 400)
            return

        self._sse_start()
        self._sse("stage", {"stage": "generate", "status": "running"})
        chip = parsed.get("chip")
        self._sse("log", {"msg": f"芯片={chip}，引脚={len(parsed.get('pinmux', []))} 条，模型={model}"})
        self._sse("log", {"msg": "提交引脚约束给模型，等待返回…"})
        started = time.time()
        gen = CodeGenerator(model)
        run = STATE.get("run")
        if run:
            # 厂商与模型在生成这一步才确定，回填到本次存档
            run.meta.update({
                "provider": model, "goal": goal,
                "model": str(getattr(gen.provider, "model", "") or ""),
            })
            try:
                run.write("prompt.txt", gen.build_prompt(parsed, goal))
            except Exception:  # noqa: BLE001 — prompt 落盘失败不影响生成
                pass
            run.save()
        try:
            code = gen.generate(parsed, goal)
        except Exception as exc:  # noqa: BLE001
            self._sse("error", {"msg": f"生成失败: {exc}"})
            self._sse("stage", {"stage": "generate", "status": "fail"})
            if run:
                run.stage("generate", "fail", f"生成失败：{exc}", time.time() - started)
                run.finish(False)
            return

        code_path = os.path.join(_tmpdir(), "generated.ino")
        with open(code_path, "w", encoding="utf-8") as fh:
            fh.write(code)
        STATE["code"] = code
        STATE["code_path"] = code_path
        elapsed = round(time.time() - started, 1)
        if run:
            usage = getattr(gen.provider, "last_usage", None)
            run.write("code.ino", code)
            run.stage(
                "generate", "pass",
                f"{len(code.splitlines())} 行 / {'真实调用' if usage else 'mock'}"
                + (f" / {usage.get('total_tokens')} tokens" if isinstance(usage, dict)
                   and usage.get("total_tokens") else ""),
                time.time() - started,
            )
            if isinstance(usage, dict):
                run.meta["tokens"] = usage
                run.save()
        self._sse("log", {"msg": f"代码已生成：{len(code.splitlines())} 行，{elapsed}s"})
        self._sse("code", {"code": code, "path": code_path, "elapsed": elapsed})
        self._sse("stage", {"stage": "generate", "status": "done"})
        self._sse("done", {})

    def _api_verify(self, qs: Dict[str, list]) -> None:
        if not _begin_job("verify", _job_timeout(qs)):
            self._json({"error": f"已有任务运行中：{STATE.get('busy')}，请稍候"}, 409)
            return
        try:
            self._verify_impl(qs)
        except JobAbort as exc:
            with _STATE_LOCK:
                if _JOB is not None and _JOB.status == "running":
                    _JOB.status = "cancelled" if exc.code == "E_JOB_CANCELLED" else "timeout"
                    _JOB.error_code = exc.code
                run = STATE.get("run")
            if run is not None:
                try:
                    run.meta["status"] = "cancelled" if exc.code == "E_JOB_CANCELLED" else "timeout"
                    run.meta["error_code"] = exc.code
                    run.save()
                    run.stage(run.meta["status"], "fail", str(exc))
                except Exception:  # noqa: BLE001
                    pass
            try:
                self._sse("error", {"msg": str(exc), "error_code": exc.code})
                self._sse("done", {})
            except Exception:  # noqa: BLE001
                pass
        finally:
            _end_job()

    def _verify_impl(self, qs: Dict[str, list]) -> None:
        code = STATE.get("code")
        parsed = STATE.get("parsed") or {}
        if not code or not STATE.get("code_path"):
            self._json({"error": "还没有生成代码，先跑 /api/generate"}, 400)
            return

        port = _one(qs, "port") or None
        _rem = _JOB.remaining() if _JOB is not None else None
        verifier = Verifier(port=port, timeout=_rem, cancel_check=_check_job)
        code_path = STATE["code_path"]

        self._sse_start()
        stages: list = []

        # 1) 静态校验
        self._sse("stage", {"stage": "static", "status": "running"})
        started = time.time()
        static_result = verifier.static_check(code, parsed)
        static_result.duration = round(time.time() - started, 3)
        stages.append(static_result)
        self._sse("stage", {
            "stage": "static",
            "status": "pass" if static_result.ok else "fail",
            "duration": static_result.duration,
            "errors": static_result.errors,
            "warnings": static_result.warnings,
            "violations": static_result.violations,
            "root_causes": static_result.root_causes,
        })
        for err in static_result.errors:
            self._sse("log", {"msg": f"[静态] {err}", "level": "error"})
        for warn in static_result.warnings:
            self._sse("log", {"msg": f"[提示] {warn}", "level": "warn"})

        # 静态都不过就不往硬件走（省时间，也让失败原因聚焦）
        if not static_result.ok:
            self._finish_verify(stages, parsed, port)
            return

        sketch_dir = verifier._stage_sketch(code_path)  # noqa: SLF001 同包内部约定
        build_path = tempfile.mkdtemp(prefix="pinpilot_web_build_")
        try:
            # 2) 编译
            self._sse("stage", {"stage": "compile", "status": "running"})
            self._sse("log", {"msg": "arduino-cli 编译中，首次编译 core 约 60s…"})
            started = time.time()
            compile_result = verifier.compile(code_path, parsed["chip"], sketch_dir, build_path)
            compile_result.duration = round(time.time() - started, 3)
            stages.append(compile_result)
            self._sse("stage", {
                "stage": "compile",
                "status": "skip" if compile_result.skipped else ("pass" if compile_result.ok else "fail"),
                "duration": compile_result.duration,
                "errors": compile_result.errors,
                "log": (compile_result.log or "")[-1200:],
            })

            if compile_result.ok or compile_result.skipped:
                # 3) 烧录
                self._sse("stage", {"stage": "upload", "status": "running"})
                started = time.time()
                upload_result = verifier.upload(code_path, parsed["chip"], sketch_dir, build_path)
                upload_result.duration = round(time.time() - started, 3)
                stages.append(upload_result)
                self._sse("stage", {
                    "stage": "upload",
                    "status": "skip" if upload_result.skipped else ("pass" if upload_result.ok else "fail"),
                    "duration": upload_result.duration,
                    "errors": upload_result.errors,
                    "log": (upload_result.log or "")[-1200:],
                })

                if upload_result.ok or upload_result.skipped:
                    # 4) 串口回读
                    self._sse("stage", {"stage": "serial", "status": "running"})
                    started = time.time()
                    serial_result = verifier.serial_verify()
                    serial_result.duration = round(time.time() - started, 3)
                    stages.append(serial_result)
                    self._sse("stage", {
                        "stage": "serial",
                        "status": "skip" if serial_result.skipped else ("pass" if serial_result.ok else "fail"),
                        "duration": serial_result.duration,
                        "errors": serial_result.errors,
                        "log": (serial_result.log or "")[-1200:],
                    })
        finally:
            shutil.rmtree(sketch_dir, ignore_errors=True)
            shutil.rmtree(build_path, ignore_errors=True)

        self._finish_verify(stages, parsed, port)

    def _finish_verify(self, stages: list, parsed: Dict[str, Any], port: Optional[str]) -> None:
        active_errors = [e for s in stages for e in s.errors if not s.skipped]
        ok = bool(stages) and stages[0].ok and all(s.ok or s.skipped for s in stages)
        result = {
            "ok": ok,
            "chip": parsed.get("chip"),
            "stages": [
                {"stage": s.stage, "ok": s.ok, "skipped": s.skipped,
                 "errors": s.errors, "log": s.log, "duration": s.duration,
                 "warnings": list(s.warnings), "violations": list(s.violations),
                 "root_causes": list(s.root_causes)}
                for s in stages
            ],
            "errors": active_errors,
            "warnings": [w for s in stages for w in s.warnings],
            "verification": advisor.verify_advice(
                STATE.get("netlist") or parsed, parsed.get("chip") or None),
        }
        report_path = os.path.join(_tmpdir(), "report.html")
        render_report(result, parsed, report_path, {
            "netlist": STATE.get("source") or "—",
            "code": STATE.get("code_path") or "—",
            "port": port or "未指定",
            "arduino_cli": os.getenv("ARDUINO_CLI", "arduino-cli（从 PATH 查找）"),
        })
        STATE["verify"] = result
        STATE["report"] = report_path

        # 全部阶段与结论写入本次存档，事后可按 run id 回放
        run = STATE.get("run")
        if run:
            for s in stages:
                status = "skip" if s.skipped else ("pass" if s.ok else "fail")
                run.stage(s.stage, status, (s.log or "")[-300:], s.duration,
                          [str(e) for e in s.errors])
            try:
                with open(report_path, encoding="utf-8") as fh:
                    run.write("report.html", fh.read())
            except OSError:
                pass
            run.finish(ok, run.meta.get("tokens"))
            self._sse("log", {"msg": f"本次运行已存档：runs/{run.id}"})

        self._sse("result", {"ok": ok, "errors": active_errors,
                             "stages": [{"stage": s.stage, "ok": s.ok,
                                         "skipped": s.skipped, "duration": s.duration}
                                        for s in stages]})
        self._sse("done", {})

    def _api_serial(self, qs: Dict[str, list]) -> None:
        if not _begin_job("serial", _job_timeout(qs)):
            self._json({"error": f"已有任务运行中：{STATE.get('busy')}，请稍候"}, 409)
            return
        try:
            self._serial_impl(qs)
        finally:
            _end_job()

    def _serial_impl(self, qs: Dict[str, list]) -> None:
        port = _one(qs, "port")
        seconds = float(_one(qs, "seconds") or "15")
        if not port:
            self._json({"error": "缺少 port 参数"}, 400)
            return
        self._sse_start()
        try:
            import serial  # type: ignore
        except ImportError:
            self._sse("error", {"msg": "未安装 pyserial"})
            self._sse("done", {})
            return
        try:
            with serial.Serial(port, int(os.getenv("PINPILOT_BAUD", "115200")), timeout=1) as ser:
                self._sse("log", {"msg": f"已打开 {port}，监听 {seconds:.0f}s…"})
                deadline = time.time() + seconds
                while time.time() < deadline:
                    raw = ser.readline()
                    if raw:
                        self._sse("line", {"text": raw.decode("utf-8", errors="ignore").rstrip("\r\n")})
                self._sse("log", {"msg": "监听结束"})
        except Exception as exc:  # noqa: BLE001
            self._sse("error", {"msg": f"串口打开失败: {exc}"})
        self._sse("done", {})

    def _api_replay(self, qs: Dict[str, list]) -> None:
        """一键复跑：复用存档里的 parsed.json 开一次新运行，免去重开 EDA 工程。"""
        run = Run.load(_one(qs, "id"))
        if not run:
            self._json({"error": "未找到该存档"}, 404)
            return
        raw = run.read("parsed.json")
        if not raw:
            self._json({"error": "该存档没有 parsed.json，无法复跑"}, 400)
            return
        try:
            parsed = json.loads(raw)
            netlist_data = {
                "meta": {"source": f"replay:{run.id}", "format": "parsed.json"},
                "components": [], "nets": [],
            }
            # 用存档里的引脚表重建最小网表视图，供网表级风险联查（缺失字段不阻断）
            for row in parsed.get("pinmux", []):
                netlist_data["nets"].append({
                    "name": row["net"],
                    "pins": [{"component": row.get("component", ""), "pin": row["chip_pin"]}],
                })
            chip = _one(qs, "chip") or None
            if chip:
                parsed["chip"] = chip
            out = _commit_parsed(parsed, netlist_data, f"replay:{run.id}", entry="replay")
            self._json({
                "chip": out.get("chip"),
                "pins": len(out.get("pinmux", [])),
                "run": STATE.get("run").id if STATE.get("run") else None,
                "source": STATE.get("source"),
            })
        except (ValueError, json.JSONDecodeError, OSError) as exc:
            self._json({"error": f"复跑失败: {exc}"}, 400)

    def _api_repair(self, qs: Dict[str, list]) -> None:
        """结构化错误回灌自动改版：每轮把编译/静态错误拆结构化后交回模型重写并重验。"""
        if not _begin_job("repair", _job_timeout(qs)):
            self._json({"error": f"已有任务运行中：{STATE.get('busy')}，请稍候"}, 409)
            return
        try:
            self._repair_impl(qs)
        finally:
            _end_job()

    def _repair_impl(self, qs: Dict[str, list]) -> None:
        code = STATE.get("code")
        code_path = STATE.get("code_path")
        parsed = STATE.get("parsed") or {}
        if not code or not code_path or not parsed:
            self._json({"error": "还没有生成代码，先跑 /api/generate"}, 400)
            return
        try:
            rounds = max(1, min(3, int(_one(qs, "rounds") or "2")))
        except ValueError:
            rounds = 2
        model = _one(qs, "model") or STATE.get("run").meta.get("provider") or "deepseek"
        port = _one(qs, "port") or None
        run = STATE.get("run")

        self._sse_start()
        self._sse("stage", {"stage": "repair", "status": "running"})
        gen = CodeGenerator(model)
        verifier = Verifier(port=port)
        cur_code = code
        final_result: Dict[str, Any] = {}
        final_ok = False
        try:
            for idx in range(rounds + 1):
                self._sse("log", {"msg": f"第 {idx} 轮验证开始…", "level": "hi"})
                result = verifier.verify(cur_code, parsed, code_path)
                diags = parse_stage_logs(result.get("stages", []))
                final_result = result
                final_ok = bool(result.get("ok"))
                self._sse("round", {
                    "index": idx, "ok": final_ok,
                    "stages": [{"stage": s["stage"],
                                "status": "skip" if s["skipped"] else ("pass" if s["ok"] else "fail"),
                                "duration": s["duration"], "errors": s["errors"]}
                               for s in result["stages"]],
                    "errors": [d.to_dict() for d in diags],
                })
                for s in result["stages"]:
                    status = "skip" if s["skipped"] else ("pass" if s["ok"] else "fail")
                    self._sse("stage", {"stage": f"r{idx}-{s['stage']}", "status": status})
                    self._sse("log", {"msg": f"  {s['stage']} → {status.upper()} {s['duration']:.2f}s",
                                      "level": "ok" if status == "pass" else ("err" if status == "fail" else "")})
                if run:
                    for s in result["stages"]:
                        status = "skip" if s["skipped"] else ("pass" if s["ok"] else "fail")
                        run.stage(f"r{idx}-{s['stage']}", status,
                                  (s.get("log") or "")[-300:], s.get("duration"),
                                  [str(e) for e in s.get("errors") or []])
                if final_ok:
                    self._sse("log", {"msg": f"第 {idx} 轮通过，闭环完成 ✓", "level": "ok"})
                    break
                if idx >= rounds or not diags:
                    self._sse("log", {"msg": "无可回灌的结构化错误或已达轮数上限", "level": "err"})
                    break
                prompt = build_repair_prompt(
                    cur_code, diags, parsed, expect_tag=getattr(verifier, "expect_tag", ""))
                classes = sorted({d.code for d in diags})
                self._sse("repair", {
                    "index": idx, "errors": len(diags), "classes": classes,
                    "prompt": prompt[:600],
                })
                self._sse("log", {"msg": f"结构化错误 {len(diags)} 条（{', '.join(classes)}）"
                                         f"回灌 {model}，请求最小改动…", "level": "hi"})
                if run:
                    run.stage(f"r{idx}-repair", "running",
                              f"{len(diags)} 条结构化错误回灌：{', '.join(classes)}")
                try:
                    new_code = gen.generate_raw(prompt, parsed.get("chip", ""))
                    gate = guard_repair(cur_code, new_code, diags)
                    if not gate["ok"]:
                        self._sse("log", {"msg": f"修复稿删掉了 {len(gate['lost'])} 个"
                                                 "与报错无关的外设符号，要求重出并恢复…",
                                          "level": "err"})
                        new_code = gen.generate_raw(
                            prompt + guard_retry_block(gate["lost"]), parsed.get("chip", ""))
                        gate = guard_repair(cur_code, new_code, diags)
                    if not gate["ok"]:
                        msg = "修复稿仍删除外设符号（" + "、".join(gate["lost"]) + "），已拒绝应用"
                        self._sse("error", {"msg": msg})
                        if run:
                            run.stage(f"r{idx}-repair", "fail", msg)
                        break
                except Exception as exc:  # noqa: BLE001
                    self._sse("error", {"msg": f"修复生成失败: {exc}"})
                    if run:
                        run.stage(f"r{idx}-repair", "fail", str(exc))
                    break
                cur_code = new_code
                with open(code_path, "w", encoding="utf-8") as fh:
                    fh.write(cur_code)
                with _STATE_LOCK:
                    STATE["code"] = cur_code
                self._sse("code", {"code": cur_code, "round": idx + 1})
                self._sse("log", {"msg": f"改版固件已就绪（{len(cur_code.splitlines())} 行），进入下一轮验证"})
        finally:
            report_path = os.path.join(_tmpdir(), "report.html")
            render_report(final_result or {"ok": False, "stages": [], "errors": []},
                          parsed, report_path, {
                              "netlist": STATE.get("source") or "—",
                              "code": code_path,
                              "port": port or "未指定",
                              "mode": "结构化错误回灌自动改版",
                          })
            with _STATE_LOCK:
                STATE["code"] = cur_code
                STATE["report"] = report_path
                STATE["verify"] = final_result or STATE.get("verify")
            try:
                with open(report_path, encoding="utf-8") as fh:
                    if run:
                        run.write("report.html", fh.read())
            except OSError:
                pass
            if run:
                run.finish(final_ok)

        self._sse("result", {"ok": final_ok,
                             "errors": final_result.get("errors", [])})
        self._sse("done", {})

    def _api_artifact(self, qs: Dict[str, list]) -> None:
        kind = _one(qs, "kind") or "pinmap"
        path = STATE.get("pinmap") if kind == "pinmap" else STATE.get("report")
        if not path or not os.path.exists(path):
            self._json({"error": f"{kind} 还没生成"}, 404)
            return
        with open(path, "r", encoding="utf-8") as fh:
            self._html(fh.read())

    # -- 运行存档（可回溯化） ---------------------------------------------
    def _api_runs(self) -> None:
        runs = list_runs(60)
        self._json({"runs": runs, "summary": summarize(runs), "dir": runs_root()})

    def _api_run(self, qs: Dict[str, list]) -> None:
        run = Run.load(_one(qs, "id"))
        if not run:
            self._json({"error": "未找到该存档"}, 404)
            return
        env = read_env(run.id)
        from . import envfp
        repro = (env or {}).get("repro_command") or envfp.repro_command(run.meta)
        self._json({
            "meta": run.meta,
            "dir": run.dir,
            "code": run.read("code.ino") or "",
            "prompt": run.read("prompt.txt") or "",
            "integrity": verify_run(run.id),
            "env": env,
            "repro_command": repro,
        })

    def _api_run_verify(self, qs: Dict[str, list]) -> None:
        """存档完整性校验（对照 manifest.json 的 sha256）：ok / mismatch / missing / unverified / not_found。"""
        rid = _one(qs, "id")
        if not rid:
            self._json({"error": "缺少 id 参数"}, 400)
            return
        res = verify_run(rid)
        self._json(res, 404 if res.get("status") == "not_found" else 200)

    def _api_run_file(self, qs: Dict[str, list]) -> None:
        """按存档 id + 产物名取原始文件（引脚图 / 体检报告 / 代码 / 串口日志）。"""
        raw_name = _one(qs, "name")
        if raw_name and not is_safe_artifact_name(raw_name):
            self._json({"error": f"非法产物名（拒绝路径穿越）: {raw_name}",
                        "error_code": "E_ARTIFACT_MISSING"}, 400)
            return
        run = Run.load(_one(qs, "id"))
        name = raw_name
        if not run or not name:
            self._json({"error": "缺少 id 或 name 参数"}, 404)
            return
        path = os.path.join(run.dir, name)
        if not os.path.isfile(path):
            self._json({"error": f"产物不存在: {name}"}, 404)
            return
        ext = os.path.splitext(name)[1].lower()
        ctype = {
            ".html": "text/html; charset=utf-8",
            ".json": "application/json; charset=utf-8",
            ".txt": "text/plain; charset=utf-8",
            ".ino": "text/plain; charset=utf-8",
            ".log": "text/plain; charset=utf-8",
        }.get(ext, "application/octet-stream")
        with open(path, "rb") as fh:
            data = fh.read()
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


# ---------------------------------------------------------------------------
# 启动
# ---------------------------------------------------------------------------

def serve(host: str = "127.0.0.1", port: int = 8770) -> None:
    httpd = ThreadingHTTPServer((host, port), Handler)
    print(f"[PinPilot] 控制台已启动: http://{host}:{port}/")
    print("[PinPilot] 只监听本机回环地址，退出按 Ctrl+C")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n[PinPilot] 已停止")
    finally:
        httpd.server_close()
        if STATE.get("tmpdir") and os.path.isdir(STATE["tmpdir"]):
            shutil.rmtree(STATE["tmpdir"], ignore_errors=True)


UI_HTML = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>PinPilot 控制台</title>
<style>
  :root{
    --bg:#0b0f16; --panel:#111823; --line:#243040; --text:#c9d1d9; --muted:#7d8590;
    --accent:#2dd4bf; --err:#f85149; --warn:#d29922; --ok:#3fb950; --out:#58a6ff;
  }
  *{box-sizing:border-box}
  html,body{height:100%}
  body{margin:0;background:var(--bg);color:var(--text);overflow:hidden;
       font-family:"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;font-size:13px}
  .app{display:grid;grid-template-columns:340px minmax(0,1fr);height:100vh}
  aside{border-right:1px solid var(--line);padding:16px;overflow-y:auto;background:#0d1219}
  .brand{display:flex;align-items:center;gap:8px;margin-bottom:4px}
  .brand b{font-size:16px;letter-spacing:.4px}
  .brand em{color:var(--accent);font-style:normal}
  .sub{color:var(--muted);font-size:11.5px;line-height:1.6;margin-bottom:16px}
  label{display:block;color:var(--muted);font-size:11.5px;margin:12px 0 5px}
  input,select,textarea{width:100%;background:#0a1017;color:var(--text);
      border:1px solid var(--line);border-radius:8px;padding:8px 10px;font-size:12.5px;
      font-family:ui-monospace,Consolas,monospace}
  textarea{resize:vertical;min-height:58px;line-height:1.5}
  input:focus,select:focus,textarea:focus{outline:none;border-color:var(--accent)}
  .row{display:grid;grid-template-columns:1fr 1fr;gap:10px}
  .actions{display:grid;gap:8px;margin-top:18px}
  button{background:#16202c;color:var(--text);border:1px solid var(--line);
      border-radius:9px;padding:10px 12px;font-size:13px;cursor:pointer;
      text-align:left;transition:border-color .15s,background .15s}
  button:hover:not(:disabled){border-color:var(--accent);background:#1a2735}
  button:disabled{opacity:.45;cursor:not-allowed}
  button.primaryb{border-color:rgba(45,212,191,.45);color:var(--accent)}
  .steps{margin-top:18px;display:grid;gap:6px;font-size:12px}
  .step{display:flex;align-items:center;gap:8px;color:var(--muted)}
  .dot{width:8px;height:8px;border-radius:50%;background:#2b3646;flex:0 0 auto}
  .step.running .dot{background:var(--warn);animation:pulse 1s infinite}
  .step.pass .dot{background:var(--ok)}
  .step.fail .dot{background:var(--err)}
  .step.skip .dot{background:#4a5563}
  .step.pass,.step.fail{color:var(--text)}
  @keyframes pulse{0%,100%{opacity:1}50%{opacity:.35}}
  main{display:grid;grid-template-rows:minmax(0,1.15fr) minmax(0,.85fr) minmax(0,.7fr);
       gap:1px;background:var(--line)}
  .pane{background:var(--bg);display:flex;flex-direction:column;min-height:0}
  .pane-head{display:flex;align-items:center;gap:10px;padding:9px 16px;
      border-bottom:1px solid var(--line);color:var(--muted);font-size:12px}
  .pane-head b{color:var(--text);font-size:12.5px}
  .pane-head a{margin-left:auto;color:var(--accent);text-decoration:none;font-size:11.5px}
  iframe{flex:1;border:0;width:100%;background:#0e131b}
  pre{margin:0;padding:14px 16px;overflow:auto;flex:1;
      font-family:ui-monospace,Consolas,monospace;font-size:12px;line-height:1.6;
      white-space:pre-wrap;word-break:break-word}
  #code{color:#9aa4b2}
  #log{color:#8b949e}
  #log .err{color:var(--err)}
  #log .ok{color:var(--ok)}
  #log .hi{color:var(--accent)}
  .empty{color:var(--muted);padding:16px;font-size:12px}
  .badge{margin-left:auto;font-size:11px;padding:2px 8px;border-radius:999px;
      background:#1b2532;color:var(--muted)}
  .badge.ok{background:rgba(63,185,80,.15);color:var(--ok)}
  .badge.bad{background:rgba(248,81,73,.15);color:var(--err)}
  /* 历史存档抽屉：可回溯每次运行的输入、产物与阶段时间线 */
  .drawer{position:fixed;inset:0 0 0 auto;width:min(880px,94vw);background:#0d1219;
      border-left:1px solid var(--line);transform:translateX(104%);
      transition:transform .22s ease;display:flex;flex-direction:column;z-index:60;
      box-shadow:-18px 0 46px rgba(0,0,0,.45)}
  .drawer.open{transform:translateX(0)}
  .drawer-head{display:flex;align-items:center;gap:10px;padding:12px 16px;
      border-bottom:1px solid var(--line)}
  .drawer-head b{font-size:14px}
  .drawer-head button{margin-left:auto;padding:6px 12px;font-size:12px;width:auto}
  .drawer-body{flex:1;overflow:auto;padding:12px 16px;display:grid;gap:12px;align-content:start}
  .rcard{border:1px solid var(--line);border-radius:10px;padding:10px 12px;cursor:pointer;
      background:#0f1620;transition:border-color .15s,background .15s}
  .rcard:hover{border-color:var(--accent);background:#121b26}
  .rcard .top{display:flex;align-items:center;gap:8px;font-size:12.5px}
  .rcard .meta{color:var(--muted);font-size:11.5px;margin-top:6px;line-height:1.5;
      white-space:pre-wrap;word-break:break-all}
  .detailbox{border:1px solid var(--line);border-radius:10px;padding:12px;background:#0f1620}
  .detailbox h4{margin:0 0 8px;font-size:13px;color:var(--text)}
  .tl{margin:6px 0 0;padding:0;list-style:none;font-size:12px}
  .tl li{display:flex;flex-wrap:wrap;gap:8px;padding:5px 0;
      border-bottom:1px dashed #1b2532;align-items:baseline}
  .tl li .repaircard{flex:1 1 100%;margin:4px 0 2px}
  .tl li span.t{color:var(--muted);width:62px;flex:0 0 auto;font-family:ui-monospace,Consolas,monospace}
  .tl li span.n{width:70px;flex:0 0 auto;color:var(--text)}
  .tl li span.s{width:42px;flex:0 0 auto;font-size:11px}
  .tl li.pass span.s{color:var(--ok)} .tl li.fail span.s{color:var(--err)}
  .tl li.skip span.s{color:var(--muted)} .tl li.running span.s{color:var(--warn)}
  .arts{display:flex;flex-wrap:wrap;gap:6px;margin-top:10px}
  .arts a{font-size:11.5px;padding:5px 9px;border:1px solid var(--line);border-radius:7px;
      color:var(--accent);text-decoration:none;background:#0a1017}
  .arts a:hover{border-color:var(--accent)}
  #histCode{max-height:280px;overflow:auto;background:#080c12;border-radius:8px;padding:10px;
      font-family:ui-monospace,Consolas,monospace;font-size:11.5px;line-height:1.55;
      white-space:pre-wrap;word-break:break-word;margin:0}
  .runid{font-family:ui-monospace,Consolas,monospace;font-size:10.5px;color:var(--muted);
      margin-top:10px;line-height:1.5;word-break:break-all}
  .rcard .replay{width:auto;padding:4px 10px;font-size:11px;margin-top:8px;
      border-color:rgba(45,212,191,.4);color:var(--accent)}
  .tl li.repair span.s{color:var(--accent)}
  .repaircard{border:1px solid rgba(45,212,191,.35);background:#0e1a22;border-radius:8px;
      padding:8px 10px;margin-top:8px;font-size:11.5px;line-height:1.55;color:var(--accent)}
  .step.repairing .dot{background:var(--accent);animation:pulse 1s infinite}
  /* 整改建议（Pin Advisor）：仅在静态校验发现引脚冲突时注入，无违规不占位 */
  #advisorHost:empty{display:none}
  .advisor-box{border-bottom:1px solid var(--line);background:#0d191c;
      max-height:46%;overflow:auto;flex:0 0 auto}
  .advisor-head{display:flex;align-items:center;gap:10px;padding:8px 16px;
      border-bottom:1px solid #1b2d30;color:var(--accent);font-size:12.5px}
  .advisor-head .badge{margin-left:auto}
  .adv-verify{padding:6px 16px;font-size:11.5px;color:var(--accent);
      border-bottom:1px solid #1b2d30;background:#0b151a}
  .advisor-body{padding:8px 16px;display:grid;gap:8px}
  .adv-card{border:1px solid rgba(45,212,191,.28);border-radius:8px;
      background:#0b151a;padding:8px 10px;font-size:11.5px;line-height:1.55}
  .adv-title{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
  .adv-pin{font-family:ui-monospace,Consolas,monospace;color:var(--err);font-weight:700}
  .adv-kind{color:var(--warn);font-size:11px}
  .adv-net{color:var(--muted);font-size:11px;font-family:ui-monospace,Consolas,monospace}
  .adv-reason{color:var(--text);margin-top:3px}
  .adv-cands{margin:5px 0 0;padding-left:16px;color:var(--accent)}
  .adv-cands b{font-family:ui-monospace,Consolas,monospace}
  .adv-none{color:var(--warn);margin-top:4px}
  /* 静态违规根因分组（组头 + 展开明细），无分组数据时兼容旧日志输出 */
  #rcHost:empty{display:none}
  .rc-box{border-bottom:1px solid var(--line);background:#0e1622;
      max-height:32%;overflow:auto;flex:0 0 auto;padding:8px 16px}
  .rc-title{color:var(--muted);font-size:12px;margin-bottom:6px}
  .rc-group{border:1px solid var(--line);border-radius:8px;margin-bottom:6px;
      background:#0b131e;font-size:11.5px}
  .rc-group.error{border-color:rgba(248,81,73,.4)}
  .rc-group.warn{border-color:rgba(210,153,34,.4)}
  .rc-group summary{cursor:pointer;padding:6px 10px;display:flex;gap:8px;
      align-items:center;flex-wrap:wrap;line-height:1.5}
  .rc-sev{font-size:10px;padding:1px 7px;border-radius:999px}
  .rc-sev.error{background:rgba(248,81,73,.16);color:var(--err)}
  .rc-sev.warn{background:rgba(210,153,34,.16);color:var(--warn)}
  .rc-meta{margin-left:auto;color:var(--muted);font-family:ui-monospace,Consolas,monospace}
  .rc-detail{margin:0;padding:6px 10px 8px 26px;color:var(--text);line-height:1.6}
</style>
</head>
<body>
<div class="app">
  <aside>
    <div class="brand"><b>Pin<em>Pilot</em></b><span class="badge" id="connBadge">本地</span></div>
    <div class="sub">工程网表 → 引脚复用表 → AI 固件 → 编译烧录 → 串口回读。<br>所有环节本机执行，不上传工程文件。</div>

    <label>工程 / 网表路径</label>
    <input id="src" value="tests\\fixtures\\esp32s3_schematic.json" spellcheck="false">

    <div class="row">
      <div><label>芯片</label>
        <select id="chip">
          <option value="">自动识别</option>
          <option value="esp32s3">ESP32-S3</option>
          <option value="esp32">ESP32</option>
          <option value="esp8266">ESP8266</option>
          <option value="esp01">ESP-01</option>
        </select>
      </div>
      <div><label>模型</label>
        <select id="model">
          <option value="deepseek">DeepSeek</option>
          <option value="qwen">通义千问</option>
          <option value="zhipu">智谱 glm-4-flash</option>
          <option value="siliconflow">硅基流动</option>
          <option value="moonshot">Kimi k3</option>
          <option value="minimax">MiniMax</option>
          <option value="claude">Claude</option>
        </select>
      </div>
    </div>

    <label>串口（不选则跳过烧录）</label>
    <select id="port"><option value="">不烧录 / 已烧过</option></select>

    <label>生成需求</label>
    <textarea id="goal" spellcheck="false">根据引脚复用表生成外设驱动，并打印 PINPilot_OK 验证标记</textarea>

    <div class="actions">
      <button id="btnParse" class="primaryb">1 · 解析网表，出引脚图</button>
      <button id="btnGen">2 · 调模型生成固件</button>
      <button id="btnVerify">3 · 编译 / 烧录 / 串口验证</button>
      <button id="btnRepair">4 · 失败自动修复（结构化错误回灌）</button>
      <button id="btnSerial">串口监视 15 秒</button>
      <button id="btnHist">🗂 历史运行（回看输入、产物、时间线）</button>
      <button id="btnMatrix">📊 多厂商实测矩阵（5 家 × 3 案例）</button>
    </div>

    <div class="steps">
      <div class="step" id="s-static"><span class="dot"></span>静态校验（引脚是否出自网表）</div>
      <div class="step" id="s-compile"><span class="dot"></span>编译（arduino-cli）</div>
      <div class="step" id="s-upload"><span class="dot"></span>烧录（写入板子）</div>
      <div class="step" id="s-serial"><span class="dot"></span>串口回读 PINPilot_OK</div>
    </div>
    <div class="runid" id="runId"></div>
  </aside>

  <main>
    <section class="pane">
      <div class="pane-head"><b>引脚映射</b><span id="parseInfo">尚未解析</span>
        <a href="/api/artifact?kind=pinmap" target="_blank">新窗口打开 ↗</a></div>
      <iframe id="pinmap" src="about:blank"></iframe>
    </section>

    <section class="pane">
      <div class="pane-head"><b>固件代码</b><span id="codeInfo">尚未生成</span>
        <a id="reportLink" href="/api/artifact?kind=report" target="_blank">体检报告 ↗</a></div>
      <pre id="code">点「2 · 调模型生成固件」，这里会显示模型返回的 .ino 全文。</pre>
    </section>

    <section class="pane">
      <div id="advisorHost"></div>
      <div id="rcHost"></div>
      <div class="pane-head"><b>运行日志</b><span class="badge" id="runBadge">空闲</span></div>
      <pre id="log"></pre>
    </section>
  </main>
</div>

<!-- 历史存档抽屉：任何一次运行都能回看输入、产物与阶段时间线 -->
<div id="hist" class="drawer">
  <div class="drawer-head">
    <b>运行存档</b><span class="badge" id="histSummary">读取中</span>
    <span class="badge" id="histDir">runs/</span>
    <button id="histClose">关闭</button>
  </div>
  <div class="drawer-body">
    <div id="histList"></div>
    <div id="histDetail"></div>
  </div>
</div>

<script>
var $ = function(id){ return document.getElementById(id); };
var logEl = $('log');

function stamp(){
  var d = new Date();
  return ('0'+d.getHours()).slice(-2)+':'+('0'+d.getMinutes()).slice(-2)+':'+('0'+d.getSeconds()).slice(-2);
}
function log(msg, cls){
  var line = document.createElement('div');
  if(cls){ line.className = cls; }
  line.textContent = '[' + stamp() + '] ' + msg;
  logEl.appendChild(line);
  logEl.scrollTop = logEl.scrollHeight;
}
function setRun(text, cls){
  var b = $('runBadge');
  b.textContent = text;
  b.className = 'badge' + (cls ? ' ' + cls : '');
}
function setStep(stage, status){
  var el = $('s-' + stage);
  if(!el) return;
  el.className = 'step ' + (status || '');
}
function resetSteps(){
  ['static','compile','upload','serial'].forEach(function(s){ setStep(s, ''); });
  renderRootCauses([]);
}
var ACTIONS = ['btnParse','btnGen','btnVerify','btnRepair','btnSerial'];
function setBusy(on){
  ACTIONS.forEach(function(id){ if($(id)) $(id).disabled = !!on; });
  if(on){ setRun('运行中', ''); }
}

// 整改建议（Pin Advisor）：静态校验有引脚冲突时才渲染，无违规不占位
function clearAdvisor(){
  var host = $('advisorHost');
  if(host){ host.innerHTML = ''; }
}
function loadAdvisor(chip, fallback){
  var q = chip ? '?chip=' + encodeURIComponent(chip) : '';
  return fetch('/api/advise' + q).then(function(r){ return r.json(); })
    .then(function(d){
      if(!((d && d.advices) || []).length && fallback && fallback.length){
        var advices = [];
        fallback.forEach(function(v){
          if(v && v.suggestion){
            var m = /GPIO(\\d+)/i.exec(String(v.msg || ''));
            advices.push({pin: m ? 'GPIO' + m[1] : (v.pin || ''),
              kind_label: v.id || v.name || '', net: '',
              reason: v.msg || '', candidates: [], suggestion: v.suggestion});
          }
        });
        if(advices.length){ renderAdvisor({advices: advices}); return; }
      }
      renderAdvisor(d);
    })
    .catch(function(){ /* 静默：不影响主流程 */ });
}
function renderAdvisor(d){
  var host = $('advisorHost');
  if(!host) return;
  host.innerHTML = '';
  var advices = (d && d.advices) || [];
  if(!advices.length) return;
  var box = el('div', 'advisor-box');
  var head = el('div', 'advisor-head');
  head.appendChild(el('b', null, '整改建议（Pin Advisor）'));
  head.appendChild(el('span', 'badge bad', advices.length + ' 处引脚冲突'));
  box.appendChild(head);
  if(d && d.verification){
    var v = d.verification;
    var b = v.before || {}, a = v.after || {};
    if(b.violation_count !== undefined && a.violation_count !== undefined){
      box.appendChild(el('div', 'adv-verify',
        '建议前/后静态结果（未上板）：前 ' + b.violation_count + ' 条 → 后 ' + a.violation_count + ' 条'));
    }
  }
  var body = el('div', 'advisor-body');
  // 仅 UI 按 pin 聚合：同脚多条建议合一张卡，列全部 kind 与各自建议（advise JSON 不变）
  var byPin = {};
  var pinOrder = [];
  advices.forEach(function(a){
    var k = a.pin || '—';
    if(!byPin[k]){ byPin[k] = []; pinOrder.push(k); }
    byPin[k].push(a);
  });
  pinOrder.forEach(function(k){
    var items = byPin[k];
    var card = el('div', 'adv-card');
    var title = el('div', 'adv-title');
    title.appendChild(el('span', 'adv-pin', k));
    items.forEach(function(a){
      title.appendChild(el('span', 'adv-kind', a.kind_label || a.kind || '违规'));
    });
    var nets = items.map(function(a){ return a.net; }).filter(Boolean);
    if(nets.length){ title.appendChild(el('span', 'adv-net', nets.join(' / '))); }
    card.appendChild(title);
    items.forEach(function(a){
      if(a.reason){ card.appendChild(el('div', 'adv-reason', a.reason)); }
      var cands = a.candidates || [];
      if(cands.length){
        var ul = el('ul', 'adv-cands');
        cands.forEach(function(c){
          var li = el('li');
          li.appendChild(el('b', null, c.pin || '—'));
          li.appendChild(el('span', null, ' — ' + (c.reason || '')));
          ul.appendChild(li);
        });
        card.appendChild(ul);
      } else {
        card.appendChild(el('div', 'adv-none', a.suggestion || '无可行替代脚'));
      }
    });
    body.appendChild(card);
  });
  box.appendChild(body);
  host.appendChild(box);
}

// 静态违规根因分组：组头 + 展开明细；无 root_causes 时不占位，保留旧日志逐条输出
function renderRootCauses(groups){
  var host = $('rcHost');
  if(!host) return;
  host.innerHTML = '';
  if(!groups || !groups.length) return;
  var box = el('div', 'rc-box');
  box.appendChild(el('div', 'rc-title', '静态违规根因归并（' + groups.length + ' 组，点击展开逐条明细）'));
  groups.forEach(function(g){
    var sev = g.severity === 'error' ? 'error' : 'warn';
    var det = el('details', 'rc-group ' + sev);
    var sum = el('summary');
    sum.appendChild(el('span', 'rc-sev ' + sev, sev === 'error' ? '阻断' : '提示'));
    sum.appendChild(el('b', null, g.root_cause || ''));
    sum.appendChild(el('span', 'rc-meta',
      '规则 ' + ((g.rule_ids || []).join('/') || '—') + ' · ' + (g.count || 0) + ' 条'));
    det.appendChild(sum);
    var ul = el('ul', 'rc-detail');
    (g.hits || []).forEach(function(h){
      var li = el('li');
      li.textContent = (h.id ? '[' + h.id + '] ' : '') + (h.msg || h.reason || '');
      ul.appendChild(li);
    });
    det.appendChild(ul);
    box.appendChild(det);
  });
  host.appendChild(box);
}

// 串口列表
fetch('/api/ports').then(function(r){ return r.json(); }).then(function(d){
  var sel = $('port');
  (d.ports || []).forEach(function(p){
    var opt = document.createElement('option');
    opt.value = p.device;
    opt.textContent = p.device + ' — ' + (p.desc || '');
    sel.appendChild(opt);
  });
  if((d.ports || []).length){
    log('检测到 ' + d.ports.length + ' 个串口：' + d.ports.map(function(p){return p.device;}).join(', '));
  } else {
    log('未检测到串口，第 3 步会跳过烧录与串口环节（软件模式）');
  }
});

function srcParams(){
  var v = $('src').value.trim();
  var isNetlist = /\\.json$/i.test(v);
  return (isNetlist ? 'netlist=' : 'project=') + encodeURIComponent(v)
       + '&chip=' + encodeURIComponent($('chip').value);
}

// 1 解析
$('btnParse').onclick = function(){
  var btn = this;
  setBusy(true);
  setRun('解析中', '');
  log('解析网表：' + $('src').value.trim(), 'hi');
  fetch('/api/parse?' + srcParams())
    .then(function(r){ return r.json(); })
    .then(function(d){
      if(d.error){ log('解析失败：' + d.error, 'err'); setRun('解析失败', 'bad'); return; }
      log('识别芯片 ' + d.chip + '，引脚 ' + d.pins + ' 条；风险 ' + (d.stats && d.stats.issues || 0)
          + '（阻断 ' + (d.stats && d.stats.errors || 0) + '）', 'ok');
      $('parseInfo').textContent = d.chip + ' · ' + d.pins + ' 引脚';
      $('pinmap').src = '/api/artifact?kind=pinmap&t=' + Date.now();
      setRun('已解析', 'ok');
      if(d.run){ $('runId').textContent = '本次存档：runs/' + d.run; }
      loadAdvisor(d.chip);
      loadRuns();
    })
    .catch(function(e){ log('请求异常：' + e, 'err'); })
    .then(function(){ setBusy(false); });
};

// 2 生成（SSE）
$('btnGen').onclick = function(){
  var btn = this;
  logEl.innerHTML = '';
  setBusy(true);
  resetSteps();
  setRun('生成中', '');
  var url = '/api/generate?' + srcParams()
          + '&model=' + encodeURIComponent($('model').value)
          + '&goal=' + encodeURIComponent($('goal').value);
  var es = new EventSource(url);
  es.addEventListener('log', function(ev){ log(JSON.parse(ev.data).msg); });
  es.addEventListener('code', function(ev){
    var d = JSON.parse(ev.data);
    $('code').textContent = d.code;
    $('codeInfo').textContent = d.code.split('\\n').length + ' 行 · ' + d.elapsed + 's';
    log('代码已就绪，可执行第 3 步', 'ok');
    setRun('已生成', 'ok');
  });
  es.addEventListener('error', function(ev){
    if(ev.data){ log('错误：' + JSON.parse(ev.data).msg, 'err'); }
    setRun('生成失败', 'bad');
  });
  es.addEventListener('done', function(){ es.close(); setBusy(false); loadRuns(); });
  es.onerror = function(){
    if(es.readyState === 2){ es.close(); setBusy(false); }
  };
};

// 3 验证（SSE）
$('btnVerify').onclick = function(){
  var btn = this;
  setBusy(true);
  resetSteps();
  setRun('验证中', '');
  log('开始验证：静态 → 编译 → 烧录 → 串口', 'hi');
  var port = $('port').value;
  var es = new EventSource('/api/verify?port=' + encodeURIComponent(port));
  es.addEventListener('stage', function(ev){
    var d = JSON.parse(ev.data);
    if(d.status === 'running'){
      setStep(d.stage, 'running');
      log('▶ ' + d.stage + ' 开始');
    } else {
      setStep(d.stage, d.status);
      if(d.stage === 'static'){
        if(d.status === 'pass'){ clearAdvisor(); renderRootCauses([]); }
        else if(d.status === 'fail'){
          renderRootCauses(d.root_causes || []);
          loadAdvisor('', d.violations || []);
        }
      }
      var mark = d.status === 'pass' ? 'PASS' : (d.status === 'fail' ? 'FAIL' : 'SKIP');
      log('■ ' + d.stage + ' ' + mark + ' ' + (d.duration || 0) + 's',
          d.status === 'pass' ? 'ok' : (d.status === 'fail' ? 'err' : ''));
      (d.errors || []).forEach(function(e){ log('    ' + e, d.status === 'fail' ? 'err' : ''); });
    }
  });
  es.addEventListener('result', function(ev){
    var d = JSON.parse(ev.data);
    if(d.ok){ log('整条链路通过 ✓', 'ok'); setRun('全部通过', 'ok'); }
    else { log('存在阻断项：' + (d.errors || []).join(' / '), 'err'); setRun('未通过', 'bad'); }
  });
  es.addEventListener('error', function(ev){
    if(ev.data){ log('错误：' + JSON.parse(ev.data).msg, 'err'); }
  });
  es.addEventListener('done', function(){
    es.close(); setBusy(false);
    $('reportLink').href = '/api/artifact?kind=report&t=' + Date.now();
    loadRuns();
  });
  es.onerror = function(){
    if(es.readyState === 2){ es.close(); setBusy(false); }
  };
};

// 4 结构化错误回灌自动改版（SSE，逐轮显示失败 → 回灌 → 重试）
$('btnRepair').onclick = function(){
  if(!$('code').textContent || $('code').textContent.indexOf('点「2') === 0){
    log('先跑第 2 步生成固件，再执行自动修复', 'err'); return;
  }
  setBusy(true);
  resetSteps();
  setRun('自动修复中', '');
  log('启动结构化错误回灌：失败 → 抽取错误 → 重写 → 重验', 'hi');
  var es = new EventSource('/api/repair?model=' + encodeURIComponent($('model').value)
      + '&port=' + encodeURIComponent($('port').value) + '&rounds=2');
  es.addEventListener('round', function(ev){
    var d = JSON.parse(ev.data);
    log('■ 第 ' + d.index + ' 轮：' + (d.ok ? 'PASS' : 'FAIL')
        + '（结构化错误 ' + (d.errors || []).length + ' 条）', d.ok ? 'ok' : 'err');
    (d.errors || []).slice(0, 5).forEach(function(e){
      log('    [' + e.stage + '/' + e.code + '] ' + e.message.slice(0, 110), 'err');
    });
  });
  es.addEventListener('repair', function(ev){
    var d = JSON.parse(ev.data);
    log('↻ 错误 ' + d.errors + ' 条（' + (d.classes || []).join(', ')
        + '）回灌模型，请求最小改动重生成…', 'hi');
  });
  es.addEventListener('code', function(ev){
    var d = JSON.parse(ev.data);
    $('code').textContent = d.code;
    $('codeInfo').textContent = d.code.split('\\n').length + ' 行 · 修复第 ' + d.round + ' 版';
    log('改版固件已写入（' + d.code.split('\\n').length + ' 行）', 'ok');
  });
  es.addEventListener('error', function(ev){
    if(ev.data){ log('错误：' + JSON.parse(ev.data).msg, 'err'); }
  });
  es.addEventListener('result', function(ev){
    var d = JSON.parse(ev.data);
    log(d.ok ? '自动修复闭环通过 ✓' : '自动修复后仍未通过，请查看体检报告',
        d.ok ? 'ok' : 'err');
    setRun(d.ok ? '修复通过' : '修复未通过', d.ok ? 'ok' : 'bad');
  });
  es.addEventListener('done', function(){
    es.close(); setBusy(false);
    $('reportLink').href = '/api/artifact?kind=report&t=' + Date.now();
    loadRuns();
  });
  es.onerror = function(){
    if(es.readyState === 2){ es.close(); setBusy(false); }
  };
};
$('btnMatrix').onclick = function(){ window.open('/api/matrix', '_blank'); };

// 串口监视
$('btnSerial').onclick = function(){
  var port = $('port').value;
  if(!port){ log('先在「串口」里选一个端口', 'err'); return; }
  setBusy(true);
  log('监听 ' + port + ' 15 秒…', 'hi');
  var es = new EventSource('/api/serial?port=' + encodeURIComponent(port) + '&seconds=15');
  es.addEventListener('line', function(ev){
    var t = JSON.parse(ev.data).text;
    log('  ' + t, t.indexOf('PINPilot_OK') >= 0 ? 'ok' : '');
  });
  es.addEventListener('log', function(ev){ log(JSON.parse(ev.data).msg); });
  es.addEventListener('error', function(ev){
    if(ev.data){ log('错误：' + JSON.parse(ev.data).msg, 'err'); }
  });
  es.addEventListener('done', function(){ es.close(); setBusy(false); });
  es.onerror = function(){
    if(es.readyState === 2){ es.close(); setBusy(false); }
  };
};

// ---- 历史运行（可回溯化）：列表 / 详情 / 产物直取 ----
function el(tag, cls, text){
  var e = document.createElement(tag);
  if(cls){ e.className = cls; }
  if(text !== undefined){ e.textContent = text; }
  return e;
}
function okText(ok){
  if(ok === null || ok === undefined){ return '未完成'; }
  return ok ? 'PASS' : 'FAIL';
}
function loadRuns(){
  return fetch('/api/runs').then(function(r){ return r.json(); }).then(function(d){
    var s = d.summary || {};
    $('histSummary').textContent = '共 ' + (s.total || 0) + ' 条 · PASS ' + (s.passed || 0)
        + ' / FAIL ' + (s.failed || 0);
    if(d.dir){ $('histDir').textContent = d.dir; }
    var box = $('histList');
    box.innerHTML = '';
    var runs = d.runs || [];
    if(!runs.length){
      box.appendChild(el('div', 'empty',
        '还没有存档。跑一次 1 → 2 → 3，每个阶段的输入、产物与结论都会自动落盘。'));
      return;
    }
    runs.forEach(function(r){ box.appendChild(runCard(r)); });
  }).catch(function(){ /* 静默：不影响主流程 */ });
}
function runCard(r){
  var c = el('div', 'rcard');
  var top = el('div', 'top');
  top.appendChild(el('b', null, (r.chip || '—') + ' · ' + (r.provider || '—')));
  top.appendChild(el('span', 'badge' + (r.ok === true ? ' ok' : (r.ok === false ? ' bad' : '')),
    okText(r.ok)));
  c.appendChild(top);
  var m = el('div', 'meta');
  m.textContent = String(r.created_at || '').replace('T', ' ').slice(0, 19)
      + ' · ' + (r.model || '未选模型')
      + ' · ' + (r.duration || 0) + 's · ' + (r.stages_count || 0) + ' 个阶段'
      + ' · 入口 ' + (r.entry || '—')
      + (r.source ? '\\n' + r.source : '');
  c.appendChild(m);
  var rp = el('button', 'replay', '↻ 一键复跑（复用该次引脚表）');
  rp.onclick = function(ev){
    ev.stopPropagation();
    setBusy(true);
    log('复跑存档 ' + r.id + ' 的解析结果…', 'hi');
    fetch('/api/replay?id=' + encodeURIComponent(r.id)).then(function(resp){ return resp.json(); })
      .then(function(d){
        setBusy(false);
        if(d.error){ log('复跑失败：' + d.error, 'err'); return; }
        log('已载入存档引脚表：' + d.chip + ' · ' + d.pins + ' 引脚；新存档 runs/' + d.run, 'ok');
        $('parseInfo').textContent = d.chip + ' · ' + d.pins + ' 引脚（复跑）';
        $('pinmap').src = '/api/artifact?kind=pinmap&t=' + Date.now();
        $('runId').textContent = '本次存档：runs/' + d.run;
        loadAdvisor(d.chip);
        $('hist').classList.remove('open');
        loadRuns();
      }).catch(function(e){ setBusy(false); log('复跑异常：' + e, 'err'); });
  };
  c.appendChild(rp);
  c.onclick = function(){ showRun(r.id, c); };
  return c;
}
function showRun(id, cardEl){
  Array.prototype.forEach.call(document.querySelectorAll('.rcard'), function(n){
    n.style.borderColor = '';
  });
  if(cardEl){ cardEl.style.borderColor = 'var(--accent)'; }
  var box = $('histDetail');
  box.innerHTML = '';
  box.appendChild(el('div', 'empty', '读取存档 ' + id + ' …'));
  fetch('/api/run?id=' + encodeURIComponent(id)).then(function(r){ return r.json(); }).then(function(d){
    box.innerHTML = '';
    if(d.error){ box.appendChild(el('div', 'empty', d.error)); return; }
    var meta = d.meta || {};
    var wrap = el('div', 'detailbox');
    wrap.appendChild(el('h4', null,
      (meta.chip || '—') + ' · ' + (meta.provider || '—') + ' · ' + okText(meta.ok)
      + (meta.commit ? ' · commit ' + meta.commit : '') + ' · ' + (meta.duration || 0) + 's'));
    var tl = el('ul', 'tl');
    (meta.stages || []).forEach(function(st){
      var cls = st.status || '';
      if(String(st.name || '').indexOf('repair') >= 0 && cls === 'running') cls = 'repair';
      var li = el('li', cls);
      li.appendChild(el('span', 't', String(st.at || '').slice(11, 19)));
      li.appendChild(el('span', 'n', st.name || ''));
      li.appendChild(el('span', 's', String(st.status || '').toUpperCase()));
      var info = el('span', 'i',
        (st.detail || '').slice(0, 140) + (st.seconds != null ? '  ·  ' + st.seconds + 's' : ''));
      info.style.flex = '1';
      info.style.color = '#8b949e';
      info.style.fontSize = '11.5px';
      li.appendChild(info);
      tl.appendChild(li);
      if(String(st.name || '').indexOf('repair') >= 0 && (st.errors || []).length){
        var rc = el('div', 'repaircard', '回灌错误：' + st.errors.slice(0, 3).join(' ｜ '));
        li.appendChild(rc);
      }
    });
    wrap.appendChild(tl);
    var arts = el('div', 'arts');
    (meta.artifacts || []).forEach(function(name){
      var a = el('a', null, name);
      a.href = '/api/run/file?id=' + encodeURIComponent(id) + '&name=' + encodeURIComponent(name);
      a.target = '_blank';
      arts.appendChild(a);
    });
    wrap.appendChild(arts);
    box.appendChild(wrap);
    if(d.code){
      var cw = el('div', 'detailbox');
      cw.appendChild(el('h4', null, '固件代码（存档原文，未重新生成）'));
      var pre = el('pre', null, d.code);
      pre.id = 'histCode';
      cw.appendChild(pre);
      box.appendChild(cw);
    }
  }).catch(function(e){
    box.innerHTML = '';
    box.appendChild(el('div', 'empty', '读取失败：' + e));
  });
}

$('btnHist').onclick = function(){ $('hist').classList.add('open'); loadRuns(); };
$('histClose').onclick = function(){ $('hist').classList.remove('open'); };
document.addEventListener('keydown', function(ev){
  if(ev.key === 'Escape'){ $('hist').classList.remove('open'); }
});

loadRuns();
log('控制台就绪。第 1 步读网表，第 2 步生成，第 3 步上板子验证。');
</script>
</body>
</html>
"""

