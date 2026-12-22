"""cli.py — PinPilot 命令行入口

子命令：
    parse     导出并解析网表，生成 pinmux.csv
    generate  生成固件代码
    run       端到端：接入 → 解析 → 生成 → 验证（可选错误回灌改版）
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import tempfile

from .eda_bridge import EDABridge, EDABridgeError
from .netlist_parser import NetlistParser
from .codegen import CodeGenerator
from .verifier import Verifier


def _load_netlist(args) -> dict:
    bridge = EDABridge()
    if args.netlist:
        return bridge.load_netlist(args.netlist)
    if args.project:
        return bridge.export_netlist(args.project)
    raise EDABridgeError("请提供 --project (.eprj2/.eprj3) 或 --netlist (JSON)，或 --dry-run")


def cmd_parse(args) -> int:
    nl = _load_netlist(args)
    parser = NetlistParser()
    parsed = parser.parse(nl, args.chip)
    import csv

    out = args.out or "pinmux.csv"
    with open(out, "w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.writer(fh)
        writer.writerow(["net", "chip_pin", "component", "function", "direction"])
        for p in parsed["pinmux"]:
            writer.writerow(
                [p["net"], p["chip_pin"], p["component"], p["function"], p["direction"]]
            )
    print(f"[PinPilot] 识别芯片: {parsed['chip']}")
    print(f"[PinPilot] 引脚复用表已写入: {out}")
    print(json.dumps(parsed, ensure_ascii=False, indent=2))
    return 0


def cmd_generate(args) -> int:
    nl = _load_netlist(args)
    parsed = NetlistParser().parse(nl, args.chip)
    gen = CodeGenerator(args.model)
    code = gen.generate(parsed, args.goal)
    out = args.out or "generated.ino"
    gen.save(code, out)
    print(f"[PinPilot] 代码已生成: {out} (模型: {gen.provider.name}/{gen.provider.model})")
    print("-" * 50)
    print(code)
    return 0


def cmd_run(args) -> int:
    nl = _load_netlist(args)
    parser = NetlistParser()
    parsed = parser.parse(nl, args.chip)
    print(f"[PinPilot] 芯片={parsed['chip']}, 引脚记录={len(parsed['pinmux'])}")

    goal = args.goal or "根据引脚复用表生成外设驱动，并打印 PINPilot_OK 验证标记"
    gen = CodeGenerator(args.model)
    verifier = Verifier(port=args.port, expect_tag=args.goal or "GPIO")

    # 生成 → 验证 →（失败）错误回灌改版，最多 args.retries 次
    for attempt in range(1, args.retries + 1):
        print(f"\n[PinPilot] 第 {attempt}/{args.retries} 轮：生成代码…")
        code = gen.generate(parsed, goal)
        with tempfile.NamedTemporaryFile("w", suffix=".ino", delete=False, encoding="utf-8") as fh:
            fh.write(code)
            code_path = fh.name
        result = verifier.verify(code, parsed, code_path)
        print(f"[PinPilot] 验证结果: ok={result['ok']}")
        for s in result["stages"]:
            print(f"  - {s['stage']}: {'PASS' if s['ok'] else 'FAIL'} {s['errors']}")
        if result["ok"]:
            print("[PinPilot] 闭环成功 ✅")
            return 0
        # 错误回灌：把错误追加到 goal，下一轮让模型改版
        goal += "\n上次验证失败，错误如下，请修正：" + "; ".join(result["errors"])
        print("[PinPilot] 错误已回灌模型，准备改版重验…")
    print("[PinPilot] 达到最大重试次数，仍未通过 ❌", file=sys.stderr)
    return 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="pinpilot", description="PinPilot 嵌入式开发 AI 助手")
    sub = p.add_subparsers(dest="cmd")

    def common(sp):
        sp.add_argument("--project", help="EDA 工程路径（.eprj/.eprj2/.eprj3/.elib，真实 EDA 接入）")
        sp.add_argument("--netlist", help="已导出的网表 JSON（dry-run/fixtures）")
        sp.add_argument("--chip", help="芯片型号，如 esp32s3；不填则自动识别")
        sp.add_argument("--dry-run", action="store_true",
                        help="软件模式：跳过编译/串口等硬件在环环节")

    sp_parse = sub.add_parser("parse", help="导出并解析网表")
    common(sp_parse)
    sp_parse.add_argument("--out", default="pinmux.csv")
    sp_parse.set_defaults(func=cmd_parse)

    sp_gen = sub.add_parser("generate", help="生成固件代码")
    common(sp_gen)
    sp_gen.add_argument("--model", default="deepseek")
    sp_gen.add_argument("--goal", default="根据引脚复用表生成外设驱动")
    sp_gen.add_argument("--out", default="generated.ino")
    sp_gen.set_defaults(func=cmd_generate)

    sp_run = sub.add_parser("run", help="端到端闭环")
    common(sp_run)
    sp_run.add_argument("--model", default="deepseek")
    sp_run.add_argument("--goal", default="根据引脚复用表生成外设驱动，并打印 PINPilot_OK 验证标记")
    sp_run.add_argument("--port", help="串口，如 COM3 / /dev/ttyUSB0")
    sp_run.add_argument("--retries", type=int, default=2)
    sp_run.set_defaults(func=cmd_run)

    return p


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    if not getattr(args, "cmd", None):
        parser.print_help()
        return 0
    try:
        return args.func(args)
    except EDABridgeError as exc:
        print(f"[PinPilot] 错误: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
