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
        for net in netlist.get("nets", []):
            name = net.get("name", "")
            for pin in net.get("pins", []):
                comp = pin.get("component", "")
                pin_name = pin.get("pin", "")
                if not self._is_chip_pin(pin_name, chip):
                    continue
                func, direction = self._infer_function(name, pin_name)
                usages.append(
                    PinUsage(
                        net=name,
                        chip_pin=pin_name,
                        component=comp,
                        function=func,
                        direction=direction,
                    )
                )
        if not usages:
            raise EDABridgeError("网表中未发现主控芯片 GPIO 连接")
        return usages

    @staticmethod
    def _is_chip_pin(pin_name: str, chip: str) -> bool:
        """判断引脚是否为主控 GPIO（如 GPIO2 / PA0 / D4）。"""
        p = pin_name.upper()
        return bool(
            re.match(r"^(GPIO|PA|PB|PC|D)\d+$", p)
            or p in {"TX", "RX", "SDA", "SCL", "SCK", "MISO", "MOSI"}
        )

    @staticmethod
    def _infer_function(net_name: str, pin_name: str) -> tuple[str, str]:
        """根据网络名推断外设功能与方向。"""
        n = net_name.upper()
        if any(k in n for k in ("LED", "PWM", "BLINK")):
            return "GPIO_OUTPUT", "output"
        if any(k in n for k in ("KEY", "BTN", "BUTTON")):
            return "GPIO_INPUT", "input"
        if "SCL" in n:
            return "I2C_CLOCK", "output"
        if "SDA" in n or "I2C" in n:
            return "I2C_DATA", "bidirectional"
        if "TX" in n:
            return "UART_TX", "output"
        if "RX" in n:
            return "UART_RX", "input"
        return "GPIO", "bidirectional"

    def write_csv(self, usages: List[PinUsage], path: str) -> None:
        """输出引脚复用表 CSV。"""
        with open(path, "w", newline="", encoding="utf-8-sig") as fh:
            writer = csv.writer(fh)
            writer.writerow(["net", "chip_pin", "component", "function", "direction"])
            for u in usages:
                writer.writerow(
                    [u.net, u.chip_pin, u.component, u.function, u.direction]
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
                }
                for u in usages
            ],
        }
