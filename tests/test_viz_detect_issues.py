"""可视化与网表级风险检测回归：多脚短接、总线两端语义不符、外设分组。

参赛话题: #嘉立创EDA AI生态热身赛
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pinpilot.eda_bridge import EDABridge
from pinpilot.netlist_parser import NetlistParser
from pinpilot import viz

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")


def test_8pin_pinmap_has_zero_risks_and_device_groups(tmp_path):
    nl = EDABridge.load_netlist(os.path.join(FIXTURES, "xiaozhi_compact_wifi_8pin.json"))
    parsed = NetlistParser().parse(nl)
    out = str(tmp_path / "pinmap_8pin.html")
    stats = viz.render_pinmap(parsed, out, netlist=nl)
    assert stats["issues"] == 0
    html = open(out, encoding="utf-8").read()
    assert "__COMPS__" not in html
    for label in ("DS1", "SSD1306", "MK1", "INMP441", "MAX98357A"):
        assert label in html
    assert ">3<" in html or "外设节点" in html


def test_detect_netlist_level_short_and_mismatch():
    """只有拿到网表原文才能查出的两类问题。"""
    nl = {
        "meta": {"source": "test"},
        "components": [
            {"ref": "U1", "value": "ESP32-S3-WROOM-1", "model": "ESP32-S3"},
            # 型号未知：功能只能靠网络名推断，于是与外设端 SCL 形成语义冲突
            {"ref": "DS1", "value": "LCD", "model": "UNKNOWN_DISPLAY"},
        ],
        "nets": [
            # 主控两脚被同一网络短接
            {"name": "NET_SHORT", "pins": [{"component": "U1", "pin": "GPIO2"},
                                           {"component": "U1", "pin": "GPIO3"}]},
            # 主控侧判 I2C_DATA，外设端却是 SCL
            {"name": "NET_I2C_SDA", "pins": [{"component": "U1", "pin": "GPIO41"},
                                             {"component": "DS1", "pin": "SCL"}]},
        ],
    }
    parsed = NetlistParser().parse(nl)
    issues = viz.detect_issues(parsed, netlist=nl)
    kinds = {i["kind"] for i in issues}
    assert "net_short" in kinds
    assert "pin_mismatch" in kinds
    assert any(i["level"] == "error" and i["kind"] == "net_short" for i in issues)
