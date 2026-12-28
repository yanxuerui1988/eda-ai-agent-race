# -*- coding: utf-8 -*-
"""rulepack.py — 规则包版本化与变更影响（只读派生，不改冻结口径）。

- 规则包快照（pinpilot/rulepack.json）由 pinpilot/rules.py 的 catalog() 确定性生成；
- hash = sha256(canonical JSON(catalog))，任何规则新增/删除/改名/分级/范围/依据变化都会改变 hash；
- 评估结果与运行存档绑定 rulepack_hash；旧存档无该字段标 unverified，不误报；
- `rulepack diff --from A --to B` 输出受影响规则与「需重评 15 份产物」提示。
"""
from __future__ import annotations

import hashlib
import json
import os
from typing import Any, Dict, List, Optional

SCHEMA_VERSION = "1"
SNAPSHOT_REL = os.path.join("pinpilot", "rulepack.json")
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
NOTE = "规则包快照只读派生自 pinpilot/rules.py；hash 变化表示规则集合/分级/范围/依据发生变化，需重评 15 份产物并重新绑定，不改变冻结口径"


def canonical_hash(catalog: List[Dict[str, Any]]) -> str:
    rows = sorted(
        ({k: str(r.get(k, "")) for k in ("id", "name", "level", "scope", "source")}
         for r in catalog),
        key=lambda x: x["id"],
    )
    raw = json.dumps(rows, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def snapshot() -> Dict[str, Any]:
    from . import rules

    cat = rules.catalog()
    return {
        "schema_version": SCHEMA_VERSION,
        "hash": canonical_hash(cat),
        "count": len(cat),
        "error": sum(1 for c in cat if c.get("level") == "error"),
        "warn": sum(1 for c in cat if c.get("level") == "warn"),
        "rules": cat,
        "note": NOTE,
    }


def current_hash() -> str:
    return snapshot()["hash"]


def snapshot_path(root: Optional[str] = None) -> str:
    return os.path.join(root or REPO_ROOT, SNAPSHOT_REL)


def load_file(path: str) -> Optional[Dict[str, Any]]:
    if not path or not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception:  # noqa: BLE001
        return None
    return data if isinstance(data, dict) and "rules" in data else None


def resolve(spec: str, root: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """把 hash / 快照路径 / current 解析为规则包快照；未知返回 None。"""
    spec = (spec or "").strip()
    cur = snapshot()
    if spec in ("", "current", "HEAD", cur["hash"], cur["hash"][:12]):
        return cur
    if os.path.isfile(spec):
        data = load_file(spec)
        if data is not None:
            data.setdefault("hash", canonical_hash(data["rules"]))
            return data
    snap = load_file(snapshot_path(root))
    if snap and spec in (snap.get("hash"), str(snap.get("hash", ""))[:12]):
        return snap
    return None


def _index(snap: Dict[str, Any]) -> Dict[str, Dict[str, str]]:
    return {str(r.get("id")): {k: str(r.get(k, "")) for k in
                               ("id", "name", "level", "scope", "source")}
            for r in snap.get("rules") or []}


def diff(before: Dict[str, Any], after: Dict[str, Any]) -> Dict[str, Any]:
    a, b = _index(before), _index(after)
    added = sorted(set(b) - set(a))
    removed = sorted(set(a) - set(b))
    changed: List[Dict[str, Any]] = []
    for rid in sorted(set(a) & set(b)):
        fields = {k: {"from": a[rid][k], "to": b[rid][k]}
                  for k in ("name", "level", "scope", "source")
                  if a[rid][k] != b[rid][k]}
        if fields:
            changed.append({"id": rid, "fields": fields})
    affected = sorted(set(added) | set(removed) | {c["id"] for c in changed})
    from_hash = before.get("hash") or canonical_hash(before.get("rules") or [])
    to_hash = after.get("hash") or canonical_hash(after.get("rules") or [])
    changed_flag = bool(affected) or from_hash != to_hash
    return {
        "schema_version": SCHEMA_VERSION,
        "from_hash": from_hash,
        "to_hash": to_hash,
        "changed": changed_flag,
        "added": added,
        "removed": removed,
        "changed_rules": changed,
        "affected_rule_ids": affected,
        "requires_recheck": changed_flag,
        "note": ("规则包无变化" if not changed_flag else
                 f"规则包变化：新增 {len(added)} / 删除 {len(removed)} / 修改 {len(changed)} 条；"
                 "需重评 15 份产物并重新绑定 rulepack_hash（展示层提示，不改变冻结口径）"),
    }


def check_archive(run_id: str, root: Optional[str] = None) -> Dict[str, Any]:
    """存档绑定的规则包 hash：ok / drift / unverified / not_found（只读，不误报旧存档）。"""
    from .runs import Run

    try:
        run = Run.load(run_id)
    except Exception:  # noqa: BLE001
        run = None
    if not run:
        return {"schema_version": SCHEMA_VERSION, "run_id": run_id,
                "status": "not_found", "note": "未找到存档"}
    stored = str(run.meta.get("rulepack_hash") or "").strip()
    cur = current_hash()
    if not stored:
        return {"schema_version": SCHEMA_VERSION, "run_id": run.id,
                "status": "unverified", "rulepack_hash": "", "current_hash": cur,
                "note": "旧存档未记录 rulepack_hash：不判断是否同版本，不误报漂移"}
    status = "ok" if stored == cur else "drift"
    return {"schema_version": SCHEMA_VERSION, "run_id": run.id, "status": status,
            "rulepack_hash": stored, "current_hash": cur,
            "note": "存档规则包与当前一致" if status == "ok"
            else "存档规则包与当前不同：建议用当前规则重评后重新绑定"}


def write_snapshot(root: Optional[str] = None) -> str:
    path = snapshot_path(root)
    data = snapshot()
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(data, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    return path