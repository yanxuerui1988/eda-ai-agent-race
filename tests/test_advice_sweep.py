# -*- coding: utf-8 -*-
"""Advisor 建议采纳修复率实测（docs/advice_sweep.json）回归。

约束：本指标单列，不覆盖冻结口径「现行静态复评 11/15」；只做静态，未编译未上板。
"""

from __future__ import annotations

import io
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

sys.path.insert(0, str(ROOT / "tools"))

import advice_sweep  # noqa: E402


def _equiv():
    with io.open(ROOT / "docs" / "provider_equiv.json", encoding="utf-8") as fh:
        return json.load(fh)


def _sweep():
    with io.open(ROOT / "docs" / "advice_sweep.json", encoding="utf-8") as fh:
        return json.load(fh)


def test_sweep_covers_all_static_failing_samples():
    """样本集必须等于 provider_equiv 里 static_ok=false 的集合（不多不少）。"""
    eq = _equiv()
    expected = {(c, p) for c, rec in eq["cases"].items()
                for p, v in rec["providers"].items() if not v["static_ok"]}
    got = {(s["case"], s["provider"]) for s in _sweep()["samples"]}
    assert got == expected and len(got) == 4


def test_sweep_matches_equiv_errors():
    """每个样本的 before 错误要能与 provider_equiv 记录逐条对上，防两套口径漂移。"""
    data = _sweep()
    assert data["summary"]["matches_equiv_all"] is True
    for s in data["samples"]:
        assert s["before"]["matches_equiv"] is True
        assert s["before"]["static_ok"] is False
        assert s["before"]["error_count"] == len(s["before"]["errors"]) >= 1


def test_sweep_advice_is_structurally_usable():
    """有候选的样本必须给出合法替代脚（不能等于违规脚、不能是幻觉脚）。"""
    suggested = [s for s in _sweep()["samples"] if s["advice"]["suggested_count"] > 0]
    assert suggested, "至少应有 1 个样本能给出候选脚"
    for s in suggested:
        for a in s["advice"]["advices"]:
            if not a["candidates"]:
                continue
            cand = a["candidates"][0]
            assert cand["reason"] and cand["pin"].startswith("GPIO")
            assert cand["pin"] != a["pin"]


def test_sweep_turned_pass_is_honest():
    """turned_pass 只能来自补丁后真跑通的静态复评；失败也要如实归因。"""
    data = _sweep()
    s = data["summary"]
    assert s["turned_pass"] == sum(1 for x in data["samples"] if x["turned_pass"])
    assert s["patched"] == sum(1 for x in data["samples"]
                               if x["code_patch"]["patch_count"] > 0)
    blocked = sum(1 for x in data["samples"] if x["blocked_by"])
    assert s["turned_pass"] + blocked == s["samples"]
    allowed = {"residual_after_auto_patch", "manual_review_required",
               "code_level_edit_required", "no_pin_level_violation"}
    supported = {"C03", "C04", "C05", "C06", "C08"}
    assert set(s["blocked_reasons"]) <= allowed
    assert s["manual_review"] == sum(
        1 for x in data["samples"] if x["code_patch"]["manual_review_count"] > 0)
    for x in data["samples"]:
        cp = x["code_patch"]
        assert cp["verification_scope"] == "static_only"
        assert cp["after_error_count"] == len(cp["residual_errors"])
        for m in cp["manual_review"]:
            assert m["rule"] in supported and m["reason"] and m["line"] >= 1
        if x["turned_pass"]:
            assert cp["after_static_ok"] is True
            assert cp["after_error_count"] == 0
            assert cp["patch_count"] > 0
            assert x["blocked_by"] == ""
        else:
            assert cp["after_static_ok"] is False
            assert x["blocked_by"] in allowed


def test_sweep_patches_are_auditable():
    """每条补丁必须带规则号、行号与 before/after，且规则号在支持集合内。"""
    supported = {"C03", "C04", "C05", "C06", "C08"}
    for x in _sweep()["samples"]:
        for p in x["code_patch"]["patches"]:
            assert p["rule"] in supported
            assert isinstance(p["line"], int) and p["line"] >= 1
            assert p["before"] and p["after"] and p["reason"]
            assert p["before"] != p["after"]


def test_sweep_netlist_level_reports_static_scope():
    """网表层复验必须标 static_only，且 before/after 与 fixed_count 自洽。"""
    for s in _sweep()["samples"]:
        nl = s["netlist_level"]
        assert nl["verification_scope"] == "static_only"
        assert nl["fixed_count"] == max(0, nl["before_violations"] - nl["after_violations"])


def test_sweep_rebuild_is_reproducible():
    """现算结果与落盘文件一致（--check 同一条路径），保证评委可一键核验。"""
    fresh = advice_sweep.build()
    assert advice_sweep._dump(fresh) == advice_sweep._dump(_sweep())
    assert advice_sweep.main(["--check"]) == 0
