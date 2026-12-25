# -*- coding: utf-8 -*-
"""多厂商功能等价性对照工具（tools/provider_equiv_diff.py）的离线回归。

不调 API：只校验解析/统计口径本身。产物是 docs/provider_equiv.json，
由 `python tools/provider_equiv_diff.py` 用已落盘的 15 份生成代码算出来。
"""

import importlib.util
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "provider_equiv_diff.py")


def _load():
    spec = importlib.util.spec_from_file_location("provider_equiv_diff", TOOL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_tool_loads_and_cases_declared():
    mod = _load()
    assert set(mod.CASES) == {"case1", "case2", "case3"}
    assert mod.PROVIDERS == ["deepseek", "qwen", "zhipu", "siliconflow", "moonshot"]


def test_analyse_counts_pins_and_static():
    mod = _load()
    meta = {"allowed": {15, 41}, "goal": [15], "chip": "esp32s3",
            "pins": 2, "parsed": {"chip": "esp32s3",
                                  "pinmux": [{"chip_pin": "GPIO15"}, {"chip_pin": "GPIO41"}]}}
    code = ("#define LED_PIN 15\nconst int BTN_PIN = 4;\n"
            "void setup(){ pinMode(BTN_PIN, INPUT); Serial.begin(115200);\n"
            "Serial.println(\"PINPilot_OK\"); }\nvoid loop(){}\n")
    item = mod.analyse(code, meta, "case1")
    assert item["goal_covered"] == [15]
    assert item["hallucinated_pins"] == [4]
    assert item["static_ok"] is False        # 4 不在网表里
    assert "Serial.begin" in item["calls"]
