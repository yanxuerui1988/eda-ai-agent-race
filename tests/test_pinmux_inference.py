"""引脚功能双判据回归：外设型号 + 引脚名，网络名不规范时仍不退化成 GPIO。

参赛话题: #嘉立创EDA AI生态热身赛
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pinpilot.eda_bridge import EDABridge
from pinpilot.netlist_parser import NetlistParser

FIXTURES = os.path.join(os.path.dirname(__file__), "fixtures")


def test_device_pin_dual_criteria_on_8pin_fixture():
    """8 脚全外设：SSD1306 / INMP441 / MAX98357A 精确识别功能与方向。"""
    nl = EDABridge.load_netlist(os.path.join(FIXTURES, "xiaozhi_compact_wifi_8pin.json"))
    parsed = NetlistParser().parse(nl)
    assert parsed["chip"] == "esp32s3"
    rows = {r["chip_pin"]: r for r in parsed["pinmux"]}
    assert len(rows) == 8

    assert rows["GPIO41"]["function"] == "I2C_DATA"
    assert rows["GPIO41"]["peripheral"] == "DS1"
    assert "SSD1306" in rows["GPIO41"]["peripheral_model"]
    assert rows["GPIO42"]["function"] == "I2C_CLOCK"
    assert rows["GPIO42"]["direction"] == "output"
    assert rows["GPIO4"]["function"] == "I2S_WS"
    assert rows["GPIO5"]["function"] == "I2S_SCK"
    assert rows["GPIO6"]["function"] == "I2S_MIC_DIN"
    assert rows["GPIO6"]["direction"] == "input"
    assert rows["GPIO7"]["function"] == "I2S_SPK_DOUT"
    assert rows["GPIO15"]["function"] == "I2S_BCLK"
    assert rows["GPIO16"]["function"] == "I2S_LRCK"


def test_uninformative_net_names_still_inferred():
    """网络名完全无语义（N1..N5）时，靠「型号 + 外设引脚名」照样识别。"""
    nl = {
        "meta": {"source": "test"},
        "components": [
            {"ref": "U1", "value": "ESP32-S3-WROOM-1", "model": "ESP32-S3"},
            {"ref": "DS1", "value": "OLED 0.91", "model": "SSD1306"},
            {"ref": "MK1", "value": "INMP441", "model": "I2S_MIC"},
            {"ref": "U2", "value": "MAX98357A", "model": "I2S_AMP"},
            {"ref": "D2", "value": "WS2812C", "model": "RGB_LED"},
        ],
        "nets": [
            {"name": "N1", "pins": [{"component": "U1", "pin": "GPIO41"},
                                    {"component": "DS1", "pin": "SDA"}]},
            {"name": "N2", "pins": [{"component": "U1", "pin": "GPIO42"},
                                    {"component": "DS1", "pin": "SCL"}]},
            {"name": "N3", "pins": [{"component": "U1", "pin": "GPIO5"},
                                    {"component": "MK1", "pin": "SCK"}]},
            {"name": "N4", "pins": [{"component": "U1", "pin": "GPIO7"},
                                    {"component": "U2", "pin": "DIN"}]},
            {"name": "N5", "pins": [{"component": "U1", "pin": "GPIO48"},
                                    {"component": "D2", "pin": "DIN"}]},
        ],
    }
    rows = {r["chip_pin"]: r for r in NetlistParser().parse(nl)["pinmux"]}
    assert rows["GPIO41"]["function"] == "I2C_DATA"
    assert rows["GPIO42"]["function"] == "I2C_CLOCK"
    assert rows["GPIO5"]["function"] == "I2S_SCK"
    assert rows["GPIO7"]["function"] == "I2S_SPK_DOUT"
    assert rows["GPIO48"]["function"] == "RGB_LED_DATA"
    assert rows["GPIO48"]["direction"] == "output"


def test_case1_net_name_heuristics_preserved():
    """原有三案例的网络名启发式行为不回退。"""
    nl = EDABridge.load_netlist(os.path.join(FIXTURES, "esp32s3_schematic.json"))
    rows = {r["chip_pin"]: r for r in NetlistParser().parse(nl)["pinmux"]}
    assert rows["GPIO2"]["function"] == "GPIO_OUTPUT"
    assert rows["GPIO3"]["function"] == "GPIO_INPUT"
    assert rows["GPIO4"]["function"] == "I2C_DATA"
    assert rows["GPIO5"]["function"] == "I2C_CLOCK"
