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
            f"请生成完整可编译的 Arduino/ESP-IDF 固件代码。"
        )

    def generate(self, parsed: Dict[str, Any], goal: str) -> str:
        prompt = self.build_prompt(parsed, goal)
        raw = self.provider.generate(prompt, parsed["chip"])
        return self._extract_code(raw)

    @staticmethod
    def _extract_code(raw: str) -> str:
        """从模型回复中提取代码块；无代码块时返回原文。"""
        match = re.search(r"```(?:c|cpp|arduino)?\s*(.*?)```", raw, re.DOTALL)
        if match:
            return match.group(1).strip() + "\n"
        return raw.strip() + "\n"

    @staticmethod
    def save(code: str, path: str) -> None:
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(code)
