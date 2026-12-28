# -*- coding: utf-8 -*-
"""Pin Advisor 建议→修正→静态复验闭环回归（仅网表级静态，未编译未上板）。

参赛话题: #嘉立创EDA AI生态热身赛
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

from pinpilot import advisor, server
from pinpilot.cli import build_parser, cmd_advise
from pinpilot.report import build_html
from tests.test_advisor import _netlist, _pinmux_violations
from tests.test_server_api import CONFLICT_FIXTURE, _FakeHandler, _reset_state

ROOT = Path(__file__).resolve().parent.parent


def test_esp32s3_gpio43_fixed_to_zero():
    nl = _netlist("esp32s3", [("NET_LED", "GPIO43")])
    v = advisor.verify_advice(nl, "esp32s3")
    assert v["before"]["passed"] is False and v["before"]["violation_count"] == 1
    assert v["after"]["passed"] is True and v["after"]["violation_count"] == 0
    assert v["fixed_count"] == 1
    assert v["note"] == "仅静态复验，未编译未上板，不得作为可交付结论"
    assert v["verification_scope"] == "static_only"
    assert set(v) == {"before", "after", "fixed_count", "verification_scope", "note"}


def test_fixed_function_strapping_reserved_all_fixed_in_one_pass():
    nl = _netlist("esp32s3", [
        ("NET_LED", "GPIO43"), ("NET_LED0", "GPIO0"), ("NET_FLASH", "GPIO26"),
        ("NET_SCL", "GPIO15"),
    ])
    v = advisor.verify_advice(nl, "esp32s3")
    kinds = {x["kind"] for x in v["before"]["violations"]}
    assert {"fixed_function", "strapping", "reserved"} <= kinds
    assert v["before"]["violation_count"] >= 3
    assert v["after"]["violation_count"] == 0, v["after"]["violations"]
    assert v["after"]["passed"] is True
    assert v["fixed_count"] == v["before"]["violation_count"]


def test_esp01_no_candidate_after_still_fails():
    nl = _netlist("esp01", [
        ("NET_LED", "TX"), ("NET_A", "GPIO0"), ("NET_B", "GPIO2"),
    ])
    v = advisor.verify_advice(nl, "esp01")
    assert v["before"]["passed"] is False
    assert v["after"]["passed"] is False
    assert v["after"]["violation_count"] == v["before"]["violation_count"]
    assert v["fixed_count"] == 0
    assert "仅静态复验，未编译未上板" in v["note"]
    assert v["verification_scope"] == "static_only"


def test_original_netlist_not_mutated():
    nl = _netlist("esp32", [("NET_LED", "GPIO34"), ("NET_OK", "GPIO4")])
    original = copy.deepcopy(nl)
    v = advisor.verify_advice(nl, "esp32")
    assert nl == original
    assert v["before"]["violation_count"] == 1
    assert v["after"]["violation_count"] == 0
    assert len(_pinmux_violations("esp32", nl)) == 1


def test_cli_verify_adds_json_field_and_summary_line(capsys):
    args = build_parser().parse_args(
        ["advise", "--netlist", str(CONFLICT_FIXTURE), "--chip", "esp32s3", "--verify"])
    assert cmd_advise(args) == 0
    out = capsys.readouterr().out
    payload, _ = json.JSONDecoder().raw_decode(out.lstrip())
    assert "verification" in payload
    assert payload["verification"]["before"]["violation_count"] == 1
    assert payload["verification"]["after"]["violation_count"] == 0
    assert "静态复验：修正前 1 条违规 → 修正后 0 条（仅静态，未编译未上板）" in out


def test_api_advise_includes_verification(tmp_path, monkeypatch):
    _reset_state(tmp_path, monkeypatch)
    h = _FakeHandler()
    server.Handler._api_parse(h, {"netlist": [str(CONFLICT_FIXTURE)]})
    assert h.calls[-1][1] == 200

    h2 = _FakeHandler()
    server.Handler._api_advise(h2, {})
    kind, status, payload = h2.calls[-1]
    assert kind == "json" and status == 200
    v = payload["verification"]
    assert v["before"]["violation_count"] == 1
    assert v["after"]["violation_count"] == 0
    assert v["note"] == "仅静态复验，未编译未上板，不得作为可交付结论"
    assert "建议前/后静态结果（未上板）" in server.UI_HTML


def test_report_panel_shows_before_after_line():
    nl = _netlist("esp32s3", [("NET_LED", "GPIO43")])
    v = advisor.verify_advice(nl, "esp32s3")
    result = {
        "ok": False, "errors": ["GPIO43 是 U0TXD 固定功能脚"],
        "verification": v,
        "stages": [{
            "stage": "static", "ok": False, "skipped": False, "duration": 0.01,
            "errors": ["GPIO43 是 U0TXD 固定功能脚"], "log": "", "warnings": [],
            "violations": [{"id": "N03", "level": "error",
                            "msg": "GPIO43 是 U0TXD 固定功能脚",
                            "suggestion": "将 NET_LED 从 GPIO43 改接到 GPIO1"}],
        }],
    }
    doc = build_html(result, {"chip": "esp32s3", "pinmux": []}, {})
    assert "整改建议（Pin Advisor）" in doc
    assert "建议前/后静态结果（未上板）：前 1 条 → 后 0 条" in doc


def test_report_legacy_archive_without_verification():
    result = {
        "ok": False, "errors": ["err"],
        "stages": [{
            "stage": "static", "ok": False, "skipped": False, "duration": 0.01,
            "errors": ["err"], "log": "", "warnings": [],
            "violations": [{"id": "N03", "msg": "GPIO43 是 U0TXD 固定功能脚",
                            "suggestion": "将 NET_LED 从 GPIO43 改接到 GPIO1"}],
        }],
    }
    doc = build_html(result, {"chip": "esp32s3", "pinmux": []}, {})
    assert "整改建议（Pin Advisor）" in doc
    assert "建议前/后静态结果" not in doc
