"""tools/hil_case3.py — Case3（ESP-01 AT 配网交互）上板脚本：网表 → 固件 → 编译/烧录/串口回读。

输入网表 `tests/fixtures/esp01_schematic.json`（ESP-01S：TX / RX / GPIO2），
固件默认用横评里 DeepSeek 的那一份 `generated_case3_deepseek.ino`（真实编译 4/5 之一）。
板型映射固定 `esp01` → `esp8266:esp8266:generic:eesz=1M`（ESP-01 模组 1MB）。

用法::

    python tools/hil_case3.py                              # 不接板：只做静态校验 + 真实编译
    python tools/hil_case3.py --port COM4                  # 接 ESP-01：编译 + 烧录 + 串口回读 PINPilot_OK:AT

说明（如实限定）：Case3 的生成固件是把「发 AT 指令、等 OK」的代码跑在单片机上——
真实硬件里 AT 固件本来就在 ESP-01 模块内部，由外部主控发 AT；这份产物是模型按
「ESP-01 是 AT 模组」的 fixture 写出来的，烧进 ESP-01 后它自己发 AT、自己等 OK，
TX/RX 不回环所以等不到 OK。板端能证明的是：**固件编译/烧录成功、上电打印握手标记
`PINPilot_OK:AT`**；不能声称「AT 配网成功」。结果写到 `docs/report_case3_hil_esp01.json`。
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

DEFAULT_NETLIST = ROOT / "tests" / "fixtures" / "esp01_schematic.json"
DEFAULT_CODE = ROOT / "generated_case3_deepseek.ino"


def main() -> int:
    ap = argparse.ArgumentParser(description="Case3（ESP-01 AT 配网）上板")
    ap.add_argument("--port", default=None, help="ESP-01 串口，如 COM4；不传则只做静态校验+编译")
    ap.add_argument("--netlist", default=str(DEFAULT_NETLIST), help="ESP-01 网表 JSON")
    ap.add_argument("--code", default=str(DEFAULT_CODE), help="待验证固件 .ino")
    ap.add_argument("--out", default=str(ROOT / "docs" / "report_case3_hil_esp01.json"), help="结果 JSON 输出路径")
    args = ap.parse_args()

    nl = EDABridge.load_netlist(args.netlist)
    parsed = NetlistParser().parse(nl, "esp01")
    print(f"[Case3] 芯片={parsed['chip']}  引脚={[(u['net'], u['chip_pin'], u['function']) for u in parsed['pinmux']]}")

    code = Path(args.code).read_text(encoding="utf-8")
    with tempfile.NamedTemporaryFile("w", suffix=".ino", delete=False, encoding="utf-8") as fh:
        fh.write(code)
        code_path = fh.name

    port = args.port
    if not port:
        print("[Case3] 未给 --port：只做静态校验 + 真实编译，不烧录、不回读")
    verifier = Verifier(port=port, expect_tag="AT")
    t0 = time.time()
    result = verifier.verify(code, parsed, code_path)

    print(f"\n[Case3] 结果 ok={result['ok']}  用时 {time.time() - t0:.1f}s")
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
                                    "source": f"ESP-01 网表 fixture · {Path(args.code).name} · 家里机 ESP-01 模组"}),
        encoding="utf-8", newline="\n")
    print(f"[Case3] 结果已写 {out} / {html_out}")
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())