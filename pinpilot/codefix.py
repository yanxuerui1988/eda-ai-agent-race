# -*- coding: utf-8 -*-
"""codefix.py — 对生成代码做**高置信、可审计**的最小补丁（静态层）

为什么需要它：
    ``advisor.py`` 解决的是网表层的引脚冲突（换哪只脚），但 advice_sweep 实测发现
    存量失败样本的问题在**生成代码层**：把 ``GPIO2`` 当内核宏、标记没加引号、
    把 UART0 脚当普通 IO、给 ESP-01 的 RX 错配 GPIO0。本模块只做规则命中后
    **确定性的字面量级补丁**，每条补丁都带规则编号、行号、before/after 与理由，
    并在打完后由 ``Verifier.static_check`` 重新判定；不做语义重写、不假装编译通过。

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
_PINMODE_RE = re.compile(r"pinMode\s*\(\s*([A-Za-z_]\w*|\d+)\s*,", re.I)
_CONST_RE = re.compile(
    r"^\s*(?:const\s+(?:int|uint8_t|byte|char)\s+|#\s*define\s+)"
    r"([A-Za-z_]\w*)\s*=?\s*(\d+)\b", re.M)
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


def _plan(code: str, parsed: Dict[str, Any], hits: List[Dict[str, Any]]
          ) -> Tuple[Dict[int, List[Tuple[int, int, str, str, str]]],
                     Dict[int, Tuple[str, str]]]:
    """返回行内替换计划 {行号0基: [(col_s,col_e,repl,rule,reason)]} 与整行注释计划。"""
    chip = str(parsed.get("chip") or "")
    masked = _mask(code)
    line_starts = [0]
    for ln in code.splitlines(keepends=True)[:-1]:
        line_starts.append(line_starts[-1] + len(ln))
    consts = _const_map(masked)
    edits: Dict[int, List[Tuple[int, int, str, str, str]]] = {}
    comments: Dict[int, Tuple[str, str]] = {}

    def li_of(pos: int) -> int:
        return bisect.bisect_right(line_starts, pos) - 1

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
                if msg_pins and int(m.group(1)) not in msg_pins:
                    continue
                li = li_of(m.start())
                ls = line_starts[li]
                edits.setdefault(li, []).append((
                    m.start() - ls, m.end() - ls, m.group(1), rid,
                    "Arduino 脚参数必须是数字：GPIO%s → %s（内核未定义该宏）"
                    % (m.group(1), m.group(1))))

        elif rid == "C03":
            for m in _MARKER_RE.finditer(masked):
                li = li_of(m.start())
                ls = line_starts[li]
                edits.setdefault(li, []).append((
                    m.start() - ls, m.end() - ls, '"%s"' % m.group(0), "C03",
                    "PINPilot_OK 必须写在字符串字面量里，否则编译失败"))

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
                edits.setdefault(li, []).append((
                    dm.start(2) - ls, dm.end(2) - ls, str(target), "C06",
                    "%s 错配 GPIO%d：按 %s 芯片 UART0 %s 改为 GPIO%d（网表 %s 行）"
                    % (name, bad, chip or "?", direction, target, direction)))

        elif rid == "C08":
            m = _C08_PIN_RE.search(msg)
            if not m:
                continue
            bad = int(m.group(1))
            for pm in _PINMODE_RE.finditer(masked):
                arg = pm.group(1)
                resolved = int(arg) if arg.isdigit() else consts.get(arg)
                if resolved != bad:
                    continue
                li = li_of(pm.start())
                comments[li] = (
                    "C08",
                    "pinMode(%d) 操作了 UART0 串口脚，会让串口回读拿不到 PINPilot_OK；"
                    "注释该行，如需 GPIO 请改接其他脚" % bad)

    return edits, comments


def _apply_round(code: str, parsed: Dict[str, Any],
                 hits: List[Dict[str, Any]]) -> Tuple[str, List[Dict[str, Any]]]:
    """执行一轮补丁（行号基于本轮代码；所有变换均为单行内替换/整行注释，不增删行）。"""
    edits, comments = _plan(code, parsed, hits)
    lines = code.splitlines(keepends=True)
    patches: List[Dict[str, Any]] = []

    for li, group in sorted(edits.items()):
        original = lines[li]
        body = original.rstrip("\r\n")
        for s, e, repl, rid, reason in sorted(group, key=lambda x: x[0], reverse=True):
            body = body[:s] + repl + body[e:]
        nl = "\r\n" if original.endswith("\r\n") else ("\n" if original.endswith("\n") else "")
        lines[li] = body + nl
        for s, e, repl, rid, reason in sorted(group, key=lambda x: x[0]):
            patches.append({"rule": rid, "line": li + 1,
                            "before": original.strip()[:160],
                            "after": body.strip()[:160], "reason": reason})

    for li, (rid, reason) in sorted(comments.items()):
        original = lines[li]
        body = original.rstrip("\r\n")
        indent = body[:len(body) - len(body.lstrip())]
        nl = "\r\n" if original.endswith("\r\n") else ("\n" if original.endswith("\n") else "")
        lines[li] = (indent + "// [PinPilot 自动补丁 · %s] %s | 原行：%s%s"
                     % (rid, reason, body.strip(), nl))
        patches.append({"rule": rid, "line": li + 1,
                        "before": original.strip()[:160],
                        "after": lines[li].strip()[:160], "reason": reason})

    patches.sort(key=lambda p: (p["line"], p["rule"]))
    return "".join(lines), patches


def fix_code(code: str, parsed: Dict[str, Any],
             hits: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """生成补丁、应用并立即静态复验；不覆盖磁盘文件。

    补丁可能产生新的规则命中（例如 C06 把 RX 从 GPIO0 改到 GPIO3 后，原本被
    宏值掩盖的 C08 才暴露），因此按「复验 → 再补」迭代到稳定或无新补丁，最多 4 轮。
    """
    current = code
    all_patches: List[Dict[str, Any]] = []
    result = None
    for _round in range(4):
        if hits is not None and _round == 0:
            round_hits = hits
        else:
            report = rules.evaluate(current, parsed)
            round_hits = report.get("hits") or []
        current, patches = _apply_round(current, parsed, round_hits)
        if not patches:
            break
        all_patches.extend(patches)
        result = Verifier().static_check(current, parsed)
        if result.ok:
            break

    if result is None:
        result = Verifier().static_check(current, parsed)

    # 去重（同一行同一规则多轮只保留最终一条会丢过程，故保留但加 round 字段）
    for i, p in enumerate(all_patches, 1):
        p["seq"] = i
    return {
        "patch_count": len(all_patches),
        "patches": all_patches,
        "after_static_ok": bool(result.ok),
        "after_error_count": len(result.errors or []),
        "residual_errors": [str(e) for e in (result.errors or [])],
        "patched_code": current,
        "verification_scope": "static_only",
    }
