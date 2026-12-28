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
    "| 样本 id | 证据 | 芯片 | 厂商 | 预期失败阶段 | 预期规则 | 可复现范围 | 重放判定 | 未复算原因 | 判定说明 |\n"
    "| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |"
)

# 未复算原因：让评委一眼看出"为什么这行不能算"，而不是笼统一个 unverified。
REASON_NO_CODE = "no_code_binding（失败报告未绑定生成代码）"
REASON_STAGE = "failed_stage_non_static（预期失败点不在静态阶段）"
REASON_ENV = "env_missing（缺可重放环境）"
REASONS = (REASON_NO_CODE, REASON_STAGE, REASON_ENV)

# 可复现范围：这张表只说明"离线能复算什么"，不等于任何形式的通过。
SCOPE_STATIC = "static_only（仅静态可复算）"
SCOPE_BOARD = "needs_board（需板端/编译，本表不复算）"
SCOPE_NONE = "unverified（缺证据，无法复算）"


def _reason(bundle: Dict[str, Any], verdict: str) -> str:
    if verdict != "unverified":
        return ""
    code = bundle.get("code") or {}
    if not code.get("available"):
        return REASON_NO_CODE
    stage = (bundle.get("expected") or {}).get("failing_stage") or bundle.get("failing_stage") or ""
    if stage and stage != "static":
        return REASON_STAGE
    return REASON_ENV


def _scope(row: Dict[str, Any]) -> str:
    """可复现范围只看"离线能核到哪一步"，与判定分开：缺证据 / 需板端 / 仅静态可算。"""
    if not row.get("code_available"):
        return SCOPE_NONE
    if row.get("expected_stage") in ("compile", "board", "flash", "serial"):
        return SCOPE_BOARD
    return SCOPE_STATIC if row.get("replayed") else SCOPE_NONE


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
            "unverified_reason": _reason(bundle, ver.get("verdict") or "unverified"),
            "case_id": cid,
            "kind": bundle.get("kind") or meta.get("kind") or "",
            "chip": bundle.get("chip") or meta.get("chip") or "",
            "provider": bundle.get("provider") or meta.get("provider") or "",
            "expected_stage": expect.get("failing_stage") or meta.get("expected_stage") or "",
            "rule_ids": list(meta.get("rule_ids") or []),
            "verdict": ver.get("verdict") or "unverified",
            "note": ver.get("note") or "",
            "scope": "",
            "replayed": bool(stages),
            "static_ok": bool(stages and stages[0].get("ok")),
            "code_available": bool((bundle.get("code") or {}).get("available")),
        })
    for row in rows:
        row["scope"] = _scope(row)
    reasons: Dict[str, int] = {}
    for row in rows:
        key = (row.get("unverified_reason") or "").split("（")[0]
        if key:
            reasons[key] = reasons.get(key, 0) + 1
    counts: Dict[str, int] = {v: 0 for v in VERDICTS}
    for row in rows:
        counts[row["verdict"]] = counts.get(row["verdict"], 0) + 1
    return {
        "schema_version": casepack.SCHEMA_VERSION,
        "total": len(rows),
        "counts": counts,
        "unverified_reasons": reasons,
        "rows": rows,
        "note": ("**本表不是通过清单**：`重放判定` 列只在静态范围内成立，"
                 "任何一行都不代表该样本全链通过；请以 `可复现范围` 列判断离线能核到哪一步。"
                 "判定只覆盖静态重放：`STATIC_ONLY_MATCH` = 静态阶段与样本一致，"
                 "compile/板端未重放，**不当作全链通过**；`unverified` = 该样本缺代码证据、"
                 "缺重放绑定，或失败点不在静态阶段；`mismatch` / `rulepack_mismatch` = "
                 "代码或网表与包不一致 / 规则包版本不同，结论不可比。"),
    }


def matrix_markdown(matrix: Dict[str, Any]) -> str:
    rows = matrix.get("rows") or []
    counts = matrix.get("counts") or {}
    dist = "、".join("{} {}".format(k, v) for k, v in counts.items() if v) or "-"
    reasons = "、".join("{} {}".format(k, v) for k, v in (matrix.get("unverified_reasons") or {}).items()) or "-"
    scopes: Dict[str, int] = {}
    for row in rows:
        key = (row.get("scope") or "").split("（")[0]
        if key:
            scopes[key] = scopes.get(key, 0) + 1
    scope_dist = "、".join("{} {}".format(k, v) for k, v in scopes.items()) or "-"
    lines = [
        "# PinPilot 失败样本判定矩阵",
        "",
        "样本数 **{}**；判定分布：{}".format(matrix.get("total", len(rows)), dist),
        "",
        "可复现范围分布：{}（范围列只看离线能核到哪一步，与判定列分开读）。".format(scope_dist),
        "",
        "未复算原因分布：{}（`no_code_binding` = 失败报告未绑定生成代码；"
        "`failed_stage_non_static` = 预期失败点在 compile/板端/serial，静态重放原理上核不到；"
        "`env_missing` = 缺可重放环境）。".format(reasons),
        "",
        "> 表头释义：`STATIC_ONLY_MATCH` = **静态范围一致（非全链通过）**；"
        "`unverified` = 未能复算；本表不提供任何“通过”结论。",
        "",
        matrix.get("note") or "",
        "",
        TABLE_HEADER,
    ]
    for row in rows:
        lines.append("| {} | {} | {} | {} | {} | {} | {} | {} | {} | {} |".format(
            _cell(row["case_id"]), _cell(row["kind"]), _cell(row["chip"]),
            _cell(row["provider"]), _cell(row["expected_stage"]),
            _cell("、".join(row["rule_ids"])), _cell(row.get("scope")),
            _cell(row["verdict"]), _cell(row.get("unverified_reason")),
            _cell(row["note"])))
    lines.append("")
    lines.append("（本文件由 `python -m pinpilot.cli reproduce --matrix --matrix-out "
                 "docs/casepack_matrix.md` 生成，请勿手改；`tools/check_casepack_matrix.py` "
                 "在 CI 里重跑并逐字节比对，陈旧即失败。）")
    lines.append("")
    return "\n".join(lines)


def matrix_lines(matrix: Dict[str, Any]) -> List[str]:
    out = ["失败样本判定矩阵：{} 个样本".format(matrix.get("total", 0))]
    for row in matrix.get("rows") or []:
        out.append("  - {:26s} {:18s} 原因 {:<34s} 预期 {} 规则 {}".format(
            row["case_id"], row["verdict"], row.get("scope") or "-",
            row.get("expected_stage") or "-", "、".join(row["rule_ids"]) or "-"))
    return out


def write_matrix(matrix: Dict[str, Any], path: str) -> str:
    parent = os.path.dirname(os.path.abspath(path))
    os.makedirs(parent, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(matrix_markdown(matrix))
    return path
