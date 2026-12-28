"""rootcause.py — 静态违规根因归并（仅展示层，不改规则与判定）。

把同一引脚、同一违规类型的多条规则命中归并为一组，保留全部原始 hit 与
去重保序的 rule_ids，使「一条根因触发多条规则」不再被误读成多个独立问题。
无引脚信息的命中按 rule id + msg 前缀归并。
"""

from __future__ import annotations

import re
from typing import Any, Dict, List, Tuple

from . import advisor

_PIN_TOKEN_RE = re.compile(r"\b(?:GPIO|IO|GPIO_NUM_)(\d+)\b|\b(A0)\b", re.I)


def _pin_of(hit: Dict[str, Any]) -> str:
    raw = hit.get("pin")
    if raw:
        key = advisor.datasheet.pin_key(str(raw))
        return f"GPIO{key}" if key else str(raw)
    m = _PIN_TOKEN_RE.search(str(hit.get("msg") or hit.get("reason") or ""))
    if m:
        key = advisor.datasheet.pin_key(m.group(1) or m.group(2) or "")
        return f"GPIO{key}" if key else ""
    return ""


def _kind_of(hit: Dict[str, Any]) -> str:
    kind = str(hit.get("kind") or "")
    if kind in advisor._PIN_KINDS:
        return kind
    rid = str(hit.get("id") or "")
    if rid in advisor._RULE_KIND:
        return advisor._RULE_KIND[rid]
    msg = str(hit.get("msg") or hit.get("reason") or "").lower()
    for k, words in advisor._KIND_KEYWORDS:
        if any(w.lower() in msg for w in words):
            return k
    return ""


def _msg_prefix(msg: str) -> str:
    clean = (msg or "").strip()
    return clean.split("：")[0].split(":")[0][:24] or clean[:24]


def group_root_causes(hits: List[dict]) -> List[dict]:
    """按 (引脚, 违规类型) 归并；无脚信息时按 (规则编号, msg 前缀) 归并。"""
    groups: Dict[Tuple[Any, ...], dict] = {}
    order: List[Tuple[Any, ...]] = []
    for h in hits or []:
        if not isinstance(h, dict):
            continue
        pin = _pin_of(h)
        kind = _kind_of(h)
        rid = str(h.get("id") or "")
        msg = str(h.get("msg") or h.get("reason") or "")
        if pin and kind:
            key: Tuple[Any, ...] = ("pin", pin, kind)
        else:
            key = ("rule", rid, _msg_prefix(msg))
        if key not in groups:
            groups[key] = {"pin": pin, "kind": kind, "rule_ids": [],
                           "severity": "warn", "hits": [], "first_msg": msg}
            order.append(key)
        g = groups[key]
        if g["severity"] != "error" and str(h.get("level") or "") == "error":
            g["severity"] = "error"
        if rid and rid not in g["rule_ids"]:
            g["rule_ids"].append(rid)
        g["hits"].append(h)  # 原样保留，不改动 hit 内容

    out = []
    for key in order:
        g = groups[key]
        pin, kind = g["pin"], g["kind"]
        if pin and kind:
            label = advisor._KIND_LABELS.get(kind, kind)
            first = g["first_msg"].replace("[手册]", "").strip()
            root_cause = f"{pin} {label}" + (f"：{first}" if first else "")
        else:
            prefix = g["first_msg"].replace("[手册]", "").strip()
            rid = g["rule_ids"][0] if g["rule_ids"] else "静态规则"
            root_cause = f"[{rid}] {prefix}" if prefix else f"[{rid}] 静态规则命中"
        out.append({
            "root_cause": root_cause,
            "pin": pin,
            "kind": kind,
            "severity": g["severity"],
            "rule_ids": list(g["rule_ids"]),
            "count": len(g["hits"]),
            "hits": g["hits"],
        })
    return out
