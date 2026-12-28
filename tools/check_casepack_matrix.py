#!/usr/bin/env python
"""check_casepack_matrix.py — 判定矩阵快照新鲜度校验（第二十二轮）

docs/casepack_matrix.md 是"现场派生后入库"的快照，会像 manifest 一样陈旧。
本工具在 CI 里重跑一次 build_matrix，把渲染结果与入库文件逐字节比对
（CRLF→LF 归一，避免 Windows runner 换行差异），并做两条口径断言：

1. 入库文件必须与实时派生结果完全一致（不允许手改、不允许过期）；
2. 整个文件不得出现 "PASS" 字样——矩阵只是"离线能复算到哪一步"的审计表，
   任何位置出现 PASS 都会被读成通过清单。

用法：python tools/check_casepack_matrix.py [--write]
  --write  用实时结果覆盖入库快照（仅在有意更新快照时使用）
"""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pinpilot import casepack, casepack_matrix  # noqa: E402

SNAPSHOT = os.path.join(casepack.REPO_ROOT, "docs", "casepack_matrix.md")


def _norm(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true", help="用实时矩阵覆盖入库快照")
    args = ap.parse_args()

    matrix = casepack_matrix.build_matrix()
    fresh = casepack_matrix.matrix_markdown(matrix)

    if args.write:
        casepack_matrix.write_matrix(matrix, SNAPSHOT)
        print("[PinPilot] 判定矩阵快照已重写：{}（{} 个样本）".format(
            os.path.basename(SNAPSHOT), matrix.get("total", 0)))
        return 0

    problems = []
    if "PASS" in fresh:
        problems.append("实时矩阵里出现 PASS 字样（矩阵不得暗示通过）")

    if not os.path.exists(SNAPSHOT):
        problems.append("缺少入库快照 docs/casepack_matrix.md")
    else:
        with open(SNAPSHOT, "r", encoding="utf-8") as fh:
            stored = fh.read()
        if "PASS" in stored:
            problems.append("入库快照里出现 PASS 字样")
        if _norm(stored).strip() != _norm(fresh).strip():
            problems.append("入库快照与实时派生结果不一致（快照陈旧或被手改）")

    counts = "、".join("{} {}".format(k, v) for k, v in (matrix.get("counts") or {}).items() if v)
    print("[PinPilot] 判定矩阵新鲜度：{} 个样本 / {}".format(matrix.get("total", 0), counts))
    if problems:
        for item in problems:
            print("  ✗ " + item)
        print("  → FAIL（有意更新请跑 python tools/check_casepack_matrix.py --write）")
        return 1
    print("  → PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
