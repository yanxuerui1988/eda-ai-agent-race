"""advisor.py — 引脚冲突自动整改建议（Pin Advisor）。

现状静态校验只会判负、不给出该接到哪个脚。本模块把校验从“报错”升级成
“可执行整改方案”：

    advise(netlist, chip, violations=None)
        对每条引脚类违规给出：违规脚、违规类型、原因一句话、最多 3 个推荐替代脚
        （每个候选附一句理由）；无可行候选时明确说明。
    apply_advice(netlist, advices)
        按建议生成修正后的网表副本（深拷贝，不改原文件、不改网表 schema）。
    attach_suggestions(hits, parsed)
        给 verifier / rules 的静态违规项附加 ``suggestion`` 字段。

候选排序优先级：普通可输出 GPIO（避开已占用 / 仅输入 / 固定功能 / 保留 / 不存在 /
strapping / 模组差异脚）→ 仅有 strapping 或模组差异提示的可输出 GPIO（说明理由）；
任何情况下都不会推荐已被占用的脚或不可输出的脚。
"""

from __future__ import annotations

import copy
import re
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple

from . import datasheet
from .netlist_parser import NetlistParser

# 引脚类违规类型（与 datasheet.audit 的 kind 对齐）
_PIN_KINDS = ("nonexistent", "reserved", "fixed_function",
              "input_only", "strapping", "no_adc")
_KIND_LABELS = {
    "nonexistent": "不存在引脚",
    "reserved": "保留脚被占用",
    "fixed_function": "固定功能脚被占用",
    "input_only": "仅输入脚被驱动",
    "strapping": "strapping 脚被当输出",
    "no_adc": "模拟采样脚无 ADC",
}
# 静态规则编号 → 引脚类违规类型（仅映射真正的引脚类规则）
_RULE_KIND = {
    "C08": "fixed_function", "C15": "input_only", "C16": "input_only",
    "C17": "no_adc", "N01": "nonexistent", "N02": "reserved",
    "N03": "fixed_function", "N04": "fixed_function", "N05": "input_only",
    "N06": "no_adc", "N07": "strapping",
}
_KIND_KEYWORDS = (
    ("nonexistent", ("不存在", "缺号", "没有", "编造")),
    ("reserved", ("保留给", "保留脚", "Flash/PSRAM")),
    ("fixed_function", ("U0TXD", "U0RXD", "TXD", "RXD", "UART0", "USB D", "固定功能")),
    ("input_only", ("仅输入", "不能作输出", "no internal pull")),
    ("strapping", ("strapping", "启动模式选择", "上电电平")),
    ("no_adc", ("ADC", "模拟采样")),
)
_PIN_TOKEN_RE = re.compile(r"\b(?:GPIO|IO|GPIO_NUM_)(\d+)\b|\b(A0)\b", re.I)
_PIN_CALL_RE = re.compile(
    r"\b(?:pinMode|digitalWrite|digitalRead|analogWrite|analogRead|tone)\s*\(\s*(\d+)\b", re.I)
_MAX_CANDIDATES = 3


def _sheet(chip: str) -> dict:
    return datasheet.load(chip) or {}


def _resolve_key(chip: str, raw: Any) -> str:
    """把 GPIO43 / IO43 / TX / RX 等归一成手册里的数字键。"""
    key = datasheet.pin_key(raw)
    return str((_sheet(chip).get("aliases") or {}).get(key.upper(), key))


def _pinmux_of(netlist: Dict[str, Any], chip: str) -> List[dict]:
    """网表可以是原始网表（components/nets）或已解析结果（chip/pinmux）。"""
    if not isinstance(netlist, dict):
        return []
    if "pinmux" in netlist:
        return list(netlist.get("pinmux") or [])
    try:
        return list(NetlistParser().parse(netlist, chip).get("pinmux") or [])
    except Exception:  # noqa: BLE001 — 解析失败时按空复用表处理，仍可产出建议
        return []


def _chip_of(netlist: Dict[str, Any], chip: Optional[str]) -> str:
    chip = (chip or "").strip().lower()
    if chip:
        return chip
    if isinstance(netlist, dict) and netlist.get("chip"):
        return str(netlist["chip"]).strip().lower()
    try:
        return NetlistParser().detect_chip(netlist or {})
    except Exception:  # noqa: BLE001
        return ""


def _occupied_keys(pinmux: List[dict], chip: str) -> Set[str]:
    """网表已占用的引脚键集合（含 UART 符号脚映射）。"""
    out: Set[str] = set()
    for row in pinmux:
        raw = row.get("chip_pin") or row.get("pin") or ""
        key = _resolve_key(chip, raw)
        if key:
            out.add(key)
    return out


def _all_gpio_keys(chip: str) -> List[str]:
    sheet = _sheet(chip)
    lo, hi = sheet.get("gpio_range", [0, 0])
    absent = {str(x) for x in sheet.get("absent_gpio", [])}
    return [str(n) for n in range(int(lo), int(hi) + 1) if str(n) not in absent]


def _infer_kind_from_text(text: str, pin: str, chip: str) -> Optional[str]:
    low = (text or "").lower()
    for kind, words in _KIND_KEYWORDS:
        if any(w.lower() in low for w in words):
            return kind
    c = datasheet.caps(chip, pin)
    if not c.get("known") or not c.get("exists"):
        return "nonexistent"
    if c.get("reserved"):
        return "reserved"
    if c.get("fixed"):
        return "fixed_function"
    if c.get("input_only"):
        return "input_only"
    if c.get("strapping"):
        return "strapping"
    return None


def _extract_pin(text: str, chip: str) -> str:
    m = _PIN_TOKEN_RE.search(text or "")
    if m:
        return _resolve_key(chip, m.group(1) or m.group(2) or "")
    m = _PIN_CALL_RE.search(text or "")
    return _resolve_key(chip, m.group(1)) if m else ""


def _normalize_violations(violations: Any, chip: str,
                          pinmux: List[dict]) -> List[dict]:
    """把 verifier/rules/datasheet.audit 的违规项统一成 {pin, kind, net, msg}。"""
    if violations is None:
        direction_by_pin: Dict[str, str] = {}
        for row in pinmux:
            key = _resolve_key(chip, row.get("chip_pin") or row.get("pin") or "")
            if key:
                direction_by_pin[key] = str(row.get("direction") or "").lower()
        out: List[dict] = []
        for issue in datasheet.audit(chip, pinmux):
            kind = str(issue.get("kind") or "")
            if kind not in _PIN_KINDS:
                continue
            key = _resolve_key(chip, issue.get("pin") or "")
            # strapping 只在被当输出/双向时算冲突；纯输入不干扰启动
            if kind == "strapping" and direction_by_pin.get(key) == "input":
                continue
            out.append({"pin": key, "kind": kind,
                        "net": str(issue.get("net") or ""),
                        "msg": str(issue.get("msg") or "")})
        return out

    items = violations if isinstance(violations, Iterable) else [violations]
    net_by_key: Dict[str, str] = {}
    for row in pinmux:
        key = _resolve_key(chip, row.get("chip_pin") or row.get("pin") or "")
        if key and row.get("net"):
            net_by_key.setdefault(key, str(row["net"]))
    out = []
    seen: Set[Tuple[str, str]] = set()
    for item in items:
        if isinstance(item, dict):
            msg = str(item.get("msg") or item.get("reason") or item.get("message") or "")
            pin = _resolve_key(chip, item.get("pin") or "")
            if not pin:
                pin = _extract_pin(msg, chip)
            kind = str(item.get("kind") or "")
            if kind not in _PIN_KINDS:
                kind = _RULE_KIND.get(str(item.get("id") or ""), "")
            if kind not in _PIN_KINDS:
                kind = _infer_kind_from_text(msg, pin, chip) or ""
            net = str(item.get("net") or "")
        else:
            msg = str(item or "")
            pin = _extract_pin(msg, chip)
            kind = _infer_kind_from_text(msg, pin, chip) or ""
            net = ""
        if not pin or kind not in _PIN_KINDS:
            continue
        net = net or net_by_key.get(pin, "")
        sig = (pin, kind)
        if sig in seen:
            continue
        seen.add(sig)
        out.append({"pin": pin, "kind": kind, "net": net, "msg": msg})
    return out


def _reason_of_violation(chip: str, pin: str, kind: str,
                         net: str, msg: str) -> str:
    c = datasheet.caps(chip, pin)
    sheet = _sheet(chip)
    name = sheet.get("name", chip)
    net_txt = net or "该网络"
    if kind == "nonexistent":
        return f"{name} 上没有 GPIO{pin} 这颗脚（{net_txt}），属于编造或不存在的引脚号"
    if kind == "reserved":
        return f"GPIO{pin} 保留给 {c.get('reserved') or '内部 Flash/PSRAM'}，占用会导致启动或存储访问异常（{net_txt}）"
    if kind == "fixed_function":
        fixed = str(c.get("fixed") or "固定功能").split("（")[0].strip()
        return f"GPIO{pin} 是 {fixed} 固定功能脚，被当普通 IO 占用会打断串口/USB 回读（{net_txt}）"
    if kind == "input_only":
        return f"GPIO{pin} {c.get('input_only') or '仅输入'}，不能作为输出驱动 {net_txt}"
    if kind == "strapping":
        strap = str(c.get("strapping") or "").split("（")[0].strip()
        return f"GPIO{pin} 是 strapping 脚（{strap}），作输出时上电瞬间电平会干扰启动（{net_txt}）"
    if kind == "no_adc":
        return f"{net_txt} 需要模拟采样，但 GPIO{pin} 没有 ADC 通道"
    return msg.replace("[手册]", "").strip() or f"GPIO{pin} 与芯片手册约束冲突（{net_txt}）"


def _candidates(chip: str, occupied: Set[str],
                need_adc: bool = False) -> List[dict]:
    """按优先级挑最多 3 个可输出 GPIO，附一句候选理由。"""
    sheet = _sheet(chip)
    if not sheet:
        return []
    # 复用 datasheet.find：仅输入脚与 ADC 能力都从手册能力表查出
    input_only = {str(r["pin"]) for r in datasheet.find(chip, "input_only")}
    adc_ok = set()
    if need_adc:
        adc_ok = {str(r["pin"]) for r in
                  (datasheet.find(chip, "adc1") + datasheet.find(chip, "adc"))}

    tier0: List[Tuple[int, dict]] = []
    tier1: List[Tuple[int, dict]] = []
    for key in _all_gpio_keys(chip):
        if key in occupied or key in input_only:
            continue
        c = datasheet.caps(chip, key)
        if not (c.get("known") and c.get("exists") and c.get("usable")
                and c.get("output_capable")):
            continue
        if need_adc and key not in adc_ok and not c.get("adc"):
            continue
        clean = not c.get("strapping") and not c.get("conditional")
        extras = []
        if c.get("adc"):
            extras.append(f"支持 {c['adc']}")
        if c.get("dac"):
            extras.append(f"支持 {c['dac']}")
        if c.get("touch"):
            extras.append("支持 TOUCH")
        extra_txt = ("，" + "、".join(extras)) if extras else ""
        if clean:
            reason = "普通可输出 GPIO，未被占用，无 strapping / 固定功能 / 保留限制" + extra_txt
            tier0.append((int(key), {"pin": f"GPIO{key}", "reason": reason}))
        else:
            caveat = []
            if c.get("strapping"):
                caveat.append(f"strapping 脚（{c['strapping']}），上电电平须保证")
            if c.get("conditional"):
                caveat.append(f"模组差异：{c['conditional']}")
            reason = ("可输出 GPIO，未被占用" + extra_txt + "，但为"
                      + "；".join(caveat))
            tier1.append((int(key), {"pin": f"GPIO{key}", "reason": reason}))

    tier0.sort(key=lambda x: x[0])
    tier1.sort(key=lambda x: x[0])
    return [item for _, item in (tier0 + tier1)][:_MAX_CANDIDATES]


def _no_candidate_text(chip: str, pin: str) -> str:
    name = _sheet(chip).get("name", chip)
    if chip == "esp01":
        return ("无可行替代脚：ESP-01 仅引出 GPIO0/2（strapping）与 UART0（GPIO1/3），"
                "当前均被占用或属固定功能，请先释放引脚或更换模组")
    return (f"无可行替代脚：{name} 上未被占用且无 strapping / 固定功能 / 保留 / "
            f"仅输入限制的普通可输出 GPIO 已用尽，请先释放已有引脚或更换模组")


def advise(netlist: Dict[str, Any], chip: Optional[str] = None,
           violations: Any = None) -> Dict[str, Any]:
    """对每条引脚类违规给出可执行整改建议。

    返回 ``{"chip", "advices", "violation_count", "suggested_count"}``；
    每条 advice 含 ``pin``（违规脚）、``kind``（违规类型）、``reason``（原因一句话）、
    ``candidates``（最多 3 个 ``{"pin", "reason"}``）与 ``suggestion``（一句话整改方案）。
    """
    chip = _chip_of(netlist, chip)
    pinmux = _pinmux_of(netlist or {}, chip)
    occupied = _occupied_keys(pinmux, chip)
    normalized = _normalize_violations(violations, chip, pinmux)

    advices: List[dict] = []
    for v in normalized:
        pin, kind, net, msg = v["pin"], v["kind"], v["net"], v["msg"]
        cands = _candidates(chip, occupied, need_adc=(kind == "no_adc"))
        if cands:
            suggestion = (f"将 {net or '该网络'} 从 GPIO{pin} 改接到 {cands[0]['pin']}"
                          f"（{cands[0]['reason']}）")
        else:
            suggestion = _no_candidate_text(chip, pin)
        advices.append({
            "pin": f"GPIO{pin}",
            "kind": kind,
            "kind_label": _KIND_LABELS.get(kind, kind),
            "net": net,
            "reason": _reason_of_violation(chip, pin, kind, net, msg),
            "candidates": cands,
            "suggestion": suggestion,
        })
    return {
        "chip": chip,
        "advices": advices,
        "violation_count": len(advices),
        "suggested_count": sum(1 for a in advices if a["candidates"]),
    }


def apply_advice(netlist: Dict[str, Any], advices: List[dict]) -> Dict[str, Any]:
    """按建议生成修正副本：深拷贝替换主控侧违规脚，不动原对象、不改 schema。"""
    if not isinstance(netlist, dict):
        return netlist
    fixed: Dict[str, str] = {}
    for a in advices or []:
        cands = a.get("candidates") or []
        if not cands:
            continue
        old_raw = a.get("pin") or ""
        new_raw = cands[0].get("pin") or ""
        if not old_raw or not new_raw:
            continue
        chip = ""
        from_key = datasheet.pin_key(old_raw)
        to_key = datasheet.pin_key(new_raw)
        if from_key and to_key and from_key != to_key:
            fixed[from_key] = f"GPIO{to_key}"

    if not fixed:
        return copy.deepcopy(netlist)

    out = copy.deepcopy(netlist)
    chip = str(out.get("chip") or "")
    # 原始网表：只替换主控元件上的引脚，外设同名脚不动
    if isinstance(out.get("nets"), list):
        masters = NetlistParser._master_refs(out)
        for net in out["nets"]:
            for entry in (net.get("pins") or []):
                comp = str(entry.get("component") or "")
                if masters and comp not in masters:
                    continue
                raw = str(entry.get("pin") or "")
                key = datasheet.pin_key(raw)
                if key in fixed and (not masters or re.match(r"^(GPIO|IO)\d+$", raw, re.I)):
                    entry["pin"] = fixed[key]
    # 已解析网表：同步替换 pinmux 里的 chip_pin
    if isinstance(out.get("pinmux"), list):
        for row in out["pinmux"]:
            key = datasheet.pin_key(row.get("chip_pin") or "")
            if key in fixed:
                row["chip_pin"] = fixed[key]
    return out


def attach_suggestions(hits: List[dict], parsed: Dict[str, Any]) -> List[dict]:
    """给静态违规项逐条附加 ``suggestion`` 字段（非引脚类为空串）。"""
    chip = _chip_of(parsed, (parsed or {}).get("chip"))
    pinmux = _pinmux_of(parsed or {}, chip)
    result = advise(parsed or {}, chip, violations=hits)
    by_pair: Dict[Tuple[str, str], dict] = {}
    by_pin: Dict[str, dict] = {}
    for a in result["advices"]:
        by_pair[(_resolve_key(chip, a["pin"]), a["kind"])] = a
        by_pin.setdefault(_resolve_key(chip, a["pin"]), a)

    out = []
    for h in hits or []:
        item = dict(h)
        msg = str(item.get("msg") or "")
        pin = _resolve_key(chip, item.get("pin") or "") or _extract_pin(msg, chip)
        kind = _RULE_KIND.get(str(item.get("id") or ""), "")
        advice = by_pair.get((pin, kind)) or by_pin.get(pin)
        item["suggestion"] = advice["suggestion"] if advice else ""
        out.append(item)
    return out
