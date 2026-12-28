# -*- coding: utf-8 -*-
"""校验 casepack_manifest.json 与 docs/report_case*.json 是否一致（防索引陈旧）。

只读：多出报告 / 缺条目 / sha256 漂移，任一即 FAIL。
用法：python tools/check_casepack_manifest.py [--json]
"""
from __future__ import annotations

import glob
import hashlib
import json
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pinpilot import casepack  # noqa: E402


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            h.update(chunk.replace(b"\r\n", b"\n"))  # 与 casepack._sha256 同口径
    return h.hexdigest()


def check() -> dict:
    mani = casepack.load_manifest(ROOT)
    cases = mani.get("cases") or {}
    files = sorted(glob.glob(os.path.join(ROOT, "docs", "report_case*.json")))
    expected = {os.path.splitext(os.path.basename(p))[0].replace("report_", "", 1): p
                for p in files}
    missing = sorted(set(expected) - set(cases))
    extra = sorted(set(cases) - set(expected))
    drift = []
    for cid, entry in sorted(cases.items()):
        rel = entry.get("source") or ""
        path = rel if os.path.isabs(rel) else os.path.join(ROOT, rel)
        if not os.path.isfile(path):
            drift.append(f"{cid}: 证据文件不存在 {rel}")
            continue
        got = _sha256(path)
        if entry.get("source_sha256") and got != entry["source_sha256"]:
            drift.append(f"{cid}: sha256 {got[:12]} != {entry['source_sha256'][:12]}")
    ok = not (missing or extra or drift)
    return {"ok": ok, "cases": len(cases), "reports": len(files),
            "missing": missing, "extra": extra, "drift": drift,
            "note": "manifest 由 python -m pinpilot.cli reproduce --manifest --write 重建"}


def main() -> int:
    res = check()
    if "--json" in sys.argv:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(f"[PinPilot] casepack manifest 一致性：{res['cases']} 条索引 / {res['reports']} 份报告")
        for label, items in (("缺条目", res["missing"]), ("多余条目", res["extra"]),
                             ("sha256 漂移", res["drift"])):
            for it in items:
                print(f"  - {label}：{it}")
        print("  → " + ("PASS" if res["ok"] else "FAIL（先跑 reproduce --manifest --write 重建）"))
        print(f"  （{res['note']}）")
    return 0 if res["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
