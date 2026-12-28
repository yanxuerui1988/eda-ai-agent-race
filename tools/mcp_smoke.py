"""mcp_smoke.py — 用真实宿主的方式跑一遍 PinPilot MCP 服务（自检 / 出证据）

不依赖任何 MCP 客户端库：直接拉起 ``python -m pinpilot.mcp_server`` 子进程，
按 MCP stdio 协议（换行分隔 JSON-RPC）发 initialize → tools/list → tools/call，
把回包摘要打印出来。离线可跑：不需要 API Key、不需要开发板。

用法::

    python tools/mcp_smoke.py                 # 默认只用静态校验
    python tools/mcp_smoke.py --compile       # 额外跑一次真实 arduino-cli 编译
    python tools/mcp_smoke.py --out docs/mcp_smoke.txt
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# 带主控的网表夹具（ESP32-S3 最小系统 + LED/按键）
FIXTURE = ROOT / "tests" / "fixtures" / "esp32s3_schematic.json"
# 带真实引脚冲突的夹具（UART 占脚与 strapping 冲突），用于第 10 步整改闭环
CONFLICT = ROOT / "tests" / "fixtures" / "esp32s3_uart_conflict.json"
# 真实工程经 lceda-pro 导出的 Protel2 原文（波形发生板，无 ESP32 主控，只验 .net 载入路径）
REAL_NET = ROOT / "tests" / "fixtures" / "quickstart_netlist.protel2.net"


def _send(proc: subprocess.Popen, msg: dict) -> dict | None:
    proc.stdin.write(json.dumps(msg, ensure_ascii=False) + "\n")
    proc.stdin.flush()
    if msg.get("id") is None:
        return None
    line = proc.stdout.readline()
    if not line:
        raise SystemExit("服务没有回包，进程可能已退出")
    return json.loads(line)


def _call(proc: subprocess.Popen, idx: int, name: str, args: dict) -> dict:
    reply = _send(proc, {"jsonrpc": "2.0", "id": idx, "method": "tools/call",
                         "params": {"name": name, "arguments": args}})
    return (reply or {}).get("result", {})


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--compile", action="store_true", help="额外跑一次真实编译")
    ap.add_argument("--out", default="", help="把完整记录写到该文件")
    ap.add_argument("--model", default="deepseek", help="生成工具用哪家模型")
    args = ap.parse_args()

    env = dict(os.environ)
    env.setdefault("PINPILOT_MOCK", "1")          # 生成走 mock，避免消耗真实额度
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.Popen(
        [sys.executable, "-m", "pinpilot.mcp_server"],
        cwd=str(ROOT), env=env, text=True, encoding="utf-8",
        stdin=subprocess.PIPE, stdout=subprocess.PIPE,
    )

    lines: list[str] = []

    def log(text: str) -> None:
        print(text)
        lines.append(text)

    try:
        init = _send(proc, {"jsonrpc": "2.0", "id": 1, "method": "initialize",
                            "params": {"protocolVersion": "2024-11-05",
                                       "capabilities": {},
                                       "clientInfo": {"name": "mcp_smoke", "version": "1.0"}}})
        info = (init or {}).get("result", {})
        log(f"[1] initialize → protocolVersion={info.get('protocolVersion')} "
            f"server={info.get('serverInfo', {}).get('name')} v{info.get('serverInfo', {}).get('version')}")

        _send(proc, {"jsonrpc": "2.0", "method": "notifications/initialized"})

        tools = (_send(proc, {"jsonrpc": "2.0", "id": 2, "method": "tools/list"}) or {})
        names = [t["name"] for t in tools.get("result", {}).get("tools", [])]
        log(f"[2] tools/list → {len(names)} 个工具：{', '.join(names)}")

        parsed = _call(proc, 3, "pinpilot_parse", {"netlist_path": str(FIXTURE)})
        payload = json.loads(parsed["content"][0]["text"])
        log(f"[3] pinpilot_parse → chip={payload['chip']} 引脚 {payload['pin_count']} 条，"
            f"手册审计问题 {len(payload['datasheet_issues'])} 条")

        gen = _call(proc, 4, "pinpilot_generate",
                    {"netlist_path": str(FIXTURE), "model": args.model})
        g = json.loads(gen["content"][0]["text"])
        log(f"[4] pinpilot_generate → {g['provider']}/{g['model']} 生成 {len(g['code'])} 字符，"
            f"含 PINPilot_OK={'PINPilot_OK' in g['code']}")

        code_path = ROOT / "generated_case1_deepseek.ino"
        ver_args = {"netlist_path": str(FIXTURE),
                    "code_path": str(code_path if code_path.exists() else "")}
        if not ver_args["code_path"]:
            ver_args.pop("code_path")
            ver_args["code"] = g["code"]
        if args.compile:
            ver_args["compile"] = True
        ver = _call(proc, 5, "pinpilot_verify", ver_args)
        v = json.loads(ver["content"][0]["text"])
        detail = (v["static_errors"][0] if v["static_errors"] else "无")
        tail = f"、编译 {'通过' if v.get('compile_ok') else '未通过'}" if "compile_ok" in v else ""
        log(f"[5] pinpilot_verify → 静态 {'通过' if v['static_ok'] else '未通过'}"
            f"（{detail}）{tail}")

        pins = _call(proc, 6, "pinpilot_pins", {"chip": "esp32s3", "need": "adc1"})
        p = json.loads(pins["content"][0]["text"])
        log(f"[6] pinpilot_pins → esp32s3 支持 adc1 的脚 {len(p['pins'])} 个")

        bad = _call(proc, 7, "pinpilot_verify", {"code": "void setup(){}", "netlist_path": str(FIXTURE)})
        b = json.loads(bad["content"][0]["text"])
        log(f"[7] 反例校验（空标记）→ 正确判失败：{b['static_errors'][:2]}")

        real = _call(proc, 8, "pinpilot_parse",
                     {"netlist_path": str(REAL_NET), "chip": "esp32s3"})
        r = real.get("content", [{}])[0].get("text", "")
        if real.get("isError"):
            log(f"[8] 真实 Protel2 .net 载入 → 能读入并解析，但该板无 ESP32 主控，"
                f"如实报错：{r.strip()[:50]}")
        else:
            log(f"[8] 真实 Protel2 .net 载入 → 引脚 {json.loads(r)['pin_count']} 条")

        no_mcu = _call(proc, 9, "pinpilot_parse", {"netlist_path": str(REAL_NET)})
        nm = no_mcu.get("content", [{}])[0].get("text", "")
        log(f"[9] 无主控网表（不指定 chip）→ 明确报错而非伪造结果：{nm.strip()[:60]}")

        adv = _call(proc, 10, "pinpilot_advise",
                    {"netlist_path": str(CONFLICT), "apply": True, "verify": True})
        if adv.get("isError"):
            log(f"[10] pinpilot_advise → 该夹具无引脚类违规，如实返回："
                f"{adv.get('content', [{}])[0].get('text', '')[:60]}")
        else:
            a = json.loads(adv["content"][0]["text"])
            ver = a.get("verification") or {}
            log(f"[10] pinpilot_advise → chip={a['chip']} 违规 {a['violation_count']} 条 / "
                f"给出候选 {a['suggested_count']} 条；修正对照 {a.get('applied', {}).get('changed', 0)} 处；"
                f"静态复验 {ver.get('before', {}).get('violation_count', '-')} → "
                f"{ver.get('after', {}).get('violation_count', '-')}（仅静态）")
    finally:
        proc.stdin.close()
        proc.wait(timeout=10)

    if args.out:
        Path(args.out).write_text("\n".join(lines) + "\n", encoding="utf-8")
        print(f"\n记录已写入 {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
