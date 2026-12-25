# -*- coding: utf-8 -*-
"""规则库（pinpilot/rules.py）单测：条数、编号唯一、每条规则至少一个正例。

约定：
    - ``error`` 级 → 必须出现在 errors 里（static 判 FAIL）；
    - ``warn``  级 → 必须出现在 warnings 里且以 ``[编号]`` 开头，不阻断。
"""

from __future__ import annotations

import os

import pytest

from pinpilot import rules
from pinpilot.eda_bridge import EDABridge
from pinpilot.netlist_parser import NetlistParser
from pinpilot.verifier import Verifier

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 干净基线：ESP32-S3 + 单脚 GPIO15，代码满足 C01-C19 全部约定
S3 = {"chip": "esp32s3", "pinmux": [
    {"chip_pin": "GPIO15", "function": "GPIO", "net": "IO15", "direction": "bidirectional"}]}
GOOD_BODY = (
    "#include <Arduino.h>\n"
    "#define LED_PIN 15\n"
    "void setup(){ Serial.begin(115200); pinMode(LED_PIN, OUTPUT); delay(200);"
    " Serial.println(\"PINPilot_OK:GPIO\"); }\n"
    "void loop(){}\n"
)


def _code(body: str = GOOD_BODY) -> str:
    return body


def _body(pin: int = 15) -> str:
    """以 GOOD_BODY 为模板，换一个引脚号的干净基线。"""
    return GOOD_BODY.replace("#define LED_PIN 15", f"#define LED_PIN {pin}")


def _hits(code: str, parsed: dict):
    return rules.evaluate(code, parsed)["hits"]


def _ids(hits, level=None):
    return {h["id"] for h in hits if level is None or h["level"] == level}


def _mk(chip: str, rows: list) -> dict:
    return {"chip": chip, "pinmux": rows}


def _row(pin: str, net: str = "NET", func: str = "GPIO", direction: str = "bidirectional"):
    return {"chip_pin": pin, "net": net, "function": func, "direction": direction}


# ------------------------------------------------------------------ 目录与基线

def test_catalog_has_30_plus_rules():
    cat = rules.catalog()
    assert len(cat) >= 30, f"规则库只有 {len(cat)} 条"
    ids = [c["id"] for c in cat]
    assert len(ids) == len(set(ids)), "规则编号重复"
    assert all(c["name"] and c["source"] and c["scope"] for c in cat)
    assert {c["level"] for c in cat} <= {"error", "warn"}
    # 三块都要有：代码约定 / 网表手册 / 交叉
    assert {c["scope"] for c in cat} == {"代码", "网表/手册", "交叉"}


def test_good_baseline_has_no_blockers_and_no_warnings():
    rep = rules.evaluate(GOOD_BODY, S3)
    assert rep["errors"] == []
    assert rep["warnings"] == []


def test_evaluate_matches_verifier_static_check():
    rep = rules.evaluate("#include <Arduino.h>\nvoid setup(){}\nvoid loop(){}\n", S3)
    res = Verifier().static_check("#include <Arduino.h>\nvoid setup(){}\nvoid loop(){}\n", S3)
    assert res.ok is (rep["errors"] == [])
    assert res.errors == rep["errors"]
    assert res.warnings == rep["warnings"]


# ------------------------------------------------------------------ C：代码约定

def test_c01_empty_code():
    res = Verifier().static_check("   \n", S3)
    assert not res.ok and any("生成代码为空" in e for e in res.errors)


def test_c02_missing_marker():
    code = GOOD_BODY.replace('Serial.println("PINPilot_OK:GPIO");', "")
    assert "C02" in _ids(_hits(code, S3), "error")


def test_c03_marker_unquoted():
    code = GOOD_BODY.replace('"PINPilot_OK:GPIO"', "PINPilot_OK:GPIO")
    hits = _hits(code, S3)
    assert "C03" in _ids(hits, "error")


def test_c04_symbolic_pin_macro():
    code = GOOD_BODY.replace("#define LED_PIN 15", "#define LED_PIN GPIO21")
    assert "C04" in _ids(_hits(code, S3), "error")


def test_c05_bare_gpio_argument():
    code = GOOD_BODY.replace("pinMode(LED_PIN, OUTPUT);", "pinMode(LED_PIN, OUTPUT); pinMode(GPIO2, OUTPUT);")
    assert "C05" in _ids(_hits(code, S3), "error")


def test_c06_hallucinated_pin():
    code = GOOD_BODY.replace("#define LED_PIN 15", "#define LED_PIN 99")
    hits = _hits(code, S3)
    assert "C06" in _ids(hits, "error")
    assert any("幻觉" in h["msg"] for h in hits if h["id"] == "C06")


def test_c07_espidf_api_mixed_in():
    code = GOOD_BODY.replace("pinMode(LED_PIN, OUTPUT);", "pinMode(LED_PIN, OUTPUT); gpio_set_level((gpio_num_t)LED_PIN, 1);")
    assert "C07" in _ids(_hits(code, S3), "error")


def test_c08_uart0_pin_as_gpio():
    parsed = _mk("esp32s3", [_row("GPIO43", net="LED", direction="output")])
    code = GOOD_BODY.replace("#define LED_PIN 15", "#define LED_PIN 43")
    hits = _hits(code, parsed)
    assert "C08" in _ids(hits, "error")


def test_c09_missing_serial_begin_is_warning():
    code = GOOD_BODY.replace("Serial.begin(115200);", "")
    rep = rules.evaluate(code, S3)
    assert rep["errors"] == []
    assert any(w.startswith("[C09]") for w in rep["warnings"])


def test_c10_no_delay_before_marker_is_warning():
    code = GOOD_BODY.replace("delay(200);", "")
    rep = rules.evaluate(code, S3)
    assert rep["errors"] == []
    assert any(w.startswith("[C10]") for w in rep["warnings"])


def test_c11_delay_exceeds_serial_window():
    code = GOOD_BODY.replace("delay(200);", "delay(16000);")
    assert any(w.startswith("[C11]") for w in rules.evaluate(code, S3)["warnings"])


def test_c12_two_macros_same_pin():
    code = GOOD_BODY.replace("#define LED_PIN 15", "#define LED_PIN 15\n#define STATUS_PIN 15")
    assert any(w.startswith("[C12]") for w in rules.evaluate(code, S3)["warnings"])


def test_c13_macro_redefined():
    code = GOOD_BODY.replace("#define LED_PIN 15", "#define LED_PIN 15\n#define LED_PIN 15")
    assert any(w.startswith("[C13]") for w in rules.evaluate(code, S3)["warnings"])


def test_c14_macro_value_not_literal():
    code = GOOD_BODY.replace("#define LED_PIN 15", "#define LED_PIN LED_CHANNEL")
    assert any(w.startswith("[C14]") for w in rules.evaluate(code, S3)["warnings"])


def test_c15_input_only_configured_as_output():
    esp32 = _mk("esp32", [_row("GPIO34", direction="input")])
    code = GOOD_BODY.replace("#define LED_PIN 15", "#define LED_PIN 34") \
        .replace("pinMode(LED_PIN, OUTPUT);", "pinMode(LED_PIN, OUTPUT); digitalWrite(LED_PIN, HIGH);")
    assert "C15" in _ids(_hits(code, esp32), "error")


def test_c16_input_only_pwm():
    esp32 = _mk("esp32", [_row("GPIO34", direction="input")])
    code = GOOD_BODY.replace("#define LED_PIN 15", "#define LED_PIN 34") \
        .replace("pinMode(LED_PIN, OUTPUT);", "analogWrite(LED_PIN, 128);")
    assert "C16" in _ids(_hits(code, esp32), "error")


def test_c17_analogread_without_adc():
    s3_gpio0 = _mk("esp32s3", [_row("GPIO0")])
    code = GOOD_BODY.replace("#define LED_PIN 15", "#define LED_PIN 0") \
        .replace("pinMode(LED_PIN, OUTPUT);", "analogRead(LED_PIN);")
    assert "C17" in _ids(_hits(code, s3_gpio0), "error")


def test_c18_esp8266_gpio16_pwm():
    esp8266 = _mk("esp8266", [_row("GPIO16")])
    code = GOOD_BODY.replace("#define LED_PIN 15", "#define LED_PIN 16") \
        .replace("pinMode(LED_PIN, OUTPUT);", "analogWrite(LED_PIN, 128);")
    assert any(w.startswith("[C18]") for w in rules.evaluate(code, esp8266)["warnings"])


def test_c19_missing_loop():
    code = GOOD_BODY.replace("void loop(){}", "")
    assert any(w.startswith("[C19]") for w in rules.evaluate(code, S3)["warnings"])


# ------------------------------------------------------------- N：网表 / 芯片手册

def test_n01_nonexistent_pin():
    parsed = _mk("esp32s3", [_row("GPIO99")])
    hits = _hits(GOOD_BODY, parsed)
    assert "N01" in _ids(hits, "error")


def test_n02_reserved_flash_pin():
    esp32 = _mk("esp32", [_row("GPIO6")])
    assert "N02" in _ids(_hits(GOOD_BODY, esp32), "error")


def test_n03_fixed_uart_pin_occupied():
    parsed = _mk("esp32s3", [_row("GPIO43", net="LED", direction="output")])
    hits = _hits(GOOD_BODY, parsed)
    assert "N03" in _ids(hits, "error")


def test_n04_fixed_usb_pin_is_warning():
    parsed = _mk("esp32s3", [_row("GPIO19", net="LED", direction="output")])
    rep = rules.evaluate(_body(19), parsed)
    assert rep["errors"] == []
    assert any(w.startswith("[N04]") for w in rep["warnings"])


def test_n05_input_only_as_output_in_netlist():
    esp32 = _mk("esp32", [_row("GPIO34", direction="output")])
    assert "N05" in _ids(_hits(GOOD_BODY, esp32), "error")


def test_n06_analog_net_without_adc():
    esp32 = _mk("esp32", [_row("GPIO5", net="BATTERY_ADC", direction="input")])
    assert "N06" in _ids(_hits(GOOD_BODY, esp32), "error")


def test_n07_strapping_pin_is_warning():
    esp32 = _mk("esp32", [_row("GPIO12", direction="output")])
    rep = rules.evaluate(_body(12), esp32)
    assert rep["errors"] == []
    assert any(w.startswith("[N07]") for w in rep["warnings"])


def test_n08_module_variant_is_warning():
    parsed = _mk("esp32s3", [_row("GPIO48", direction="output")])
    rep = rules.evaluate(_body(48), parsed)
    assert rep["errors"] == []
    assert any(w.startswith("[N08]") for w in rep["warnings"])


def test_n09_duplicate_pin_in_netlist():
    parsed = _mk("esp32s3", [_row("GPIO15", net="A"), _row("GPIO15", net="B")])
    assert "N09" in _ids(_hits(GOOD_BODY, parsed), "error")


def test_n10_i2c_sda_scl_same_pin():
    parsed = _mk("esp32s3", [_row("GPIO41", net="SDA", func="I2C_DATA"),
                             _row("GPIO41", net="SCL", func="I2C_CLOCK")])
    assert "N10" in _ids(_hits(GOOD_BODY, parsed), "error")


def test_n11_uart_tx_rx_same_pin():
    parsed = _mk("esp32s3", [_row("GPIO43", net="NET_TX", func="UART_TX"),
                             _row("GPIO43", net="NET_RX", func="UART_RX")])
    assert "N11" in _ids(_hits(GOOD_BODY, parsed), "error")


def test_n12_adc2_with_wifi_is_warning():
    esp32 = _mk("esp32", [_row("GPIO4", net="BATTERY_ADC", direction="input")])
    code = _body(4).replace("pinMode(LED_PIN, OUTPUT);",
                            "WiFi.begin(\"ssid\", \"pwd\"); pinMode(LED_PIN, OUTPUT);")
    rep = rules.evaluate(code, esp32)
    assert rep["errors"] == []
    assert any(w.startswith("[N12]") for w in rep["warnings"])


def test_n13_empty_pinmux_is_warning():
    rep = rules.evaluate(GOOD_BODY, {"chip": "esp32s3", "pinmux": []})
    assert any(w.startswith("[N13]") for w in rep["warnings"])


def test_n14_unknown_chip_datasheet_is_warning():
    parsed = _mk("stm32f103", [_row("PA0")])
    rep = rules.evaluate(GOOD_BODY, parsed)
    assert any(w.startswith("[N14]") for w in rep["warnings"])


# ------------------------------------------------------------------ X：交叉

def test_x01_external_device_pin_missing_in_code():
    nl = EDABridge.load_netlist(os.path.join(ROOT, "tests", "fixtures", "yuzuki_esp32s3.net"))
    parsed = NetlistParser().parse(nl)
    code = open(os.path.join(ROOT, "generated_case1_deepseek.ino"), encoding="utf-8").read()
    rep = rules.evaluate(code, parsed)
    assert rep["errors"] == []          # warn 不阻断：11/15 口径不变
    x01 = [w for w in rep["warnings"] if w.startswith("[X01]")]
    assert any("GPIO15" in w and "WS2812" in w for w in x01), x01


def test_x01_does_not_fire_on_connector_pins():
    """排针/排母只是把脚引出来，不算外设器件，不能报「未实现」。"""
    nl = EDABridge.load_netlist(os.path.join(ROOT, "tests", "fixtures", "yuzuki_esp32s3.net"))
    parsed = NetlistParser().parse(nl)
    code = open(os.path.join(ROOT, "generated_case1_deepseek.ino"), encoding="utf-8").read()
    rep = rules.evaluate(code, parsed)
    x01 = [w for w in rep["warnings"] if w.startswith("[X01]")]
    assert len(x01) == 1, x01      # 只剩 GPIO15（WS2812）这一条

def test_rules_doc_lists_every_rule_id():
    """docs/规则库.md 必须逐条列出规则表里的每个编号（防文档与代码漂移）。"""
    doc = open(os.path.join(ROOT, "docs", "规则库.md"), encoding="utf-8").read()
    missing = [c["id"] for c in rules.catalog() if f"| {c['id']} |" not in doc]
    assert not missing, f"docs/规则库.md 缺少规则：{missing}（重跑 python tools/make_rules_doc.py）"
