"""tools/hil_case2.py — Case2（ESP8266 Wi-Fi STA）上板脚本：真实 .eprj3 网表 → 固件 → 编译/烧录/串口回读。

Case2 的输入网表来自仓内真实 `.eprj3` 工程（`samples/eprj3_case2_esp8266/`）的导出结果
`tests/fixtures/case2_esp8266_eprj3.json`（GPIO2=NET_LED、GPIO0=WIFI_STATUS、GPIO15=GND）；
固件用多厂商横评里 DeepSeek 的那一份 `generated_case2_deepseek.ino`（四份「真实编译通过」的产物之一）。

用法::

    # 不接板子：只做静态校验 + 真实编译（esp8266:esp8266:nodemcuv2）
    python tools/hil_case2.py

    # 接上 ESP-12F / ESP8266 开发板（CH340 串口，例如 COM6）并给一个能连上的 2.4G Wi-Fi：
    python tools/hil_case2.py --port COM6 --ssid 你的WiFi名 --password 密码

说明：Case2 的 `PINPilot_OK:WIFI` 只在真实连上 Wi-Fi 后打印（这是案例定义），
所以上板回读必须提供一个可用的 2.4GHz 热点；`--ssid/--password` 只做占位符替换
（`"your_SSID"` / `"your_PASSWORD"`），其它字符一律不改，并打印替换前后的 SHA256 以便核对。
结果写到 `docs/report_case2_hil.json`（--out 可改），不带 --port 时只跑到编译。
"""

from __future__ import annotations

import argparse
import hashlib
import json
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


def inject_wifi(code: str, ssid: str, password: str) -> str:
    """把占位凭据换成真实 Wi-Fi 名/密码；其它字符不动。"""
    out = code.replace('"your_SSID"', json.dumps(ssid, ensure_ascii=False))
    out = out.replace('"your_PASSWORD"', json.dumps(password, ensure_ascii=False))
    return out


def main() -> int:
    ap = argparse.ArgumentParser(description="Case2 ESP8266 上板（真实 .eprj3 网表）")
    ap.add_argument("--port", default=None, help="ESP8266 板串口，如 COM6；不传则只做静态校验+编译")
    ap.add_argument("--ssid", default="", help="要连接 2.4GHz Wi-Fi 名称（仅上板回读时需要）")
    ap.add_argument("--password", default="", help="Wi-Fi 密码")
    ap.add_argument("--netlist", default=str(DEFAULT_NETLIST), help="Case2 网表 JSON（默认来自真实 .eprj3 导出）")
    ap.add_argument("--code", default=str(DEFAULT_CODE), help="待验证固件 .ino（默认生成的 Case2 DeepSeek 产物）")
    ap.add_argument("--out", default=str(ROOT / "docs" / "report_case2_hil.json"), help="结果 JSON 输出路径")
    ap.add_argument("--chip", default="esp8266", choices=["esp8266", "esp01"],
                    help="板型映射：esp8266=ESP-12F/NodeMCU(4MB)；esp01=ESP-01 模组(1MB, generic:eesz=1M)。"
                         "两者同为 ESP8266EX 芯片，Case2 固件只用 GPIO0/2/15，可直接在 ESP-01 上验证")
    args = ap.parse_args()

    nl = EDABridge.load_netlist(args.netlist)
    parsed = NetlistParser().parse(nl, args.chip)
    print(f"[Case2] 芯片={parsed['chip']}  引脚={[(u['net'], u['chip_pin'], u['function']) for u in parsed['pinmux']]}")

    code = Path(args.code).read_text(encoding="utf-8")
    code_sha_before = hashlib.sha256(code.encode("utf-8")).hexdigest()[:16]
    if args.ssid:
        code = inject_wifi(code, args.ssid, args.password)
    code_sha_after = hashlib.sha256(code.encode("utf-8")).hexdigest()[:16]
    print(f"[Case2] 固件 {Path(args.code).name}  sha256[:16] {code_sha_before} -> {code_sha_after}"
          + ("（已替换 Wi-Fi 占位凭据）" if args.ssid else "（未替换凭据）"))

    with tempfile.NamedTemporaryFile("w", suffix=".ino", delete=False, encoding="utf-8") as fh:
        fh.write(code)
        code_path = fh.name

    port = args.port
    if not port:
        print("[Case2] 未给 --port：只做静态校验 + 真实编译，不烧录、不回读")
    verifier = Verifier(port=port, expect_tag="WIFI")
    t0 = time.time()
    result = verifier.verify(code, parsed, code_path)

    print(f"\n[Case2] 结果 ok={result['ok']}  用时 {time.time() - t0:.1f}s")
    for s in result["stages"]:
        flag = "SKIP" if s.get("skipped") else ("PASS" if s["ok"] else "FAIL")
        detail = "；".join(s.get("errors") or []) or (s.get("log") or "").strip().splitlines()[-1:]
        if isinstance(detail, list):
            detail = detail[-1] if detail else ""
        print(f"  - {s['stage']:7s} {flag:4s} {s['duration']:7.2f}s  {str(detail)[:160]}")
    for w in result.get("warnings") or []:
        print(f"  [提示] {w}")

    out = Path(args.out)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    html_out = out.with_suffix(".html")
    html_out.write_text(
        build_html(result, parsed, {"generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                                    "source": f"Case2 真实 .eprj3 网表 · {Path(args.code).name}"}),
        encoding="utf-8", newline="\n")
    print(f"[Case2] 结果已写 {out} / {html_out}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())