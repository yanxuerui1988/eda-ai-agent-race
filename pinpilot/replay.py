# -*- coding: utf-8 -*-
"""重放执行器：按复现包里的代码 + 最小网表，真跑一遍静态规则库，派生 actual.json。

边界（写死，不许美化）：
- 只重放 ``static`` 阶段（规则库 34 条）。``compile`` 需要 arduino-cli，``upload/serial``
  需要实物板，本执行器一律不碰。
- 因此板端样本（failing_stage 在 upload/serial）重放出来只有 static 一阶段，
  ``verify_replay`` 会判 unverified——这是正确结论，不是缺陷。
- actual 里的三哈希由本执行器按同一口径（CRLF→LF 归一）现算，不接受外部自报。
"""
from __future__ import annotations

import os
from typing import Any, Dict, Optional

from . import casepack, rulepack
from .netlist_parser import NetlistParser

SCHEMA_VERSION = casepack.SCHEMA_VERSION


def _blank(reason: str) -> Dict[str, Any]:
    return {"schema_version": SCHEMA_VERSION, "stages": [], "failing_stage": "",
            "needs_hardware": False, "note": reason}


def run_replay(bundle: Dict[str, Any], root: Optional[str] = None) -> Dict[str, Any]:
    """实跑静态阶段。返回可直接交给 verify_replay 的 actual 结构。"""
    if not isinstance(bundle, dict) or bundle.get("status") != "ok":
        return _blank("复现包未就绪，无可重放内容")
    code = bundle.get("code") or {}
    net = bundle.get("netlist") or {}
    if not code.get("available"):
        return _blank("该样本没有代码证据：只能做静态回看，不能重放")
    if not net.get("available"):
        return _blank("该样本没有可用网表证据，无法重放静态阶段")
    code_path = code.get("absolute_path") or ""
    if not code_path or not os.path.isfile(code_path):
        return _blank("代码证据文件已不在原路径，请先用 --out 落盘再用落盘包重放")
    try:
        with open(code_path, encoding="utf-8") as fh:
            code_text = fh.read()
    except (OSError, UnicodeDecodeError) as exc:
        return _blank(f"代码不可读：{exc}")

    chip = str(bundle.get("chip") or net.get("chip") or "")
    raw = net.get("raw") or {}
    if raw:
        parsed = NetlistParser().parse(raw, chip or None)
    else:  # 已解析形态：直接复用 pins
        parsed = {"chip": chip, "pinmux": list(net.get("pins") or [])}

    from .verifier import Verifier
    res = Verifier(port=None).static_check(code_text, parsed)
    stage = {
        "stage": "static",
        "ok": bool(res.ok),
        "skipped": False,
        "seconds": round(float(res.duration or 0.0), 2),
        "errors": list(res.errors)[:5],
        "warnings": list(res.warnings)[:8],
    }
    netlist_path = net.get("source_rel") or ""
    net_abs = _source_abs(bundle, root)
    actual: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "case_id": bundle.get("case_id"),
        "rulepack_hash": _safe_rulepack(),
        "code_sha256": casepack._sha256(code_path),
        "netlist_sha256": casepack._sha256(net_abs) if net_abs else "",
        "verification_scope": "static_only",
        "stages": [stage],
        "failing_stage": "" if res.ok else "static",
        "needs_hardware": False,
        "diagnostics": {"stage_hint_code": "" if res.ok else "E_STATIC_VERIFY"},
        "note": ("由 replay 执行器实跑规则库派生：只覆盖 static 阶段，"
                 "compile 与 board 阶段未重放（不伪造）"),
        "netlist_source": netlist_path,
    }
    return actual


def _safe_rulepack() -> str:
    try:
        return rulepack.current_hash()
    except Exception:  # noqa: BLE001 - 快照缺失时留空，交由 verify 判 unverified
        return ""


def _source_abs(bundle: Dict[str, Any], root: Optional[str]) -> str:
    """取原网表绝对路径：优先 bundle 里记录的仓库相对路径，再回退 root。"""
    net = bundle.get("netlist") or {}
    rel = str(net.get("source_rel") or "")
    if not rel:
        return ""
    if os.path.isabs(rel):
        return rel
    base = root or casepack.REPO_ROOT
    p = os.path.join(base, rel)
    return p if os.path.isfile(p) else ""
