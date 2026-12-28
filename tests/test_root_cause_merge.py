# -*- coding: utf-8 -*-
"""静态违规根因归并（pinpilot/rootcause.py）展示层回归。"""

from __future__ import annotations

import importlib.util
import os
import sys

from pinpilot import rootcause, rules
from pinpilot.report import build_html
from pinpilot.server import UI_HTML
from pinpilot.verifier import Verifier

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _hits():
    return [
        {"id": "C08", "level": "error", "msg": "GPIO43 是 U0TXD 固定功能脚，禁止当普通 IO"},
        {"id": "N03", "level": "error", "msg": "GPIO43 是 U0TXD（占用后串口回读失败）"},
        {"id": "N04", "level": "warn", "msg": "GPIO43 固定功能脚被占用"},
        {"id": "N07", "level": "warn", "msg": "GPIO0 strapping 脚被当输出"},
    ]


def test_same_pin_and_kind_merged():
    groups = rootcause.group_root_causes(_hits())
    assert len(groups) == 2
    g = groups[0]
    assert g["pin"] == "GPIO43" and g["kind"] == "fixed_function"
    assert g["count"] == 3
    assert "GPIO43" in g["root_cause"]


def test_rule_ids_complete_and_ordered():
    groups = rootcause.group_root_causes(_hits())
    assert groups[0]["rule_ids"] == ["C08", "N03", "N04"]
    assert groups[1]["rule_ids"] == ["N07"]
    # 重复 id 去重且保序
    dup = [{"id": "N03", "level": "error", "msg": "GPIO43 固定功能脚"},
           {"id": "C08", "level": "error", "msg": "GPIO43 固定功能脚"},
           {"id": "N03", "level": "error", "msg": "GPIO43 固定功能脚"}]
    assert rootcause.group_root_causes(dup)[0]["rule_ids"] == ["N03", "C08"]


def test_hits_preserved_one_for_one():
    hits = _hits()
    groups = rootcause.group_root_causes(hits)
    flat = [h for g in groups for h in g["hits"]]
    assert len(flat) == len(hits)
    assert flat == hits
    assert sum(g["count"] for g in groups) == len(hits)


def test_error_severity_wins():
    groups = rootcause.group_root_causes(_hits())
    assert groups[0]["severity"] == "error"
    assert groups[1]["severity"] == "warn"
    # 首条 warn、后续 error 时也应升级为 error
    mixed = [{"id": "N04", "level": "warn", "msg": "GPIO43 固定功能脚"},
             {"id": "N03", "level": "error", "msg": "GPIO43 固定功能脚"}]
    assert rootcause.group_root_causes(mixed)[0]["severity"] == "error"


def test_no_pin_fallback_by_rule_and_prefix():
    hits = [
        {"id": "C01", "level": "warn", "msg": "引脚宏未符号化：aaa"},
        {"id": "C01", "level": "warn", "msg": "引脚宏未符号化：bbb"},
        {"id": "C02", "level": "error", "msg": "另一条规则"},
    ]
    groups = rootcause.group_root_causes(hits)
    assert len(groups) == 2
    assert groups[0]["pin"] == "" and groups[0]["kind"] == ""
    assert groups[0]["count"] == 2 and groups[0]["rule_ids"] == ["C01"]
    assert "[C01]" in groups[0]["root_cause"]


def test_rules_and_verifier_old_fields_unchanged():
    parsed = {"chip": "esp32s3", "pinmux": [
        {"chip_pin": "GPIO43", "net": "NET_LED", "function": "GPIO_OUTPUT", "direction": "output"},
    ]}
    code = ('#include <Arduino.h>\n#define LED_PIN 43\n'
            'void setup(){ Serial.begin(115200); pinMode(LED_PIN, OUTPUT); delay(200); '
            'Serial.println("PINPilot_OK:GPIO"); }\nvoid loop(){}\n')
    rep = rules.evaluate(code, parsed)
    res = Verifier().static_check(code, parsed)
    assert res.ok is False
    assert res.errors == rep["errors"] and res.warnings == rep["warnings"]
    assert res.violations == rep["hits"]
    assert len(res.root_causes) == len(rep["root_causes"])
    assert sum(g["count"] for g in rep["root_causes"]) == len(rep["hits"])
    assert len(rep["errors"]) > 0


def test_equiv_review_still_11_of_15():
    spec = importlib.util.spec_from_file_location(
        "check_materials", os.path.join(ROOT, "tools", "check_materials.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    n = mod.equiv_numbers()
    assert (n["passed"], n["total"]) == (11, 15)
    assert (n["goal_hit"], n["goal_groups"]) == (3, 10)


def test_report_groups_root_causes_with_details():
    result = {
        "ok": False, "errors": ["GPIO43 固定功能脚"],
        "stages": [{
            "stage": "static", "ok": False, "skipped": False, "duration": 0.01,
            "errors": ["GPIO43 固定功能脚"], "warnings": [], "log": "",
            "root_causes": rootcause.group_root_causes(_hits()),
        }],
    }
    doc = build_html(result, {"chip": "esp32s3", "pinmux": []}, {})
    assert "根因归并" in doc
    assert "C08/N03/N04" in doc and "阻断" in doc and "3 条" in doc
    for h in _hits():
        assert h["msg"] in doc


def test_report_legacy_without_root_causes():
    legacy = {
        "ok": False, "errors": ["GPIO43 固定功能脚"],
        "stages": [{
            "stage": "static", "ok": False, "skipped": False, "duration": 0.01,
            "errors": ["GPIO43 固定功能脚"], "warnings": [], "log": "",
        }],
    }
    doc = build_html(legacy, {"chip": "esp32s3", "pinmux": []}, {})
    assert "根因归并" not in doc
    assert "GPIO43 固定功能脚" in doc  # 回退逐条展示


def test_ui_contains_root_cause_grouping():
    assert "renderRootCauses" in UI_HTML
    assert "静态违规根因归并" in UI_HTML
    assert "rcHost" in UI_HTML
    assert "root_causes" in UI_HTML
