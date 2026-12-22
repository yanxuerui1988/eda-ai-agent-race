"""案例3：ESP-01 AT 指令配网交互代码生成。

验证判据（接实物板）：串口发送 AT+CWJAP，返回 OK / WIFI CONNECTED，
PinPilot 捕获后打印 PINPilot_OK:AT。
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

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "esp01_schematic.json")


def run():
    nl = EDABridge.load_netlist(FIXTURE)
    parsed = NetlistParser().parse(nl)
    assert parsed["chip"] == "esp01"

    code = CodeGenerator("deepseek").generate(parsed, "发送 AT+CWJAP 配网")
    assert "AT+" in code
    assert "PINPilot_OK" in code
    result = Verifier().static_check(code, parsed)
    assert result.ok, result.errors
    print("[Case3] 生成代码:\n", code)
    return parsed, code


def test_case3_esp01_at():
    run()


if __name__ == "__main__":
    run()
