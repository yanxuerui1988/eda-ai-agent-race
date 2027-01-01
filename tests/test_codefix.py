# -*- coding: utf-8 -*-
"""pinpilot.codefix 高置信最小补丁回归。

覆盖：
* C04/C05 裸 GPIO<n> 转数字（注释与字符串内不动）；
* C03 裸 PINPilot_OK 标记加引号（已加引号不动）；
* C06 RX/TX 宏错配按芯片 UART0 映射改值；
* C08 UART0 脚 pinMode 注释，且 C06 改值后新暴露的 C08 能迭代补掉；
* 四个存量失败样本端到端补丁后静态复验 PASS（static_only，未编译未上板）。
"""

from __future__ import annotations

import io
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

from pinpilot import codefix                       # noqa: E402
import advice_sweep                                # noqa: E402


def _hits(*ids_msgs):
    return [{"level": "error", "id": rid, "msg": msg} for rid, msg in ids_msgs]


def test_gpio_token_to_number_skips_comments_and_strings():
    code = (
        "#define LED_PIN GPIO21  // GPIO21 注释里的不动\n"
        'const char *tag = "GPIO21 字符串里也不动";\n'
        "pinMode(GPIO2, OUTPUT);\n"
    )
    rendered, patches, _ = codefix._apply_round(
        code, {"chip": "esp32s3"},
        _hits(("C04", "引脚宏被写成符号名 GPIO21（ESP32 内核未定义该宏），必须写成数字"),
              ("C05", "把 GPIO2 当脚号直接用（内核未定义该宏，实测编译失败），应写 2")))
    assert "GPIO21" in rendered.splitlines()[1]      # 注释保留
    assert '"GPIO21 字符串里也不动"' in rendered    # 字符串保留
    assert "#define LED_PIN 21" in rendered
    assert "pinMode(2, OUTPUT);" in rendered
    assert {p["rule"] for p in patches} == {"C04", "C05"}


def test_marker_quoted_only_when_bare():
    code = 'Serial.println(PINPilot_OK:WIFI);\nSerial.println("PINPilot_OK:AT");\n'
    rendered, patches, _ = codefix._apply_round(
        code, {"chip": "esp8266"},
        _hits(("C03", "PINPilot_OK 未写在字符串字面量里")))
    assert 'Serial.println("PINPilot_OK:WIFI");' in rendered
    assert rendered.count('"PINPilot_OK:AT"') == 1
    assert len(patches) == 1 and patches[0]["rule"] == "C03"


def test_c06_rx_const_remapped_and_c08_iterated_to_clean():
    parsed = advice_sweep._load_case("case3")["parsed"]
    code = (
        "const int PIN_RX = 0; // UART_RX\n"
        "const int PIN_TX = 1; // UART_TX\n"
        "pinMode(PIN_RX, INPUT_PULLUP);\n"
        "pinMode(PIN_TX, OUTPUT);\n"
        'Serial.println("PINPilot_OK:AT");\n'
    )
    # 第一轮：C06 指出 GPIO0 幻觉，C08 只暴露 pinMode(1)
    first = codefix.fix_code(
        code, parsed,
        hits=_hits(("C06", "引脚 GPIO0 不在网表允许引脚 ['1', '2', '3', 'RX', 'TX'] 中"),
                   ("C08", "对 UART0 串口脚做了 GPIO 操作：pinMode(1)")))
    assert first["patch_count"] >= 3
    assert "const int PIN_RX = 3;" in first["patched_code"]
    # C06 把 RX 0→3 后，pinMode(3) 的 C08 应在后续轮次被注释，最终无 error
    assert first["after_static_ok"] is True
    assert first["after_error_count"] == 0
    assert first["residual_errors"] == []
    assert sum(1 for p in first["patches"] if p["rule"] == "C08") == 2


def test_c08_neutralizes_only_the_pinmode_call():
    code = "pinMode(1, OUTPUT);\n"
    rendered, patches, manual = codefix._apply_round(
        code, {"chip": "esp8266"},
        _hits(("C08", "对 UART0 串口脚做了 GPIO 操作：pinMode(1)")))
    assert "/* [PinPilot" in rendered and "pinMode(1, OUTPUT)" in rendered
    assert rendered.strip().startswith("/*")
    assert patches[0]["line"] == 1 and patches[0]["before"] == "pinMode(1, OUTPUT)"
    assert manual == []


def test_c08_same_line_sibling_statements_preserved():
    """DS 反例：同一行多个语句，只能移除 UART0 那个 pinMode，LED 初始化必须保留。"""
    code = "pinMode(PIN_TX, OUTPUT); pinMode(LED_PIN, OUTPUT);\n"
    parsed = {"chip": "esp8266"}
    # 让 PIN_TX 解析为 1、LED_PIN 解析为 2
    code = ("const int PIN_TX = 1;\nconst int LED_PIN = 2;\n" + code)
    rendered, patches, _ = codefix._apply_round(
        code, parsed,
        _hits(("C08", "对 UART0 串口脚做了 GPIO 操作：pinMode(1)")))
    assert "pinMode(LED_PIN, OUTPUT)" in rendered
    assert "pinMode(PIN_TX, OUTPUT)" in rendered  # 原文保留在块注释里
    # 生效代码中 LED 调用仍可执行（不在块注释内）；被注释的 PIN_TX 调用整体移除
    active = __import__("re").sub(r"/\*.*?\*/", " ", rendered, flags=__import__("re").S)
    assert "pinMode(LED_PIN, OUTPUT)" in active
    assert "pinMode(PIN_TX" not in active


def test_softserial_blocks_c06_remap_and_goes_manual():
    """DS 反例：SoftwareSerial 引用的 RX/TX 常量不得自动改到硬件 UART0。"""
    parsed = advice_sweep._load_case("case3")["parsed"]
    code = (
        "#define PIN_RX 0\n"
        "#define PIN_TX 2\n"
        "SoftwareSerial espSerial(PIN_RX, PIN_TX);\n"
        "void setup(){ espSerial.begin(9600); }\n"
    )
    out = codefix.fix_code(
        code, parsed,
        hits=_hits(("C06", "引脚 GPIO0 不在网表允许引脚 ['1', '2', '3', 'RX', 'TX'] 中")))
    assert out["patch_count"] == 0
    assert out["manual_review_count"] == 1
    assert "SoftwareSerial" in out["manual_review"][0]["reason"]
    assert "#define PIN_RX 0" in out["patched_code"]


def test_user_defined_gpio_macro_not_replaced():
    """代码自己 #define GPIO2 5 时，C04/C05 不得再把 GPIO2 当未定义宏替换。"""
    code = "#define GPIO2 5\npinMode(GPIO2, OUTPUT);\n"
    rendered, patches, _ = codefix._apply_round(
        code, {"chip": "esp8266"},
        _hits(("C05", "把 GPIO2 当脚号直接用（内核未定义该宏，实测编译失败），应写 2")))
    assert rendered == code
    assert patches == []


def test_no_patches_without_error_hits():
    out = codefix.fix_code("int x = 1;\n", {"chip": "esp32s3"}, hits=[])
    assert out["patch_count"] == 0
    assert out["patches"] == []
    assert out["verification_scope"] == "static_only"


@pytest.mark.parametrize("case,provider,expect_pass", [
    ("case1", "qwen", True),
    ("case2", "zhipu", True),
    ("case3", "qwen", True),
    # case3-zhipu 用 SoftwareSerial 占用 RX/TX：安全闸拒绝自动改值，转人工复核，
    # 不允许为了 4/4 把软串口挪到硬件 UART0（DS 对抗评审反例）。
    ("case3", "zhipu", False),
])
def test_real_failing_samples_behavior(case, provider, expect_pass):
    """真实存量样本：能安全自动修的必须转 PASS；不安全的必须转 manual_review。"""
    meta = advice_sweep._load_case(case)
    path = ROOT / ("generated_%s_%s.ino" % (case, provider))
    code = io.open(path, encoding="utf-8", errors="replace").read()
    out = codefix.fix_code(code, meta["parsed"])
    assert out["verification_scope"] == "static_only"
    assert out["after_static_ok"] is expect_pass
    if expect_pass:
        assert out["patch_count"] > 0
        assert out["after_error_count"] == 0
        assert out["residual_errors"] == []
        assert out["manual_review_count"] == 0
    else:
        assert out["manual_review_count"] >= 1
        assert any("SoftwareSerial" in m["reason"] for m in out["manual_review"])
        assert out["after_error_count"] >= 1
    # 补丁不得改动磁盘原文件
    assert io.open(path, encoding="utf-8", errors="replace").read() == code
