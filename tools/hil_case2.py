"""tools/hil_case2.py — Case2（ESP8266 Wi-Fi STA）上板脚本：真实 .eprj3 网表 → 固件 → 编译/烧录/串口回读。

Case2 的输入网表来自仓内真实 `.eprj3` 工程（`samples/eprj3_case2_esp8266/`）的导出结果
`tests/fixtures/case2_esp8266_eprj3.json`（GPIO2=NET_LED、GPIO0=WIFI_STATUS、GPIO15=GND）；
固件默认用多厂商横评里 DeepSeek 的那一份 `generated_case2_deepseek.ino`，`--code` 可换任意一家
（qwen / moonshot / siliconflow 均「真实编译通过」；zhipu 的产物静态与编译都过不了，不上板）。

用法::

    # 不接板子：只做静态校验 + 真实编译（esp8266:esp8266:nodemcuv2）
    python tools/hil_case2.py

    # 接上 ESP-12F / ESP8266 开发板（CH340 串口，例如 COM4）并给一个能连上的 2.4G Wi-Fi：
    python tools/hil_case2.py --port COM4 --ssid 你的WiFi名 --password 密码

    # 换一家模型产物（各家用过的占位符写法不同，脚本统一识别 your[ _]?ssid / your[ _]?pass(word)）：
    python tools/hil_case2.py --chip esp8266 --port COM4 --code generated_case2_qwen.ino \
        --board-note "ESP-12F 原模组(4MB, MAC 50:02:91:7b:8f:99)" --out docs/report_case2_hil_esp12f_qwen.json

    # 裸模组烧完 GPIO0 还接在 GND（下载模式）、串口阶段必然收不到标记时：
    # 先挂上监听（最长 --serial-timeout 秒），再把 GPIO0 改接 3V3 并复位；不重编译不重烧，结果并进已有报告
    python tools/hil_case2.py --serial-retry --chip esp8266 --port COM4 --code generated_case2_qwen.ino \
        --board-note "ESP-12F 原模组(4MB, MAC 50:02:91:7b:8f:99)" --out docs/report_case2_hil_esp12f_qwen.json

说明：Case2 的 `PINPilot_OK:WIFI` 只在真实连上 Wi-Fi 后打印（这是案例定义），
所以上板回读必须提供一个可用的 2.4GHz 热点；`--ssid/--password` 只做占位符替换
（各家写的 `"your_SSID"` / `"YOUR_SSID"` / `"yourSSID"` / `"yourPassword"` / `"yourPASS"` …），
其它字符一律不改，并打印替换前后的 SHA256 以便核对。
结果写到 `docs/report_case2_hil.json`（--out 可改），不带 --port 时只跑到编译。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pinpilot.eda_bridge import EDABridge  # noqa: E402
from pinpilot.netlist_parser import NetlistParser  # noqa: E402
from pinpilot.report import build_html  # noqa: E402
from pinpilot.verifier import Verifier  # noqa: E402

DEFAULT_NETLIST = ROOT / "tests" / "fixtures" / "case2_esp8266_eprj3.json"
DEFAULT_CODE = ROOT / "generated_case2_deepseek.ino"

# 五家模型产物实际用过的 Wi-Fi 占位符写法：
#   deepseek / qwen / moonshot: "your_SSID" / "YOUR_SSID" (+ your_PASSWORD / YOUR_PASSWORD)
#   siliconflow: "yourSSID" / "yourPassword"      zhipu: "yourSSID" / "yourPASS"（且本身编译不过）
_WIFI_PLACEHOLDER = re.compile(r'"(?:your[_\s]?ssid|your[_\s]?pass(?:word)?)"', re.IGNORECASE)


def inject_wifi(code: str, ssid: str, password: str) -> str:
    """把占位凭据换成真实 Wi-Fi 名/密码；只动占位符那一个字符串字面量，其它字符一律不动。"""

    def _sub(match: "re.Match[str]") -> str:
        token = match.group(0).lower()
        value = ssid if "ssid" in token else password
        return json.dumps(value, ensure_ascii=False)

    return _WIFI_PLACEHOLDER.sub(_sub, code)


def count_placeholders(code: str) -> int:
    """还剩几处 Wi-Fi 占位符没被替换（替换后应为 0，否则固件连不上热点也查不出原因）。"""
    return len(_WIFI_PLACEHOLDER.findall(code))


def _report_meta(args: argparse.Namespace, generated_at: str) -> dict:
    code_name = Path(args.code).name
    suffix = f" · {args.board_note}" if args.board_note else ""
    return {
        "generated_at": generated_at,
        "source": f"Case2 真实 .eprj3 网表 · {code_name}{suffix}",
        "netlist": f"真实 .eprj3 导出 → {Path(args.netlist).name}",
        "code": f"{code_name}{suffix}",
        "port": args.port or "未指定（烧录/串口环节跳过）",
        "arduino_cli": os.getenv("ARDUINO_CLI", "arduino-cli"),
    }


def _print_result(result: dict) -> None:
    print(f"\n[Case2] 结果 ok={result['ok']}")
    for s in result["stages"]:
        flag = "SKIP" if s.get("skipped") else ("PASS" if s["ok"] else "FAIL")
        detail = "；".join(s.get("errors") or []) or (s.get("log") or "").strip().splitlines()[-1:]
        if isinstance(detail, list):
            detail = detail[-1] if detail else ""
        print(f"  - {s['stage']:7s} {flag:4s} {s['duration']:7.2f}s  {str(detail)[:160]}")
    for w in result.get("warnings") or []:
        print(f"  [提示] {w}")


def _serial_retry(args: argparse.Namespace) -> int:
    """不重编译、不重烧：只重跑串口回读，把结果合并进已有报告（--out）。

    场景：ESP-12F 裸模组没有自动下载电路，烧录时 GPIO0 接 GND，烧完人还没把线改到 3V3，
    `Verifier.serial_verify()` 那 15 s 窗口里芯片还在下载模式，串口阶段必然 FAIL。
    这里由人手工改线复位，脚本只负责：打开端口（DTR/RTS 先拉低再 open，避免 open 瞬间
    的自动下载脉冲把芯片踢回下载模式）→ 等 `PINPilot_OK:<tag>` → 合并进报告并重建 HTML。
    """
    try:
        import serial  # pyserial
    except ImportError:
        print("[Case2] 未安装 pyserial，无法串口回读")
        return 2

    out = Path(args.out)
    if not out.exists():
        print(f"[Case2] --serial-retry 需要已有报告：{out} 不存在（先正常跑一遍编译+烧录）")
        return 2
    result = json.loads(out.read_text(encoding="utf-8"))
    expect = f"PINPilot_OK:{args.expect_tag}" if args.expect_tag else "PINPilot_OK"
    timeout = args.serial_timeout if args.serial_timeout > 0 else 300.0

    ser = serial.Serial()
    ser.port = args.port
    ser.baudrate = 115200
    ser.bytesize = 8
    ser.parity = "N"
    ser.stopbits = 1
    ser.timeout = 0.2
    ser.dtr = False   # 必须先设再 open：open 默认拉高 DTR/RTS，等于一次自动下载脉冲
    ser.rts = False
    ser.open()
    try:
        ser.reset_input_buffer()
        print(f"[Case2] 监听 {args.port} @115200，最多等 {timeout:.0f}s 等 {expect}……"
              f"现在把 GPIO0 改接 3V3 并复位（RST 碰 GND 或断电重上电）")
        t0 = time.time()
        buf = ""
        found = False
        while time.time() - t0 < timeout:
            chunk = ser.read(4096)
            if chunk:
                buf += chunk.decode("utf-8", errors="ignore")
                if expect in buf:
                    found = True
                    break
        elapsed = round(time.time() - t0, 2)
    finally:
        ser.close()

    if not found:
        print(f"[Case2] {timeout:.0f}s 内未收到 {expect}，报告未改动（{out}）")
        return 1

    # 启动瞬间 74880 波特率的 ROM 日志在 115200 下是乱码/控制字符，只留可打印部分
    log = "".join(ch for ch in buf if ch in "\r\n\t" or 32 <= ord(ch) < 127).strip()[-2000:]
    serial_stage = {
        "stage": "serial", "ok": True, "skipped": False, "errors": [], "warnings": [],
        "log": log, "duration": elapsed,
    }
    for i, s in enumerate(result["stages"]):
        if s["stage"] == "serial":
            result["stages"][i] = serial_stage
            break
    else:
        result["stages"].append(serial_stage)

    active = [s for s in result["stages"] if not s.get("skipped")]
    static_ok = next((s["ok"] for s in result["stages"] if s["stage"] == "static"), False)
    result["ok"] = all(s["ok"] for s in active) and static_ok
    result["errors"] = [e for s in active for e in (s.get("errors") or [])]
    result["warnings"] = [w for s in result["stages"] for w in (s.get("warnings") or [])]

    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    nl = EDABridge.load_netlist(args.netlist)
    parsed = NetlistParser().parse(nl, args.chip)
    html_out = out.with_suffix(".html")
    html_out.write_text(
        build_html(result, parsed, _report_meta(args, time.strftime("%Y-%m-%d %H:%M:%S"))),
        encoding="utf-8", newline="\n")
    print(f"[Case2] 串口回读 PASS（{elapsed:.1f}s）：{log.splitlines()[-1] if log else ''}")
    _print_result(result)
    print(f"[Case2] 结果已更新 {out} / {html_out}")
    return 0 if result["ok"] else 1


def main() -> int:
    ap = argparse.ArgumentParser(description="Case2 ESP8266 上板（真实 .eprj3 网表）")
    ap.add_argument("--port", default=None, help="ESP8266 板串口，如 COM4；不传则只做静态校验+编译")
    ap.add_argument("--ssid", default="", help="要连接 2.4GHz Wi-Fi 名称（仅上板回读时需要）")
    ap.add_argument("--password", default="", help="Wi-Fi 密码")
    ap.add_argument("--netlist", default=str(DEFAULT_NETLIST), help="Case2 网表 JSON（默认来自真实 .eprj3 导出）")
    ap.add_argument("--code", default=str(DEFAULT_CODE), help="待验证固件 .ino（默认生成的 Case2 DeepSeek 产物）")
    ap.add_argument("--out", default=str(ROOT / "docs" / "report_case2_hil.json"), help="结果 JSON 输出路径")
    ap.add_argument("--chip", default="esp8266", choices=["esp8266", "esp01"],
                    help="板型映射：esp8266=ESP-12F/NodeMCU(4MB)；esp01=ESP-01 模组(1MB, generic:eesz=1M)。"
                         "两者同为 ESP8266EX 芯片，Case2 固件只用 GPIO0/2/15，可直接在 ESP-01 上验证")
    ap.add_argument("--board-note", default="", help="写进报告 HTML 的板卡备注，如「ESP-12F 原模组(4MB, MAC …)」")
    ap.add_argument("--expect-tag", default="WIFI", help="串口期望标记 PINPilot_OK:<tag> 的后缀（Case2 = WIFI）")
    ap.add_argument("--serial-retry", action="store_true",
                    help="不重编译不重烧：只重跑串口回读并合并进已有 --out 报告（等人工把 GPIO0 切到 3V3 复位）")
    ap.add_argument("--serial-timeout", type=float, default=0.0,
                    help="--serial-retry 的监听等待秒数（默认 300）")
    args = ap.parse_args()

    if args.serial_retry:
        if not args.port:
            print("[Case2] --serial-retry 需要 --port")
            return 2
        return _serial_retry(args)

    nl = EDABridge.load_netlist(args.netlist)
    parsed = NetlistParser().parse(nl, args.chip)
    print(f"[Case2] 芯片={parsed['chip']}  引脚={[(u['net'], u['chip_pin'], u['function']) for u in parsed['pinmux']]}")

    code = Path(args.code).read_text(encoding="utf-8")
    code_sha_before = hashlib.sha256(code.encode("utf-8")).hexdigest()[:16]
    if args.ssid:
        code = inject_wifi(code, args.ssid, args.password)
        left = count_placeholders(code)
        if left:
            print(f"[Case2] 警告：替换后仍有 {left} 处 Wi-Fi 占位符没认出，固件会连不上热点")
    code_sha_after = hashlib.sha256(code.encode("utf-8")).hexdigest()[:16]
    print(f"[Case2] 固件 {Path(args.code).name}  sha256[:16] {code_sha_before} -> {code_sha_after}"
          + ("（已替换 Wi-Fi 占位凭据）" if args.ssid else "（未替换凭据）"))

    with tempfile.NamedTemporaryFile("w", suffix=".ino", delete=False, encoding="utf-8") as fh:
        fh.write(code)
        code_path = fh.name

    port = args.port
    if not port:
        print("[Case2] 未给 --port：只做静态校验 + 真实编译，不烧录、不回读")
    verifier = Verifier(port=port, expect_tag=args.expect_tag)
    t0 = time.time()
    result = verifier.verify(code, parsed, code_path)

    print(f"\n[Case2] 结果 ok={result['ok']}  用时 {time.time() - t0:.1f}s")
    _print_result(result)

    out = Path(args.out)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    html_out = out.with_suffix(".html")
    html_out.write_text(
        build_html(result, parsed, _report_meta(args, time.strftime("%Y-%m-%d %H:%M:%S"))),
        encoding="utf-8", newline="\n")
    print(f"[Case2] 结果已写 {out} / {html_out}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())