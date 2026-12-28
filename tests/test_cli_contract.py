# -*- coding: utf-8 -*-
"""CLI / API 机器可读契约回归（schema_version / verification_scope / 退出码）。

约定：
- verify_advice 必带 verification_scope == "static_only"，note 注明不得作为可交付结论；
- CLI advise JSON 顶层、GET /api/advise 响应顶层、diff --json 顶层均带 schema_version == "1"；
- 退出码沿用现状：0 成功 / 1 业务失败 / 2 参数或输入错误（diff 缺文件返回 2），README 有书面约定。
"""

from __future__ import annotations

import json
from pathlib import Path

from pinpilot import advisor
from pinpilot.cli import build_parser, cmd_advise, cmd_diff
from pinpilot import server
from tests.test_advisor import _netlist
from tests.test_server_api import CONFLICT_FIXTURE, _FakeHandler, _reset_state

ROOT = Path(__file__).resolve().parent.parent


def test_verify_advice_scope_and_note():
    nl = _netlist("esp32s3", [("NET_LED", "GPIO43")])
    v = advisor.verify_advice(nl, "esp32s3")
    assert v["verification_scope"] == "static_only"
    assert v["note"] == "仅静态复验，未编译未上板，不得作为可交付结论"
    assert "可交付" in v["note"]


def test_cli_advise_json_has_schema_version(capsys):
    args = build_parser().parse_args(
        ["advise", "--netlist", str(CONFLICT_FIXTURE), "--chip", "esp32s3", "--verify"])
    assert cmd_advise(args) == 0
    out = capsys.readouterr().out
    payload, _ = json.JSONDecoder().raw_decode(out.lstrip())
    assert payload["schema_version"] == "1"
    assert payload["verification"]["verification_scope"] == "static_only"
    assert "不得作为可交付结论" in payload["verification"]["note"]
    assert payload["advices"][0]["pin"] == "GPIO43"


def test_api_advise_has_schema_version_and_scope(tmp_path, monkeypatch):
    _reset_state(tmp_path, monkeypatch)
    h = _FakeHandler()
    server.Handler._api_parse(h, {"netlist": [str(CONFLICT_FIXTURE)]})
    assert h.calls[-1][1] == 200
    h2 = _FakeHandler()
    server.Handler._api_advise(h2, {})
    kind, status, payload = h2.calls[-1]
    assert kind == "json" and status == 200
    assert payload["schema_version"] == "1"
    assert payload["verification"]["verification_scope"] == "static_only"
    assert "不得作为可交付结论" in payload["verification"]["note"]


def test_cli_diff_json_has_schema_version(tmp_path, capsys):
    old = tmp_path / "old.json"
    new = tmp_path / "new.json"
    old.write_text(json.dumps(_netlist("esp32s3", [("NET_LED", "GPIO2")]),
                              ensure_ascii=False), encoding="utf-8")
    new.write_text(json.dumps(_netlist("esp32s3", [("NET_LED", "GPIO2"),
                                                    ("NET_KEY", "GPIO4")]),
                              ensure_ascii=False), encoding="utf-8")
    args = build_parser().parse_args(
        ["diff", "--old", str(old), "--new", str(new), "--json"])
    assert cmd_diff(args) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["schema_version"] == "1"
    assert payload["pins_added"] == [{"pin": "GPIO4", "net": "NET_KEY"}]
    assert payload["need_regenerate"] is True


def test_cli_diff_missing_file_exit_code_2(tmp_path, capsys):
    args = build_parser().parse_args(
        ["diff", "--old", str(tmp_path / "nope.json"),
         "--new", str(tmp_path / "nope2.json")])
    assert cmd_diff(args) == 2
    assert "错误" in capsys.readouterr().err


def test_readme_documents_contract_and_exit_codes():
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    assert "退出码约定" in readme
    assert "schema_version" in readme
    assert "verification_scope" in readme
    assert "static_only" in readme
    assert "不得作为可交付结论" in readme