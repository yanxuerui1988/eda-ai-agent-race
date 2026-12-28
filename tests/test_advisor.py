# -*- coding: utf-8 -*-
"""引脚冲突自动整改建议（pinpilot/advisor.py）离线回归。

覆盖：strapping / 仅输入脚 / 已占用排除 / 无可行候选 / apply 后复验违规下降 /
四芯片都能跑 / verifier suggestion 字段 / CLI advise 子命令。
"""

from __future__ import annotations

import copy
import json
from pathlib import Path

from pinpilot import advisor, datasheet, rules
from pinpilot.cli import build_parser, cmd_advise
from pinpilot.netlist_parser import NetlistParser
from pinpilot.verifier import Verifier

ROOT = Path(__file__).resolve().parent.parent
CHIPS = ("esp32", "esp32s3", "esp8266", "esp01")
_MASTER = {
    "esp32": "ESP32-WROOM-32",
    "esp32s3": "ESP32-S3-WROOM-1",
    "esp8266": "ESP8266-12F",
    "esp01": "ESP-01",
}
_UNAVAILABLE = {
    "esp32": {"1", "3", "6", "7", "8", "9", "10", "11", "20", "21", "22", "23",
              "24", "28", "29", "30", "31", "34", "35", "36", "37", "38", "39",
              "0", "2", "5", "12", "15"},
    "esp32s3": {"0", "3", "19", "20", "22", "23", "24", "25", "26", "27", "28",
                "29", "30", "31", "32", "43", "44", "45", "46"},
    "esp8266": {"1", "3", "6", "7", "8", "9", "10", "11", "0", "2", "15"},
    "esp01": {"1", "3", "0", "2"},
}


def _netlist(chip: str, rows: list) -> dict:
    """rows = [(net_name, master_pin), ...]，按 PinPilot 标准网表 schema 构造。"""
    return {
        "components": [
            {"ref": "U1", "value": _MASTER[chip], "model": _MASTER[chip]},
            {"ref": "D1", "value": "LED", "model": "LED"},
        ],
        "nets": [
            {"name": net, "pins": [
                {"component": "U1", "pin": pin},
                {"component": "D1", "pin": "A"},
            ]}
            for net, pin in rows
        ],
    }


def _pinmux_violations(chip: str, nl: dict) -> list:
    """与 advisor 同口径：strapping 只在被当输出/双向时算冲突。"""
    pm = NetlistParser().parse(nl, chip)["pinmux"]
    direction = {datasheet.pin_key(r["chip_pin"]): str(r.get("direction") or "").lower()
                 for r in pm}
    out = []
    for i in datasheet.audit(chip, pm):
        if i["kind"] not in advisor._PIN_KINDS:
            continue
        if i["kind"] == "strapping" and direction.get(i["pin"]) == "input":
            continue
        out.append(i)
    return out


def _only(result: dict, pin: str, kind: str) -> dict:
    hits = [a for a in result["advices"] if a["pin"] == pin and a["kind"] == kind]
    assert len(hits) == 1, (pin, kind, result["advices"])
    return hits[0]


def test_strapping_output_gets_safe_alternatives():
    nl = _netlist("esp32s3", [("NET_LED", "GPIO0"), ("NET_KEY", "GPIO4")])
    res = advisor.advise(nl, "esp32s3")
    a = _only(res, "GPIO0", "strapping")
    assert "strapping" in a["reason"] or "启动" in a["reason"]
    assert 1 <= len(a["candidates"]) <= 3
    for cand in a["candidates"]:
        key = datasheet.pin_key(cand["pin"])
        assert cand["reason"]
        assert key not in {"0", "4"}          # 避开自身与其它已占用脚
        assert key not in _UNAVAILABLE["esp32s3"]
    assert "改接" in a["suggestion"]


def test_input_only_pin_driven():
    nl = _netlist("esp32", [("NET_LED", "GPIO34")])
    res = advisor.advise(nl, "esp32")
    a = _only(res, "GPIO34", "input_only")
    assert "仅输入" in a["reason"]
    assert 1 <= len(a["candidates"]) <= 3
    for cand in a["candidates"]:
        key = datasheet.pin_key(cand["pin"])
        assert key not in _UNAVAILABLE["esp32"]
        assert datasheet.caps("esp32", key)["output_capable"]


def test_occupied_and_fixed_pins_excluded():
    nl = _netlist("esp32s3", [
        ("NET_LED", "GPIO43"), ("NET_KEY", "GPIO4"), ("NET_SDA", "GPIO5"),
    ])
    res = advisor.advise(nl, "esp32s3")
    a = _only(res, "GPIO43", "fixed_function")
    assert "U0TXD" in a["reason"]
    assert len(a["candidates"]) == 3
    for cand in a["candidates"]:
        key = datasheet.pin_key(cand["pin"])
        assert key not in {"43", "4", "5"}
        assert key not in _UNAVAILABLE["esp32s3"]


def test_nonexistent_and_reserved_pins():
    nl = _netlist("esp32s3", [
        ("NET_FAKE", "GPIO22"), ("NET_FLASH", "GPIO26"),
    ])
    res = advisor.advise(nl, "esp32s3")
    assert res["violation_count"] == 2
    a1 = _only(res, "GPIO22", "nonexistent")
    a2 = _only(res, "GPIO26", "reserved")
    assert "不存在" in a1["reason"] and "保留" in a2["reason"]
    assert a1["candidates"] and a2["candidates"]
    for a in (a1, a2):
        for cand in a["candidates"]:
            assert datasheet.pin_key(cand["pin"]) not in {"22", "26"}


def test_no_feasible_candidate_explained():
    # ESP-01 仅引出 0/2(strapping) 与 1/3(UART0)，全占用后无替代脚
    nl = _netlist("esp01", [
        ("NET_LED", "TX"), ("NET_A", "GPIO0"), ("NET_B", "GPIO2"),
    ])
    res = advisor.advise(nl, "esp01")
    a = _only(res, "GPIO1", "fixed_function")
    assert a["candidates"] == []
    assert "无可行替代脚" in a["suggestion"]
    assert res["suggested_count"] == 0


def test_apply_advice_reduces_violations_without_mutating_schema():
    nl = _netlist("esp32s3", [
        ("NET_LED", "GPIO43"), ("NET_LED2", "GPIO0"),
        ("NET_SDA", "GPIO26"), ("NET_OK", "GPIO15"),
    ])
    original = copy.deepcopy(nl)
    res = advisor.advise(nl, "esp32s3")
    assert res["violation_count"] >= 3
    before = len(_pinmux_violations("esp32s3", nl))
    fixed = advisor.apply_advice(nl, res["advices"])
    after = len(_pinmux_violations("esp32s3", fixed))
    assert before >= 3 and after < before
    assert after == 0, _pinmux_violations("esp32s3", fixed)
    assert nl == original                       # 原网表对象未被改动
    assert set(fixed) == set(original)          # schema 不变
    assert all(set(a) == set(b) for a, b in zip(fixed["nets"], original["nets"]))
    assert fixed["nets"][-1]["pins"][0]["pin"] == "GPIO15"  # 正常脚未动


def test_all_four_chips_run():
    cases = {
        "esp32": ("NET_LED", "GPIO34"),
        "esp32s3": ("NET_LED", "GPIO43"),
        "esp8266": ("NET_LED", "GPIO15"),
        "esp01": ("NET_LED", "GPIO2"),
    }
    for chip, (net, pin) in cases.items():
        nl = _netlist(chip, [(net, pin)])
        res = advisor.advise(nl, chip)
        assert res["chip"] == chip
        assert res["violation_count"] >= 1, chip
        assert all(0 <= len(a["candidates"]) <= 3 for a in res["advices"])
        assert all(a["reason"] and a["suggestion"] for a in res["advices"])
        fixed = advisor.apply_advice(nl, res["advices"])
        assert set(fixed) == set(nl) and len(fixed["nets"]) == len(nl["nets"])


def test_verifier_static_violations_have_suggestion():
    assert len(rules.catalog()) == 34
    parsed = {"chip": "esp32s3", "pinmux": [
        {"chip_pin": "GPIO43", "net": "NET_LED", "function": "GPIO_OUTPUT",
         "direction": "output"},
    ]}
    code = ("#include <Arduino.h>\n#define LED_PIN 43\n"
            "void setup(){ Serial.begin(115200); pinMode(LED_PIN, OUTPUT); "
            "delay(200); Serial.println(\"PINPilot_OK:GPIO\"); }\nvoid loop(){}\n")
    rep = rules.evaluate(code, parsed)
    res = Verifier().static_check(code, parsed)
    assert rep["errors"] == res.errors
    assert rep["warnings"] == res.warnings
    assert res.violations == rep["hits"]
    assert all("suggestion" in v for v in res.violations)
    assert any("GPIO43" in v["msg"] and "改接" in v["suggestion"]
               for v in res.violations)


def test_cli_advise_and_apply(tmp_path, capsys):
    src = ROOT / "tests" / "fixtures" / "esp32s3_uart_conflict.json"
    args = build_parser().parse_args(["advise", "--netlist", str(src), "--chip", "esp32s3"])
    assert cmd_advise(args) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["advices"][0]["pin"] == "GPIO43"

    out = tmp_path / "advised.json"
    args = build_parser().parse_args(
        ["advise", "--netlist", str(src), "--chip", "esp32s3", "--apply", "--out", str(out)])
    assert cmd_advise(args) == 0
    assert "修正副本" in capsys.readouterr().out
    assert out.is_file()
    fixed = json.loads(out.read_text(encoding="utf-8"))
    before = json.loads(src.read_text(encoding="utf-8"))
    assert set(fixed) == set(before) and len(fixed["nets"]) == len(before["nets"])
    assert _pinmux_violations("esp32s3", fixed) == []
