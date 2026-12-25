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

from . import datasheet


@dataclass
class VerifyResult:
    ok: bool
    stage: str
    errors: List[str] = field(default_factory=list)
    log: str = ""
    skipped: bool = False
    duration: float = 0.0


class Verifier:
    """硬件在环验证器。"""

    def __init__(self, port: Optional[str] = None, expect_tag: str = "GPIO"):
        self.port = port
        self.expect_tag = expect_tag
        baud = int(os.getenv("PINPILOT_BAUD", "115200"))
        self.baud = baud

    # ------------------------------------------------------------------ 静态

    def static_check(self, code: str, parsed: Dict[str, Any]) -> VerifyResult:
        """静态校验：验证标记存在 + 代码非空 + 引脚未越出网表。"""
        errors: List[str] = []
        if not code.strip():
            errors.append("生成代码为空")
        if "PINPilot_OK" not in code:
            errors.append("缺少 PINPilot_OK 验证标记，无法做硬件在环判定")
        elif not re.search(r'"[^"\n]*PINPilot_OK', code):
            # 标记必须落在字符串字面量里：`Serial.println(PINPilot_OK:WIFI)`
            # 少了引号就是 C++ 语法错，但按子串查会误判成"标记齐全"（智谱 case2 实测）
            errors.append("PINPilot_OK 未写在字符串字面量里（少引号会导致编译失败）")

        allowed_pins = {
            p["chip_pin"].upper().replace("GPIO", "") for p in parsed["pinmux"]
        }
        # 网表用 TX/RX 这种符号名时（ESP-01/ESP8266），补上该系列 UART0 的
        # 数字脚，否则模型老老实实写 1/3 反而会被判成幻觉引脚。
        chip_name = str(parsed.get("chip", "")).lower()
        if chip_name in ("esp8266", "esp01") and allowed_pins & {"TX", "RX"}:
            allowed_pins |= {"1", "3"}
        # 收集代码里出现的引脚编号：引脚宏、GPIO_NUM_x、Arduino 数字引脚。
        declared = re.findall(
            r"#define\s+\w*(?:PIN|LED|KEY|GPIO)\w*\s+(\d+)", code
        )
        # 引脚被写成符号名（#define LED_PIN GPIO21）——ESP32 Arduino 内核里
        # 只有 GPIO_NUM_21，没有 GPIO21；这类写法能过"数字比对"却编不过。
        if str(parsed.get("chip", "")).startswith("esp32"):
            for sym in sorted(set(re.findall(
                    r"#define\s+\w*(?:PIN|LED|KEY|GPIO)\w*\s+(GPIO\d+|IO\d+)\s*(?://.*)?$",
                    code, re.M))):
                errors.append(
                    f"引脚宏被写成符号名 {sym}（ESP32 内核未定义该宏），必须写成数字")
        # 把 GPIO2 直接当脚号写进 pinMode/digitalWrite：ESP32 与 ESP8266 3.1.2
        # 内核都没有 GPIO2 这种宏（只有 GPIO_NUM_2 或数字），编译实测报
        # "'GPIO2' was not declared in this scope"（智谱 case2、通义 case3 各中一次）
        if chip_name.startswith("esp32") or chip_name in ("esp8266", "esp01"):
            for bad in sorted(set(re.findall(
                    r"(?:pinMode|digitalWrite|digitalRead|analogWrite|analogRead|tone)"
                    r"\(\s*GPIO(\d+)", code))):
                errors.append(f"把 GPIO{bad} 当脚号直接用（内核未定义该宏，实测编译失败），应写 {bad}")
        declared += re.findall(
            r"(?:const|static)\s+(?:int|uint8_t|uint16_t|byte)\s+"
            r"\w*(?:PIN|LED|KEY)\w*\s*=\s*(\d+)", code)
        gpio_num = re.findall(r"GPIO_NUM_(\d+)", code)
        arduino = re.findall(r"(?:pinMode|digitalWrite|digitalRead)\(\s*(\d+)", code)
        for pin in (*declared, *gpio_num, *arduino):
            if allowed_pins and pin not in allowed_pins:
                errors.append(
                    f"引脚 GPIO{pin} 不在网表允许引脚 {sorted(allowed_pins)} 中（疑似幻觉）"
                )

        # 网表引脚本身要与芯片手册相符（不存在的脚 / 保留脚 / 串口脚被占用）
        for issue in datasheet.audit(parsed.get("chip", ""), parsed.get("pinmux", [])):
            if issue.get("level") == "error":
                errors.append(f"[手册] {issue['msg']}")

        return VerifyResult(ok=not errors, stage="static", errors=errors)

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
                result = subprocess.run(
                    cmd, capture_output=True, text=True, timeout=self.compile_timeout,
                    env=self._tool_env(),
                )
            except FileNotFoundError:
                # 环境未装 arduino-cli：可选环节跳过，不计失败。
                return VerifyResult(
                    True, "compile",
                    ["未安装 arduino-cli，跳过编译（离线/软件模式正常）"],
                    skipped=True,
                )
            except subprocess.TimeoutExpired:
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
            try:
                result = subprocess.run(
                    cmd, capture_output=True, text=True, timeout=180,
                    env=self._tool_env(),
                )
            except FileNotFoundError:
                return VerifyResult(
                    True, "upload",
                    ["未安装 arduino-cli，跳过烧录（离线/软件模式正常）"],
                    skipped=True,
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
        """完整验证链：静态 → 编译 → 烧录（可选）→ 串口回读（可选）。"""
        timings: Dict[str, float] = {}

        started = time.time()
        stages = [self.static_check(code, parsed)]
        timings["static"] = round(time.time() - started, 3)

        # 编译→烧录共用同一临时 sketch 目录与固定 build-path，保证 upload 能
        # 找到 compile 产出的固件；环节全部结束后统一清理。
        sketch_dir = self._stage_sketch(code_path)
        build_path = tempfile.mkdtemp(prefix="pinpilot_build_")
        try:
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
        finally:
            shutil.rmtree(sketch_dir, ignore_errors=True)
            shutil.rmtree(build_path, ignore_errors=True)
        # 仅收集非跳过环节的错误；跳过环节视为通过。
        active_errors = [e for s in stages for e in s.errors if not s.skipped]
        ok = all(s.ok or s.skipped for s in stages) and stages[0].ok
        for s in stages:
            s.duration = timings.get(s.stage, 0.0)
        return {
            "ok": ok,
            "chip": parsed.get("chip"),
            "stages": [
                {"stage": s.stage, "ok": s.ok, "skipped": s.skipped,
                 "errors": s.errors, "log": s.log, "duration": s.duration}
                for s in stages
            ],
            "errors": active_errors,
        }
