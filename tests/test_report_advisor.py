# -*- coding: utf-8 -*-
"""体检报告「整改建议（Pin Advisor）」面板回归（含旧存档兼容）。

参赛话题: #嘉立创EDA AI生态热身赛
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pinpilot.report import build_html, render_report


def _parsed():
    return {
        "chip": "esp32s3",
        "pinmux": [
            {"chip_pin": "GPIO43", "net": "NET_LED", "direction": "output",
             "component": "U1", "function": "GPIO_OUTPUT"},
        ],
    }


def _result_with_suggestion():
    return {
        "ok": False,
        "chip": "esp32s3",
        "errors": ["GPIO43 是 U0TXD 固定功能脚"],
        "stages": [{
            "stage": "static", "ok": False, "skipped": False, "duration": 0.01,
            "errors": ["GPIO43 是 U0TXD 固定功能脚"],
            "log": "", "warnings": [],
            "violations": [
                {"id": "N03", "level": "error", "msg": "GPIO43 是 U0TXD 固定功能脚",
                 "suggestion": "将 NET_LED 从 GPIO43 改接到 GPIO9（普通可输出 GPIO，未被占用）"},
            ],
        }],
    }


def test_report_renders_advisor_candidates(tmp_path):
    """静态阶段带 violations/suggestion 时，报告渲染替代脚列表。"""
    result = _result_with_suggestion()
    result["stages"][0]["violations"][0]["candidates"] = [
        {"pin": "GPIO9", "reason": "普通可输出 GPIO，无 strapping / 固定功能限制"},
        {"pin": "GPIO10", "reason": "普通可输出 GPIO，未被占用"},
    ]
    doc = build_html(result, _parsed(), {"netlist": "esp32s3_uart_conflict.json"})
    assert "整改建议（Pin Advisor）" in doc
    assert "GPIO43" in doc
    assert "GPIO9" in doc and "GPIO10" in doc
    assert "普通可输出 GPIO，无 strapping / 固定功能限制" in doc

    out = str(tmp_path / "report.html")
    summary = render_report(result, _parsed(), out)
    assert summary["ok"] is False and summary["errors"] == 1
    assert "整改建议（Pin Advisor）" in open(out, encoding="utf-8").read()


def test_report_legacy_result_without_violations():
    """旧存档无 violations / suggestion 字段时保持原样，不崩溃也不占位。"""
    legacy = {
        "ok": True,
        "chip": "esp32s3",
        "errors": [],
        "stages": [{
            "stage": "static", "ok": True, "skipped": False, "duration": 0.01,
            "errors": [], "log": "", "warnings": [],
        }],
    }
    doc = build_html(legacy, _parsed(), {})
    assert "整改建议（Pin Advisor）" not in doc
    assert "静态校验" in doc
