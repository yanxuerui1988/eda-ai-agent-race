"""tools/hil_esp32s3.py — ESP32-S3（Case1 网表：LED=GPIO2 / KEY=GPIO3 / I2C=GPIO4,5）上板脚本。

用于在家里机（笔记本）复验 ESP32-S3 实物板：真实编译 → 烧录 → 串口回读 `PINPilot_OK:GPIO`。
输入网表 `tests/fixtures/esp32s3_schematic.json`，固件 `generated_esp32s3_deepseek.ino`
（此前已在办公机同一块板 MAC f0:f5:bd:4b:dc:b0 上跑通过）。

用法::

    python tools/hil_esp32s3.py                          # 不接板：静态校验 + 真实编译
    python tools/hil_esp32s3.py --port COM9              # 接板：编译 + 烧录 + 串口回读
"""

from __future__ import annotations

import argparse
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

DEFAULT_NETLIST = ROOT / "tests" / "fixtures" / "esp32s3_schematic.json"
DEFAULT_CODE = ROOT / "generated_esp32s3_deepseek.ino"


def main() -> int:
    ap = argparse.ArgumentParser(description="ESP32-S3 上板（Case1 网表）")
    ap.add_argument("--port", default=None, help="ESP32-S3 板串口，如 COM9；不传则只做静态校验+编译")
    ap.add_argument("--netlist", default=str(DEFAULT_NETLIST), help="ESP32-S3 网表 JSON")
    ap.add_argument("--code", default=str(DEFAULT_CODE), help="待验证固件 .ino")
    ap.add_argument("--out", default=str(ROOT / "docs" / "report_esp32s3_home.json"), help="结果 JSON 输出路径")
    ap.add_argument("--tag", default="GPIO", help="串口期望标记 PINPilot_OK:<tag>")
    args = ap.parse_args()

    nl = EDABridge.load_netlist(args.netlist)
    parsed = NetlistParser().parse(nl, "esp32s3")
    print(f"[ESP32-S3] 芯片={parsed['chip']}  引脚={[(u['net'], u['chip_pin'], u['function']) for u in parsed['pinmux']]}")

    code = Path(args.code).read_text(encoding="utf-8")
    with tempfile.NamedTemporaryFile("w", suffix=".ino", delete=False, encoding="utf-8") as fh:
        fh.write(code)
        code_path = fh.name

    port = args.port
    if not port:
        print("[ESP32-S3] 未给 --port：只做静态校验 + 真实编译，不烧录、不回读")
    verifier = Verifier(port=port, expect_tag=args.tag)
    t0 = time.time()
    result = verifier.verify(code, parsed, code_path)

    print(f"\n[ESP32-S3] 结果 ok={result['ok']}  用时 {time.time() - t0:.1f}s")
    for s in result["stages"]:
        flag = "SKIP" if s.get("skipped") else ("PASS" if s["ok"] else "FAIL")
        print(f"  - {s['stage']:7s} {flag:4s} {s['duration']:7.2f}s  {s.get('errors') or ''}")
    for w in result.get("warnings") or []:
        print(f"  [提示] {w}")

    out = Path(args.out)
    out.write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8", newline="\n")
    html_out = out.with_suffix(".html")
    html_out.write_text(
        build_html(result, parsed, {"generated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
                                    "source": f"ESP32-S3 网表 fixture · {Path(args.code).name} · 家里机复验"}),
        encoding="utf-8", newline="\n")
    print(f"[ESP32-S3] 结果已写 {out} / {html_out}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())