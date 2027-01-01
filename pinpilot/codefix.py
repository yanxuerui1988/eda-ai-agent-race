# -*- coding: utf-8 -*-
"""codefix.py — 对生成代码做**高置信、可审计**的最小补丁（静态层）

为什么需要它：
    ``advisor.py`` 解决的是网表层的引脚冲突（换哪只脚），但 advice_sweep 实测发现
    存量失败样本的问题在**生成代码层**：把 ``GPIO2`` 当内核宏、标记没加引号、
    把 UART0 脚当普通 IO、给 ESP-01 的 RX 错配 GPIO0。本模块只做规则命中后
    **确定性的字面量级补丁**，每条补丁都带规则编号、行号、before/after 与理由，
    并在打完后由 ``Verifier.static_check`` 重新判定；不做语义重写、不假装编译通过。

安全闸（DeepSeek 对抗评审 + 主控裁决，2027-01-01 第三十一轮）：
    * C06 改 RX/TX 常量前，若该常量被 ``SoftwareSerial(...)`` 构造引用，**不自动改**：
      软串口自定义脚被挪到硬件 UART0 会破坏功能，转 ``manual_review`` 人工判定；
    * C08 只把**具体的那一个** ``pinMode(...)`` 调用替换成块注释，同行其他语句保留
      （旧实现整行注释会误删同行 LED 初始化等语句）；
    * C04/C05 若代码自己 ``#define GPIO<n> ...`` 定义了该宏，则不替换。

边界：
    * 只处理 C03 / C04 / C05 / C06 / C08 五类有明确改法的 error；
    * 字符串字面量与注释里的同名文本一律不动（先做掩码再匹配）；
    * 补丁是「建议 + 可应用副本」，不直接覆盖磁盘上的生成文件；
    * 复验仍为 static_only：未编译、未上板。
"""

from __future__ import annotations

import bisect
import re
from typing import Any, Dict, List, Optional, Tuple

from . import rules
from .verifier import Verifier

# 各芯片 UART0 的固定脚（用于 C06：RX/TX 宏错配时给确定性目标）
_UART0_NUMERIC = {
    "esp8266": {"RX": 3, "TX": 1},
    "esp01": {"RX": 3, "TX": 1},
    "esp32": {"RX": 3, "TX": 1},
    "esp32s3": {"RX": 44, "TX": 43},
}

_GPIO_TOKEN_RE = re.compile(r"\bGPIO\s*(\d+)\b")
_MARKER_RE = re.compile(r"\bPINPilot_OK(?::[A-Za-z0-9_]+)?\b")
_PINMODE_CALL_RE = re.compile(
    r"pinMode\s*\(\s*([A-Za-z_]\w*|\d+)\s*,[^()]*\)", re.I)
_CONST_RE = re.compile(
    r"^\s*(?:const\s+(?:int|uint8_t|byte|char)\s+|#\s*define\s+)"
    r"([A-Za-z_]\w*)\s*=?\s*(\d+)\b", re.M)
_GPIO_DEFINE_RE = re.compile(r"^\s*#\s*define\s+GPIO(\d+)\b", re.M)
_SOFT_SERIAL_RE = re.compile(r"SoftwareSerial\s+\w+\s*\(([^;)]*)\)", re.I)
_C06_PIN_RE = re.compile(r"引脚\s*GPIO(\d+)\s*不在网表允许引脚")
_C08_PIN_RE = re.compile(r"pinMode\((\d+)\)")


def _mask(code: str) -> str:
    """把字符串/字符字面量与注释内容替换为空格（保留换行与列位置）。"""
    out = list(code)
    i, n = 0, len(code)
    state = "code"
    while i < n:
        c = code[i]
        nxt = code[i + 1] if i + 1 < n else ""
        if state == "code":
            if c == "/" and nxt == "/":
                out[i] = out[i + 1] = " "; i += 2; state = "line_comment"; continue
            if c == "/" and nxt == "*":
                out[i] = out[i + 1] = " "; i += 2; state = "block_comment"; continue
            if c == '"':
                out[i] = " "; i += 1; state = "dq"; continue
            if c == "'":
                out[i] = " "; i += 1; state = "sq"; continue
            i += 1; continue
        if state == "line_comment":
            if c == "\n":
                state = "code"
            else:
                out[i] = " "
            i += 1; continue
        if state == "block_comment":
            if c == "*" and nxt == "/":
                out[i] = out[i + 1] = " "; i += 2; state = "code"; continue
            if c != "\n":
                out[i] = " "
            i += 1; continue
        if state in ("dq", "sq"):
            quote = '"' if state == "dq" else "'"
            if c == "\\":
                if i + 1 < n and code[i + 1] != "\n":
                    out[i] = out[i + 1] = " "; i += 2; continue
            if c == quote:
                out[i] = " "; i += 1; state = "code"; continue
            if c != "\n":
                out[i] = " "
            i += 1; continue
    return "".join(out)


def _const_map(masked: str) -> Dict[str, int]:
    consts: Dict[str, int] = {}
    for m in _CONST_RE.finditer(masked):
        consts.setdefault(m.group(1), int(m.group(2)))
    return consts


def _uart_pin(chip: str, direction: str) -> Optional[int]:
    table = _UART0_NUMERIC.get((chip or "").lower())
    return table.get(direction.upper()) if table else None


def _soft_serial_args(masked: str) -> set:
    """收集 SoftwareSerial(...) 构造里出现的标识符/数字（这些脚是软串口自定义脚）。"""
    args: set = set()
    for m in _SOFT_SERIAL_RE.finditer(masked):
        for tok in re.findall(r"[A-Za-z_]\w*|\d+", m.group(1)):
            args.add(tok)
    return args


def _plan(code: str, parsed: Dict[str, Any], hits: List[Dict[str, Any]]
          ) -> Tuple[Dict[int, List[Tuple[int, int, str, str, str, str]]],
                     List[Dict[str, Any]]]:
    """返回行内替换计划与人工复核项。

    edits[行号0基] = [(col_s, col_e, repl, rule, reason, snippet_before)]
    """
    chip = str(parsed.get("chip") or "")
    masked = _mask(code)
    line_starts = [0]
    for ln in code.splitlines(keepends=True)[:-1]:
        line_starts.append(line_starts[-1] + len(ln))
    consts = _const_map(masked)
    defined_gpio = {int(x) for x in _GPIO_DEFINE_RE.findall(masked)}
    soft_args = _soft_serial_args(masked)
    edits: Dict[int, List[Tuple[int, int, str, str, str, str]]] = {}
    manual: List[Dict[str, Any]] = []

    def li_of(pos: int) -> int:
        return bisect.bisect_right(line_starts, pos) - 1

    def add(li: int, s: int, e: int, repl: str, rid: str, reason: str,
            snippet: str) -> None:
        edits.setdefault(li, []).append((s, e, repl, rid, reason, snippet))

    for hit in hits or []:
        if hit.get("level") != "error":
            continue
        rid = hit.get("id") or ""
        msg = str(hit.get("msg") or "")

        if rid in ("C04", "C05"):
            # 错误原文会点名具体脚（如「GPIO21 未定义」）；只改被点名的 token，
            # 避免同一轮 C04/C05 对同一处重复出补丁。
            msg_pins = {int(x) for x in re.findall(r"GPIO\s*(\d+)", msg)}
            for m in _GPIO_TOKEN_RE.finditer(masked):
                num = int(m.group(1))
                if msg_pins and num not in msg_pins:
                    continue
                if num in defined_gpio:
                    # 代码自己 #define GPIO<n>，该宏已定义，不是内核宏误用
                    continue
                li = li_of(m.start())
                ls = line_starts[li]
                add(li, m.start() - ls, m.end() - ls, m.group(1), rid,
                    "Arduino 脚参数必须是数字：GPIO%s → %s（内核未定义该宏）"
                    % (m.group(1), m.group(1)), m.group(0))

        elif rid == "C03":
            for m in _MARKER_RE.finditer(masked):
                li = li_of(m.start())
                ls = line_starts[li]
                add(li, m.start() - ls, m.end() - ls, '"%s"' % m.group(0), "C03",
                    "PINPilot_OK 必须写在字符串字面量里，否则编译失败", m.group(0))

        elif rid == "C06":
            m = _C06_PIN_RE.search(msg)
            if not m:
                continue
            bad = int(m.group(1))
            for name, val in consts.items():
                if val != bad:
                    continue
                upper = name.upper()
                direction = "RX" if "RX" in upper else ("TX" if "TX" in upper else "")
                if not direction:
                    continue
                # 安全闸：SoftwareSerial 构造在用这个常量 → 不能挪到硬件 UART0
                if name in soft_args or str(bad) in soft_args:
                    li = li_of(m.start())
                    manual.append({
                        "rule": "C06", "line": li + 1,
                        "reason": "%s=%d 被 SoftwareSerial 构造引用：软串口自定义脚，"
                                  "自动改值会把它挪到硬件 UART0 脚并破坏串口功能，"
                                  "需人工判定串口架构（保留/改接/移除 SoftwareSerial）"
                                  % (name, bad)})
                    continue
                target = _uart_pin(chip, direction)
                if target is None or target == bad:
                    continue
                dm = re.search(
                    r"^(\s*(?:const\s+(?:int|uint8_t|byte|char)\s+|#\s*define\s+)"
                    + re.escape(name) + r"\s*=?\s*)(" + str(bad) + r")\b",
                    masked, re.M)
                if not dm:
                    continue
                li = li_of(dm.start(2))
                ls = line_starts[li]
                add(li, dm.start(2) - ls, dm.end(2) - ls, str(target), "C06",
                    "%s 错配 GPIO%d：按 %s 芯片 UART0 %s 改为 GPIO%d（网表 %s 行）"
                    % (name, bad, chip or "?", direction, target, direction),
                    dm.group(2))

        elif rid == "C08":
            m = _C08_PIN_RE.search(msg)
            if not m:
                continue
            bad = int(m.group(1))
            # 只替换解析后实参为 bad 的那一个 pinMode(...) 调用（同行其他语句保留）
            for pm in _PINMODE_CALL_RE.finditer(masked):
                arg = pm.group(1)
                resolved = int(arg) if arg.isdigit() else consts.get(arg)
                if resolved != bad:
                    continue
                li = li_of(pm.start())
                ls = line_starts[li]
                call = pm.group(0)
                repl = ("/* [PinPilot 自动补丁 · C08] %s 操作 UART0 串口脚，"
                        "已移除该调用；如需 GPIO 请改接其他脚 */" % call)
                add(li, pm.start() - ls, pm.end() - ls, repl, "C08",
                    "pinMode(%s) 操作了 UART0 串口脚，会让串口回读拿不到 PINPilot_OK；"
                    "仅移除该调用，同行其他语句保留" % arg, call)

    return edits, manual


def _apply_round(code: str, parsed: Dict[str, Any],
                 hits: List[Dict[str, Any]]
                 ) -> Tuple[str, List[Dict[str, Any]], List[Dict[str, Any]]]:
    """执行一轮补丁（行号基于本轮代码；所有变换均为单行内替换，不增删行）。"""
    edits, manual = _plan(code, parsed, hits)
    lines = code.splitlines(keepends=True)
    patches: List[Dict[str, Any]] = []

    for li, group in sorted(edits.items()):
        original = lines[li]
        body = original.rstrip("\r\n")
        # 先记录每条补丁的精确片段，再按列倒序应用
        records = []
        for s, e, repl, rid, reason, snippet in group:
            records.append((s, e, repl, rid, reason, snippet))
        for s, e, repl, rid, reason, snippet in sorted(records, key=lambda x: x[0],
                                                       reverse=True):
            body = body[:s] + repl + body[e:]
        nl = "\r\n" if original.endswith("\r\n") else ("\n" if original.endswith("\n") else "")
        lines[li] = body + nl
        for s, e, repl, rid, reason, snippet in sorted(records, key=lambda x: x[0]):
            patches.append({"rule": rid, "line": li + 1,
                             "before": snippet[:160],
                             "after": repl.strip()[:200], "reason": reason})

    patches.sort(key=lambda p: (p["line"], p["rule"]))
    return "".join(lines), patches, manual


def fix_code(code: str, parsed: Dict[str, Any],
             hits: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """生成补丁、应用并立即静态复验；不覆盖磁盘文件。

    补丁可能产生新的规则命中（例如 C06 把 RX 从 GPIO0 改到 GPIO3 后，原本被
    宏值掩盖的 C08 才暴露），因此按「复验 → 再补」迭代到稳定或无新补丁，最多 4 轮。
    """
    current = code
    all_patches: List[Dict[str, Any]] = []
    all_manual: Dict[Tuple[str, int, str], Dict[str, Any]] = {}
    result = None
    for _round in range(4):
        if hits is not None and _round == 0:
            round_hits = hits
        else:
            report = rules.evaluate(current, parsed)
            round_hits = report.get("hits") or []
        current, patches, manual = _apply_round(current, parsed, round_hits)
        for item in manual:
            all_manual[(item["rule"], item["line"], item["reason"])] = item
        if not patches:
            break
        all_patches.extend(patches)
        result = Verifier().static_check(current, parsed)
        if result.ok:
            break

    if result is None:
        result = Verifier().static_check(current, parsed)

    for i, p in enumerate(all_patches, 1):
        p["seq"] = i
    manual_list = sorted(all_manual.values(), key=lambda m: (m["line"], m["rule"]))
    return {
        "patch_count": len(all_patches),
        "patches": all_patches,
        "manual_review": manual_list,
        "manual_review_count": len(manual_list),
        "after_static_ok": bool(result.ok),
        "after_error_count": len(result.errors or []),
        "residual_errors": [str(e) for e in (result.errors or [])],
        "patched_code": current,
        "verification_scope": "static_only",
    }
