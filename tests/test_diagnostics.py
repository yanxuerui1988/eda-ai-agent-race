# -*- coding: utf-8 -*-
"""第十一轮：统一诊断码字典（diagnostics.py / CLI diagnostics / MCP diagnostic 映射）。"""

from __future__ import annotations

import json

from pinpilot import diagnostics, mcp_server as m
from pinpilot.cli import build_parser, cmd_diagnostics


def test_catalog_is_valid_and_large_enough():
    cat = diagnostics.catalog()
    assert cat["schema_version"] == "1"
    assert cat["count"] == len(cat["codes"]) >= 12
    codes = [c["code"] for c in cat["codes"]]
    assert len(codes) == len(set(codes))
    for item in cat["codes"]:
        assert set(item) == {"code", "category", "severity", "hint"}
        assert item["category"] in diagnostics.CATEGORIES
        assert item["severity"] in diagnostics.SEVERITIES
        assert item["hint"]


def test_describe_known_and_unknown():
    e = diagnostics.describe("E_INPUT_MISSING")
    assert e and e["category"] == "input" and e["severity"] == "error"
    assert diagnostics.describe("E_NOPE") is None
    # 返回副本，改它不污染字典
    e["hint"] = "x"
    assert diagnostics.describe("E_INPUT_MISSING")["hint"] != "x"


def test_make_unknown_falls_back_to_internal():
    d = diagnostics.make("E_NOT_IN_CATALOG", detail="boom")
    assert d["code"] == "E_INTERNAL" and "未收录诊断码" in d["detail"]
    assert d["category"] == "runtime"


def test_from_legacy_maps_all_mcp_codes():
    mapping = {
        "MISSING_INPUT": "E_INPUT_MISSING",
        "NETLIST_READ_FAILED": "E_NETLIST_READ",
        "CODE_READ_FAILED": "E_CODE_READ",
        "UNKNOWN_TOOL": "E_TOOL_UNKNOWN",
        "INVALID_ARGUMENTS": "E_INPUT_ARGUMENT",
        "INTERNAL_ERROR": "E_INTERNAL",
    }
    for legacy, want in mapping.items():
        d = diagnostics.from_legacy(legacy, detail="x")
        assert d["code"] == want and d["legacy_code"] == legacy
        assert d["hint"] and d["category"] in diagnostics.CATEGORIES
    unknown = diagnostics.from_legacy("SOMETHING_NEW", detail="y")
    assert unknown["code"] == "E_INTERNAL" and unknown["legacy_code"] == "SOMETHING_NEW"


def test_cli_diagnostics_json_and_query(capsys):
    args = build_parser().parse_args(["diagnostics", "--json"])
    assert cmd_diagnostics(args) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["schema_version"] == "1" and out["count"] >= 12

    args2 = build_parser().parse_args(["diagnostics", "--code", "E_RUN_MISMATCH", "--json"])
    assert cmd_diagnostics(args2) == 0
    one = json.loads(capsys.readouterr().out)
    assert one["code"] == "E_RUN_MISMATCH" and one["category"] == "security"

    args3 = build_parser().parse_args(["diagnostics", "--code", "E_NOPE"])
    assert cmd_diagnostics(args3) == 2
    assert "未收录诊断码" in capsys.readouterr().err


def test_mcp_failure_structured_content_carries_diagnostic():
    res = m.call_tool("pinpilot_parse", {})
    sc = res["structuredContent"]
    assert sc["ok"] is False and sc["error_code"] == "MISSING_INPUT"
    diag = sc["diagnostic"]
    assert diag["code"] == "E_INPUT_MISSING"
    assert diag["legacy_code"] == "MISSING_INPUT"
    assert diag["category"] == "input" and diag["severity"] == "error"
    assert diag["hint"]

    ok = m.call_tool("pinpilot_pins", {"chip": "esp32s3", "pin": "GPIO43"})
    assert ok["structuredContent"]["ok"] is True
    assert "diagnostic" not in ok["structuredContent"]

    bad = m.call_tool("pinpilot_nope", {})
    assert bad["structuredContent"]["diagnostic"]["code"] == "E_TOOL_UNKNOWN"