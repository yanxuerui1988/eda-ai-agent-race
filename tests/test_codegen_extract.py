"""codegen 代码块提取：围栏剥离与前导噪声截断的离线守护测试。

参赛话题: #嘉立创EDA AI生态热身赛
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pinpilot.codegen import CodeGenerator


def test_extract_strips_fence():
    raw = (
        "```cpp\n"
        "#include <Arduino.h>\n"
        "#define LED 2\n"
        "void setup() { Serial.println(\"PINPilot_OK\"); }\n"
        "void loop() {}\n"
        "```"
    )
    code = CodeGenerator._extract_code(raw)
    assert "```" not in code
    assert code.splitlines()[0] == "#include <Arduino.h>"
    assert "PINPilot_OK" in code


def test_extract_plain_code_without_fence():
    raw = "#include <Arduino.h>\nvoid setup() {}\n"
    code = CodeGenerator._extract_code(raw)
    assert code == raw.strip() + "\n"
