# -*- coding: utf-8 -*-
"""修复守门：修复稿不许删掉与报错无关的外设符号。"""

from pinpilot.repair import (DiagError, extract_guard_symbols, guard_repair,
                             guard_retry_block)

BEFORE = """#define LED_PIN 38
#define BTN_PIN 4

void setup() {
  pinMode(BTN_PIN, INPUT);
  Wire.begin(41, 42);
  Serial.begin(115200);
}
"""


def test_extract_symbols():
    syms = extract_guard_symbols(BEFORE)
    assert "LED_PIN" in syms["defines"] and "BTN_PIN" in syms["defines"]
    assert {"pinMode", "Wire.begin", "Serial.begin"} <= syms["calls"]


def test_no_loss_passes():
    after = BEFORE + "\n// 只补了注释\n"
    gate = guard_repair(BEFORE, after)
    assert gate["ok"] and gate["lost"] == []


def test_dropping_bus_init_is_blocked():
    after = BEFORE.replace("  Wire.begin(41, 42);\n", "")
    gate = guard_repair(BEFORE, after)
    assert not gate["ok"]
    assert "calls:Wire.begin" in gate["lost"]


def test_loss_allowed_when_error_points_at_it():
    after = BEFORE.replace("#define BTN_PIN 4\n", "")
    diags = [DiagError(stage="compile", code="undeclared_symbol",
                       message="'BTN_PIN' was not declared in this scope",
                       file="sketch.ino", line=6, col=11,
                       snippet="  pinMode(BTN_PIN, INPUT);")]
    gate = guard_repair(BEFORE, after, diags)
    assert gate["ok"], gate["lost"]


def test_retry_block_lists_lost_symbols():
    txt = guard_retry_block(["calls:Wire.begin", "defines:LED_PIN"])
    assert "Wire.begin" in txt and "LED_PIN" in txt and "恢复" in txt


# ---- 实参级守门：函数还在，但引脚参数被悄悄换号 --------------------------

def test_changing_bus_pins_is_blocked():
    """Wire.begin(41,42) → Wire.begin(4,5)：编译过、硬件连的还是 41/42。"""
    after = BEFORE.replace("Wire.begin(41, 42)", "Wire.begin(4, 5)")
    gate = guard_repair(BEFORE, after)
    assert not gate["ok"]
    assert any(x.startswith("args:") and "Wire.begin(41, 42)" in x
               for x in gate["lost"]), gate["lost"]


def test_changed_pin_allowed_when_error_points_at_it():
    after = BEFORE.replace("pinMode(BTN_PIN, INPUT)", "pinMode(5, INPUT)")
    diags = [DiagError(stage="compile", code="wrong_arg_count",
                       message="too few arguments to function 'void pinMode(uint8_t, uint8_t)'",
                       file="sketch.ino", line=11, col=3,
                       snippet="  pinMode(BTN_PIN, INPUT);")]
    assert guard_repair(BEFORE, after, diags)["ok"]


def test_arg_whitespace_is_not_a_change():
    after = BEFORE.replace("Wire.begin(41, 42)", "Wire.begin(41,42)")
    gate = guard_repair(BEFORE, after)
    assert gate["ok"], gate["lost"]


def test_arg_signatures_extracted():
    sigs = extract_guard_symbols(BEFORE)["callsigs"]
    assert "Wire.begin(41, 42)" in sigs and "Serial.begin(115200)" in sigs


def test_other_pinmode_error_does_not_license_this_one():
    """报错在 LED_PIN 上，不能顺手把 BTN_PIN 的 pinMode 换成裸脚号。"""
    after = BEFORE.replace("pinMode(BTN_PIN, INPUT)", "pinMode(5, INPUT)")
    diags = [DiagError(stage="compile", code="undeclared_symbol",
                       message="'LED_PIN' was not declared in this scope",
                       file="sketch.ino", line=6, col=3,
                       snippet="  pinMode(LED_PIN, OUTPUT);")]
    gate = guard_repair(BEFORE, after, diags)
    assert not gate["ok"], gate["lost"]
    assert any("pinMode(BTN_PIN, INPUT)" in x for x in gate["lost"])
