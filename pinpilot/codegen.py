"""codegen.py — BSP / 驱动代码生成

职责：
    1. 把引脚复用表 + 用户需求组织成生成 prompt；
    2. 调用 LLM 生成代码；
    3. 提取代码块并保存为 .ino / .c 文件。
"""

from __future__ import annotations

import re
from typing import Any, Dict

from . import datasheet, llm


class CodeGenerator:
    """把 pinmux 结果转成固件代码。"""

    def __init__(self, model: str = "deepseek"):
        self.provider = llm.get_provider(model)

    # 各芯片/功能对应的固定验证标记 TAG（与测试断言保持一致）
    _OK_TAG = {
        "esp32s3": "GPIO", "esp32": "GPIO",
        "esp8266": "WIFI", "esp01": "AT",
    }

    def build_prompt(self, parsed: Dict[str, Any], goal: str) -> str:
        chip = parsed["chip"]
        tag = self._OK_TAG.get(chip, "PIN")
        lines = "\n".join(
            f"- 网络 {p['net']}: 芯片引脚 {p['chip_pin']} "
            f"({p['function']}, {p['direction']})"
            + (f" → 外设 {p['peripheral']}（{p['peripheral_model']}）"
               if p.get("peripheral") else "")
            for p in parsed["pinmux"]
        )
        sheet_block = datasheet.prompt_block(chip, parsed["pinmux"])
        return (
            f"目标芯片: {chip}\n"
            f"用户需求: {goal}\n"
            f"以下是从嘉立创 EDA 工程网表解析出的引脚复用表（必须严格使用其中引脚）:\n"
            f"{lines}\n"
            + (f"{sheet_block}\n" if sheet_block else "")
            + f"请生成完整可编译的 Arduino 框架固件代码，遵守：\n"
            f"1. 输出引脚用 pinMode(pin, OUTPUT) + digitalWrite；输入引脚用 "
            f"pinMode(pin, INPUT_PULLUP) + digitalRead；不要混用 ESP-IDF 原生 "
            f"gpio_set_level/gpio_set_direction 等函数。\n"
            f"2. 引脚名为 TX/RX 的 UART 引脚走硬件串口 Serial，不要对其 pinMode，"
            f"也不要把它们换算成 GPIO 编号。\n"
            f"3. 只有当引脚功能确为 I2C/SPI 等通信总线时，才使用对应库并显式 "
            f"#include <Wire.h>（或 SPI.h）；网表未给出外设器件或地址时，不要臆造"
            f"总线初始化。\n"
            f"4. 用到的每个标准库都必须在文件顶部显式 #include；代码自包含、可直接编译。\n"
            f"5. setup() 内完成初始化并 Serial.println 打印固定标记 "
            f"PINPilot_OK:{tag}（使用这个 TAG，不要改成别的）；loop() 内实现需求逻辑。"
            f"只输出代码，不要解释。"
        )

    def generate(self, parsed: Dict[str, Any], goal: str) -> str:
        prompt = self.build_prompt(parsed, goal)
        raw = self.provider.generate(prompt, parsed["chip"])
        return self._extract_code(raw)

    def generate_raw(self, prompt: str, chip: str = "") -> str:
        """用现成 prompt 生成（结构化错误回灌时复用同一条模型通路）。"""
        raw = self.provider.generate(prompt, chip or "esp32")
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
