"""第十二轮：主口径一键复现索引（只读派生、缺证据即 FAIL）。"""
from __future__ import annotations

import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pinpilot import reproduce

EXPECTED_IDS = {
    "rules_total", "rules_error", "rules_warn", "equiv_static", "goal_pins",
    "compile_case1", "compile_case2", "compile_case3", "compile_total",
    "mcp_steps", "mcp_tools", "guard", "materials",
}


def test_reproduce_summary_all_derived_and_pass():
    s = reproduce.build_summary()
    assert s["schema_version"] == "1"
    assert s["total"] >= 12 and s["total"] == len(s["items"])
    ids = {it["id"] for it in s["items"]}
    assert EXPECTED_IDS <= ids and len(ids) == len(s["items"])
    assert s["passed"] is True and s["pass_count"] == s["total"]
    for it in s["items"]:
        assert it["ok"] is True
        assert it["actual"] == it["expected"] and it["evidence"] and it["source"]
        assert it["missing_evidence"] == []


def test_reproduce_matches_frozen_numbers():
    s = reproduce.build_summary()
    got = {it["id"]: it["actual"] for it in s["items"]}
    assert got["rules_total"] == "34" and got["rules_error"] == "19" and got["rules_warn"] == "15"
    assert got["equiv_static"] == "11/15" and got["goal_pins"] == "3/10"
    assert got["compile_case1"] == "4/5" and got["compile_case2"] == "4/5"
    assert got["compile_case3"] == "4/5" and got["compile_total"] == "12/15"
    assert got["mcp_steps"] == "10" and got["mcp_tools"] == "5"
    assert got["guard"] == "3/3" and got["materials"] == "13/13"
    assert "只读派生" in s["note"] and "不新增结论" in s["note"]


def test_reproduce_missing_evidence_fails(tmp_path):
    s = reproduce.build_summary(root=str(tmp_path))
    assert s["passed"] is False and s["pass_count"] < s["total"]
    assert s["missing"] and "docs/provider_equiv.json" in s["missing"]
    failed = {it["id"] for it in s["items"] if not it["ok"]}
    assert {"equiv_static", "compile_case1", "mcp_steps", "guard", "materials"} <= failed
    # 缺证据项明确列出 missing_evidence，而不是静默通过
    assert any(it["missing_evidence"] for it in s["items"] if not it["ok"])


def test_reproduce_cli_json_and_text():
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PINPILOT_MOCK="1")
    p = subprocess.run([sys.executable, "-m", "pinpilot.cli", "reproduce", "--summary", "--json"],
                       cwd=reproduce.REPO_ROOT, capture_output=True, text=True,
                       encoding="utf-8", errors="replace", env=env, timeout=180)
    assert p.returncode == 0, p.stderr
    data = json.loads(p.stdout)
    assert data["schema_version"] == "1" and data["passed"] is True
    assert data["total"] >= 12 and data["pass_count"] == data["total"]
    p2 = subprocess.run([sys.executable, "-m", "pinpilot.cli", "reproduce", "--summary"],
                        cwd=reproduce.REPO_ROOT, capture_output=True, text=True,
                        encoding="utf-8", errors="replace", env=env, timeout=180)
    assert p2.returncode == 0 and "[PASS] rules_total" in p2.stdout
    assert "只读派生" in p2.stdout


def test_reproduce_text_lines_cover_all_items():
    s = reproduce.build_summary()
    lines = reproduce.summary_lines(s)
    assert len(lines) == s["total"]
    assert all(line.startswith("[PASS]") for line in lines)
    assert any("docs/provider_equiv.json" in line for line in lines)

def test_reproduce_cli_root_from_foreign_cwd(tmp_path):
    """非仓库 cwd 调用：默认仍按包所在仓库定位；--root 指向缺证据目录返回结构化 FAIL 而非异常。"""
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PINPILOT_MOCK="1",
               PYTHONPATH=reproduce.REPO_ROOT)
    p = subprocess.run([sys.executable, "-m", "pinpilot.cli", "reproduce", "--summary", "--json"],
                       cwd=str(tmp_path), capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env=env, timeout=180)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout)["passed"] is True
    p2 = subprocess.run([sys.executable, "-m", "pinpilot.cli", "reproduce", "--root",
                         str(tmp_path), "--json"],
                        cwd=str(tmp_path), capture_output=True, text=True, encoding="utf-8",
                        errors="replace", env=env, timeout=180)
    assert p2.returncode == 1
    data = json.loads(p2.stdout)
    assert data["passed"] is False and data["missing"]
    assert "docs/provider_equiv.json" in data["missing"]
