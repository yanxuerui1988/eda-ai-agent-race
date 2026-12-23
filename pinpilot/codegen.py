"""codegen.py — BSP / 驱动代码生成

职责：
    1. 把引脚复用表 + 用户需求组织成生成 prompt；
    2. 调用 LLM 生成代码；
    3. 提取代码块并保存为 .ino / .c 文件。
"""

from __future__ import annotations

import re
from typing import Any, Dict

from . import llm


class CodeGenerator:
    """把 pinmux 结果转成固件代码。"""

    def __init__(self, model: str = "deepseek"):
        self.provider = llm.get_provider(model)

    def build_prompt(self, parsed: Dict[str, Any], goal: str) -> str:
        chip = parsed["chip"]
        lines = "\n".join(
            f"- 网络 {p['net']}: 芯片引脚 {p['chip_pin']} "
            f"({p['function']}, {p['direction']})"
            for p in parsed["pinmux"]
        )
        return (
            f"目标芯片: {chip}\n"
            f"用户需求: {goal}\n"
            f"以下是从嘉立创 EDA 工程网表解析出的引脚复用表（必须严格使用其中引脚）:\n"
            f"{lines}\n"
            f"请生成完整可编译的 Arduino 框架固件代码，遵守：\n"
            f"1. 输出引脚用 pinMode(pin, OUTPUT) + digitalWrite；输入引脚用 "
            f"pinMode(pin, INPUT_PULLUP) + digitalRead；不要混用 ESP-IDF 原生 "
            f"gpio_set_level/gpio_set_direction 等函数。\n"
            f"2. 只有当引脚功能确为 I2C/SPI 等通信总线时，才使用对应库并显式 "
            f"#include <Wire.h>（或 SPI.h）；网表未给出外设器件或地址时，不要臆造"
            f"总线初始化。\n"
            f"3. 用到的每个标准库都必须在文件顶部显式 #include；代码自包含、可直接编译。\n"
            f"4. setup() 内完成初始化并 Serial.println 打印 PINPilot_OK 标记，"
            f"loop() 内实现需求逻辑。只输出代码，不要解释。"
        )

    def generate(self, parsed: Dict[str, Any], goal: str) -> str:
        prompt = self.build_prompt(parsed, goal)
        raw = self.provider.generate(prompt, parsed["chip"])
        return self._extract_code(raw)

    # 可作为 C/Arduino 固件起始的行首 token（用于截断模型偶发的前导噪声）
    _LEADING_CODE_START = re.compile(
        r"^\s*(#include|#define|#pragma|#if|#ifdef|#ifndef|#endif|"
        r"//|/\*|void|int|char|bool|static|const|typedef|struct|enum|"
        r"extern|uint8_t|uint16_t|uint32_t|size_t|float|double|"
        r"unsigned|signed|long|short)\b",
        re.MULTILINE,
    )

    @staticmethod
    def _strip_leading_noise(body: str) -> str:
        """定位首个代码起始行，截断之前的零散噪声字符（模型偶发前导标记）。"""
        match = CodeGenerator._LEADING_CODE_START.search(body)
        if match and match.start() > 0:
            body = body[match.start():]
        return body

    @staticmethod
    def _extract_code(raw: str) -> str:
        """从模型回复中提取代码块；无代码块时返回原文。"""
        match = re.search(r"```(?:[a-zA-Z0-9_+-]+)?\s*(.*?)```", raw, re.DOTALL)
        body = match.group(1) if match else raw
        # 兜底：逐行剔除残留的代码围栏标记行（``` 开头）
        body = "\n".join(
            ln for ln in body.splitlines() if not ln.strip().startswith("```")
        )
        body = CodeGenerator._strip_leading_noise(body)
        return body.strip() + "\n"

    @staticmethod
    def save(code: str, path: str) -> None:
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(code)
