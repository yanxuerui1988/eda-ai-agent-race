"""多厂商实测矩阵可视化回归：数据全部来自真实 docs/provider_bench.json。

参赛话题: #嘉立创EDA AI生态热身赛
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pinpilot import matrix


def test_matrix_uses_real_bench_data(tmp_path):
    out = str(tmp_path / "provider_matrix.html")
    stats = matrix.render_matrix(out)
    assert stats["vendors"] == 5
    assert stats["groups"] == 15
    assert stats["passed"] == 15

    doc = open(out, encoding="utf-8").read()
    for name in ("deepseek-v4-pro", "qwen-plus", "glm-4-flash",
                 "Qwen/Qwen2.5-7B-Instruct", "kimi-k3"):
        assert name in doc
    assert "15/15" in doc
    assert "#嘉立创EDA AI生态热身赛" in doc
    assert "<script" not in doc  # 纯静态页，无外部脚本
    assert "http://" not in doc and "https://" not in doc  # 无 CDN 外链


def test_summarize_sorted_by_avg_latency():
    rows = matrix.summarize_bench(matrix.load_bench())
    assert len(rows) == 5
    assert rows[0]["avg"] <= rows[-1]["avg"]
    assert all(r["passed"] == 3 and r["total"] == 3 for r in rows)
