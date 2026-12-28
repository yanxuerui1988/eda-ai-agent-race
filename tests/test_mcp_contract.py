# -*- coding: utf-8 -*-
"""MCP 响应契约（structuredContent：schema_version / ok / error_code）回归。

约束：MCP 工具 5 个（第二十八轮新增 pinpilot_advise，口径 4→5 已同步）；
旧字段 content / isError 与 JSON-RPC 协议层行为保持兼容。
"""

from __future__ import annotations

import json
from pathlib import Path

from pinpilot import mcp_server as m

ROOT = Path(__file__).resolve().parent.parent
S3 = ROOT / "tests" / "fixtures" / "esp32s3_schematic.json"
CONFLICT = ROOT / "tests" / "fixtures" / "esp32s3_uart_conflict.json"


def _check(res, tool, ok):
    assert "content" in res and isinstance(res["content"], list)
    assert "isError" in res and res["isError"] is (not ok)
    sc = res["structuredContent"]
    assert sc["schema_version"] == "1"
    assert sc["tool"] == tool
    assert sc["ok"] is ok
    assert isinstance(sc["error_code"], str)
    if ok:
        assert sc["error_code"] == "" and "result" in sc
    else:
        assert sc["error_code"] and sc["error_code"] != "TOOL_ERROR"
        assert "error" in sc and sc["error"]
    return sc


def test_parse_success_and_missing_input():
    ok = m.call_tool("pinpilot_parse", {"netlist_path": str(S3)})
    sc = _check(ok, "pinpilot_parse", True)
    assert sc["result"]["chip"]

    bad = m.call_tool("pinpilot_parse", {})
    sc2 = _check(bad, "pinpilot_parse", False)
    assert sc2["error_code"] == "MISSING_INPUT"


def test_parse_bad_path_error_code(tmp_path):
    bad = m.call_tool("pinpilot_parse", {"netlist_path": str(tmp_path / "nope.json")})
    sc = _check(bad, "pinpilot_parse", False)
    assert sc["error_code"] in ("NETLIST_READ_FAILED", "EDABridgeError")


def test_generate_success_and_missing_input(monkeypatch):
    monkeypatch.setenv("PINPILOT_MOCK", "1")
    ok = m.call_tool("pinpilot_generate", {"netlist_path": str(S3), "model": "deepseek"})
    sc = _check(ok, "pinpilot_generate", True)
    assert len(sc["result"]["code"]) > 50

    bad = m.call_tool("pinpilot_generate", {})
    sc2 = _check(bad, "pinpilot_generate", False)
    assert sc2["error_code"] == "MISSING_INPUT"


def test_verify_success():
    ok = m.call_tool("pinpilot_verify", {
        "netlist_path": str(S3),
        "code": "void setup(){ Serial.begin(115200); }\nvoid loop(){}\n",
    })
    sc = _check(ok, "pinpilot_verify", True)
    assert "static_ok" in sc["result"]


def test_verify_missing_code_and_bad_code_file(tmp_path):
    bad = m.call_tool("pinpilot_verify", {"netlist_path": str(S3)})
    sc = _check(bad, "pinpilot_verify", False)
    assert sc["error_code"] == "MISSING_INPUT"

    bad2 = m.call_tool("pinpilot_verify", {
        "netlist_path": str(S3), "code_path": str(tmp_path / "nope.ino")})
    sc2 = _check(bad2, "pinpilot_verify", False)
    assert sc2["error_code"] == "CODE_READ_FAILED"


def test_pins_success_and_invalid_arguments():
    ok = m.call_tool("pinpilot_pins", {"chip": "esp32s3", "pin": "GPIO43"})
    sc = _check(ok, "pinpilot_pins", True)
    assert sc["result"]["caps"]

    bad = m.call_tool("pinpilot_pins", ["not-a-dict"])  # type: ignore[arg-type]
    sc2 = _check(bad, "pinpilot_pins", False)
    assert sc2["error_code"] == "INVALID_ARGUMENTS"


def test_unknown_tool_structured_and_protocol_error():
    res = m.call_tool("pinpilot_nope", {})
    sc = _check(res, "pinpilot_nope", False)
    assert sc["error_code"] == "UNKNOWN_TOOL"

    reply = m.handle_message({
        "jsonrpc": "2.0", "id": 9, "method": "tools/call",
        "params": {"name": "pinpilot_nope", "arguments": {}}})
    assert reply["error"]["code"] == -32602


def test_tools_list_still_five_tools():
    reply = m.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    names = [t["name"] for t in reply["result"]["tools"]]
    assert names == ["pinpilot_parse", "pinpilot_generate", "pinpilot_verify",
                     "pinpilot_pins", "pinpilot_advise"]
    assert len(names) == 5


def test_advise_tool_returns_candidates_and_exclusions():
    """MCP 第 5 工具：候选脚 + 排除理由都要结构化返回（WB 验收①）。"""
    res = m.call_tool("pinpilot_advise", {"netlist_path": str(CONFLICT)})
    sc = _check(res, "pinpilot_advise", True)
    out = sc["result"]
    assert out["violation_count"] >= 1
    assert out["suggested_count"] >= 1
    first = out["advices"][0]
    assert first["pin"] and first["kind"]
    assert first["candidates"] and set(first["candidates"][0]) >= {"pin", "reason"}
    assert first["why_not"] and first["suggestion"]


def test_advise_tool_apply_and_verify_improve():
    """apply 出替换对照、verify 出 before/after 且违规数不增（WB 验收②）。"""
    res = m.call_tool("pinpilot_advise",
                      {"netlist_path": str(CONFLICT), "apply": True, "verify": True})
    out = _check(res, "pinpilot_advise", True)["result"]
    assert out["applied"]["changed"] >= 1
    assert all(set(c) >= {"net", "from", "to"} for c in out["applied"]["changes"])
    ver = out["verification"]
    assert ver["verification_scope"] == "static_only"
    assert ver["after"]["violation_count"] <= ver["before"]["violation_count"]
    assert ver["fixed_count"] == max(0, ver["before"]["violation_count"]
                                     - ver["after"]["violation_count"])


def test_advise_tool_matches_cli_verify(capsys):
    """MCP 结论与 CLI `advise --verify` 一致（WB 验收③）。"""
    res = m.call_tool("pinpilot_advise", {"netlist_path": str(CONFLICT), "verify": True})
    out = _check(res, "pinpilot_advise", True)["result"]

    from pinpilot.cli import build_parser, cmd_advise

    args = build_parser().parse_args(
        ["advise", "--netlist", str(CONFLICT), "--chip", "esp32s3", "--verify"])
    assert cmd_advise(args) == 0
    payload, _ = json.JSONDecoder().raw_decode(capsys.readouterr().out.lstrip())
    assert payload["violation_count"] == out["violation_count"]
    assert payload["verification"]["before"]["violation_count"] == \
        out["verification"]["before"]["violation_count"]
    assert payload["verification"]["after"]["violation_count"] == \
        out["verification"]["after"]["violation_count"]


def test_advise_tool_rejects_bad_violations_and_missing_input():
    res = m.call_tool("pinpilot_advise", {"netlist_path": str(CONFLICT), "violations": "x"})
    assert _check(res, "pinpilot_advise", False)["error_code"] == "INVALID_ARGUMENT"
    res = m.call_tool("pinpilot_advise", {})
    assert _check(res, "pinpilot_advise", False)["error_code"] == "MISSING_INPUT"


def test_handle_message_tools_call_structured_passthrough():
    reply = m.handle_message({
        "jsonrpc": "2.0", "id": 2, "method": "tools/call",
        "params": {"name": "pinpilot_parse", "arguments": {"netlist_path": str(S3)}}})
    res = reply["result"]
    assert res["isError"] is False
    assert res["structuredContent"]["schema_version"] == "1"
    assert res["structuredContent"]["ok"] is True
    assert res["structuredContent"]["tool"] == "pinpilot_parse"