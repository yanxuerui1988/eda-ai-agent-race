"""verifier.py — 编译 / 烧录 / 串口回读验证（硬件在环 HIL）

职责：
    1. 对生成代码做静态校验（引脚合法性、验证标记存在）；
    2.（可选）调用 arduino-cli 编译 / 烧录；
    3.（可选）打开串口回读 PINPilot_OK 标记判定功能；
    4. 失败时返回结构化错误，供 Workflow 回灌模型自动改版。

判定规则：
    - ``static`` 为必过环节；
    - ``compile`` / ``serial`` 为可选环节：缺少 arduino-cli、未接串口等环境缺失时
      记为 ``skipped``，不计入失败；只有真实执行后失败才记 FAIL。
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import time
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from . import datasheet, rules


@dataclass
class VerifyResult:
    ok: bool
    stage: str
    errors: List[str] = field(default_factory=list)
    log: str = ""
    skipped: bool = False
    duration: float = 0.0
    warnings: List[str] = field(default_factory=list)
    # 静态违规项明细（含 suggestion 字段，给「该接到哪个脚」的可执行建议）
    violations: List[Dict[str, Any]] = field(default_factory=list)
    # 根因归并（仅展示层，逐条明细与判定口径不变）
    root_causes: List[Dict[str, Any]] = field(default_factory=list)
    # 长任务超时/取消时带统一诊断码（E_JOB_TIMEOUT / E_JOB_CANCELLED）
    error_code: str = ""


class Verifier:
    """硬件在环验证器。"""

    def __init__(self, port: Optional[str] = None, expect_tag: str = "GPIO",
                 timeout: Optional[float] = None, cancel_check=None):
        self.port = port
        self.expect_tag = expect_tag
        baud = int(os.getenv("PINPILOT_BAUD", "115200"))
        self.baud = baud
        from .jobs import JobControl
        self.job = JobControl("verify", timeout)
        self.cancel_check = cancel_check

    def _check_job(self) -> None:
        """检查任务级超时/外部取消；命中抛 JobTimeout / JobCancelled。"""
        self.job.check()
        if callable(self.cancel_check):
            self.cancel_check()

    # ------------------------------------------------------------------ 静态

    def static_check(self, code: str, parsed: Dict[str, Any]) -> VerifyResult:
        """静态校验：走规则库（pinpilot/rules.py，共 34 条，编号见 docs/规则库.md）。

        返回的 ``errors`` 是阻断项（error 级），``warnings`` 是提示项（warn 级，
        不阻断、只记录）。规则库之外的语义/时序问题交给编译与串口回读。
        """
        report = rules.evaluate(code, parsed)
        return VerifyResult(ok=not report["errors"], stage="static",
                            errors=report["errors"],
                            warnings=report["warnings"],
                            violations=report["hits"],
                            root_causes=report["root_causes"])

    # 旧版逐条判定保留在 rules.py 的各规则函数里；这里只做规则库入口。

    # ------------------------------------------------------------------ 编译/烧录

    @staticmethod
    def _tool_env() -> Dict[str, str]:
        """构造子进程环境：Windows 上补回系统目录。

        arduino-cli 编译时会起 cmd.exe 子进程，若 PATH 缺 C:\\Windows\\System32，
        会报 ``exec: "cmd": executable file not found in %PATH%`` 并在 3 秒内退出，
        完全看不出是环境问题（ESP32 DevKit 真机实测踩到）。
        """
        env = os.environ.copy()
        if os.name == "nt":
            need = [r"C:\Windows\System32", r"C:\Windows", r"C:\Windows\System32\Wbem"]
            path = env.get("PATH", "")
            lower = path.lower()
            missing = [p for p in need if p.lower() not in lower]
            if missing:
                env["PATH"] = ";".join(missing) + ";" + path
        return env

    def _is_native_usb(self) -> bool:
        """端口是否为 ESP32-S3 芯片自带的 USB（Espressif VID 303A）。

        同一块板通常有两个 Type-C：一个走 CH343/CH340 转 UART，一个直通芯片
        原生 USB。插法不同，正确固件也不同，必须按端口自动判断。
        """
        if not self.port:
            return False
        try:
            from serial.tools import list_ports
            for p in list_ports.comports():
                if (p.device or "").upper() == self.port.upper():
                    return (p.vid == 0x303A) or ("303A" in (p.hwid or "").upper())
        except Exception:
            pass
        return False

    def _fqbn(self, chip: str) -> Optional[str]:
        # esp8266 用 nodemcuv2：ESP-12F 真机实测为 ESP8266EX、esptool 报 4MB，
        # 对应 NodeMCU 1.0 (ESP-12E) 板型。注意启动日志里的 "8Mbit(512KB+512KB)"
        # 是旧固件自己的 OTA 分区声明，不是真实容量，不能据此选板型。
        # ESP8266 core 3.x 已移除 esp01 / esp01_1m 板型，统一并入 generic；
        # ESP-01 实测 1MB，故用 eesz=1M。
        fqbn = {
            "esp32s3": "esp32:esp32:esp32s3",
            "esp32": "esp32:esp32:esp32",
            "esp8266": "esp8266:esp8266:nodemcuv2",
            "esp01": "esp8266:esp8266:generic:eesz=1M",
        }.get(chip)
        # ESP32-S3 走芯片原生 USB 时，Serial 必须重定向到 USB CDC，否则串口回读
        # 一个字节都收不到；走 CH343/CH340 的 UART 口时不能加，否则 Serial 跑到
        # USB 上、UART 口反而没了输出。两者固件二进制不同，只能按端口自动判。
        if fqbn and chip == "esp32s3" and self._is_native_usb():
            fqbn += ":CDCOnBoot=cdc"
        return fqbn

    def _stage_sketch(self, code_path: str) -> str:
        """把代码落到独立临时 sketch 目录，主文件与目录同名（CLI 要求）。"""
        sketch_dir = tempfile.mkdtemp(prefix="pinpilot_sketch_")
        main_ino = os.path.join(sketch_dir, os.path.basename(sketch_dir) + ".ino")
        with open(code_path, "r", encoding="utf-8") as src, \
                open(main_ino, "w", encoding="utf-8") as dst:
            dst.write(src.read())
        return sketch_dir

    # 首次全量编译在机械盘 + 杀毒实时扫描环境下可能远超 3 分钟（实测冷编译
    # 曾达 180s 以上）。超时不应让整条 run 崩溃，而是按 FAIL 进入错误回灌。
    compile_timeout = int(os.getenv("PINPILOT_COMPILE_TIMEOUT", "600"))

    def compile(self, code_path: str, chip: str,
                sketch_dir: Optional[str] = None,
                build_path: Optional[str] = None) -> VerifyResult:
        """调用 arduino-cli 编译（需安装 Arduino CLI + 对应开发板包）。"""
        self._check_job()
        fqbn = self._fqbn(chip)
        if not fqbn:
            return VerifyResult(False, "compile", [f"未知芯片编译目标: {chip}"])

        cli = os.getenv("ARDUINO_CLI", "arduino-cli")
        own_sketch = sketch_dir is None
        sketch_dir = sketch_dir or self._stage_sketch(code_path)
        try:
            cmd = [cli, "compile", "--fqbn", fqbn]
            if build_path:
                cmd += ["--build-path", build_path]
            cmd.append(sketch_dir)
            try:
                from .jobs import run_process
                result = run_process(
                    cmd, timeout=self.job.effective_timeout(self.compile_timeout),
                    env=self._tool_env(), cancel_check=self._check_job,
                )
            except FileNotFoundError:
                # 环境未装 arduino-cli：可选环节跳过，不计失败。
                return VerifyResult(
                    True, "compile",
                    ["未安装 arduino-cli，跳过编译（离线/软件模式正常）"],
                    skipped=True,
                )
            except subprocess.TimeoutExpired:
                # 任务级超时/取消：优先抛 JobAbort，由 verify() 记 aborted=timeout/cancelled
                self._check_job()
                # 真实出现过的异常：冷编译（新 build-path 全量重建）超过时限。
                # 以前这里直接抛 TimeoutExpired 打断整个 run，现在降级为 FAIL，
                # 让结构化错误回灌接管，下一轮可继续改版重验。
                return VerifyResult(
                    False, "compile",
                    [f"编译超时（>{self.compile_timeout}s）：首次全量编译过慢或工具链阻塞，"
                     f"可设 PINPILOT_COMPILE_TIMEOUT 放宽后重试"],
                )
        finally:
            if own_sketch:
                shutil.rmtree(sketch_dir, ignore_errors=True)
        if result.returncode != 0:
            # 诊断行（file:line:col: error: ...）走的是 stderr，必须完整带给
            # 结构化错误回灌，否则只能退回“整段日志”的粗糙回灌。
            diag = (result.stderr or "")
            if result.stdout:
                diag += "\n" + result.stdout
            return VerifyResult(False, "compile", [result.stderr[-2000:]], diag[-6000:])
        return VerifyResult(True, "compile", log=result.stdout[-1000:])

    def upload(self, code_path: str, chip: str,
               sketch_dir: Optional[str] = None,
               build_path: Optional[str] = None) -> VerifyResult:
        """调用 arduino-cli 烧录到指定串口；未指定串口则跳过。"""
        self._check_job()
        if not self.port:
            return VerifyResult(
                True, "upload", ["未指定 --port，跳过烧录（软件模式正常）"],
                skipped=True,
            )
        fqbn = self._fqbn(chip)
        if not fqbn:
            return VerifyResult(False, "upload", [f"未知芯片烧录目标: {chip}"])

        cli = os.getenv("ARDUINO_CLI", "arduino-cli")
        own_sketch = sketch_dir is None
        sketch_dir = sketch_dir or self._stage_sketch(code_path)
        try:
            # arduino-cli 的 upload 不接受 --build-path（那是 compile 专用），
            # 必须用 --input-dir 指向同一份构建产物，否则它会重新编译一遍。
            cmd = [cli, "upload", "-p", self.port, "--fqbn", fqbn]
            if build_path:
                cmd += ["--input-dir", build_path]
            cmd.append(sketch_dir)
            tmo_upload = self.job.effective_timeout(180)
            try:
                from .jobs import run_process
                result = run_process(
                    cmd, timeout=tmo_upload,
                    env=self._tool_env(), cancel_check=self._check_job,
                )
            except FileNotFoundError:
                return VerifyResult(
                    True, "upload",
                    ["未安装 arduino-cli，跳过烧录（离线/软件模式正常）"],
                    skipped=True,
                )
            except subprocess.TimeoutExpired:
                self._check_job()
                return VerifyResult(
                    False, "upload",
                    [f"烧录超时（>{tmo_upload}s）：已终止子进程树并释放锁"],
                )
        finally:
            if own_sketch:
                shutil.rmtree(sketch_dir, ignore_errors=True)
        if result.returncode != 0:
            return VerifyResult(False, "upload", [result.stderr[-1000:]], result.stdout)
        return VerifyResult(True, "upload", log=result.stdout[-1000:])

    # ------------------------------------------------------------------ 串口

    def serial_verify(self, timeout: float = 15.0) -> VerifyResult:
        """打开串口回读 PINPilot_OK 标记；未指定串口则跳过。"""
        self._check_job()
        if not self.port:
            return VerifyResult(
                True, "serial", ["未指定 --port，跳过串口验证（软件模式正常）"],
                skipped=True,
            )
        try:
            import serial  # type: ignore
        except ImportError:
            return VerifyResult(False, "serial", ["未安装 pyserial，无法串口验证"])
        expect = f"PINPilot_OK:{self.expect_tag}" if self.expect_tag else "PINPilot_OK"
        try:
            with serial.Serial(self.port, self.baud, timeout=1) as ser:
                # 烧录后芯片需要一次硬复位才会运行新固件；
                # 用 RTS 拉一次复位，等价于按一下 RST（ESP32 DevKit 的自动复位电路支持）。
                try:
                    ser.setDTR(False)
                    ser.setRTS(True)
                    time.sleep(0.1)
                    ser.setRTS(False)
                    time.sleep(0.05)
                except Exception:  # noqa: BLE001
                    pass
                deadline = time.time() + timeout
                buf = ""
                while time.time() < deadline:
                    self._check_job()
                    line = ser.readline().decode("utf-8", errors="ignore")
                    if line:
                        buf += line
                        if expect in line:
                            return VerifyResult(True, "serial", log=buf[-2000:])
        except Exception as exc:  # noqa: BLE001
            return VerifyResult(False, "serial", [f"串口打开失败: {exc}"])
        # 收到了 PINPilot_OK 但后缀不对，也要如实判失败：标记是自动修复流程的锚点，
        # 允许它漂移就等于放弃了“这份固件真的跑起来了”这个判据。
        if "PINPilot_OK" in buf:
            got = next((ln.strip() for ln in buf.splitlines() if "PINPilot_OK" in ln), "")
            return VerifyResult(
                False, "serial",
                [f"串口收到 {got!r}，但期望的标记是 {expect!r}（标记被改写了）"],
                buf[-2000:],
            )
        return VerifyResult(False, "serial", [f"{timeout}s 内未收到 {expect}"], buf[-2000:])

    # ------------------------------------------------------------------ 汇总

    def verify(self, code: str, parsed: Dict[str, Any], code_path: str) -> Dict[str, Any]:
        """完整验证链：静态 → 编译 → 烧录（可选）→ 串口回读（可选）。

        支持任务级超时/取消：命中时追加 timeout/cancelled 阶段并带统一诊断码，
        aborted 字段记 timeout/cancelled（存档据此标注），不伪装成普通编译失败。
        """
        from .jobs import JobAbort

        timings: Dict[str, float] = {}
        aborted = ""
        abort_code = ""
        stages: list = []

        def _abort_stage(exc: "JobAbort") -> None:
            nonlocal aborted, abort_code
            aborted = "cancelled" if exc.code == "E_JOB_CANCELLED" else "timeout"
            abort_code = exc.code
            stages.append(VerifyResult(False, aborted, [str(exc)],
                                       error_code=exc.code))

        # 编译→烧录共用同一临时 sketch 目录与固定 build-path，保证 upload 能
        # 找到 compile 产出的固件；环节全部结束后统一清理。
        sketch_dir = self._stage_sketch(code_path)
        build_path = tempfile.mkdtemp(prefix="pinpilot_build_")
        try:
            try:
                started = time.time()
                self._check_job()
                stages.append(self.static_check(code, parsed))
                timings["static"] = round(time.time() - started, 3)
                started = time.time()
                compile_result = self.compile(
                    code_path, parsed["chip"], sketch_dir, build_path)
                timings["compile"] = round(time.time() - started, 3)
                stages.append(compile_result)
                # 编译真实失败时不再继续烧录/串口；跳过或通过才进入下一环节。
                if compile_result.ok or compile_result.skipped:
                    started = time.time()
                    upload_result = self.upload(
                        code_path, parsed["chip"], sketch_dir, build_path)
                    timings["upload"] = round(time.time() - started, 3)
                    stages.append(upload_result)
                    if upload_result.ok or upload_result.skipped:
                        started = time.time()
                        stages.append(self.serial_verify())
                        timings["serial"] = round(time.time() - started, 3)
            except JobAbort as exc:
                _abort_stage(exc)
        finally:
            shutil.rmtree(sketch_dir, ignore_errors=True)
            shutil.rmtree(build_path, ignore_errors=True)
        # 仅收集非跳过环节的错误；跳过环节视为通过。
        active_errors = [e for s in stages for e in s.errors if not s.skipped]
        ok = (not aborted) and all(s.ok or s.skipped for s in stages) and bool(stages) and stages[0].ok
        for s in stages:
            s.duration = timings.get(s.stage, 0.0)
        try:
            from . import rulepack
            rp_hash = rulepack.current_hash()
        except Exception:  # noqa: BLE001
            rp_hash = ""
        return {
            "ok": ok,
            "chip": parsed.get("chip"),
            "aborted": aborted,
            "error_code": abort_code,
            "rulepack_hash": rp_hash,
            "stages": [
                {"stage": s.stage, "ok": s.ok, "skipped": s.skipped,
                 "errors": s.errors, "log": s.log, "duration": s.duration,
                 "error_code": s.error_code,
                 "warnings": list(s.warnings),
                 "violations": [dict(v) for v in s.violations],
                 "root_causes": [dict(g) for g in s.root_causes]}
                for s in stages
            ],
            "errors": active_errors,
            "warnings": [w for s in stages for w in s.warnings],
        }
