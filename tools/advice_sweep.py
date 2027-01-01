"""advice_sweep.py — Advisor 建议采纳修复率实测（静态，未编译未上板）

为什么要做这件事：
    Pin Advisor 已经能对被指出来的引脚冲突给候选脚与排除理由，但评委最容易追问的
    一句是「建议真的有用吗」——此前只有单个夹具的演示，没有对存量失败样本的整体
    命中率。本脚本对 ``docs/provider_equiv.json`` 里 **静态未通过** 的样本逐个跑
    「静态校验 → 建议 → 修正 → 复验」，把 before/after 落盘成 ``docs/advice_sweep.json``。

口径边界（不得夸大）：
    * 样本失败点在**生成代码**（幻觉脚、宏名当脚号、UART 脚被当 IO）。本脚本做两层：
      ① 设计层 Advisor 给候选脚与排除理由；② 代码层 codefix 对 C03/C04/C05/C06/C08
      五类高置信问题出可审计最小补丁并重新静态复验。
    * ``turned_pass`` 以**代码补丁后静态复验**为准；补丁未覆盖的残留错误如实保留，
      不做语义重写、不预填数字。
    * ``verification_scope = static_only``：未编译、未上板，不得作为可交付结论。
    * 不覆盖冻结口径「现行静态复评 11/15」；本指标单列。

用法::

    python tools/advice_sweep.py            # 重算并写 docs/advice_sweep.json
    python tools/advice_sweep.py --check    # 只核对现有文件是否与现算一致（CI 用）
"""

from __future__ import annotations

import argparse
import io
import json
import os
import sys
from typing import Any, Dict, List

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

from pinpilot import advisor, codefix              # noqa: E402
from pinpilot.eda_bridge import EDABridge        # noqa: E402
from pinpilot.netlist_parser import NetlistParser  # noqa: E402
from pinpilot.verifier import Verifier           # noqa: E402

OUT = os.path.join(ROOT, "docs", "advice_sweep.json")
EQUIV = os.path.join(ROOT, "docs", "provider_equiv.json")

# case -> 网表夹具（与 tools/provider_equiv_diff.py 的 CASES 保持一致）
CASE_FIXTURES = {
    "case1": "tests/fixtures/yuzuki_esp32s3.net",
    "case2": "tests/fixtures/esp8266_schematic.json",
    "case3": "tests/fixtures/esp01_schematic.json",
}


def _load_case(case: str) -> Dict[str, Any]:
    nl = EDABridge.load_netlist(os.path.join(ROOT, CASE_FIXTURES[case]))
    parsed = NetlistParser().parse(nl)
    return {"netlist": nl, "parsed": parsed}


def _load_equiv() -> Dict[str, Any]:
    with io.open(EQUIV, encoding="utf-8") as fh:
        return json.load(fh)


def _code_path(case: str, provider: str) -> str:
    return os.path.join(ROOT, "generated_%s_%s.ino" % (case, provider))


def _read(path: str) -> str:
    with io.open(path, encoding="utf-8", errors="replace") as fh:
        return fh.read()


def sweep_sample(case: str, provider: str, meta: Dict[str, Any],
                 expected_errors: List[str]) -> Dict[str, Any]:
    """单个失败样本：静态复核 → 设计层建议 → 复验建议有效性（不伪造代码修正）。"""
    path = _code_path(case, provider)
    code = _read(path)
    static = Verifier().static_check(code, meta["parsed"])
    errors = [str(e) for e in (static.errors or [])]
    chip = str(meta["parsed"].get("chip") or "")

    # 设计层：把静态错误原文喂给 Advisor，看它能否指出该用哪只脚
    adv = advisor.advise(meta["netlist"], chip, violations=errors)
    advices = []
    for a in adv["advices"]:
        advices.append({
            "pin": a["pin"],
            "kind": a["kind"],
            "reason": a["reason"],
            "candidates": a["candidates"],
            "suggestion": a["suggestion"],
            "why_not_count": len(a.get("why_not") or []),
        })

    # 网表层：确认该 case 的网表本身是否干净（决定「代码改不改得动」的归因）
    net = advisor.verify_advice(meta["netlist"], chip)

    # 代码层：对 C03/C04/C05/C06/C08 出高置信最小补丁并立即静态复验
    fix = codefix.fix_code(code, meta["parsed"], hits=static.violations)

    turned_pass = bool(fix["after_static_ok"])
    if turned_pass:
        blocked_by = ""
    elif fix["manual_review_count"]:
        blocked_by = "manual_review_required"
    elif fix["patch_count"]:
        blocked_by = "residual_after_auto_patch"
    elif advices:
        blocked_by = "code_level_edit_required"
    else:
        blocked_by = "no_pin_level_violation"
    return {
        "case": case,
        "provider": provider,
        "code_path": os.path.relpath(path, ROOT).replace("\\", "/"),
        "chip": chip,
        "before": {
            "static_ok": bool(static.ok),
            "error_count": len(errors),
            "errors": errors,
            # 与 docs/provider_equiv.json 的记录逐条对齐，防两套口径漂移
            "matches_equiv": sorted(errors) == sorted(str(e) for e in expected_errors),
        },
        "advice": {
            "violation_count": adv["violation_count"],
            "suggested_count": adv["suggested_count"],
            "advices": advices,
        },
        "code_patch": {
            "patch_count": fix["patch_count"],
            "patches": fix["patches"],
            "manual_review_count": fix["manual_review_count"],
            "manual_review": fix["manual_review"],
            "after_static_ok": fix["after_static_ok"],
            "after_error_count": fix["after_error_count"],
            "residual_errors": fix["residual_errors"],
            "verification_scope": fix["verification_scope"],
        },
        "netlist_level": {
            "before_violations": net["before"]["violation_count"],
            "after_violations": net["after"]["violation_count"],
            "fixed_count": net["fixed_count"],
            "verification_scope": net["verification_scope"],
        },
        "turned_pass": turned_pass,
        "blocked_by": blocked_by,
        "note": "turned_pass 以代码层最小补丁后静态复验为准；补丁只做字面量级修正，"
                "未编译未上板，残留错误如实列出",
    }


def build() -> Dict[str, Any]:
    equiv = _load_equiv()
    samples: List[Dict[str, Any]] = []
    for case, c in equiv["cases"].items():
        meta = _load_case(case)
        for provider, rec in c["providers"].items():
            if rec.get("static_ok"):
                continue
            samples.append(sweep_sample(case, provider, meta,
                                        rec.get("static_errors") or []))

    suggested = sum(1 for s in samples if s["advice"]["suggested_count"] > 0)
    patched = sum(1 for s in samples if s["code_patch"]["patch_count"] > 0)
    manual = sum(1 for s in samples if s["code_patch"]["manual_review_count"] > 0)
    turned = sum(1 for s in samples if s["turned_pass"])
    reasons: Dict[str, int] = {}
    for s in samples:
        if s["blocked_by"]:
            reasons[s["blocked_by"]] = reasons.get(s["blocked_by"], 0) + 1

    return {
        "generated_by": "tools/advice_sweep.py",
        "metric": "建议采纳修复率（设计层建议 + 代码层最小补丁，静态，未编译未上板）",
        "source": "docs/provider_equiv.json 中 static_ok=false 的样本",
        "scope_note": (
            "不覆盖冻结口径「现行静态复评 11/15」；本指标单列。样本失败点在生成代码"
            "（幻觉脚/宏名当脚号/UART 脚当 IO/标记未加引号）。turned_pass 表示"
            "「按 codefix 高置信最小补丁修正后，静态复评是否 PASS」；补丁逐条带规则号、"
            "行号与 before/after，残留错误与 manual_review 安全闸（如 SoftwareSerial "
            "软串口脚不自动改值）如实列出；verification_scope=static_only。"
        ),
        "summary": {
            "samples": len(samples),
            "suggested": suggested,
            "patched": patched,
            "manual_review": manual,
            "turned_pass": turned,
            "blocked_reasons": reasons,
            "matches_equiv_all": all(s["before"]["matches_equiv"] for s in samples),
        },
        "samples": samples,
    }


def _dump(data: Dict[str, Any]) -> str:
    return json.dumps(data, ensure_ascii=False, indent=2, sort_keys=False) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Advisor 建议采纳修复率实测")
    ap.add_argument("--check", action="store_true", help="只核对现有文件与现算是否一致")
    args = ap.parse_args(argv)

    data = build()
    text = _dump(data)
    if args.check:
        if not os.path.exists(OUT):
            print("缺少 docs/advice_sweep.json，先跑 python tools/advice_sweep.py")
            return 1
        with io.open(OUT, encoding="utf-8") as fh:
            old = fh.read()
        if old.strip() != text.strip():
            print("docs/advice_sweep.json 与现算不一致，请重跑 python tools/advice_sweep.py")
            return 1
        print("OK: docs/advice_sweep.json 与现算一致")
        return 0

    with io.open(OUT, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    s = data["summary"]
    print("样本 %d 个；给出候选 %d 个；代码静态转 PASS %d 个；归因 %s"
          % (s["samples"], s["suggested"], s["turned_pass"], s["blocked_reasons"]))
    print("已写入 docs/advice_sweep.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
