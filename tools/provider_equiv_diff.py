# -*- coding: utf-8 -*-
"""多厂商「换模型后功能是否还成立」对照（不是只看 PASS）。

背景：
    docs/provider_bench.json 里的 15/15 是**静态校验 PASS**——它只回答
    "这段代码过没过引脚/结构检查"，不回答"换了模型，生成出来的东西功能还一样吗"。
    赛事兼容性评审关心的是后者。这里用**已有的 15 份生成产物**做离线对照，
    不需要新的 API 调用、不需要开发板。

三项指标：
    1) 幻觉引脚：代码里 #define 出来的引脚值，是否都落在网表允许的集合内；
    2) 目标引脚覆盖：案例目标外设（WS2812 / LED / UART）在网表里的脚，代码有没有用上；
    3) 主流符号保留率：5 家里 ≥3 家都写了的调用（pinMode / Wire.begin / WiFi.begin …），
       某一家缺了哪些——缺的那家就是"偷工减料但仍过静态校验"的候选。

用法：
    python tools/provider_equiv_diff.py            # 读 generated_*.ino，写 docs/provider_equiv.json
    python tools/provider_equiv_diff.py --print    # 只打印表格
"""

import glob
import json
import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pinpilot.eda_bridge import EDABridge          # noqa: E402
from pinpilot.netlist_parser import NetlistParser  # noqa: E402
from pinpilot.verifier import Verifier             # noqa: E402

PROVIDERS = ["deepseek", "qwen", "zhipu", "siliconflow", "moonshot"]

# case -> (夹具, 目标引脚从哪个外设推出, 必须出现的行为锚点)
CASES = {
    "case1": {"fixture": "tests/fixtures/yuzuki_esp32s3.net",
              "goal_by": lambda p: "WS2812" in (p.get("peripheral_model") or ""),
              "behaviors": ["PINPILOT_OK"]},
    "case2": {"fixture": "tests/fixtures/esp8266_schematic.json",
              "goal_by": lambda p: p.get("function") == "GPIO_OUTPUT",
              "behaviors": ["PINPILOT_OK", "WiFi.begin"]},
    "case3": {"fixture": "tests/fixtures/esp01_schematic.json",
              "goal_by": lambda p: False,          # UART 走 Serial，不按脚号算
              "behaviors": ["PINPILOT_OK", "AT+"]},
}

_DEFINE_PIN_RE = re.compile(
    r"^\s*#define\s+([A-Za-z_]\w*(?:PIN|LED|IO|GPIO)\w*)\s+(\d+)\s*$", re.M)
_CONST_PIN_RE = re.compile(
    r"(?:const|static)\s+(?:int|uint8_t|uint16_t|byte)\s+"
    r"([A-Za-z_]\w*(?:PIN|LED|KEY)\w*)\s*=\s*(\d+)")
_SYMBOLIC_PIN_RE = re.compile(
    r"^\s*#define\s+([A-Za-z_]\w*(?:PIN|LED|IO|GPIO)\w*)\s+(GPIO\d+|IO\d+)\s*(?://.*)?$",
    re.M)
_CALL_RE = re.compile(r"\b([A-Za-z_]\w*(?:\.\w+)?)\s*\(")
_INTERESTING_CALLS = {
    "pinMode", "digitalWrite", "digitalRead", "analogRead", "analogWrite",
    "delay", "tone", "noTone", "Wire.begin", "Wire.beginTransmission",
    "SPI.begin", "Serial.begin", "Serial1.begin", "Serial2.begin",
    "Serial.printf", "Serial.println", "WiFi.begin", "ledcSetup", "ledcAttach",
}


def pin_number(chip_pin: str):
    m = re.search(r"(\d+)", chip_pin or "")
    return int(m.group(1)) if m else None


def load_case(case: str):
    cfg = CASES[case]
    nl = EDABridge.load_netlist(os.path.join(ROOT, cfg["fixture"]))
    parsed = NetlistParser().parse(nl)
    allowed, goal = set(), []
    for p in parsed.get("pinmux", []):
        num = pin_number(p.get("chip_pin", ""))
        if num is None:
            continue
        allowed.add(num)
        if cfg["goal_by"](p):
            goal.append(num)
    return {"allowed": allowed, "goal": sorted(set(goal)),
            "chip": parsed.get("chip", ""), "pins": len(parsed.get("pinmux", [])),
            "parsed": parsed}


def analyse(code: str, case_meta: dict, case: str):
    declared = [(m.group(1), int(m.group(2))) for m in _DEFINE_PIN_RE.finditer(code)]
    declared += [(m.group(1), int(m.group(2))) for m in _CONST_PIN_RE.finditer(code)]
    values = {v for _, v in declared}
    symbolic = [m.group(1) + "=" + m.group(2) for m in _SYMBOLIC_PIN_RE.finditer(code)]
    calls = {m.group(1) for m in _CALL_RE.finditer(code)} & _INTERESTING_CALLS
    static = Verifier().static_check(code, case_meta["parsed"])
    return {
        "declared_pins": sorted(values),
        "declared_names": dict(declared),
        "symbolic_pins": symbolic,
        "hallucinated_pins": sorted(values - case_meta["allowed"]),
        "goal_pins": case_meta["goal"],
        "goal_covered": [v for v in case_meta["goal"] if v in values],
        "calls": sorted(calls),
        "static_ok": bool(static.ok),
        "static_errors": list(static.errors),
        "chars": len(code),
        "lines": len(code.splitlines()),
    }


def main():
    only_print = "--print" in sys.argv
    report = {"generated_by": "tools/provider_equiv_diff.py",
              "note": "同一 fixture / 同一 prompt，唯一变量是厂商；指标为离线对照，"
                      "不是编译或上板结果", "cases": {}}

    for case, cfg in CASES.items():
        meta = load_case(case)
        per_provider = {}
        for prov in PROVIDERS:
            path = os.path.join(ROOT, f"generated_{case}_{prov}.ino")
            if not os.path.exists(path):
                continue
            with open(path, encoding="utf-8", errors="ignore") as fh:
                code = fh.read()
            item = analyse(code, meta, case)
            for b in cfg["behaviors"]:
                item.setdefault("behaviors", {})[b] = b in code
            per_provider[prov] = item

        # 主流符号：≥3 家有
        all_calls = [set(v["calls"]) for v in per_provider.values()]
        majority = set()
        for c in set().union(*all_calls) if all_calls else set():
            if sum(1 for s in all_calls if c in s) >= 3:
                majority.add(c)
        for prov, v in per_provider.items():
            v["missing_majority_calls"] = sorted(majority - set(v["calls"]))

        report["cases"][case] = {
            "chip": meta["chip"], "net_pins": meta["pins"],
            "allowed_pins": sorted(meta["allowed"]), "goal_pins": meta["goal"],
            "majority_calls": sorted(majority), "providers": per_provider,
        }

    if not only_print:
        out = os.path.join(ROOT, "docs", "provider_equiv.json")
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(report, fh, ensure_ascii=False, indent=2)
        print(f"写出 {os.path.relpath(out, ROOT)}")

    # ---- 汇总表 ----
    print(f"{'case':6} {'厂商':12} {'目标脚':10} {'覆盖':6} {'幻觉脚':8} {'静态复评'} {'缺主流符号'}")
    for case, blob in report["cases"].items():
        for prov, v in blob["providers"].items():
            print(f"{case:6} {prov:12} {str(v['goal_pins']):10} "
                  f"{len(v['goal_covered'])}/{len(v['goal_pins'])}   "
                  f"{str(v['hallucinated_pins']):8} "
                  f"{'PASS' if v['static_ok'] else 'FAIL':8}   "
                  f"{','.join(v['missing_majority_calls']) or '-'}")

    total = sum(len(b["providers"]) for b in report["cases"].values())
    cover_ok = sum(1 for b in report["cases"].values()
                   for v in b["providers"].values()
                   if len(v["goal_covered"]) == len(v["goal_pins"]))
    hallu = sum(1 for b in report["cases"].values()
                for v in b["providers"].values() if v["hallucinated_pins"])
    miss = sum(len(v["missing_majority_calls"]) for b in report["cases"].values()
               for v in b["providers"].values())
    static_ok = sum(1 for b in report["cases"].values()
                    for v in b["providers"].values() if v["static_ok"])
    symbolic = sum(len(v["symbolic_pins"]) for b in report["cases"].values()
                   for v in b["providers"].values())
    print(f"\n合计 {total} 组：目标引脚全覆盖 {cover_ok}/{total}；"
          f"含幻觉引脚 {hallu}/{total}；主流符号缺失 {miss} 处")
    print(f"按当前校验器（含符号化引脚规则）复评静态校验：{static_ok}/{total} PASS；"
          f"符号化引脚写法 {symbolic} 处")


if __name__ == "__main__":
    main()
