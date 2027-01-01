# -*- coding: utf-8 -*-
"""compile_advice_sweep.py — 补丁后代码的**真实编译复核**（本地 arduino-cli）

为什么要做：
    ``advice_sweep.py`` 只证明补丁后**静态规则**转 PASS（static_only）。DeepSeek 对抗评审
    指出「4/4 可能是为过规则而补丁」，静态通过不等于能编译。本工具对 4 个存量失败样本
    应用 ``codefix`` 补丁后，用本机 arduino-cli + 已装核心做真实编译，把结果落盘
    ``docs/compile_advice_sweep.json``。

两种模式：
    * 默认 / ``--check``：**不调用编译器**，只重算确定性字段（补丁后代码 sha256、FQBN、
      静态复验结论、人工复核数）并与落盘 JSON 比对，同时校验编译记录字段完整。CI 用这一模式，
      不依赖 arduino-cli 与开发板。
    * ``--run-compile``：在本机真实编译（耗时数分钟），重写 JSON。编译失败/超时**如实记录**，
      不预设 4/4 通过；失败原因区分 compile_error / timeout / env_missing。

口径边界：
    * 只编译补丁后的**临时副本**，不覆盖仓库里的 generated_*.ino；
    * 编译通过 ≠ 上板通过；仍未烧录、未串口回读；
    * 本指标单列，不覆盖冻结口径「现行静态复评 11/15」与「真实编译 12/15」（那是原始产物口径）。
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from typing import Any, Dict, List, Optional

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)
sys.path.insert(0, os.path.join(ROOT, "tools"))

import advice_sweep                                # noqa: E402
from pinpilot import codefix                        # noqa: E402

OUT = os.path.join(ROOT, "docs", "compile_advice_sweep.json")
DEFAULT_TIMEOUT_S = 300

# 与 verifier._fqbn 保持一致（esp01 用 generic:eesz=1M；esp8266 用 nodemcuv2）
FQBN = {
    "esp32s3": "esp32:esp32:esp32s3",
    "esp32": "esp32:esp32:esp32",
    "esp8266": "esp8266:esp8266:nodemcuv2",
    "esp01": "esp8266:esp8266:generic:eesz=1M",
}

STATIC_KEYS = ("code_sha256", "original_sha256", "fqbn", "after_static_ok",
               "after_error_count", "manual_review_count")


def fqbn_for(chip: str) -> str:
    return FQBN.get((chip or "").lower(), "")


def _sha256(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _arduino_version(runner=subprocess.run) -> str:
    try:
        proc = runner(["arduino-cli", "version", "--format", "json"],
                      capture_output=True, text=True, timeout=30)
        if proc.returncode == 0:
            try:
                data = json.loads(proc.stdout)
                return str(data.get("VersionString") or data.get("Version") or "").strip()
            except Exception:
                pass
        return (proc.stdout or proc.stderr or "").strip().splitlines()[0][:80]
    except Exception as exc:  # pragma: no cover - 环境缺失分支
        return "unavailable: %s" % type(exc).__name__


try:  # 与 tools/check_local_paths.py 共用归一化/脱敏实现（r35 DS 终审建议）
    from check_local_paths import sanitize_text as _shared_sanitize_paths
except Exception:  # pragma: no cover - 极端打包环境兜底
    _shared_sanitize_paths = None

_USER_HOME_RE = re.compile(r"[A-Za-z]:[\\/]+Users[\\/]+[^\\/\"\s)]+")


def _sanitize_paths(text: str) -> str:
    """把本机用户目录路径替换为 <HOME>，避免公开证据泄露用户名/机器目录。"""
    if not text:
        return text
    if _shared_sanitize_paths is not None:
        return _shared_sanitize_paths(text)
    home = os.path.expanduser("~")
    text = text.replace(home, "<HOME>")
    text = text.replace(home.replace("\\", "\\\\"), "<HOME>")  # JSON 转义形态
    return _USER_HOME_RE.sub("<HOME>", text)


def _is_postprocess_flake(tail: str) -> bool:
    """elf2bin 打包后处理抖动：链接已完成，缺段是 objdump/打包阶段报的，不是编译器诊断。"""
    if "elf2bin" not in tail and "Unable to find size and start point" not in tail:
        return False
    compiler_errors = [
        ln for ln in tail.splitlines()
        if "error:" in ln and "Elf2BinException" not in ln and "Error during build" not in ln
    ]
    return not compiler_errors


def static_record(sample: Dict[str, Any], meta: Dict[str, Any]) -> Dict[str, Any]:
    """重算不依赖编译器的确定性字段。"""
    case, provider = sample["case"], sample["provider"]
    path = advice_sweep._code_path(case, provider)
    code = advice_sweep._read(path)
    fix = codefix.fix_code(code, meta["parsed"])
    chip = str(meta["parsed"].get("chip") or sample.get("chip") or "")
    return {
        "key": "%s/%s" % (case, provider),
        "case": case,
        "provider": provider,
        "sketch": "%s_%s" % (case, provider),
        "chip": chip,
        "fqbn": fqbn_for(chip),
        "original_sha256": _sha256(code),
        "code_sha256": _sha256(fix["patched_code"]),
        "after_static_ok": fix["after_static_ok"],
        "after_error_count": fix["after_error_count"],
        "manual_review_count": fix["manual_review_count"],
        "residual_errors": fix["residual_errors"],
    }


def _stage_sketch(name: str, code: str, stage_root: str) -> str:
    sketch_dir = os.path.join(stage_root, name)
    os.makedirs(sketch_dir, exist_ok=True)
    with io.open(os.path.join(sketch_dir, name + ".ino"), "w",
                 encoding="utf-8", newline="\n") as fh:
        fh.write(code)
    return sketch_dir


def _extract_error_lines(tail: str, limit: int = 20) -> List[str]:
    out = []
    for line in tail.splitlines():
        s = line.strip()
        if "error:" in s or "undefined reference" in s or "Elf2BinException" in s:
            out.append(s[:300])
    return out[-limit:]


def attach_compile(rec: Dict[str, Any], code: str, stage_root: str,
                   runner=subprocess.run, timeout_s: int = DEFAULT_TIMEOUT_S) -> None:
    """在记录上原地附加真实编译结果；任何失败都落成字段而不是抛断。

    esp8266 core 3.1.2 的 elf2bin 后处理偶发
    「Unable to find size and start point ... for .text」（编译链接本身已成功，
    多为增量缓存/后处理抖动）：首次遇到该特征时自动 ``--clean`` 重试一次，
    并在 retry_reasons 里如实记录。
    """
    if not rec["fqbn"]:
        rec.update(compile_ok=False, returncode=None, duration_s=0.0, attempts=0,
                   fail_reason="env_missing", retry_reasons=[], error_lines=[],
                   attempts_log=[], error_tail="未知芯片 %r，无法映射 FQBN" % rec.get("chip"))
        return
    sketch_dir = _stage_sketch(rec["sketch"], code, stage_root)
    started = __import__("time").monotonic()
    attempts = 0
    retry_reasons: List[str] = []
    attempts_log: List[Dict[str, Any]] = []
    last_tail = ""
    last_rc = None
    clean = False
    try:
        while attempts < 3:
            attempts += 1
            cmd = ["arduino-cli", "compile", "--fqbn", rec["fqbn"], "--warnings", "none"]
            if clean:
                cmd.append("--clean")
            cmd.append(sketch_dir)
            t0 = __import__("time").monotonic()
            proc = runner(cmd, capture_output=True, text=True,
                          timeout=timeout_s, encoding="utf-8", errors="replace")
            dur = round(__import__("time").monotonic() - t0, 1)
            last_tail = _sanitize_paths(
                ((proc.stdout or "") + "\n" + (proc.stderr or ""))[-6000:])
            last_rc = proc.returncode
            flake = _is_postprocess_flake(last_tail)
            attempts_log.append({"attempt": attempts, "clean": clean, "returncode": last_rc,
                                 "duration_s": dur, "postprocess_flake": flake})
            if proc.returncode == 0:
                break
            if flake and attempts < 3:
                why = "elf2bin 后处理抖动（无编译器 error 诊断），第 %d 次尝试用 --clean" % (attempts + 1)
                retry_reasons.append(why)
                clean = True
                continue
            break
    except subprocess.TimeoutExpired as exc:
        duration = round(__import__("time").monotonic() - started, 1)
        tail = ((exc.stdout or "") if isinstance(exc.stdout, str) else "") + \
               ((exc.stderr or "") if isinstance(exc.stderr, str) else "")
        tail = _sanitize_paths(tail or ("编译超时 %ss" % timeout_s))
        rec.update(compile_ok=False, returncode=None, duration_s=duration, attempts=attempts,
                   fail_reason="timeout", retry_reasons=retry_reasons, error_lines=[],
                   attempts_log=attempts_log, error_tail=tail[-4000:])
        return
    except FileNotFoundError as exc:
        rec.update(compile_ok=False, returncode=None, duration_s=0.0, attempts=0,
                   fail_reason="env_missing", retry_reasons=[], error_lines=[],
                   attempts_log=[], error_tail="未找到 arduino-cli：%s" % exc)
        return

    duration = round(__import__("time").monotonic() - started, 1)
    ok = last_rc == 0
    if ok:
        fail_reason = ""
    elif _is_postprocess_flake(last_tail):
        fail_reason = "postprocess_flake"
    else:
        fail_reason = "compile_error"
    rec.update(compile_ok=ok, returncode=last_rc, duration_s=duration, attempts=attempts,
               fail_reason=fail_reason, retry_reasons=retry_reasons,
               error_lines=_extract_error_lines(last_tail),
               attempts_log=attempts_log, error_tail=last_tail[-4000:])


def build_payload(run_compile: bool = False, runner=subprocess.run,
                 timeout_s: int = DEFAULT_TIMEOUT_S) -> Dict[str, Any]:
    sweep = advice_sweep.build()
    stage_root = tempfile.mkdtemp(prefix="pinpilot_compile_sweep_") if run_compile else None
    records: List[Dict[str, Any]] = []
    try:
        for sample in sweep["samples"]:
            meta = advice_sweep._load_case(sample["case"])
            rec = static_record(sample, meta)
            if run_compile:
                code = advice_sweep._read(advice_sweep._code_path(
                    sample["case"], sample["provider"]))
                fix = codefix.fix_code(code, meta["parsed"])
                attach_compile(rec, fix["patched_code"], stage_root,
                               runner=runner, timeout_s=timeout_s)
            else:
                rec.update(compile_ok=None, returncode=None, duration_s=None,
                           attempts=0, fail_reason="not_run_in_check_mode",
                           retry_reasons=[], error_lines=[], attempts_log=[],
                           error_tail="")
            records.append(rec)
    finally:
        if stage_root:
            shutil.rmtree(stage_root, ignore_errors=True)

    summary = {
        "samples": len(records),
        "static_turned_pass": sum(1 for r in records if r["after_static_ok"]),
        "manual_review": sum(r["manual_review_count"] for r in records),
    }
    if run_compile:
        summary.update({
            "compile_ok": sum(1 for r in records if r.get("compile_ok") is True),
            "compile_error": sum(1 for r in records
                                 if r.get("fail_reason") == "compile_error"),
            "postprocess_flake": sum(1 for r in records
                                    if r.get("fail_reason") == "postprocess_flake"),
            "timeout": sum(1 for r in records if r.get("fail_reason") == "timeout"),
            "env_missing": sum(1 for r in records if r.get("fail_reason") == "env_missing"),
            "retried": sum(1 for r in records if r.get("attempts", 1) > 1),
        })
    return {
        "generated_by": "tools/compile_advice_sweep.py",
        "metric": "补丁后代码真实编译复核（本地 arduino-cli；未烧录未上板）",
        "scope_note": (
            "编译对象是 codefix 补丁后的临时副本，不覆盖 generated_*.ino；compile_ok 仅代表"
            "arduino-cli 编译通过，不等于上板/串口回读通过。本指标单列，不覆盖冻结口径"
            "「现行静态复评 11/15」与「真实编译 12/15」（原始产物口径）。--check 不调用编译器，"
            "只核对确定性字段与编译记录结构。"
        ),
        "evidence_notes": [
            "2027-01-01 本机 arduino-cli 1.6.1（esp32:esp32 2.0.17、esp8266:esp8266 3.1.2）前台复跑取证。",
            "首跑在后台任务环境连续遇到 esp8266 elf2bin 后处理报错 "
            "「Unable to find size and start point ... for .text/.irom0.text」（编译链接已完成、"
            "无编译器 error 诊断，事后 objdump 复查看段表完整）；改前台分批复跑后最终 4/4 编译通过，"
            "其中 case2/zhipu 首次仍遇同一抖动，第 2 次 --clean 通过（见 attempts_log）。"
            "该现象判为 esp8266 3.1.2 elf2bin 后处理在本机的非确定性抖动（疑似杀软占用新生成 ELF），"
            "不是补丁代码的编译错误；工具保留最多 3 次尝试与 attempts_log，最终失败不刷绿、"
            "如实分类 postprocess_flake。",
            "case3/zhipu 静态复评 FAIL（C06 转人工）但编译通过：编译通过只证明语法/链接成立，"
            "不代表网表一致性或 UART0/SoftwareSerial 语义正确，两者口径不可互相替代。",
        ],
        "tool": {"arduino_cli": _arduino_version(runner) if run_compile else "not_run_in_check_mode"},
        "summary": summary,
        "samples": records,
    }


def verify_payload(payload: Dict[str, Any]) -> List[str]:
    """与现算的确定性字段比对；返回问题列表（空=通过）。"""
    problems: List[str] = []
    fresh = build_payload(run_compile=False)
    fresh_by_key = {(r["case"], r["provider"]): r for r in fresh["samples"]}
    old_by_key = {(r.get("case"), r.get("provider")): r for r in payload.get("samples", [])}

    if set(fresh_by_key) != set(old_by_key):
        problems.append("样本集合不一致：落盘 %s vs 现算 %s"
                        % (sorted(old_by_key), sorted(fresh_by_key)))
    for key, fr in fresh_by_key.items():
        old = old_by_key.get(key)
        if old is None:
            continue
        for k in STATIC_KEYS:
            if old.get(k) != fr[k]:
                problems.append("%s/%s 字段 %s 漂移：落盘 %r vs 现算 %r"
                                % (key[0], key[1], k, old.get(k), fr[k]))
        # 编译记录结构（真实跑过的文件必须有这些字段且类型正确）
        for k in ("compile_ok", "returncode", "duration_s", "attempts",
                  "fail_reason", "retry_reasons", "error_lines", "attempts_log",
                  "error_tail"):
            if k not in old:
                problems.append("%s/%s 缺编译记录字段 %s" % (key[0], key[1], k))
        if old.get("compile_ok") is True and old.get("returncode") != 0:
            problems.append("%s/%s compile_ok=true 但 returncode=%r"
                            % (key[0], key[1], old.get("returncode")))
        if old.get("compile_ok") is False and not old.get("fail_reason"):
            problems.append("%s/%s compile_ok=false 但缺 fail_reason" % key)
        if not isinstance(old.get("retry_reasons", []), list):
            problems.append("%s/%s retry_reasons 必须是列表" % key)

    # 汇总的静态计数必须与样本自洽
    for k in ("samples", "static_turned_pass", "manual_review"):
        if payload.get("summary", {}).get(k) != fresh["summary"][k]:
            problems.append("summary.%s 漂移：%r vs %r"
                            % (k, payload.get("summary", {}).get(k), fresh["summary"][k]))
    # 真实编译汇总（落盘文件必须是跑过的，计数与样本自洽）
    if any(r.get("fail_reason") not in (None, "not_run_in_check_mode")
           for r in payload.get("samples", [])):
        counts = {
            "compile_ok": sum(1 for r in payload["samples"] if r.get("compile_ok") is True),
            "compile_error": sum(1 for r in payload["samples"]
                                 if r.get("fail_reason") == "compile_error"),
            "postprocess_flake": sum(1 for r in payload["samples"]
                                     if r.get("fail_reason") == "postprocess_flake"),
            "timeout": sum(1 for r in payload["samples"] if r.get("fail_reason") == "timeout"),
            "env_missing": sum(1 for r in payload["samples"]
                               if r.get("fail_reason") == "env_missing"),
            "retried": sum(1 for r in payload["samples"] if r.get("attempts", 1) > 1),
        }
        for k, v in counts.items():
            if payload.get("summary", {}).get(k) != v:
                problems.append("summary.%s 与样本不自洽：%r vs %r"
                                % (k, payload.get("summary", {}).get(k), v))
    return problems


def _dump(data: Dict[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2, sort_keys=False) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="补丁后代码编译复核")
    ap.add_argument("--run-compile", action="store_true", help="本机真实编译并重写 JSON")
    ap.add_argument("--check", action="store_true", help="只核对落盘证据（CI 用，不编译）")
    ap.add_argument("--timeout", type=int, default=DEFAULT_TIMEOUT_S)
    ap.add_argument("--only", default="", help="逗号分隔，仅重编 case/provider（如 case2/zhipu）；其余沿用旧记录")
    args = ap.parse_args(argv)

    if args.run_compile:
        only = {x.strip() for x in args.only.split(",") if x.strip()}
        only_norm = {x.replace("/", "_") for x in only}
        previous: Dict[str, Dict[str, Any]] = {}
        if only and os.path.exists(OUT):
            try:
                old = json.load(io.open(OUT, encoding="utf-8"))
                previous = {s["key"]: s for s in old.get("samples", []) if "key" in s}
            except (OSError, ValueError):
                previous = {}

        data = build_payload(run_compile=False)
        stage_root = tempfile.mkdtemp(prefix="pinpilot_compile_")
        try:
            for rec in data["samples"]:
                if only and rec["key"] not in only and rec["key"].replace("/", "_") not in only_norm:
                    old = previous.get(rec["key"])
                    if old:
                        for k in ("compile_ok", "returncode", "duration_s", "attempts",
                                  "fail_reason", "retry_reasons", "error_lines",
                                  "attempts_log", "error_tail"):
                            if k in old:
                                rec[k] = old[k]
                    continue
                code = advice_sweep._read(advice_sweep._code_path(rec["case"], rec["provider"]))
                fix = codefix.fix_code(code, advice_sweep._load_case(rec["case"])["parsed"])
                attach_compile(rec, fix["patched_code"], stage_root, timeout_s=args.timeout)
        finally:
            shutil.rmtree(stage_root, ignore_errors=True)
        data["summary"] = {
            "samples": len(data["samples"]),
            "static_turned_pass": sum(1 for r in data["samples"] if r["after_static_ok"]),
            "manual_review": sum(r["manual_review_count"] for r in data["samples"]),
            "compile_ok": sum(1 for r in data["samples"] if r.get("compile_ok") is True),
            "compile_error": sum(1 for r in data["samples"]
                                 if r.get("fail_reason") == "compile_error"),
            "postprocess_flake": sum(1 for r in data["samples"]
                                     if r.get("fail_reason") == "postprocess_flake"),
            "timeout": sum(1 for r in data["samples"] if r.get("fail_reason") == "timeout"),
            "env_missing": sum(1 for r in data["samples"]
                               if r.get("fail_reason") == "env_missing"),
            "retried": sum(1 for r in data["samples"] if r.get("attempts", 1) > 1),
        }
        data["tool"]["arduino_cli"] = _arduino_version()
        data["generated_at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
        with io.open(OUT, "w", encoding="utf-8", newline="\n") as fh:
            fh.write(_dump(data))
        print("已写入 %s" % os.path.relpath(OUT, ROOT))
        print(json.dumps(data["summary"], ensure_ascii=False))
        for s in data["samples"]:
            print("  %-14s %-8s ok=%s rc=%s %ss %s att=%s"
                  % (s["case"] + "/" + s["provider"], s["fqbn"], s["compile_ok"],
                     s["returncode"], s["duration_s"], s["fail_reason"], s["attempts"]))
        return 0

    # 默认 / --check：核对落盘
    if not os.path.exists(OUT):
        print("缺少 docs/compile_advice_sweep.json；先在本机跑 python tools/compile_advice_sweep.py --run-compile")
        return 1
    with io.open(OUT, encoding="utf-8") as fh:
        payload = json.load(fh)
    problems = verify_payload(payload)
    if problems:
        print("编译复核证据不一致：")
        for p in problems:
            print("  -", p)
        return 1
    print("OK: docs/compile_advice_sweep.json 确定性字段与现算一致；"
          "编译结论 %s（%s）"
          % (payload["summary"].get("compile_ok", "未在本模式校验"),
             payload.get("tool", {}).get("arduino_cli", "")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
