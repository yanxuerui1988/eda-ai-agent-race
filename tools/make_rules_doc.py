# -*- coding: utf-8 -*-
"""生成 docs/规则库.md —— 从 pinpilot/rules.py 的规则表直接渲染，避免文档与代码漂移。

用法：
    python tools/make_rules_doc.py
"""

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pinpilot import rules  # noqa: E402


def render() -> str:
    cat = rules.catalog()
    n_err = sum(1 for c in cat if c["level"] == "error")
    n_warn = sum(1 for c in cat if c["level"] == "warn")
    lines = [
        "# PinPilot 静态规则库",
        "",
        "> 代码：`pinpilot/rules.py`（唯一来源，本文件由 `python tools/make_rules_doc.py` 生成）",
        "> 接入点：`Verifier.static_check()` → `rules.evaluate(code, parsed)`",
        "",
        f"**共 {len(cat)} 条**：`error` 阻断 {n_err} 条，`warn` 提示 {n_warn} 条；"
        "分三块：代码约定（C）· 网表/芯片手册（N）· 代码×网表交叉（X）。",
        "",
        "## 怎么读",
        "",
        "- **error（阻断）**：命中即 `static` 阶段判 FAIL，进入结构化错误回灌（或直接拒交付）。",
        "- **warn（提示）**：不阻断，写进 `warnings`，在控制台日志以 `[提示]` 输出，"
        "并在体检报告 `docs/report_*.html` 里以黄色列表呈现。",
        "- 每条规则的**依据**都可追溯：芯片手册 `pinpilot/datasheets/*.json`、"
        "编译器实测 `docs/compile_case*.json`、Arduino 内核行为，或本项目生成 prompt 的硬约束。",
        "- 只做确定性规则（正则 + 查表），**不做语义分析**：控制流/时序被改坏这类错，靠编译与串口回读兜底。",
        "",
        "## 当前口径（2026-12-25，规则库落地后复跑）",
        "",
        "- 15 份多厂商产物复评：**11/15 PASS**（与规则库落地前一致，未因新规则放宽或收紧口径）；",
        "- 新增一条真命中：`zhipu case3` 旧规则只报「GPIO0 不在网表」，规则库的 **C08** 又抓出 "
        "`pinMode(1)` 把 UART0 的 TX 当普通 IO（该组原本已是 FAIL，PASS 数不变）；",
        "- `X01` 在 5 家 case1 产物上全部命中「网表 WS2812 脚 GPIO15 未在代码里出现」——"
        "即多厂商实测里那个「case1 五家都没用 GPIO15」，现在由规则自动抓出（warn 级，不改变 PASS 口径）。",
        "",
        "## 规则表",
        "",
        "| 编号 | 级别 | 范围 | 规则 | 依据 |",
        "|---|---|---|---|---|",
    ]
    for c in cat:
        lvl = "error" if c["level"] == "error" else "warn"
        lines.append(f"| {c['id']} | {lvl} | {c['scope']} | {c['name']} | {c['source']} |")
    lines += [
        "",
        "## 复现",
        "",
        "```bash",
        "# 规则库全量单测（逐条正例 + 目录/文档同步）",
        "PINPILOT_MOCK=1 python -m pytest tests/test_rules_library.py -q",
        "# 多厂商产物复评（离线，不调 API、不接板子）",
        "python tools/provider_equiv_diff.py --print",
        "# 重新生成本文件",
        "python tools/make_rules_doc.py",
        "```",
        "",
        "## 边界（不美化）",
        "",
        "- 规则库是**静态**约束：能拦下编不过、脚不在网表、方向冲突、串口脚被占、延时超窗这类确定性错误；",
        "- 拦不住语义级改动（改 `if` 条件、删 `delay` 节奏、改 PWM 占空比、删掉未报错的外设逻辑）——"
        "后一类由 `repair.guard_repair` 的符号级 + 实参级守门、编译与串口回读负责；",
        "- `X01` 只做提示：模型用别的方式实现功能（例如不经过网表那根脚）也会命中，需要人看一眼。",
        "",
    ]
    return "\n".join(lines)


def main():
    try:                                   # Windows 控制台/CI 默认 cp1252，打印中文会抛 UnicodeEncodeError
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    out = os.path.join(ROOT, "docs", "规则库.md")
    text = render()
    if "--check" in sys.argv[1:]:
        # 只核对不写盘：CI / 本地自检用（docs/规则库.md 必须与 rules.py 渲染结果逐字一致）
        cur = ""
        if os.path.exists(out):
            with open(out, encoding="utf-8", newline="") as fh:
                cur = fh.read().replace("\r\n", "\n")
        if cur != text:
            print("FAIL: docs/规则库.md 与 pinpilot/rules.py 不一致；请运行 python tools/make_rules_doc.py 重新生成")
            return 1
        print(f"OK: docs/规则库.md 与 pinpilot/rules.py 一致（{len(rules.catalog())} 条规则）")
        return 0
    with open(out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(text)
    print(f"写出 {os.path.relpath(out, ROOT)}（{len(rules.catalog())} 条规则）")
    return 0


if __name__ == "__main__":
    sys.exit(main())