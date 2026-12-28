# -*- coding: utf-8 -*-
"""Pin Advisor 落盘审计（--record / runs.record_advice）离线回归。

全部用 tmp_path + PINPILOT_RUNS_DIR 隔离，不污染真实 runs/。
"""

from __future__ import annotations

import json

from pinpilot import runs
from pinpilot.cli import build_parser, cmd_advise
from tests.test_server_api import CONFLICT_FIXTURE


def _isolate(tmp_path, monkeypatch):
    root = tmp_path / "runs"
    monkeypatch.setenv("PINPILOT_RUNS_DIR", str(root))
    return root


def test_cli_record_writes_advice_json(tmp_path, monkeypatch, capsys):
    _isolate(tmp_path, monkeypatch)
    args = build_parser().parse_args(
        ["advise", "--netlist", str(CONFLICT_FIXTURE), "--chip", "esp32s3",
         "--verify", "--record"])
    assert cmd_advise(args) == 0
    out = capsys.readouterr().out
    assert "[PinPilot] 已写入存档 runs/" in out and "advice.json" in out

    found = list((tmp_path / "runs").glob("*/advice.json"))
    assert len(found) == 1
    payload = json.loads(found[0].read_text(encoding="utf-8"))
    assert payload["chip"] == "esp32s3"
    assert payload["advices"][0]["pin"] == "GPIO43"
    assert payload["advices"][0]["why_not"]["counts"]
    assert payload["advices"][0]["candidates"][0]["evidence"]
    assert payload["verification"]["before"]["violation_count"] == 1
    assert payload["verification"]["after"]["violation_count"] == 0
    assert payload["source"] == str(CONFLICT_FIXTURE)


def test_record_meta_entry_and_stage(tmp_path, monkeypatch):
    _isolate(tmp_path, monkeypatch)
    rec = runs.record_advice({"chip": "esp32s3", "violation_count": 1,
                              "advices": [], "verification": {
                                  "before": {"violation_count": 1},
                                  "after": {"violation_count": 0}}},
                             chip="esp32s3")
    back = runs.Run.load(rec["id"])
    assert back is not None
    assert back.meta["entry"] == "advise"
    assert back.meta["chip"] == "esp32s3"
    assert "静态复验 1 → 0" in back.meta["goal"]
    assert back.meta["artifacts"] == ["env.json", "advice.json"]
    assert back.meta["stages"][0]["name"] == "advise"
    assert back.meta["stages"][0]["status"] == "pass"
    assert back.meta["ok"] is True


def test_list_runs_sees_advice_archive(tmp_path, monkeypatch, capsys):
    _isolate(tmp_path, monkeypatch)
    assert runs.list_runs() == []
    args = build_parser().parse_args(
        ["advise", "--netlist", str(CONFLICT_FIXTURE), "--chip", "esp32s3",
         "--record"])
    assert cmd_advise(args) == 0
    capsys.readouterr()

    items = runs.list_runs()
    assert len(items) == 1
    assert items[0]["entry"] == "advise"
    assert items[0]["chip"] == "esp32s3"
    assert runs.summarize()["total"] == 1
