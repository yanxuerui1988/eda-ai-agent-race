# -*- coding: utf-8 -*-
"""静态校验的引脚规则：符号化引脚 / const 声明 / UART 符号名映射。

这几条规则来自真实产物：
    - 通义在 case1 写出 `#define LED_PIN GPIO21`（ESP32 内核里不存在该宏），
      旧校验器只比对数字，放过了这种编不过的写法；
    - `const int LED_PIN = 99;` 这种声明会绕过 #define 比对；
    - ESP-01 网表只有 TX/RX 符号名，模型写 1/3 反而被判成幻觉引脚。
"""

from pinpilot.verifier import Verifier

ESP32_PARSED = {"chip": "esp32s3",
                "pinmux": [{"chip_pin": "GPIO15", "function": "GPIO"},
                           {"chip_pin": "GPIO41", "function": "I2C_SDA"}]}
ESP01_PARSED = {"chip": "esp01",
                "pinmux": [{"chip_pin": "TX", "function": "UART_TX"},
                           {"chip_pin": "RX", "function": "UART_RX"},
                           {"chip_pin": "GPIO2", "function": "GPIO"}]}


def _code(body: str) -> str:
    return "#include <Arduino.h>\n" + body + \
        "\nvoid setup(){ Serial.println(\"PINPilot_OK\"); }\nvoid loop(){}\n"


def test_symbolic_pin_rejected_on_esp32():
    res = Verifier().static_check(_code("#define LED_PIN GPIO15\n"), ESP32_PARSED)
    assert not res.ok
    assert any("符号名" in e for e in res.errors)


def test_numeric_pin_still_ok():
    res = Verifier().static_check(_code("#define LED_PIN 15\n"), ESP32_PARSED)
    assert res.ok, res.errors


def test_const_pin_outside_netlist_rejected():
    res = Verifier().static_check(_code("const int LED_PIN = 99;\n"), ESP32_PARSED)
    assert not res.ok
    assert any("幻觉" in e for e in res.errors)


def test_const_pin_inside_netlist_ok():
    res = Verifier().static_check(_code("const int LED_PIN = 15;\n"), ESP32_PARSED)
    assert res.ok, res.errors


def test_esp01_uart_numbers_not_flagged():
    """TX/RX 符号名对应的 1/3 是合法数字脚，不能判成幻觉。"""
    res = Verifier().static_check(
        _code("const int PIN_TX = 1;\nconst int PIN_RX = 3;\n"), ESP01_PARSED)
    assert res.ok, res.errors


def test_esp01_wrong_uart_number_flagged():
    res = Verifier().static_check(_code("const int PIN_RX = 0;\n"), ESP01_PARSED)
    assert not res.ok


def test_bare_gpio_macro_as_argument_rejected():
    """pinMode(GPIO2, OUTPUT)：内核没有 GPIO2 这个宏，实测编译报未声明。"""
    res = Verifier().static_check(
        _code("#define LED_PIN 15\nvoid setup(){ pinMode(GPIO2, OUTPUT); }\n"), ESP32_PARSED)
    assert not res.ok
    assert any("GPIO2" in e for e in res.errors)


def test_unquoted_marker_rejected():
    """`Serial.println(PINPilot_OK:WIFI)` 少了引号——按子串查会误判成标记齐全。"""
    body = "#define LED_PIN 15\nvoid setup(){ Serial.println(PINPilot_OK:WIFI); }\n"
    res = Verifier().static_check("#include <Arduino.h>\n" + body, ESP32_PARSED)
    assert not res.ok
    assert any("字符串字面量" in e for e in res.errors)
