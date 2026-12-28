# -*- coding: utf-8 -*-
"""Pin Advisor 约束回归：参数化覆盖四芯片 × 违规类型 × 不同占用量。

每条 advice 必须给出 why_not（分类计数 + 示例脚），每个候选脚必须带来自芯片手册
（datasheet.caps / find）的非空 evidence，且推荐脚与已占用 / 仅输入 / 固定功能 /
保留 / 不存在 / strapping 冲突数恒为 0。
"""

from __future__ import annotations

import pytest

from pinpilot import advisor, datasheet
from pinpilot.netlist_parser import NetlistParser
from tests.test_advisor import _netlist

# 每颗芯片可稳定触发的违规类型与代表脚
_KIND_PIN = {
    "esp32s3": {"strapping": "0", "fixed_function": "43", "reserved": "26",
                "nonexistent": "22", "no_adc": "21"},
    "esp32": {"strapping": "2", "fixed_function": "1", "reserved": "6",
              "nonexistent": "21", "input_only": "34", "no_adc": "18"},
    "esp8266": {"strapping": "15", "fixed_function": "1", "nonexistent": "6"},
    "esp01": {"strapping": "0", "fixed_function": "1", "nonexistent": "7"},
}
_OCCUPANCY = (0, 2, 4)
_REQUIRED_CATS = ("occupied", "input_only", "fixed_function",
                  "reserved", "nonexistent", "strapping", "module_variant")
_CASES = [
    (chip, kind, pin, n_occ)
    for chip, kinds in _KIND_PIN.items()
    for kind, pin in kinds.items()
    for n_occ in _OCCUPANCY
]


def _clean_occupancy(chip: str, target: str, n: int, need_adc: bool) -> list:
    """挑 n 颗可占用的普通 GPIO（不引入额外违规类型，也不抢走 ADC 候选）。"""
    out = []
    for key in advisor._all_gpio_keys(chip):
        if key == target:
            continue
        c = datasheet.caps(chip, key)
        if not (c.get("usable") and c.get("output_capable")
                and not c.get("strapping") and not c.get("conditional")):
            continue
        if need_adc and not c.get("adc"):
            continue
        out.append(key)
        if len(out) == n:
            break
    return out


@pytest.mark.parametrize("chip,kind,pin,n_occ", _CASES,
                         ids=[f"{c}-{k}-{p}-occ{n}" for c, k, p, n in _CASES])
def test_advice_constraints_and_evidence(chip, kind, pin, n_occ):
    need_adc = kind == "no_adc"
    net = "NET_ADC_SAMPLE" if need_adc else "NET_TARGET"
    rows = [(net, f"GPIO{pin}")]
    occ = _clean_occupancy(chip, pin, n_occ, need_adc)
    rows += [(f"NET_OCC_{i}", f"GPIO{k}") for i, k in enumerate(occ)]
    nl = _netlist(chip, rows)

    res = advisor.advise(nl, chip)
    pm = NetlistParser().parse(nl, chip)["pinmux"]
    violations = advisor._normalize_violations(None, chip, pm)
    assert res["violation_count"] == len(violations), (chip, kind, pin, rows)
    assert res["advices"], (chip, kind, pin, rows)

    occupied = advisor._occupied_keys(pm, chip)
    input_only = {str(r["pin"]) for r in datasheet.find(chip, "input_only")}
    banned = set()
    for k in advisor._all_gpio_keys(chip):
        c = datasheet.caps(chip, k)
        if not c.get("exists") or c.get("reserved") or c.get("fixed") or c.get("strapping"):
            banned.add(k)

    for a in res["advices"]:
        # 旧字段向后兼容
        assert {"pin", "kind", "kind_label", "net", "reason", "candidates", "suggestion"} <= set(a)
        assert a["pin"].startswith("GPIO") and a["reason"] and a["suggestion"]
        # why_not：分类计数 + 示例脚
        wn = a["why_not"]
        assert set(_REQUIRED_CATS) <= set(wn["counts"])
        assert isinstance(wn["total"], int) and wn["total"] == sum(wn["counts"].values())
        assert wn["examples"], (chip, kind, pin)
        assert all(set(e) == {"pin", "why"} and e["pin"] and e["why"] for e in wn["examples"])
        assert len(wn["examples"]) <= 3
        assert set(wn["by_category"]) >= set(_REQUIRED_CATS)
        # 推荐脚：零冲突 + 手册 evidence
        for cand in a["candidates"]:
            key = datasheet.pin_key(cand["pin"])
            assert key not in occupied, (chip, kind, pin, cand)
            assert key not in input_only, (chip, kind, pin, cand)
            assert key not in banned, (chip, kind, pin, cand)
            assert not datasheet.caps(chip, key).get("strapping")
            assert cand["reason"]
            ev = cand["evidence"]
            assert ev and chip in ev and "usable=true" in ev and "output_capable=true" in ev, ev
