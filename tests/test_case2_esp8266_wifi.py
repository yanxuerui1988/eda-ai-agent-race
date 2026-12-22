"""案例2：ESP8266 Wi-Fi STA 初始化驱动代码生成。

验证判据（接实物板）：连上 AP 后串口打印 PINPilot_OK:WIFI 及 IP。
参赛话题: #嘉立创EDA AI生态热身赛
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pinpilot.eda_bridge import EDABridge
from pinpilot.netlist_parser import NetlistParser
from pinpilot.codegen import CodeGenerator
from pinpilot.verifier import Verifier

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "esp8266_schematic.json")


def run():
    nl = EDABridge.load_netlist(FIXTURE)
    parsed = NetlistParser().parse(nl)
    assert parsed["chip"] == "esp8266"

    code = CodeGenerator("deepseek").generate(parsed, "连接 Wi-Fi 并打印 IP")
    assert "WiFi" in code or "wifi" in code.lower()
    assert "PINPilot_OK:WIFI" in code
    result = Verifier().static_check(code, parsed)
    assert result.ok, result.errors
    print("[Case2] 生成代码:\n", code)
    return parsed, code


def test_case2_esp8266_wifi():
    run()


if __name__ == "__main__":
    run()
