# -*- coding: utf-8 -*-
"""从 docs/provider_bench.json 生成离线多厂商矩阵可视化页 docs/provider_matrix.html。

用法：python tools/make_provider_matrix.py
"""
from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pinpilot.matrix import render_matrix  # noqa: E402


if __name__ == "__main__":
    out = os.path.join(ROOT, "docs", "provider_matrix.html")
    stats = render_matrix(out)
    print(f"[PinPilot] 多厂商矩阵页已生成: {stats['out']}")
    print(f"[PinPilot] {stats['vendors']} 家厂商 × 3 案例 = {stats['groups']} 组，"
          f"静态校验 PASS {stats['passed']}/{stats['groups']}")
