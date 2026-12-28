# -*- coding: utf-8 -*-
"""reproduce.py — 主口径一键复现索引（只读派生、不新增结论）。

面向评委：一条命令把项目所有「冻结口径」数字从仓库现有 JSON / 规则代码 / 测试证据里
现算出来，逐项给出 PASS/FAIL、证据路径与派生来源，缺证据直接 FAIL。
不写文件、不调模型、不接板子、不修改任何口径。
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from typing import Any, Dict, List, Optional

SCHEMA_VERSION = "1"
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

NOTE = "只读派生、不新增结论；每项 actual 均从 evidence 指向的现有文件/代码现算"

# 冻结口径期望值（只做对照，不作为 actual 来源；actual 一律现算）
EXPECTED = {
    "rules_total": "34",
    "rules_error": "19",
    "rules_warn": "15",
    "equiv_static": "11/15",
    "goal_pins": "3/10",
    "compile_case1": "4/5",
    "compile_case2": "4/5",
    "compile_case3": "4/5",
    "compile_total": "12/15",
    "mcp_steps": "10",
    "mcp_tools": "5",
    "guard": "3/3",
    "materials": "13/13",
}

_EVIDENCE = {
    "rules": ["pinpilot/rules.py", "docs/规则库.md"],
    "equiv": ["docs/provider_equiv.json"],
    "compile": ["docs/compile_case1.json", "docs/compile_case2.json", "docs/compile_case3.json"],
    "mcp": ["docs/mcp_smoke.txt"],
    "guard": ["docs/guard_evidence.txt"],
    "materials": ["tools/check_materials.py", "README.md", "docs/统一数字口径表.md"],
    "tests": ["tests/"],
}


def _read(path: str) -> str:
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def _load_json(root: str, rel: str) -> Optional[Any]:
    p = os.path.join(root, rel)
    if not os.path.isfile(p):
        return None
    try:
        return json.loads(_read(p))
    except Exception:  # noqa: BLE001
        return None


def _rules_counts(root: str) -> Dict[str, Optional[int]]:
    # 规则目录从代码现算（与仓库 pinpilot/rules.py 同源）
    sys.path.insert(0, root)
    try:
        from pinpilot import rules  # type: ignore
        cat = rules.catalog()
    except Exception:  # noqa: BLE001
        return {"total": None, "error": None, "warn": None}
    return {
        "total": len(cat),
        "error": sum(1 for c in cat if c.get("level") == "error"),
        "warn": sum(1 for c in cat if c.get("level") == "warn"),
    }


def _equiv(root: str) -> Dict[str, Optional[int]]:
    data = _load_json(root, "docs/provider_equiv.json")
    if not isinstance(data, dict):
        return {"passed": None, "total": None, "goal_hit": None, "goal_groups": None}
    passed = total = goal_hit = goal_groups = 0
    for _case, c in (data.get("cases") or {}).items():
        for _prov, r in (c.get("providers") or {}).items():
            total += 1
            if r.get("static_ok"):
                passed += 1
            if r.get("goal_pins"):
                goal_groups += 1
                if r.get("goal_covered"):
                    goal_hit += 1
    return {"passed": passed, "total": total, "goal_hit": goal_hit, "goal_groups": goal_groups}


def _compile(root: str) -> Dict[str, Optional[Dict[str, int]]]:
    out: Dict[str, Optional[Dict[str, int]]] = {}
    for case in ("case1", "case2", "case3"):
        d = _load_json(root, f"docs/compile_{case}.json")
        if not isinstance(d, dict):
            out[case] = None
            continue
        prov = d.get("providers") or {}
        out[case] = {"ok": sum(1 for v in prov.values() if v.get("ok")),
                     "total": len(prov)}
    return out


def _mcp(root: str) -> Dict[str, Optional[int]]:
    p = os.path.join(root, "docs/mcp_smoke.txt")
    if not os.path.isfile(p):
        return {"steps": None, "tools": None}
    txt = _read(p)
    steps = len(re.findall(r"^\[\d+\]", txt, flags=re.M))
    m = re.search(r"tools/list → (\d+) 个工具", txt)
    return {"steps": steps, "tools": int(m.group(1)) if m else None}


def _guard(root: str) -> Optional[str]:
    p = os.path.join(root, "docs/guard_evidence.txt")
    if not os.path.isfile(p):
        return None
    return "3/3" if "3/3 符合预期" in _read(p) else "未通过"


def _materials(root: str, timeout: float = 120.0) -> Optional[str]:
    tool = os.path.join(root, "tools", "check_materials.py")
    if not os.path.isfile(tool):
        return None
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    try:
        proc = subprocess.run([sys.executable, tool], cwd=root, env=env,
                              capture_output=True, text=True, encoding="utf-8",
                              errors="replace", timeout=timeout)
    except Exception:  # noqa: BLE001
        return None
    m = re.search(r"(\d+)/(\d+) 项通过", proc.stdout or "")
    if not m:
        return None
    return f"{m.group(1)}/{m.group(2)}"


def _item(item_id: str, label: str, actual: Optional[str], evidence: List[str],
          source: str, root: str) -> Dict[str, Any]:
    expected = EXPECTED[item_id]
    missing = [e for e in evidence if not os.path.exists(os.path.join(root, e))]
    if actual is None:
        return {"id": item_id, "label": label, "actual": "缺证据/无法派生",
                "expected": expected, "ok": False, "evidence": evidence,
                "missing_evidence": missing, "source": source}
    ok = (actual == expected) and not missing
    return {"id": item_id, "label": label, "actual": actual, "expected": expected,
            "ok": ok, "evidence": evidence, "missing_evidence": missing,
            "source": source}


def build_summary(root: Optional[str] = None) -> Dict[str, Any]:
    """只读派生全部主口径；任何一项缺证据或数值不符即该项 FAIL。"""
    root = root or REPO_ROOT
    rc = _rules_counts(root)
    eq = _equiv(root)
    comp = _compile(root)
    mcp = _mcp(root)
    guard = _guard(root)
    mats = _materials(root)

    rules_ev = [e for e in _EVIDENCE["rules"]]
    items: List[Dict[str, Any]] = [
        _item("rules_total", "静态规则总数", None if rc["total"] is None else str(rc["total"]),
              rules_ev, "rules.catalog()", root),
        _item("rules_error", "error 级规则数", None if rc["error"] is None else str(rc["error"]),
              rules_ev, "rules.catalog()", root),
        _item("rules_warn", "warn 级规则数", None if rc["warn"] is None else str(rc["warn"]),
              rules_ev, "rules.catalog()", root),
        _item("equiv_static", "多厂商静态复评通过", None if eq["passed"] is None
              else f"{eq['passed']}/{eq['total']}", _EVIDENCE["equiv"],
              "docs/provider_equiv.json 现算", root),
        _item("goal_pins", "目标脚采用组数", None if eq["goal_hit"] is None
              else f"{eq['goal_hit']}/{eq['goal_groups']}", _EVIDENCE["equiv"],
              "docs/provider_equiv.json 现算", root),
    ]
    for case in ("case1", "case2", "case3"):
        v = comp.get(case)
        items.append(_item(f"compile_{case}", f"真实编译 {case} 通过",
                           None if not v else f"{v['ok']}/{v['total']}",
                           [f"docs/compile_{case}.json"],
                           f"docs/compile_{case}.json 现算", root))
    total_ok = sum(v["ok"] for v in comp.values() if v)
    total_all = sum(v["total"] for v in comp.values() if v)
    items.append(_item("compile_total", "三案例真实编译合计",
                       None if any(v is None for v in comp.values()) else f"{total_ok}/{total_all}",
                       _EVIDENCE["compile"], "docs/compile_case*.json 现算", root))
    items.append(_item("mcp_steps", "MCP 自检步骤", None if mcp["steps"] is None else str(mcp["steps"]),
                       _EVIDENCE["mcp"], "docs/mcp_smoke.txt 现算", root))
    items.append(_item("mcp_tools", "MCP 工具数", None if mcp["tools"] is None else str(mcp["tools"]),
                       _EVIDENCE["mcp"], "docs/mcp_smoke.txt 现算", root))
    items.append(_item("guard", "修复守门 guard 符合预期", guard, _EVIDENCE["guard"],
                       "docs/guard_evidence.txt 现算", root))
    items.append(_item("materials", "材料一致性自检", mats, _EVIDENCE["materials"],
                       "tools/check_materials.py 现跑", root))

    missing = sorted({m for it in items for m in it.get("missing_evidence") or []})
    pass_count = sum(1 for it in items if it["ok"])
    return {
        "schema_version": SCHEMA_VERSION,
        "passed": pass_count == len(items),
        "total": len(items),
        "pass_count": pass_count,
        "items": items,
        "missing": missing,
        "note": NOTE,
    }


def summary_lines(summary: Dict[str, Any]) -> List[str]:
    lines = []
    for it in summary["items"]:
        mark = "PASS" if it["ok"] else "FAIL"
        ev = ", ".join(it["evidence"])
        lines.append(f"[{mark}] {it['id']:<15} {it['actual']:<6} 期望 {it['expected']:<6} ← {ev}")
    return lines