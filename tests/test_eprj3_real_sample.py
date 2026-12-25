"""真实 `.eprj3` 文件夹工程样例：归档 + 网表 fixture + 解析链路单测。

样例 `samples/eprj3_case2_esp8266/` 是在嘉立创 EDA 专业版 V4.1.140 里用编辑器扩展 API
画出来、落在磁盘上的真实 `.eprj3` 工程（ESP-12F + 1kΩ + LED + 电源/地标识），
`tests/fixtures/case2_esp8266_eprj3.protel2.net` 是 `lceda-pro` CLI 从这个工程导出的
Protel2 原文（非手工构造）；`case2_esp8266_eprj3.json` 是它的解析结果。

复核导出（需要本机装 lceda-pro 客户端）::

    python -m pinpilot.cli parse --project "samples/eprj3_case2_esp8266/PinPilot Case2 ESP8266.eprj3" --chip esp8266

参赛话题: #嘉立创EDA AI生态热身赛
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from pinpilot.eda_bridge import EDABridge, parse_protel2
from pinpilot.netlist_parser import NetlistParser

FIXTURES = Path(__file__).parent / "fixtures"
SAMPLE = ROOT / "samples" / "eprj3_case2_esp8266"


def test_eprj3_sample_is_on_disk():
    """归档的 .eprj3 样例结构完整：工程索引 + 原理图页源文件。"""
    assert (SAMPLE / "PinPilot Case2 ESP8266.eprj3").is_file()
    pages = list((SAMPLE / "sch").glob("*/*.esch2"))
    assert pages, "缺少原理图页源文件 (.esch2)"
    text = pages[0].read_text(encoding="utf-8", errors="replace")
    assert "ESP-12F" in text and "WIFI_STATUS" in text


def test_parse_eprj3_exported_netlist():
    """真实 .eprj3 导出的 Protel2：3 个元件 / 5 个网络，且引脚功能名被还原。"""
    text = (FIXTURES / "case2_esp8266_eprj3.protel2.net").read_text(encoding="utf-8")
    nl = parse_protel2(text, source="samples/eprj3_case2_esp8266")

    refs = {c["ref"] for c in nl["components"]}
    assert refs == {"U1", "R1", "D1"}
    net_names = {n["name"] for n in nl["nets"]}
    assert net_names == {"+3V3", "GND", "NET_LED", "WIFI_STATUS", "LED_A"}

    # Protel2 引脚条目只有脚号；第三列「符号名-引脚名」把 U1-17 还原成 IO2
    led_net = next(n for n in nl["nets"] if n["name"] == "NET_LED")
    u1 = next(p for p in led_net["pins"] if p["component"] == "U1")
    assert u1["pin"] == "17" and u1["pinFunc"] == "IO2"


def test_real_eprj3_netlist_to_pinmux():
    """真实 .eprj3 网表 → 识别为 ESP8266 → 引脚复用表落到 GPIO2 / GPIO0 / GPIO15。"""
    nl = EDABridge.load_netlist(FIXTURES / "case2_esp8266_eprj3.json")
    parsed = NetlistParser().parse(nl)

    assert parsed["chip"] == "esp8266"
    by_net = {u["net"]: u["chip_pin"] for u in parsed["pinmux"]}
    assert by_net["NET_LED"] == "GPIO2"
    assert by_net["WIFI_STATUS"] == "GPIO0"
    assert by_net["GND"] == "GPIO15"

    led = next(u for u in parsed["pinmux"] if u["net"] == "NET_LED")
    assert led["function"] == "GPIO_OUTPUT" and led["direction"] == "output"


def test_pin_name_from_protel2_function_field():
    """纯脚号的网表引脚只有在 pinFunc 是 IO/GPIO 写法时才当归一化成 GPIO 名。"""
    assert NetlistParser._chip_pin_name("17", "IO2", "esp8266") == "GPIO2"
    assert NetlistParser._chip_pin_name("18", "IO0", "esp8266") == "GPIO0"
    assert NetlistParser._chip_pin_name("4", "GPIO4", "esp32s3") == "GPIO4"
    assert NetlistParser._chip_pin_name("1", "RST", "esp8266") == ""
    assert NetlistParser._chip_pin_name("2", "ADC", "esp8266") == ""
    assert NetlistParser._chip_pin_name("17", "", "esp8266") == ""