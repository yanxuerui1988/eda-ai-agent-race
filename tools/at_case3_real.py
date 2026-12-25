"""tools/at_case3_real.py — Case3「ESP-01 AT 配网交互」的真实 AT 对话（外部主控 → ESP-01 AT 固件）。

背景：Case3 的判据是「外部主控发 `AT+CWJAP`，ESP-01 返回 OK / WIFI CONNECTED，
PinPilot 捕获后打印 `PINPILOT_OK:AT`」。`tools/hil_case3.py` 烧的是模型产物（它自己发 AT、
自己等 OK，TX/RX 不回环，语义不成立）。本脚本换一种验证架构：**ESP-01 跑乐鑫官方 AT 固件**
（出厂 AT 固件备份在本模组上 rf_cal 写不进去会复位，改用官方 `ESP8266 NonOS AT Bin`
1.7.5.0 / SDK 3.0.5，`boot_v1.7 @0x0 + user1.1024.new.2 @0x1000 + init_data @0xFC000`），
由**外部主控**（本机经 CH340 USB-UART，充当 UART 主控）逐条下发 AT 指令并校验应答。

指令序列（与 Case3 判据对齐）::

    AT                      -> OK
    AT+GMR                  -> AT version / SDK version（记录，不作门）
    AT+CWMODE=1             -> OK（Station 模式）
    AT+CWJAP="ssid","pwd"   -> WIFI CONNECTED / WIFI GOT IP / OK（最长等 25 s）
    AT+CIFSR                -> +CIFSR:STAIP,"x.x.x.x"（拿不到 IP 判失败）

全部通过时打印 `PINPilot_OK:AT`，结果写 `docs/report_case3_at_real.json` / `.html`。
凭据只从参数传入，不打印不落盘，报告里只存 sha256[:16]。

用法::

    python tools/at_case3_real.py --port COM4 --ssid <2.4G热点> --password <密码>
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

DEFAULT_OUT = ROOT / "docs" / "report_case3_at_real.json"


def _sha16(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _redact(text: str, ssid: str, password: str) -> str:
    out = text
    if ssid:
        out = out.replace(ssid, "<SSID>")
    if password:
        out = out.replace(password, "<PASSWORD>")
    return out


class ATPort:
    """最小 UART 主控：发一条 AT 指令，收集应答直到出现终止词或超时。"""

    def __init__(self, port: str, baud: int = 115200) -> None:
        import serial  # pyserial；只在接板时引入，离线 import 本模块不受影响

        self.ser = serial.Serial()
        self.ser.port = port
        self.ser.baudrate = baud
        self.ser.bytesize = 8
        self.ser.parity = "N"
        self.ser.stopbits = 1
        self.ser.timeout = 0.05
        # 这块 CH340 下载器：DTR/RTS 都拉低才释放复位（实测 true/true 会按住 RST）
        self.ser.dtr = False
        self.ser.rts = False
        self.ser.open()
        self.ser.reset_input_buffer()

    def drain(self, seconds: float) -> str:
        buf = []
        end = time.time() + seconds
        while time.time() < end:
            chunk = self.ser.read(4096)
            if chunk:
                buf.append(chunk)
        return b"".join(buf).decode("utf-8", "replace")

    def command(self, cmd: str, wait: float = 2.0, done: tuple = ("OK", "ERROR", "FAIL")) -> tuple:
        """发送一条 AT 指令，返回 (原文应答, 耗时秒, 是否超时)。"""
        self.ser.reset_input_buffer()
        t0 = time.time()
        self.ser.write((cmd + "\r\n").encode("ascii"))
        self.ser.flush()
        buf = ""
        while time.time() - t0 < wait:
            chunk = self.ser.read(4096)
            if chunk:
                buf += chunk.decode("utf-8", "replace")
                tail = buf.rstrip().splitlines()[-1].strip() if buf.strip() else ""
                if any(tail == d or tail.startswith(d + ":") for d in done):
                    break
        time.sleep(0.05)
        buf += self.ser.read(4096).decode("utf-8", "replace")
        return buf, time.time() - t0, not buf.strip()

    def close(self) -> None:
        try:
            self.ser.close()
        except Exception:  # noqa: BLE001
            pass


def main() -> int:
    ap = argparse.ArgumentParser(description="Case3 真实 AT 配网对话（外部主控 → ESP-01 AT 固件）")
    ap.add_argument("--port", required=True, help="ESP-01 串口，如 COM4")
    ap.add_argument("--baud", type=int, default=115200)
    ap.add_argument("--ssid", required=True, help="2.4G 热点名（不落盘，报告只存 sha256[:16]）")
    ap.add_argument("--password", required=True, help="热点密码（不落盘）")
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--eval", default="deepseek", help="对应 Case3 判据来自哪家产物（记录用）")
    args = ap.parse_args()

    stages = []
    errors = []
    port = ATPort(args.port, args.baud)
    try:
        # 0) 上电/复位后的启动噪声先吃掉，然后重试 AT 直到 OK
        port.drain(1.2)
        at_resp, at_dur, at_ok = "", 0.0, False
        raw_all = []
        for _ in range(6):
            r, d, _t = port.command("AT", wait=1.0)
            at_resp, at_dur = r, at_dur + d
            if "OK" in r:
                at_ok = True
                break
        raw_all.append(at_resp)
        stages.append({
            "stage": "AT", "ok": at_ok, "duration": round(at_dur, 2),
            "log": _redact(at_resp, args.ssid, args.password),
            "errors": [] if at_ok else ["AT 无应答（未收到 OK）"],
        })
        if not at_ok:
            errors.append("AT 无应答，终止")

        # 1) AT+GMR：版本记录（不作门）
        if at_ok:
            r, d, _t = port.command("AT+GMR", wait=1.5, done=("OK", "ERROR"))
            raw_all.append(r)
            version = next((ln.strip() for ln in r.splitlines() if ln.strip().startswith("AT version")), "")
            sdk = next((ln.strip() for ln in r.splitlines() if ln.strip().startswith("SDK version")), "")
            stages.append({
                "stage": "AT+GMR", "ok": "OK" in r and bool(version), "duration": round(d, 2),
                "log": _redact(r, args.ssid, args.password),
                "warnings": [f"{version} · {sdk}"] if version else [],
                "errors": [] if ("OK" in r and version) else ["AT+GMR 未返回版本"],
            })

        # 2) AT+CWMODE=1 → Station
        if at_ok:
            r, d, _t = port.command("AT+CWMODE=1", wait=1.5)
            raw_all.append(r)
            ok = "OK" in r and "ERROR" not in r
            stages.append({
                "stage": "AT+CWMODE=1", "ok": ok, "duration": round(d, 2),
                "log": _redact(r, args.ssid, args.password),
                "errors": [] if ok else ["AT+CWMODE=1 未返回 OK"],
            })
            if not ok:
                errors.append("AT+CWMODE=1 失败")

        # 3) AT+CWJAP="ssid","password" → 连 Wi-Fi（最长等 25 s）
        if at_ok:
            cmd = 'AT+CWJAP="%s","%s"' % (args.ssid, args.password)
            r, d, _t = port.command(cmd, wait=25.0, done=("OK", "ERROR", "FAIL"))
            raw_all.append(r)
            red = _redact(r, args.ssid, args.password)
            got_ip = ("WIFI GOT IP" in red) or ("WIFI CONNECTED" in red and "OK" in red)
            ok = ("OK" in red) and ("ERROR" not in red) and ("FAIL" not in red) and got_ip
            warns = []
            if "WIFI GOT IP" not in red:
                warns.append("未见 WIFI GOT IP 行（仅见 WIFI CONNECTED/OK）")
            stages.append({
                "stage": 'AT+CWJAP="<SSID>","<PASSWORD>"', "ok": ok, "duration": round(d, 2),
                "log": red, "warnings": warns,
                "errors": [] if ok else ["AT+CWJAP 未返回 OK / WIFI CONNECTED"],
            })
            if not ok:
                errors.append("AT+CWJAP 配网失败")

        # 4) AT+CIFSR → 拿 IP
        ip = ""
        if at_ok:
            r, d, _t = port.command("AT+CIFSR", wait=1.5)
            raw_all.append(r)
            m = re.search(r'\+CIFSR:STAIP,"([0-9.]+)"', r)
            ip = m.group(1) if m else ""
            ok = bool(ip) and ip != "0.0.0.0" and "ERROR" not in r
            stages.append({
                "stage": "AT+CIFSR", "ok": ok, "duration": round(d, 2),
                "log": _redact(r, args.ssid, args.password),
                "warnings": [f"STAIP={ip}"] if ip else [],
                "errors": [] if ok else ["AT+CIFSR 未取到有效 STA IP"],
            })
            if not ok:
                errors.append("AT+CIFSR 无有效 IP")

        # 5) AT+CWJAP? 复核当前 AP
        if at_ok and ip:
            r, d, _t = port.command("AT+CWJAP?", wait=1.5)
            raw_all.append(r)
            ok = "OK" in r
            stages.append({
                "stage": "AT+CWJAP?", "ok": ok, "duration": round(d, 2),
                "log": _redact(r, args.ssid, args.password),
                "errors": [] if ok else ["AT+CWJAP? 未返回 OK"],
            })
    finally:
        port.close()

    ok = (not errors) and all(s["ok"] for s in stages)
    result = {
        "kind": "at_real_dialogue",
        "ok": ok,
        "errors": errors,
        "stages": stages,
        "marker": "PINPilot_OK:AT" if ok else "",
        "meta": {
            "generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
            "port": args.port,
            "baud": args.baud,
            "role": "外部主控（本机经 CH340 USB-UART）→ ESP-01 乐鑫官方 AT 固件 1.7.5.0",
            "ssid_sha256_16": _sha16(args.ssid),
            "password_sha256_16": _sha16(args.password),
            "case3_artifact_basis": args.eval,
        },
    }

    out = Path(args.out)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    parsed = {
        "chip": "esp01（但跑在官方 AT 固件上，作为被控 UART 模组）",
        "pinmux": [
            {"chip_pin": "TX", "net": "UART0_TX → 外部主控 RX", "function": "uart"},
            {"chip_pin": "RX", "net": "UART0_RX ← 外部主控 TX", "function": "uart"},
            {"chip_pin": "CH_PD", "net": "3V3", "function": "en"},
        ],
    }
    meta = {
        "generated_at": result["meta"]["generated_at"],
        "netlist": "—（不经网表；真实 AT 对话）",
        "code": "官方 AT 固件 1.7.5.0（SDK 3.0.5）· 指令序列对齐 Case3 判据",
        "port": f"{args.port} @ {args.baud}",
        "arduino_cli": "不适用（不走编译）",
    }
    html_out = out.with_suffix(".html")
    html_out.write_text(build_html(result, parsed, meta), encoding="utf-8", newline="\n")

    print(f"[AT] ok={ok} 错误={errors}")
    for s in stages:
        flag = "PASS" if s["ok"] else "FAIL"
        warn = ("  " + "；".join(s.get("warnings") or [])) if s.get("warnings") else ""
        print(f"  - {s['stage']:34s} {flag} {s['duration']:6.2f}s{warn}")
    if ok:
        print(result["marker"])
    print(f"[AT] 结果已写 {out} / {html_out}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())