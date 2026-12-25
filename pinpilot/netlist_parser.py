"""netlist_parser.py — 网表解析与引脚复用表生成

职责：
    1. 从网表识别主控芯片型号；
    2. 提取外设连接关系（LED/按键/I2C/SPI/UART 等）；
    3. 生成引脚复用表 pinmux.csv，引脚编号与工程网表一一对应。
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass
from typing import Any, Dict, List

from .eda_bridge import EDABridgeError

# 主控芯片识别（参考设计ator / 型号关键字）
CHIP_HINTS = {
    "esp32s3": ["esp32-s3", "esp32s3"],
    "esp32": ["esp32-wroom", "esp32"],
    "esp8266": ["esp8266", "esp12", "esp-12"],
    "esp01": ["esp-01", "esp01"],
}


@dataclass
class PinUsage:
    """一条引脚复用记录。"""

    net: str
    chip_pin: str
    component: str
    function: str
    direction: str
    peripheral: str = ""
    peripheral_model: str = ""


# 器件型号 + 外设引脚名双判据：网络名不规范（如 N1 / Net-(U1-SDA)）时仍能识别功能。
# 值统一为 (function, direction)，direction 以主控视角为准（输出时钟 / 输入数据等）。
_DEVICE_PIN_RULES: list[tuple[str, dict[str, tuple[str, str]]]] = [
    (
        r"SSD1306|SH1106|OLED|OLED显示",
        {"SDA": ("I2C_DATA", "bidirectional"), "SCL": ("I2C_CLOCK", "output")},
    ),
    (
        r"INMP441|ICS-?43434|I2S_MIC|MEMS_MIC|麦克风",
        {
            "WS": ("I2S_WS", "output"), "LRCK": ("I2S_WS", "output"),
            "L/R": ("I2S_WS", "output"), "SCK": ("I2S_SCK", "output"),
            "BCLK": ("I2S_SCK", "output"), "SD": ("I2S_MIC_DIN", "input"),
            "DOUT": ("I2S_MIC_DIN", "input"), "DATA": ("I2S_MIC_DIN", "input"),
        },
    ),
    (
        r"MAX98357|I2S_AMP|PCM5102|功放|喇叭|Speaker",
        {
            "DIN": ("I2S_SPK_DOUT", "output"), "SDIN": ("I2S_SPK_DOUT", "output"),
            "DATA": ("I2S_SPK_DOUT", "output"), "BCLK": ("I2S_BCLK", "output"),
            "SCK": ("I2S_BCLK", "output"), "LRC": ("I2S_LRCK", "output"),
            "LRCK": ("I2S_LRCK", "output"), "WS": ("I2S_LRCK", "output"),
        },
    ),
    (
        r"WS2812|SK6812|NEOPIXEL|RGB_LED|全彩灯",
        {"DIN": ("RGB_LED_DATA", "output"), "DI": ("RGB_LED_DATA", "output")},
    ),
    (
        r"AT24C|EEPROM|BME280|BH1750|I2C",
        {"SDA": ("I2C_DATA", "bidirectional"), "SCL": ("I2C_CLOCK", "output")},
    ),
]

# 仅凭外设引脚名即可判定的通用信号（型号未知时的第二级判据）
_PIN_NAME_RULES: dict[str, tuple[str, str]] = {
    "SDA": ("I2C_DATA", "bidirectional"),
    "SCL": ("I2C_CLOCK", "output"),
    "TXD": ("UART_TX", "output"),
    "RXD": ("UART_RX", "input"),
    "MOSI": ("SPI_MOSI", "output"),
    "MISO": ("SPI_MISO", "input"),
    "CS": ("SPI_CS", "output"),
}


class NetlistParser:
    """解析网表，生成引脚复用表。"""

    def detect_chip(self, netlist: Dict[str, Any]) -> str:
        """从网表组件中识别主控芯片。"""
        text = " ".join(
            f"{c.get('ref', '')} {c.get('value', '')} {c.get('model', '')}"
            for c in netlist.get("components", [])
        ).lower()
        # 先匹配更具体的型号
        for chip in ("esp32s3", "esp8266", "esp01", "esp32"):
            if any(hint in text for hint in CHIP_HINTS[chip]):
                return chip
        raise EDABridgeError("未能从网表识别主控芯片（ESP32 系列）")

    def build_pinmux(self, netlist: Dict[str, Any], chip: str) -> List[PinUsage]:
        """把网表网络解析为引脚复用记录。

        网表 nets 结构约定：
            [{"name": "NET_LED", "pins": [{"component": "J1", "pin": "GPIO2"}]}, ...]
        """
        usages: List[PinUsage] = []
        masters = self._master_refs(netlist)
        comp_info = {
            c.get("ref", ""): c for c in netlist.get("components", []) if c.get("ref")
        }
        for net in netlist.get("nets", []):
            name = net.get("name", "")
            # 网络另一端的元件（非主控）就是这个引脚驱动/读取的外设
            other = next(
                (
                    p for p in net.get("pins", [])
                    if p.get("component", "") and p.get("component", "") not in masters
                ),
                None,
            )
            peripheral = other.get("component", "") if other else ""
            periph_comp = comp_info.get(peripheral, {})
            peripheral_model = " / ".join(
                x for x in (periph_comp.get("value", ""), periph_comp.get("model", "")) if x
            )
            peripheral_pin = other.get("pin", "") if other else ""
            for pin in net.get("pins", []):
                comp = pin.get("component", "")
                pin_name = pin.get("pin", "")
                # 只取主控自己的引脚：外设上的 SDA/SCL/SCK 等同名脚不能当成芯片脚
                if masters and comp not in masters:
                    continue
                chip_pin = self._chip_pin_name(pin_name, pin.get("pinFunc", ""), chip)
                if not chip_pin:
                    continue
                func, direction = self._infer_function(
                    name, chip_pin, peripheral_model, peripheral_pin
                )
                usages.append(
                    PinUsage(
                        net=name,
                        chip_pin=chip_pin,
                        component=comp,
                        function=func,
                        direction=direction,
                        peripheral=peripheral,
                        peripheral_model=peripheral_model,
                    )
                )
        if not usages:
            raise EDABridgeError("网表中未发现主控芯片 GPIO 连接")
        return usages

    @staticmethod
    def _master_refs(netlist: Dict[str, Any]) -> set[str]:
        """找出主控元件位号（如 U1），用于排除外设上的同名引脚。"""
        refs: set[str] = set()
        for c in netlist.get("components", []):
            text = f"{c.get('value', '')} {c.get('model', '')}".lower()
            if re.search(r"esp32|esp8266|esp-?01|esp-?12", text):
                ref = c.get("ref")
                if ref:
                    refs.add(ref)
        return refs

    @staticmethod
    def _chip_pin_name(pin_name: str, pin_func: str, chip: str) -> str:
        """把网表里的引脚标识归一成主控 GPIO 名（GPIO2 / GPIO0 …）；非 GPIO 脚返回空串。

        真实 .eprj3/.eprj2 的 Protel2 文本网表里引脚条目只有脚号（``U1-17``），
        符号上的引脚名在第三列（``ESP-12F-IO2`` → ``pinFunc='IO2'``）。ESP 专业版符号
        用 ``IO2`` / ``GPIO2`` 两种写法，统一成数据手册口径 ``GPIO2``；
        ``ADC`` / ``RST`` / ``EN`` 这类非 GPIO 脚不算（由 N 类规则另行核对电源脚）。
        """
        if NetlistParser._is_chip_pin(pin_name, chip):
            return pin_name
        m = re.match(r"^(?:GPIO|IO)(\d+)$", (pin_func or "").strip().upper())
        if m:
            return f"GPIO{int(m.group(1))}"
        return ""

    @staticmethod
    def _is_chip_pin(pin_name: str, chip: str) -> bool:
        """判断引脚是否为主控 GPIO（如 GPIO2 / PA0 / D4）。"""
        p = pin_name.upper()
        return bool(
            re.match(r"^(GPIO|PA|PB|PC|D)\d+$", p)
            or p in {"TX", "RX", "SDA", "SCL", "SCK", "MISO", "MOSI"}
        )

    @staticmethod
    def _infer_function(net_name: str, pin_name: str,
                        peripheral_model: str = "", peripheral_pin: str = "") -> tuple[str, str]:
        """按「外设型号 + 引脚名」双判据推断功能与方向，网络名作次级判据。

        优先级：器件型号+引脚名 > 网络名启发式 > 通用引脚名 > GPIO。
        这样即使原理图网络名不规范（N1 / NET-001），只要接的是 SSD1306 的 SDA、
        INMP441 的 WS、MAX98357A 的 BCLK，就能给出准确的功能与方向。
        """
        dev = f"{peripheral_model} {pin_name}".upper()
        ppin = (peripheral_pin or "").strip().upper()
        # 第一级：型号 + 外设引脚名
        for pattern, rules in _DEVICE_PIN_RULES:
            if re.search(pattern, dev, re.IGNORECASE) and ppin in rules:
                return rules[ppin]

        n = net_name.upper()
        if any(k in n for k in ("LED", "PWM", "BLINK")):
            return "GPIO_OUTPUT", "output"
        if any(k in n for k in ("KEY", "BTN", "BUTTON")):
            return "GPIO_INPUT", "input"
        if "I2S" in n:
            if any(k in n for k in ("MIC", "INMP")):
                return "I2S_MIC", "input"
            if any(k in n for k in ("SPK", "AMP", "MAX98357")):
                return "I2S_SPK", "output"
            return "I2S", "bidirectional"
        if "SCL" in n:
            return "I2C_CLOCK", "output"
        if "SDA" in n or "I2C" in n:
            return "I2C_DATA", "bidirectional"
        if "TX" in n:
            return "UART_TX", "output"
        if "RX" in n:
            return "UART_RX", "input"
        # 第三级：型号未知时，用外设引脚名兜底
        if ppin in _PIN_NAME_RULES:
            return _PIN_NAME_RULES[ppin]
        return "GPIO", "bidirectional"

    def write_csv(self, usages: List[PinUsage], path: str) -> None:
        """输出引脚复用表 CSV。"""
        with open(path, "w", newline="", encoding="utf-8-sig") as fh:
            writer = csv.writer(fh)
            writer.writerow(["net", "chip_pin", "component", "function", "direction",
                             "peripheral", "peripheral_model"])
            for u in usages:
                writer.writerow(
                    [u.net, u.chip_pin, u.component, u.function, u.direction,
                     u.peripheral, u.peripheral_model]
                )

    def parse(self, netlist: Dict[str, Any], chip: str | None = None) -> Dict[str, Any]:
        """解析入口：识别芯片 + 生成引脚复用记录。"""
        chip = chip or self.detect_chip(netlist)
        usages = self.build_pinmux(netlist, chip)
        return {
            "chip": chip,
            "pinmux": [
                {
                    "net": u.net,
                    "chip_pin": u.chip_pin,
                    "component": u.component,
                    "function": u.function,
                    "direction": u.direction,
                    "peripheral": u.peripheral,
                    "peripheral_model": u.peripheral_model,
                }
                for u in usages
            ],
        }
