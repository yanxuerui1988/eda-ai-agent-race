"""tools/at_case3_real_mcu.py — Case3「ESP-01 AT 配网」的外部主控换成 **ESP32-S3 MCU 开发板** 的版本。

和 `tools/at_case3_real.py` 的区别只在「外部主控是谁」：
  · `at_case3_real.py`    ：外部主控 = 本机 PC，经 CH340 USB-UART 直接对 ESP-01 发 AT
                            （诚实写法是「USB-UART 主控」，不是 MCU 板）。
  · `at_case3_real_mcu.py`：ESP-01 仍跑乐鑫官方 AT 1.7.5.0；外部主控换成一块 **ESP32-S3 开发板**，
                            烧 `hil/at_host_esp32s3/at_host_esp32s3.ino`（S3 自己开 UART1：
                            TX=GPIO17 → ESP-01 RX，RX=GPIO18 ← ESP-01 TX，自己发 AT、自己判读应答）。
                            本机 PC 只通过 S3 的 USB 串口（板载 CH340K/CH343p，115200）发一条
                            `RUN<TAB>ssid<TAB>password`，然后把 S3 打回来的分段结果整理成报告。

判据与 `at_case3_real.py` 完全一致：AT → AT+GMR（须带 AT version）→ AT+CWMODE=1 →
AT+CWJAP（OK 且无 ERROR/FAIL 且见 WIFI GOT IP）→ AT+CIFSR（STAIP 非 0.0.0.0）→ AT+CWJAP?；
S3 全部判过才打印 `PINPilot_OK:AT`。凭据只从参数传入，不打印不落盘，报告只存 sha256[:16]。

用法::

    python tools/at_case3_real_mcu.py --port COM9 --ssid <2.4G热点> --password <密码> \
        --host-note "ESP32-S3 YD-ESP32-S3-Classic (MAC f0:f5:bd:4b:dc:b0)" \
        --out docs/report_case3_at_real_mcu.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pinpilot.report import build_html  # noqa: E402

DEFAULT_OUT = ROOT / "docs" / "report_case3_at_real_mcu.json"

# S3 主控固件的段名 → 报告里的展示名 / 失败文案（与 at_case3_real.py 同一套判据措辞）
STAGE_ORDER = ["AT", "AT+GMR", "AT+CWMODE=1", "AT+CWJAP", "AT+CIFSR", "AT+CWJAP?"]
STAGE_LABEL = {"AT+CWJAP": 'AT+CWJAP="<SSID>","<PASSWORD>"'}
STAGE_ERR = {
    "AT": "AT 无应答（未收到 OK）",
    "AT+GMR": "AT+GMR 未返回版本",
    "AT+CWMODE=1": "AT+CWMODE=1 未返回 OK",
    "AT+CWJAP": "AT+CWJAP 未返回 OK / WIFI CONNECTED",
    "AT+CIFSR": "AT+CIFSR 未取到有效 STA IP",
    "AT+CWJAP?": "AT+CWJAP? 未返回 OK",
}


def _sha16(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _redact(text: str, ssid: str, password: str) -> str:
    out = text
    if ssid:
        out = out.replace(ssid, "<SSID>")
    if password:
        out = out.replace(password, "<PASSWORD>")
    return out


def parse_stages(lines: list[str]) -> list[dict]:
    """把 S3 打回来的 `###STAGE name … ###END name ok=N ms=M` 切成段。"""
    stages: list[dict] = []
    i = 0
    while i < len(lines):
        ln = lines[i]
        if ln.startswith("###STAGE "):
            name = ln[len("###STAGE "):].strip()
            raw: list[str] = []
            i += 1
            while i < len(lines) and not lines[i].startswith("###END "):
                raw.append(lines[i])
                i += 1
            end = lines[i] if i < len(lines) else ""
            m = re.search(r"ok=(\d).*?ms=(\d+)", end)
            stages.append({
                "name": name,
                "ok": bool(m and m.group(1) == "1"),
                "ms": int(m.group(2)) if m else 0,
                "log": "\n".join(raw),
            })
        i += 1
    return stages


def build_report_stages(parsed: list[dict], ssid: str, password: str) -> list[dict]:
    by_name = {p["name"]: p for p in parsed}
    out: list[dict] = []
    for name in STAGE_ORDER:
        p = by_name.get(name)
        if p is None:
            continue                      # S3 在 AT 失败时早停 / 没拿到 IP 时不问 CWJAP?，不补假段
        red = _redact(p["log"], ssid, password)
        warns: list[str] = []
        if name == "AT+GMR":
            version = next((x.strip() for x in red.splitlines() if x.strip().startswith("AT version")), "")
            sdk = next((x.strip() for x in red.splitlines() if x.strip().startswith("SDK version")), "")
            if version:
                warns.append(f"{version} · {sdk}")
        elif name == "AT+CWJAP":
            if "WIFI GOT IP" not in red:
                warns.append("未见 WIFI GOT IP 行（仅见 WIFI CONNECTED/OK）")
        elif name == "AT+CIFSR":
            m = re.search(r'\+CIFSR:STAIP,"([0-9.]+)"', red)
            if m:
                warns.append(f"STAIP={m.group(1)}")
        out.append({
            "stage": STAGE_LABEL.get(name, name),
            "ok": p["ok"],
            "duration": round(p["ms"] / 1000.0, 2),
            "log": red,
            "warnings": warns,
            "errors": [] if p["ok"] else [STAGE_ERR[name]],
        })
    return out


def _dialogue(port: str, baud: int, ssid: str, password: str, timeout: float, no_pong: str = "") -> tuple[list[str], float]:
    """打开 S3 的 USB 串口 → PING/PONG → 发 RUN 命令 → 收完全部回显行。"""
    import serial  # pyserial

    ser = serial.Serial()
    ser.port = port
    ser.baudrate = baud
    ser.bytesize = 8
    ser.parity = "N"
    ser.stopbits = 1
    ser.timeout = 0.1
    ser.dtr = False     # 先设再 open：避免 open 瞬间的 DTR/RTS 动作把 S3 复位进下载模式
    ser.rts = False
    ser.open()
    try:
        ser.reset_input_buffer()
        chunk = ""
        t0 = time.time()
        while time.time() - t0 < 8.0:          # 等 S3 的 PONG（板子刚复位时 8 s 内必应）
            ser.write(b"PING\n")
            deadline = time.time() + 1.0
            while time.time() < deadline:
                c = ser.read(4096)
                if c:
                    chunk += c.decode("utf-8", "replace")
            if "PONG" in chunk:
                break
        if "PONG" not in chunk:
            raise RuntimeError(no_pong or "主控固件无应答（未收到 PONG）：确认 COM 口与主控固件已烧录，且串口没被别的程序占用")
        ser.reset_input_buffer()
        ser.write(("RUN\t%s\t%s\n" % (ssid, password)).encode("utf-8"))
        ser.flush()

        buf = ""
        start = time.time()
        while time.time() - start < timeout:
            c = ser.read(4096)
            if c:
                buf += c.decode("utf-8", "replace")
            if "###RESULT" in buf and ("PINPilot_OK:AT" in buf or "PINPilot_FAIL:AT" in buf):
                break
        return [ln.strip("\r") for ln in buf.split("\n")], round(time.time() - start, 2)
    finally:
        ser.close()


def main() -> int:
    ap = argparse.ArgumentParser(description="Case3 真实 AT 配网 · 外部主控＝ESP32-S3 / ESP32(Classic) MCU 开发板")
    ap.add_argument("--port", required=True, help="主控板的 USB 串口，如 COM9 / COM3")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--ssid", required=True, help="2.4G 热点名（不落盘，报告只存 sha256[:16]）")
    ap.add_argument("--password", required=True, help="热点密码（不落盘）")
    ap.add_argument("--host-note", default=None, help="主控板备注（型号/MAC），写进报告")
    ap.add_argument("--timeout", type=float, default=60.0, help="等主控回完整结果的最长秒数")
    ap.add_argument("--out", default=None, help="报告输出 JSON（默认按变体：s3=report_case3_at_real_mcu.json，esp32=report_case3_at_real_mcu_esp32.json）")
    ap.add_argument("--eval", default="deepseek", help="对应 Case3 判据来自哪家产物（记录用）")
    ap.add_argument("--variant", choices=["s3", "esp32"], default="s3",
                    help="外部主控板型：s3=ESP32-S3（UART1 GPIO17/18）；esp32=经典 ESP32（UART2 GPIO23/22）")
    args = ap.parse_args()
    V = {
        "s3": {
            "role": "外部主控＝ESP32-S3 MCU 开发板（自身 UART1 发 AT 并判读应答）→ ESP-01 乐鑫官方 AT 固件 1.7.5.0",
            "host_default": "ESP32-S3",
            "host_firmware": "hil/at_host_esp32s3/at_host_esp32s3.ino（v1.0，arduino-cli esp32:esp32:esp32s3 编译）",
            "host_uart": "UART1 TX=GPIO17 → ESP-01 RX；RX=GPIO18 ← ESP-01 TX；115200 8N1",
            "chip": "ESP32-S3（外部主控）→ ESP-01（跑乐鑫官方 AT 1.7.5.0）",
            "tx": "GPIO17", "rx": "GPIO18", "txname": "S3 UART1 TX", "rxname": "S3 UART1 RX",
            "power": "ESP-01 VCC / GND（与 S3 共地）",
            "netlist": "—（不经网表；真实 AT 对话，外部主控＝ESP32-S3 开发板）",
            "code": "{host} · 主控固件 at_host_esp32s3 v1.0 · ESP-01 官方 AT 1.7.5.0",
            "port": "{port} @ {baud}（S3 板载 USB 串口）",
            "arduino_cli": "esp32:esp32:esp32s3（主控固件 hil/at_host_esp32s3）",
            "source": "Case3 真实 AT 配网 · 外部主控＝ESP32-S3 MCU（{host}）",
            "no_pong": "ESP32-S3 主控固件无应答（未收到 PONG）：确认 COM 口是 ESP32-S3、已烧 hil/at_host_esp32s3，且串口没被别的程序占用",
            "out": DEFAULT_OUT,
        },
        "esp32": {
            "role": "外部主控＝ESP32（Classic，ESP32-D0WD-V3）MCU 开发板（自身 UART2 发 AT 并判读应答）→ ESP-12F 乐鑫官方 AT 固件 1.7.5.0",
            "host_default": "ESP32-D0WD-V3（Classic）",
            "host_firmware": "hil/at_host_esp32/at_host_esp32.ino（v1.0，arduino-cli esp32:esp32:esp32 编译）",
            "host_uart": "UART2（GPIO matrix）TX=GPIO23（D23）→ ESP-12F RX；RX=GPIO22（D22）← ESP-12F TX；115200 8N1",
            "chip": "ESP32（Classic，外部主控）→ ESP-12F（跑乐鑫官方 AT 1.7.5.0）",
            "tx": "GPIO23", "rx": "GPIO22", "txname": "ESP32 UART2 TX(D23)", "rxname": "ESP32 UART2 RX(D22)",
            "power": "ESP-12F VCC / EN / RST → 3V3，GPIO15 → GND，GPIO0 → 3V3（与 ESP32 共地）",
            "netlist": "—（不经网表；真实 AT 对话，外部主控＝ESP32（Classic）开发板）",
            "code": "{host} · 主控固件 at_host_esp32 v1.0 · ESP-12F 官方 AT 1.7.5.0",
            "port": "{port} @ {baud}（ESP32 板载 CH340 USB 串口）",
            "arduino_cli": "esp32:esp32:esp32（主控固件 hil/at_host_esp32）",
            "source": "Case3 真实 AT 配网 · 外部主控＝ESP32（Classic）MCU（{host}）",
            "no_pong": "ESP32 主控固件无应答（未收到 PONG）：确认 COM 口是 ESP32（Classic）、已烧 hil/at_host_esp32，且串口没被别的程序占用",
            "out": ROOT / "docs" / "report_case3_at_real_mcu_esp32.json",
        },
    }[args.variant]
    host_note = args.host_note or V["host_default"]
    out = Path(args.out) if args.out else V["out"]

    errors: list[str] = []
    stages: list[dict] = []
    marker = ""
    host_alive = False
    try:
        lines, elapsed = _dialogue(args.port, args.baud, args.ssid, args.password, args.timeout, V["no_pong"])
        host_alive = True
    except Exception as exc:  # noqa: BLE001
        lines, elapsed = [], 0.0
        errors.append(str(exc))

    if host_alive:
        parsed = parse_stages(lines)
        stages = build_report_stages(parsed, args.ssid, args.password)
        marker_seen = any(ln.strip() == "PINPilot_OK:AT" for ln in lines)
        result_lines = [ln.strip() for ln in lines if ln.startswith("###RESULT")]
        result_flag = bool(result_lines and result_lines[-1].endswith("ok=1"))
        ok = marker_seen and result_flag and bool(stages) and all(s["ok"] for s in stages)
        if ok:
            marker = "PINPilot_OK:AT"
        else:
            if not parsed:
                errors.append(f"{elapsed}s 内未收到任何 ###STAGE 段（主控没有跑完对话）")
            elif "###RESULT" not in "\n".join(lines):
                errors.append(f"{elapsed}s 内主控未给出 ###RESULT（对话超时）")
            for s in stages:
                if not s["ok"]:
                    errors.append(f"{s['stage']} 未通过：{'；'.join(s['errors'])}")
            if "###ERR" in "\n".join(lines):
                errors += [ln.strip()[len("###ERR "):] for ln in lines if ln.startswith("###ERR ")]
            if not marker_seen and not any(ln.strip() == "PINPilot_FAIL:AT" for ln in lines) and not errors:
                errors.append("未收到 PINPilot_OK:AT / PINPilot_FAIL:AT 标记")
    else:
        ok = False

    result = {
        "kind": "at_real_dialogue_mcu_host",
        "ok": ok,
        "errors": errors,
        "stages": stages,
        "marker": marker,
        "meta": {
            "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "port": args.port,
            "baud": args.baud,
            "role": V["role"],
            "host": host_note,
            "host_firmware": V["host_firmware"],
            "host_uart": V["host_uart"],
            "host_variant": args.variant,
            "dialogue_seconds": elapsed,
            "ssid_sha256_16": _sha16(args.ssid),
            "password_sha256_16": _sha16(args.password),
            "case3_artifact_basis": args.eval,
        },
    }

    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    parsed_pins = {
        "chip": V["chip"],
        "pinmux": [
            {"chip_pin": V["tx"], "net": f"{V['txname']} → ESP-01 RX", "function": "uart"},
            {"chip_pin": V["rx"], "net": f"{V['rxname']} ← ESP-01 TX", "function": "uart"},
            {"chip_pin": "3V3/GND", "net": V["power"], "function": "power"},
        ],
    }
    fmt = {"host": host_note, "port": args.port, "baud": args.baud}
    meta = {
        "generated_at": result["meta"]["generated_at"],
        "netlist": V["netlist"],
        "code": V["code"].format(**fmt),
        "port": V["port"].format(**fmt),
        "arduino_cli": V["arduino_cli"],
        "source": V["source"].format(**fmt),
    }
    html_out = out.with_suffix(".html")
    html_out.write_text(build_html(result, parsed_pins, meta), encoding="utf-8", newline="\n")

    print(f"[AT·MCU] ok={ok} 错误={errors}")
    for s in stages:
        flag = "PASS" if s["ok"] else "FAIL"
        warn = ("  " + "；".join(s.get("warnings") or [])) if s.get("warnings") else ""
        print(f"  - {s['stage']:34s} {flag} {s['duration']:6.2f}s{warn}")
    if marker:
        print(marker)
    print(f"[AT·MCU] 结果已写 {out} / {html_out}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())