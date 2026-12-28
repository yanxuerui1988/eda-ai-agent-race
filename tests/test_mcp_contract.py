# -*- coding: utf-8 -*-
"""MCP 响应契约（structuredContent：schema_version / ok / error_code）回归。

约束：不新增 MCP 工具（仍 4 个）；旧字段 content / isError 与 JSON-RPC 协议层行为保持兼容。
"""

from __future__ import annotations

from pathlib import Path

from pinpilot import mcp_server as m

ROOT = Path(__file__).resolve().parent.parent
S3 = ROOT / "tests" / "fixtures" / "esp32s3_schematic.json"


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


def test_tools_list_still_four_tools():
    reply = m.handle_message({"jsonrpc": "2.0", "id": 1, "method": "tools/list"})
    names = [t["name"] for t in reply["result"]["tools"]]
    assert names == ["pinpilot_parse", "pinpilot_generate", "pinpilot_verify", "pinpilot_pins"]
    assert len(names) == 4


def test_handle_message_tools_call_structured_passthrough():
    reply = m.handle_message({
        "jsonrpc": "2.0", "id": 2, "method": "tools/call",
        "params": {"name": "pinpilot_parse", "arguments": {"netlist_path": str(S3)}}})
    res = reply["result"]
    assert res["isError"] is False
    assert res["structuredContent"]["schema_version"] == "1"
    assert res["structuredContent"]["ok"] is True
    assert res["structuredContent"]["tool"] == "pinpilot_parse"