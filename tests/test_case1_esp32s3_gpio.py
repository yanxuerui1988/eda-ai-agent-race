"""案例1：ESP32-S3 LED/按键 GPIO 引脚复用表与 BSP 代码生成。

验证判据（接实物板）：烧录后 LED 闪烁，串口打印 PINPilot_OK:GPIO。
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

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures", "esp32s3_schematic.json")


def run():
    nl = EDABridge.load_netlist(FIXTURE)
    parsed = NetlistParser().parse(nl)
    assert parsed["chip"] == "esp32s3"

    pinmux = {p["chip_pin"]: p for p in parsed["pinmux"]}
    assert "GPIO2" in pinmux and pinmux["GPIO2"]["function"] == "GPIO_OUTPUT"
    assert "GPIO3" in pinmux and pinmux["GPIO3"]["function"] == "GPIO_INPUT"

    code = CodeGenerator("deepseek").generate(parsed, "点亮 LED 并读取按键")
    assert "PINPilot_OK" in code
    result = Verifier().static_check(code, parsed)
    assert result.ok, result.errors
    print("[Case1] 引脚复用表:", pinmux)
    print("[Case1] 生成代码:\n", code)
    return parsed, code


def test_case1_esp32s3_gpio():
    run()


if __name__ == "__main__":
    run()
