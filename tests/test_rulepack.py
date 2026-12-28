"""第十二轮：规则包版本化、变更影响 diff 与存档绑定。"""
from __future__ import annotations

import copy
import json
import os
import subprocess
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pinpilot import rulepack, rules
from pinpilot.runs import Run


def test_snapshot_matches_live_rules_and_is_in_sync():
    live = rulepack.snapshot()
    snap = rulepack.load_file(rulepack.snapshot_path())
    assert snap is not None
    d = rulepack.diff(snap, live)
    assert snap["hash"] == live["hash"], (
        "规则包已变更但 pinpilot/rulepack.json 未同步：需重评 15 份产物并重新绑定 "
        f"added={d['added']} removed={d['removed']} changed={[c['id'] for c in d['changed_rules']]}")
    assert snap["hash"] == rulepack.canonical_hash(rules.catalog())
    assert len(snap["hash"]) == 64
    assert snap["count"] == len(rules.catalog()) == 34
    assert snap["error"] == 19 and snap["warn"] == 15
    assert snap["rules"] == rules.catalog()


def test_evaluate_binds_rulepack_hash():
    res = rules.evaluate("void setup(){}\nvoid loop(){}\n", {"chip": "esp32s3", "pinmux": []})
    assert res["rulepack_hash"] == rulepack.current_hash()
    assert res["rulepack_hash"] == rulepack.snapshot()["hash"]


def test_diff_detects_add_remove_change_and_noop():
    a = rulepack.snapshot()
    same = rulepack.diff(a, copy.deepcopy(a))
    assert same["changed"] is False and same["requires_recheck"] is False
    assert same["added"] == [] and same["removed"] == [] and same["changed_rules"] == []

    b = copy.deepcopy(a)
    b["rules"] = [r for r in b["rules"] if r["id"] != "C08"]
    b["rules"].append({"id": "Z99", "name": "新增测试规则", "level": "warn",
                       "scope": "code", "source": "单测"})
    for r in b["rules"]:
        if r["id"] == "C01":
            r["level"] = "warn" if r["level"] != "warn" else "error"
    d = rulepack.diff(a, b)
    assert d["changed"] is True and d["requires_recheck"] is True
    assert d["removed"] == ["C08"] and d["added"] == ["Z99"]
    assert [c["id"] for c in d["changed_rules"]] == ["C01"]
    assert d["changed_rules"][0]["fields"]["level"]["from"] != d["changed_rules"][0]["fields"]["level"]["to"]
    assert set(d["affected_rule_ids"]) == {"C01", "C08", "Z99"}


def test_archive_binding_ok_and_old_unverified(tmp_path, monkeypatch):
    monkeypatch.setenv("PINPILOT_RUNS_DIR", str(tmp_path / "runs"))
    run = Run.create(chip="esp32s3", entry="cli")
    assert run.meta.get("rulepack_hash") == rulepack.current_hash()
    assert rulepack.check_archive(run.id)["status"] == "ok"

    # 模拟旧存档：meta 里没有 rulepack_hash → unverified，不误报 drift
    run.meta.pop("rulepack_hash", None)
    run.save()
    res = rulepack.check_archive(run.id)
    assert res["status"] == "unverified" and res["current_hash"] == rulepack.current_hash()
    assert rulepack.check_archive("nonexistent-run-id")["status"] == "not_found"


def test_cli_rulepack_version_and_diff(tmp_path):
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PINPILOT_MOCK="1")
    cwd = rulepack.REPO_ROOT
    p = subprocess.run([sys.executable, "-m", "pinpilot.cli", "rulepack", "--version", "--json"],
                       cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env=env, timeout=60)
    assert p.returncode == 0, p.stderr
    data = json.loads(p.stdout)
    assert data["schema_version"] == "1" and data["snapshot_in_sync"] is True
    assert data["hash"] == rulepack.current_hash() and data["count"] == 34

    a = rulepack.snapshot()
    b = copy.deepcopy(a)
    b["rules"] = b["rules"][:-1]
    b["hash"] = rulepack.canonical_hash(b["rules"])
    bp = tmp_path / "old.json"
    bp.write_text(json.dumps(b, ensure_ascii=False), encoding="utf-8")
    p2 = subprocess.run([sys.executable, "-m", "pinpilot.cli", "rulepack", "diff",
                         "--from", str(bp), "--to", "current", "--json"],
                        cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                        errors="replace", env=env, timeout=60)
    assert p2.returncode == 0, p2.stderr
    d = json.loads(p2.stdout)
    assert d["changed"] is True and d["requires_recheck"] is True
    assert d["added"] == [a["rules"][-1]["id"]] and d["removed"] == []


def test_cli_rulepack_unknown_and_archive_exit_codes(tmp_path, monkeypatch):
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PINPILOT_MOCK="1",
               PINPILOT_RUNS_DIR=str(tmp_path / "runs"))
    cwd = rulepack.REPO_ROOT
    p = subprocess.run([sys.executable, "-m", "pinpilot.cli", "rulepack", "diff",
                        "--from", "deadbeefdeadbeef", "--to", "current", "--json"],
                       cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", env=env, timeout=60)
    assert p.returncode == 2
    p2 = subprocess.run([sys.executable, "-m", "pinpilot.cli", "rulepack",
                         "--archive", "missing-id", "--json"],
                        cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                        errors="replace", env=env, timeout=60)
    assert p2.returncode == 2
    assert json.loads(p2.stdout)["status"] == "not_found"

def test_canonical_hash_ignores_order_but_detects_field_changes():
    """注释/字段顺序/列表顺序不影响 hash；规则字段变化必须改变 hash（DeepSeek 审查项 C）。"""
    cat = rules.catalog()
    rev = list(reversed(cat))
    reordered = [{k: r[k] for k in reversed(list(r.keys()))} for r in rev]
    assert rulepack.canonical_hash(cat) == rulepack.canonical_hash(rev)
    assert rulepack.canonical_hash(cat) == rulepack.canonical_hash(reordered)
    mutated = copy.deepcopy(cat)
    mutated[0]["level"] = "warn" if mutated[0]["level"] != "warn" else "error"
    assert rulepack.canonical_hash(mutated) != rulepack.canonical_hash(cat)
    renamed = copy.deepcopy(cat)
    renamed[0]["name"] = renamed[0]["name"] + "（改）"
    assert rulepack.canonical_hash(renamed) != rulepack.canonical_hash(cat)
