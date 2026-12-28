"""casepack_matrix.py — 失败样本判定矩阵（第二十轮，DeepSeek 选 B）

把 casepack_manifest.json 里全部失败样本压到一屏：证据类型、芯片/厂商、
预期失败阶段、预期命中规则、以及"按复现包实跑静态重放"后的判定五态。
纯静态派生：不碰硬件、不调远端 API，结果任何人可复算。

与 matrix.py 的分工：matrix.py 是"多厂商 × 三案例"的 HTML 横向实测页，
本模块是"13 个失败样本 × 五态判定"的 Markdown 审计表，专供评委 3 分钟核对。
"""

from __future__ import annotations

import os
from typing import Any, Dict, List, Optional

from . import casepack, replay

VERDICTS = ("PASS", "STATIC_ONLY_MATCH", "mismatch", "rulepack_mismatch", "unverified")

TABLE_HEADER = (
    "| 样本 id | 证据 | 芯片 | 厂商 | 预期失败阶段 | 预期规则 | 重放判定 | 判定说明 |\n"
    "| --- | --- | --- | --- | --- | --- | --- | --- |"
)


def _cell(value: Any) -> str:
    text = str(value if value not in (None, "") else "-")
    return text.replace("|", "/").replace("\n", " ")


def build_matrix(root: Optional[str] = None) -> Dict[str, Any]:
    """逐样本派生复现包 → 静态实跑 → 判定，返回矩阵结构。"""
    root = root or casepack.REPO_ROOT
    mani = casepack.load_manifest(root)
    cases = mani.get("cases") or {}
    rows: List[Dict[str, Any]] = []
    for cid in sorted(cases):
        meta = cases.get(cid) or {}
        bundle = casepack.build_bundle(cid, root=root)
        actual = replay.run_replay(bundle, root)
        ver = casepack.verify_replay(bundle, actual)
        expect = bundle.get("expected") or {}
        stages = actual.get("stages") or []
        rows.append({
            "case_id": cid,
            "kind": bundle.get("kind") or meta.get("kind") or "",
            "chip": bundle.get("chip") or meta.get("chip") or "",
            "provider": bundle.get("provider") or meta.get("provider") or "",
            "expected_stage": expect.get("failing_stage") or meta.get("expected_stage") or "",
            "rule_ids": list(meta.get("rule_ids") or []),
            "verdict": ver.get("verdict") or "unverified",
            "note": ver.get("note") or "",
            "replayed": bool(stages),
            "static_ok": bool(stages and stages[0].get("ok")),
        })
    counts: Dict[str, int] = {v: 0 for v in VERDICTS}
    for row in rows:
        counts[row["verdict"]] = counts.get(row["verdict"], 0) + 1
    return {
        "schema_version": casepack.SCHEMA_VERSION,
        "total": len(rows),
        "counts": counts,
        "rows": rows,
        "note": ("判定只覆盖静态重放：`STATIC_ONLY_MATCH` = 静态阶段与样本一致，"
                 "compile/板端未重放，**不当作全链 PASS**；`unverified` = 该样本缺代码证据、"
                 "缺重放绑定，或失败点不在静态阶段；`mismatch` / `rulepack_mismatch` = "
                 "代码或网表与包不一致 / 规则包版本不同，结论不可比。"),
    }


def matrix_markdown(matrix: Dict[str, Any]) -> str:
    rows = matrix.get("rows") or []
    counts = matrix.get("counts") or {}
    dist = "、".join("{} {}".format(k, v) for k, v in counts.items() if v) or "-"
    lines = [
        "# PinPilot 失败样本判定矩阵",
        "",
        "样本数 **{}**；判定分布：{}".format(matrix.get("total", len(rows)), dist),
        "",
        matrix.get("note") or "",
        "",
        TABLE_HEADER,
    ]
    for row in rows:
        lines.append("| {} | {} | {} | {} | {} | {} | {} | {} |".format(
            _cell(row["case_id"]), _cell(row["kind"]), _cell(row["chip"]),
            _cell(row["provider"]), _cell(row["expected_stage"]),
            _cell("、".join(row["rule_ids"])), _cell(row["verdict"]),
            _cell(row["note"])))
    lines.append("")
    return "\n".join(lines)


def matrix_lines(matrix: Dict[str, Any]) -> List[str]:
    out = ["失败样本判定矩阵：{} 个样本".format(matrix.get("total", 0))]
    for row in matrix.get("rows") or []:
        out.append("  - {:26s} {:18s} 预期 {} 规则 {}".format(
            row["case_id"], row["verdict"], row.get("expected_stage") or "-",
            "、".join(row["rule_ids"]) or "-"))
    return out


def write_matrix(matrix: Dict[str, Any], path: str) -> str:
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(matrix_markdown(matrix))
    return path
