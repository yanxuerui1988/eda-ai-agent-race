# -*- coding: utf-8 -*-
"""MCP 工具服务单测：不依赖宿主、不联网、不占板。

覆盖：握手/工具清单/通知不回包/未知工具/四个工具的实际返回，
以及本轮修掉的网表载入 bug（Protel2 .net 走错解析器导致空网表）。
"""

import json
from pathlib import Path

from pinpilot.eda_bridge import EDABridge
from pinpilot.mcp_server import PROTOCOL_VERSION, call_tool, handle_message

FIXTURES = Path(__file__).parent / "fixtures"
S3 = FIXTURES / "esp32s3_schematic.json"
REAL_NET = FIXTURES / "quickstart_netlist.protel2.net"


def _text(result):
    return json.loads(result["content"][0]["text"])


def test_initialize_handshake():
    reply = handle_message({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}})
    assert reply["result"]["protocolVersion"] == PROTOCOL_VERSION
    assert reply["result"]["serverInfo"]["name"] == "pinpilot"
    assert "tools" in reply["result"]["capabilities"]


def test_tools_list_has_five_tools():
    reply = handle_message({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
    tools = reply["result"]["tools"]
    names = {t["name"] for t in tools}
    assert names == {"pinpilot_parse", "pinpilot_generate", "pinpilot_verify",
                     "pinpilot_pins", "pinpilot_advise"}
    for t in tools:
        assert t["description"] and isinstance(t["inputSchema"], dict)


def test_notification_gets_no_reply():
    assert handle_message({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None


def test_unknown_method_and_unknown_tool():
    err = handle_message({"jsonrpc": "2.0", "id": 3, "method": "nope"})
    assert err["error"]["code"] == -32601
    bad = handle_message({"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                          "params": {"name": "pinpilot_nope", "arguments": {}}})
    assert bad["error"]["code"] == -32602


def test_parse_tool_returns_pinmux():
    out = _text(call_tool("pinpilot_parse", {"netlist_path": str(S3)}))
    assert out["chip"].lower().startswith("esp32")
    assert out["pin_count"] >= 1 and out["pins"]
    assert "datasheet_issues" in out


def test_verify_tool_flags_hallucinated_pin():
    code = '#define LED_PIN 48\nvoid setup(){ Serial.begin(115200); }\n' \
           'void loop(){ pinMode(LED_PIN, OUTPUT); Serial.println("PINPilot_OK:GPIO"); }\n'
    out = _text(call_tool("pinpilot_verify", {"netlist_path": str(S3), "code": code}))
    assert out["static_ok"] is False
    assert any("48" in e for e in out["static_errors"])


def test_verify_tool_without_code_is_error_not_crash():
    res = call_tool("pinpilot_verify", {"netlist_path": str(S3)})
    assert res["isError"] is True


def test_pins_tool_lists_chips_and_finds_pins():
    chips = _text(call_tool("pinpilot_pins", {}))
    assert "esp32s3" in [c.lower() for c in chips["chips"]]
    found = _text(call_tool("pinpilot_pins", {"chip": "esp32s3", "need": "adc1"}))
    assert found["pins"]


def test_protel2_netlist_loads_through_bridge():
    """回归：.net 曾一律走 parse_stdnet，喂 Protel2 原文得到空网表。"""
    netlist = EDABridge.load_netlist(str(REAL_NET))
    assert netlist["meta"]["format"] == "Protel2"
    assert len(netlist["components"]) == 33 and len(netlist["nets"]) == 16
