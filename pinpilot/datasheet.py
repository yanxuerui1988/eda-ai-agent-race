"""芯片引脚能力检索（离线结构化手册）。

数据来自各芯片官方数据手册 / 技术参考手册中与“这颗脚能干什么”直接相关的章节，
按芯片整理成 datasheets/*.json，运行时只读本地文件，不联网。

对外的四个入口：
  caps(chip, pin)        —— 单颗引脚的完整能力
  find(chip, need)       —— 满足某个能力需求的引脚清单
  audit(chip, pinmux)    —— 引脚复用表与手册的冲突检查
  prompt_block(chip, pinmux) —— 拼给模型的硬约束文本
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Dict, List, Optional

_DATA_DIR = Path(__file__).with_name("datasheets")
_CACHE: Dict[str, dict] = {}

# 网络名 / 推断功能里出现这些词，说明确实需要模拟采样能力
_ANALOG_HINTS = ("ADC", "ANALOG", "电位器", "电压采样", "分压", "BATTERY", "VBAT", "NTC")


def available() -> List[str]:
    """已收录的芯片型号。"""
    if not _DATA_DIR.is_dir():
        return []
    return sorted(p.stem for p in _DATA_DIR.glob("*.json"))


def load(chip: str) -> Optional[dict]:
    """读一份芯片手册摘要，未收录返回 None。"""
    key = (chip or "").strip().lower()
    if not key:
        return None
    if key in _CACHE:
        return _CACHE[key]
    path = _DATA_DIR / f"{key}.json"
    if not path.is_file():
        return None
    with path.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    _CACHE[key] = data
    return data


def pin_key(pin: str) -> str:
    """GPIO2 / gpio2 / PA0 / A0 / 2 → 规范化键（数字或原串）。"""
    raw = str(pin or "").strip()
    if not raw:
        return ""
    upper = raw.upper()
    if upper.startswith("GPIO"):
        return upper[4:]
    if upper.startswith("PA") or upper.startswith("PB") or upper.startswith("PC"):
        return upper
    digits = "".join(ch for ch in raw if ch.isdigit())
    return digits or upper


def caps(chip: str, pin: str) -> dict:
    """一颗引脚的能力全貌；芯片未收录时返回 {"known": False}。"""
    sheet = load(chip)
    key = pin_key(pin)
    if not sheet:
        return {"known": False, "pin": key, "reason": f"未收录 {chip} 的引脚手册"}

    # 手册里的别名（TX / RX / CH_PD 等）先映射成真实脚号
    lookup = (sheet.get("aliases") or {}).get(key.upper(), key)

    lo, hi = sheet.get("gpio_range", [0, 0])
    absent = {str(x) for x in sheet.get("absent_gpio", [])}
    numeric = lookup.isdigit()
    in_range = numeric and lo <= int(lookup) <= hi and lookup not in absent
    is_adc_pin = lookup in (sheet.get("adc") or {})

    info = {
        "known": True,
        "pin": key,
        "exists": in_range or is_adc_pin,
        "strapping": (sheet.get("strapping") or {}).get(lookup),
        "reserved": (sheet.get("reserved") or {}).get(lookup),
        "input_only": (sheet.get("input_only") or {}).get(lookup),
        "adc": (sheet.get("adc") or {}).get(lookup),
        "touch": lookup in [str(t) for t in sheet.get("touch", [])],
        "dac": (sheet.get("dac") or {}).get(lookup),
        "fixed": (sheet.get("fixed_function") or {}).get(lookup),
        "conditional": (sheet.get("conditional_notes") or {}).get(lookup),
        "extra": (sheet.get("extra_pins") or {}).get(key.upper()),
    }
    # 可用性：不存在 / 保留 / 固定功能 / 仅输入 都影响“能否当普通 IO 用”
    if not info["exists"]:
        info["usable"] = False
        info["blocker"] = "该引脚在芯片上不存在（或缺号脚）"
    elif info["reserved"]:
        info["usable"] = False
        info["blocker"] = f"保留给 {info['reserved']}"
    elif info["fixed"]:
        info["usable"] = False
        info["blocker"] = f"固定功能 {info['fixed']}"
    else:
        info["usable"] = True
        info["blocker"] = None
    info["output_capable"] = bool(info["usable"] and not info["input_only"])
    return info


def find(chip: str, need: str, limit: int = 32) -> List[dict]:
    """找出满足某能力的引脚。need 支持 adc / adc1 / adc2 / dac / touch / input_only。"""
    sheet = load(chip)
    if not sheet:
        return []
    want = (need or "").strip().lower()
    out: List[dict] = []

    if want in ("adc", "adc1", "adc2"):
        for pin, label in (sheet.get("adc") or {}).items():
            tag = label.split("_")[0].lower()  # adc1 / adc2
            if want != "adc" and tag != want:
                continue
            c = caps(chip, pin)
            if c.get("usable"):
                out.append({"pin": pin, "capability": label, "note": c.get("conditional")})
    elif want == "dac":
        for pin, label in (sheet.get("dac") or {}).items():
            c = caps(chip, pin)
            if c.get("usable"):
                out.append({"pin": pin, "capability": label, "note": c.get("conditional")})
    elif want == "touch":
        for pin in sheet.get("touch", []):
            c = caps(chip, pin)
            if c.get("usable"):
                out.append({"pin": str(pin), "capability": "TOUCH", "note": c.get("conditional")})
    elif want in ("input_only", "input-only"):
        for pin, label in (sheet.get("input_only") or {}).items():
            out.append({"pin": pin, "capability": "INPUT_ONLY", "note": label})
    return out[:limit]


def audit(chip: str, pinmux: List[dict]) -> List[dict]:
    """把引脚复用表跟手册逐条对账。

    返回 [{level, kind, pin, net, msg}]，level 取 error / warn / info。
    error 表示“这颗脚根本干不了这件事”或“占了会导致验证/启动失败”。
    """
    sheet = load(chip)
    if not sheet:
        return []

    issues: List[dict] = []
    for row in pinmux or []:
        raw_pin = row.get("chip_pin") or row.get("pin") or ""
        key = pin_key(raw_pin)
        net = row.get("net") or ""
        direction = (row.get("direction") or "").lower()
        func = (row.get("function") or "").upper()
        c = caps(chip, key)
        if not c.get("known"):
            continue

        # 1) 不存在的脚（最常见的大模型幻觉）
        if not c.get("exists"):
            issues.append({
                "level": "error", "kind": "nonexistent", "pin": key, "net": net,
                "msg": f"{sheet.get('name', chip)} 上没有 {raw_pin} 这颗脚（{net}），模型编造了引脚号",
            })
            continue

        # 2) Flash / PSRAM 保留脚
        if c.get("reserved"):
            issues.append({
                "level": "error", "kind": "reserved", "pin": key, "net": net,
                "msg": f"GPIO{key} 保留给 {c['reserved']}，占用会导致程序跑不起来或无法启动（{net}）",
            })

        # 3) 固定功能脚：串口所在的脚被占用 → 验证链路必断，按 error 处理
        #    但网表本身就在用 TX/RX（外接 USB-TTL）时不算占用
        if c.get("fixed"):
            is_uart = "U0TX" in c["fixed"] or "U0RX" in c["fixed"] or "TXD" in c["fixed"] or "RXD" in c["fixed"]
            uart_net = any(k in net.upper() for k in ("TX", "RX", "UART")) or "UART" in func
            if is_uart and uart_net:
                pass  # 网表里本来就是串口网络，正常用法
            else:
                issues.append({
                    "level": "error" if is_uart else "warn",
                    "kind": "fixed_function", "pin": key, "net": net,
                    "msg": f"GPIO{key} 是 {c['fixed']}，"
                           + ("占用后串口回读拿不到 PINPilot_OK，验证必然失败" if is_uart
                              else "占用后无法用 USB 口调试"),
                })

        # 4) 仅输入脚被当输出用
        if c.get("input_only") and direction in ("output", "bidirectional"):
            issues.append({
                "level": "error", "kind": "input_only", "pin": key, "net": net,
                "msg": f"GPIO{key} {c['input_only']}，不能作输出（{net} 被判为 {direction}）",
            })

        # 5) 需要模拟采样，但这颗脚没有 ADC
        needs_analog = any(h in func for h in _ANALOG_HINTS) or any(h in net.upper() for h in _ANALOG_HINTS)
        if needs_analog and not c.get("adc"):
            issues.append({
                "level": "error", "kind": "no_adc", "pin": key, "net": net,
                "msg": f"{net} 需要模拟采样，但 GPIO{key} 没有 ADC 通道"
                       + ("（该芯片 ADC 引脚：" + "、".join(list((sheet.get('adc') or {}).keys())[:12]) + "…）"
                          if sheet.get("adc") else "（该芯片无 ADC）"),
            })

        # 6) strapping 脚
        if c.get("strapping"):
            issues.append({
                "level": "warn", "kind": "strapping", "pin": key, "net": net,
                "msg": f"GPIO{key} 是 strapping 脚（{c['strapping']}），作输出/双向时上电瞬间电平由外部电路决定（{net}）",
            })

        # 7) 模组差异提示
        if c.get("conditional"):
            issues.append({
                "level": "info", "kind": "module_variant", "pin": key, "net": net,
                "msg": f"GPIO{key}：{c['conditional']}",
            })

    return issues


def prompt_block(chip: str, pinmux: List[dict], max_pins: int = 24) -> str:
    """拼一段给模型的硬约束：只能用手册里这几个脚，其余一律不出现。"""
    sheet = load(chip)
    if not sheet:
        return ""

    lines: List[str] = [f"【芯片手册约束 · {sheet.get('name', chip)}】"]

    used = []
    for row in pinmux or []:
        key = pin_key(row.get("chip_pin") or "")
        used.append(f"GPIO{key}({row.get('net') or '-'}, {row.get('direction') or '?'})")
    if used:
        lines.append("本工程网表已确认占用：" + "、".join(used))
    lines.append("除上述引脚外，代码中不得出现任何其他引脚号；不要凭型号习惯补脚。")

    # 逐条给出这些脚的真实能力，供模型判断能不能满足外设需求
    lines.append("这些脚在手册里的实际能力：")
    for row in (pinmux or [])[:max_pins]:
        key = pin_key(row.get("chip_pin") or "")
        c = caps(chip, key)
        if not c.get("known"):
            continue
        caps_txt = []
        if c.get("adc"):
            caps_txt.append(c["adc"])
        if c.get("dac"):
            caps_txt.append(c["dac"])
        if c.get("touch"):
            caps_txt.append("TOUCH")
        if c.get("output_capable"):
            caps_txt.append("可输出")
        if c.get("input_only"):
            caps_txt.append("仅输入")
        if c.get("strapping"):
            caps_txt.append(f"strapping({c['strapping']})")
        if c.get("reserved"):
            caps_txt.append(f"保留:{c['reserved']}")
        if c.get("fixed"):
            caps_txt.append(f"固定:{c['fixed']}")
        lines.append(f"- GPIO{key}：" + (" / ".join(caps_txt) if caps_txt else "普通 GPIO"))

    # 全局禁止项
    banned = []
    for pin, why in (sheet.get("reserved") or {}).items():
        banned.append(f"GPIO{pin}({why})")
    for pin, why in (sheet.get("fixed_function") or {}).items():
        banned.append(f"GPIO{pin}({why})")
    if banned:
        lines.append("严禁使用的引脚：" + "、".join(banned[:16]))

    if sheet.get("adc_note"):
        lines.append("ADC 注意：" + sheet["adc_note"])
    if sheet.get("i2c_note"):
        lines.append("I2C 注意：" + sheet["i2c_note"])
    return "\n".join(lines)


def describe(chip: str) -> dict:
    """给 CLI 打印用的手册摘要。"""
    sheet = load(chip)
    if not sheet:
        return {"chip": chip, "known": False}
    return {
        "chip": sheet.get("chip", chip),
        "known": True,
        "name": sheet.get("name", chip),
        "source": sheet.get("source", ""),
        "strapping": list((sheet.get("strapping") or {}).keys()),
        "reserved": list((sheet.get("reserved") or {}).keys()),
        "input_only": list((sheet.get("input_only") or {}).keys()),
        "adc": (sheet.get("adc") or {}),
        "dac": list((sheet.get("dac") or {}).keys()),
        "touch": sheet.get("touch", []),
        "fixed": (sheet.get("fixed_function") or {}),
    }
