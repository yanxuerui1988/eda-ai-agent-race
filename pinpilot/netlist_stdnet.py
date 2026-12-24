"""立创EDA 标准版（网页版）「导出网表 → Protel/Altium 格式」解析器。

与专业版 CLI 导出的 Protel2 有两处不同：

1. **元件段是位置式**，没有 ``DESIGNATOR`` / ``FOOTPRINT`` / ``PARTTYPE`` 关键字：

       [
       U3                                      <- 位号
       ESP32-S3-WROOM-1                        <- 封装
       ESP32-S3-WROOM-1                        <- 型号（可为空）
       ...
       ]

   专业版是「关键字 / 值」交替出现，由 :func:`pinpilot.eda_bridge.parse_protel2` 处理；
   本模块遇到关键字式元件段会跳过，避免重复解析。

2. **引脚只有芯片脚号**（``U3-8``），没有 ``GPIO8`` 这样的功能名。本模块利用原理图的
   网络标签（``IO15`` / ``GPIO15`` 等）反推「脚号 → GPIO」映射，再交给下游的代码生成与
   静态校验使用；反推不到的脚号记入 ``meta.mcu_pins_unmapped``，不臆造名字。

用法::

    from pinpilot.netlist_stdnet import parse_stdnet
    netlist = parse_stdnet(text, source="Sheet_1.net")
"""

import re
from typing import Any, Dict, List, Optional, Tuple

# 元件段：方括号块
_COMP_BLOCK_RE = re.compile(r"\[([^\]]*)\]", re.S)
# 网络段：圆括号块（要求闭合，避免跨块吞行）
_NET_BLOCK_RE = re.compile(r"\(([^()]*)\)", re.S)
# 网络段条目：设计符-引脚
_PIN_RE = re.compile(r"^\s*([A-Za-z]+\d+)-(\S+)")

# 网络名即 GPIO 名的情形：IO15 / GPIO15
_IO_NET_RE = re.compile(r"^(?:IO|GPIO)(\d+)$", re.I)

_MCU_RE = re.compile(r"ESP32|ESP8266", re.I)
# 同板上的“长得像主控但不是主控”的器件，避免误判
_NOT_MCU_RE = re.compile(
    r"CH34\d|CP210\d|FT23\d|PL2303|USB|UART|AMS1117|LM1117|SGM\d|ME62\d|TPS\d",
    re.I,
)

_CHIP_PATTERNS = (
    (re.compile(r"ESP32-?S3", re.I), "esp32s3"),
    (re.compile(r"ESP32-?S2", re.I), "esp32s2"),
    (re.compile(r"ESP32-?C3", re.I), "esp32c3"),
    (re.compile(r"ESP32-?C6", re.I), "esp32c6"),
    (re.compile(r"ESP32-?H2", re.I), "esp32h2"),
    (re.compile(r"ESP32", re.I), "esp32"),
    (re.compile(r"ESP8266", re.I), "esp8266"),
)

_KEYWORD_HEADS = {"DESIGNATOR", "FOOTPRINT", "PARTTYPE", "VALUE", "LIBRARY"}


def _is_keyword_block(lines: List[str]) -> bool:
    """是否为专业版「关键字 / 值」式元件段。"""
    return bool(lines) and lines[0].upper() in _KEYWORD_HEADS


def _parse_components(text: str) -> Dict[str, Dict[str, str]]:
    """解析位置式元件段：位号 / 封装 / 型号。"""
    components: Dict[str, Dict[str, str]] = {}
    for block in _COMP_BLOCK_RE.findall(text):
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if len(lines) < 2 or _is_keyword_block(lines):
            continue
        ref, footprint = lines[0], lines[1]
        parttype = lines[2] if len(lines) >= 3 else ""
        if not re.match(r"^[A-Za-z]+\d+$", ref):
            continue
        components[ref] = {"ref": ref, "value": parttype or footprint, "model": footprint}
    return components


def _parse_nets(text: str) -> List[Dict[str, Any]]:
    """解析网络段：首行网络名，其余行设计符-引脚。"""
    nets: List[Dict[str, Any]] = []
    for block in _NET_BLOCK_RE.findall(text):
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue
        name = lines[0]
        pins: List[Dict[str, str]] = []
        for line in lines[1:]:
            m = _PIN_RE.match(line)
            if not m:
                continue
            pins.append({"component": m.group(1), "pin": m.group(2)})
        if pins:
            nets.append({"name": name, "pins": pins})
    return nets


def _pick_mcu(components: Dict[str, Dict[str, str]]) -> Tuple[Optional[str], str]:
    """挑出主控：型号含 ESP32/ESP8266 且不是 USB-UART 桥、LDO 等。"""
    for ref, comp in components.items():
        blob = f"{comp.get('value', '')} {comp.get('model', '')}"
        if _NOT_MCU_RE.search(blob):
            continue
        if _MCU_RE.search(blob):
            return ref, comp.get("value") or comp.get("model") or ""
    return None, ""


def _chip_of(text: str) -> str:
    for pattern, chip in _CHIP_PATTERNS:
        if pattern.search(text):
            return chip
    return ""


def _pin_map(nets: List[Dict[str, Any]], mcu_ref: str) -> Dict[str, str]:
    """从 ``IO15`` / ``GPIO15`` 这类网络名反推 脚号 → GPIO 名。"""
    mapping: Dict[str, str] = {}
    for net in nets:
        m = _IO_NET_RE.match(net["name"])
        if not m:
            continue
        gpio = f"GPIO{m.group(1)}"
        for pin in net["pins"]:
            if pin["component"] == mcu_ref:
                mapping[pin["pin"]] = gpio
    return mapping


def parse_stdnet(text: str, source: str = "") -> Dict[str, Any]:
    """把标准版导出的 Protel 网表解析成 PinPilot 统一结构。"""
    components = _parse_components(text)
    nets = _parse_nets(text)
    mcu_ref, mcu_value = _pick_mcu(components)
    chip = _chip_of(mcu_value) or _chip_of(source)

    remapped = 0
    unmapped: List[str] = []
    if mcu_ref:
        mapping = _pin_map(nets, mcu_ref)
        for net in nets:
            for pin in net["pins"]:
                if pin["component"] != mcu_ref:
                    continue
                gpio = mapping.get(pin["pin"])
                if gpio:
                    pin["pin"] = gpio
                    remapped += 1
                else:
                    unmapped.append(f"{mcu_ref}-{pin['pin']}")

    meta = {
        "source": f"lceda 标准版 Protel 网表: {source}",
        "format": "stdnet-pos",
        "chip": chip,
        "mcu": mcu_ref or "",
        "mcu_value": mcu_value,
        "gpio_remapped": remapped,
        "mcu_pins_unmapped": sorted(set(unmapped)),
    }
    return {"meta": meta, "components": list(components.values()), "nets": nets}
