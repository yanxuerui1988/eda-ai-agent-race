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
    rendered, patches = codefix._apply_round(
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
    rendered, patches = codefix._apply_round(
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


def test_c08_comments_uart_pinmode_line():
    code = "pinMode(1, OUTPUT);\n"
    rendered, patches = codefix._apply_round(
        code, {"chip": "esp8266"},
        _hits(("C08", "对 UART0 串口脚做了 GPIO 操作：pinMode(1)")))
    assert rendered.lstrip().startswith("//")
    assert "C08" in rendered and "pinMode(1, OUTPUT)" in rendered
    assert patches[0]["line"] == 1 and patches[0]["before"]


def test_no_patches_without_error_hits():
    out = codefix.fix_code("int x = 1;\n", {"chip": "esp32s3"}, hits=[])
    assert out["patch_count"] == 0
    assert out["patches"] == []
    assert out["verification_scope"] == "static_only"


@pytest.mark.parametrize("case,provider", [
    ("case1", "qwen"),
    ("case2", "zhipu"),
    ("case3", "qwen"),
    ("case3", "zhipu"),
])
def test_real_failing_samples_turn_static_pass(case, provider):
    """四个存量失败样本：补丁后必须真跑静态复验 PASS（不得只生成建议）。"""
    meta = advice_sweep._load_case(case)
    path = ROOT / ("generated_%s_%s.ino" % (case, provider))
    code = io.open(path, encoding="utf-8", errors="replace").read()
    out = codefix.fix_code(code, meta["parsed"])
    assert out["patch_count"] > 0
    assert out["after_static_ok"] is True, out["residual_errors"]
    assert out["after_error_count"] == 0
    assert out["verification_scope"] == "static_only"
    # 补丁不得改动磁盘原文件
    assert io.open(path, encoding="utf-8", errors="replace").read() == code
