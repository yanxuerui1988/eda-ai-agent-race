"""Protel2 网表解析单测（基于真实工程导出的网表 fixture）。

fixtures/quickstart_netlist.protel2.net 是由真实 .eprj2 工程经 lceda-pro 导出的
Protel2 原文；sample_from_real_project.json 是其解析后的统一结构。
参赛话题: #嘉立创EDA AI生态热身赛
"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pinpilot.eda_bridge import EDABridge, parse_protel2

FIXTURE = Path(__file__).parent / "fixtures"


def test_parse_real_protel2_netlist():
    """解析真实导出的 Protel2 原文，元件段/网络段均应被提取。"""
    text = (FIXTURE / "quickstart_netlist.protel2.net").read_text(encoding="utf-8")
    netlist = parse_protel2(text, source="real-quickstart")

    assert len(netlist["components"]) == 33
    assert len(netlist["nets"]) == 16

    net_names = {n["name"] for n in netlist["nets"]}
    assert {"GND", "VCC_IN", "VCC"} <= net_names

    gnd = next(n for n in netlist["nets"] if n["name"] == "GND")
    assert any(p["component"] == "DC1" and p["pin"] == "3" for p in gnd["pins"])

    r1 = next(c for c in netlist["components"] if c["ref"] == "R1")
    assert r1["value"] == "1k"          # 优先取 Value 字段
    assert r1["model"]                   # 封装来自 FOOTPRINT


def test_real_fixture_loadable():
    """解析后的真实结构 JSON 可被离线加载并通过结构校验。"""
    netlist = EDABridge.load_netlist(FIXTURE / "sample_from_real_project.json")
    assert netlist["components"]
    assert netlist["nets"]
    assert netlist["meta"]["format"] == "Protel2"
