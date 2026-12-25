# -*- coding: utf-8 -*-
"""给「修复守门真的会拦吗」出一份可复现的确定性证据（不调模型、不联网）。

    python tools/guard_demo.py          # 写 docs/guard_evidence.txt

做法：拿**真实模型产物**当修复前的稿子，构造三种「修复稿」，喂给
`pinpilot.repair.guard_repair`，看它放不放行：

  A 删掉一个与报错无关的 `#define`（符号级）     基底 generated_case1_qwen.ino
  B 函数还在，但引脚实参被悄悄换号（实参级）     基底 generated_case2_qwen.ino
  C 只改报错真正指向的符号（正当修复，应放行）   基底 generated_case1_qwen.ino

这是**构造样例**，不是模型真实修复过程；真实修复过程的记录点在
`pinpilot/repair.py:run_with_repair()` 的 `rounds[i].guard` 字段。
"""

import os
import re
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pinpilot.repair import DiagError, guard_repair  # noqa: E402

OUT = os.path.join(ROOT, "docs", "guard_evidence.txt")


def read(name):
    with open(os.path.join(ROOT, name), encoding="utf-8") as fh:
        text = fh.read()
    return text, len(text.splitlines())


def main():
    c1, n1 = read("generated_case1_qwen.ino")
    c2, n2 = read("generated_case2_qwen.ino")

    # A：整行删掉 #define LED_PIN ...（真实踩过的坑就是"修好报错顺手把没报错的功能删了"）
    a_code = re.sub(r"^#define\s+LED_PIN\b.*\n", "", c1, flags=re.M)

    # B：函数名不变，引脚实参从 LED_PIN 换成 WIFI_STATUS_PIN
    b_code = c2.replace("digitalWrite(LED_PIN, LOW)", "digitalWrite(WIFI_STATUS_PIN, LOW)", 1)

    # C：报错指向 LED_PIN，修复只把它的值改对
    c_code = re.sub(r"^#define\s+LED_PIN\b.*$", "#define LED_PIN 21", c1, flags=re.M)
    diag = [DiagError(stage="compile", code="undeclared", file="case_qwen.ino", line=3,
                      col=1, snippet="#define LED_PIN GPIO21",
                      message="'GPIO21' was not declared in this scope; did you mean 'LED_PIN'?")]

    rows = [
        ("A", c1, n1, a_code, [], "拦下", "删掉与报错无关的 #define（符号级）"),
        ("B", c2, n2, b_code, [], "拦下", "函数还在、引脚实参被换号（实参级）"),
        ("C", c1, n1, c_code, diag, "放行", "只改报错指向的那个符号（正当修复）"),
    ]

    lines = ["修复守门（guard_repair）确定性自检", "=" * 66, ""]
    bad = 0
    for tag, before, n_before, after, diags, expect, desc in rows:
        gate = guard_repair(before, after, diags)
        verdict = "放行" if gate["ok"] else "拦下"
        if verdict != expect:
            bad += 1
        lines.append(f"[{tag}] {desc}")
        lines.append(f"     期望 {expect} → 实际 {verdict}"
                     f"{'' if verdict == expect else '   <<< 不符合预期'}")
        lines.append(f"     lost={gate['lost'] or '[]'}")
        lines.append(f"     kept={gate['kept']}  total={gate['total']}")
        lines.append("")

    lines.append(f"结论：{len(rows) - bad}/{len(rows)} 符合预期。")
    lines.append("")
    lines.append("说明：")
    lines.append("  1. 本文件由 tools/guard_demo.py 生成，可随时重跑复现（不调模型、不联网）。")
    lines.append("  2. 真实修复轮次的守门结果记录在 run_with_repair() 的 rounds[i].guard；")
    lines.append("     当前 runs/ 存档是解析/上板类，不含 fix 轮次，故这里用确定性样例给证据，")
    lines.append("     另有 tests/test_repair_guard.py（10 条）在离线回归里覆盖同一逻辑。")
    lines.append("  3. 守门只做符号级与实参级，不做语义级：控制流/时序改坏仍靠编译与串口回读兜底。")

    text = "\n".join(lines) + "\n"
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    with open(OUT, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    print(text)


if __name__ == "__main__":
    main()
