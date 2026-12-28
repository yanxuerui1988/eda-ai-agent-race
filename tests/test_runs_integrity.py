# -*- coding: utf-8 -*-
"""运行存档完整性校验（manifest.json sha256）回归：runs.verify_run / CLI / API。"""

from __future__ import annotations

import json

from pinpilot import server
from pinpilot.cli import build_parser, cmd_runs
from pinpilot.runs import Run, verify_run
from tests.test_server_api import _FakeHandler


def _make_run(monkeypatch, tmp_path, ok=True):
    monkeypatch.setenv("PINPILOT_RUNS_DIR", str(tmp_path))
    run = Run.create(chip="esp32s3", provider="deepseek", entry="test")
    run.write("code.ino", "void setup() {}\nvoid loop() {}\n")
    run.write("parsed.json", {"chip": "esp32s3", "pinmux": []})
    run.stage("static", "pass", detail="ok")
    run.finish(ok)
    return run


def test_finish_writes_manifest_and_verify_ok(monkeypatch, tmp_path):
    run = _make_run(monkeypatch, tmp_path)
    manifest = json.loads((tmp_path / run.id / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["schema_version"] == "1" and manifest["algo"] == "sha256"
    assert set(manifest["files"]) == {"env.json", "code.ino", "parsed.json"}
    res = verify_run(run.id)
    assert res["status"] == "ok" and res["checked"] == 3
    assert res["mismatched"] == [] and res["missing"] == []
    assert res["files"] == {"env.json": "ok", "code.ino": "ok", "parsed.json": "ok"}


def test_tamper_one_byte_detected(monkeypatch, tmp_path):
    run = _make_run(monkeypatch, tmp_path)
    p = tmp_path / run.id / "code.ino"
    data = bytearray(p.read_bytes())
    data[-1] ^= 0x01
    p.write_bytes(bytes(data))
    res = verify_run(run.id)
    assert res["status"] == "mismatch"
    assert res["mismatched"] == ["code.ino"]
    assert res["files"]["parsed.json"] == "ok"


def test_missing_artifact_detected(monkeypatch, tmp_path):
    run = _make_run(monkeypatch, tmp_path)
    (tmp_path / run.id / "parsed.json").unlink()
    res = verify_run(run.id)
    assert res["status"] == "missing"
    assert res["missing"] == ["parsed.json"]


def test_legacy_run_without_manifest_is_unverified(monkeypatch, tmp_path):
    monkeypatch.setenv("PINPILOT_RUNS_DIR", str(tmp_path))
    old = tmp_path / "20261225-000000-esp32s3-legacy"
    old.mkdir(parents=True)
    (old / "meta.json").write_text(json.dumps({"id": old.name, "chip": "esp32s3"}),
                                   encoding="utf-8")
    (old / "code.ino").write_text("old", encoding="utf-8")
    res = verify_run(old.name)
    assert res["status"] == "unverified"
    assert res["checked"] == 0
    assert "旧存档" in res.get("note", "")


def test_unknown_run_not_found(monkeypatch, tmp_path):
    monkeypatch.setenv("PINPILOT_RUNS_DIR", str(tmp_path))
    assert verify_run("20990101-000000-esp32s3-nope")["status"] == "not_found"
    assert verify_run("../escape")["status"] == "not_found"


def test_cli_runs_verify_json_and_exit_codes(monkeypatch, tmp_path, capsys):
    run = _make_run(monkeypatch, tmp_path)
    args = build_parser().parse_args(["runs", "--verify", run.id, "--json"])
    assert cmd_runs(args) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "ok" and out["schema_version"] == "1"

    p = tmp_path / run.id / "parsed.json"
    p.write_text("{}", encoding="utf-8")
    assert cmd_runs(args) == 1
    out2 = json.loads(capsys.readouterr().out)
    assert out2["status"] == "mismatch"

    args_text = build_parser().parse_args(["runs", "--verify", run.id])
    assert cmd_runs(args_text) == 1
    assert "哈希不匹配" in capsys.readouterr().out

    args_missing = build_parser().parse_args(
        ["runs", "--verify", "20990101-000000-esp32s3-nope", "--json"])
    assert cmd_runs(args_missing) == 2
    capsys.readouterr()


def test_server_api_run_verify(monkeypatch, tmp_path):
    run = _make_run(monkeypatch, tmp_path)
    h = _FakeHandler()
    server.Handler._api_run_verify(h, {"id": [run.id]})
    kind, status, payload = h.calls[-1]
    assert kind == "json" and status == 200 and payload["status"] == "ok"

    h2 = _FakeHandler()
    server.Handler._api_run_verify(h2, {"id": ["20990101-000000-esp32s3-nope"]})
    assert h2.calls[-1][1] == 404

    h3 = _FakeHandler()
    server.Handler._api_run_verify(h3, {})
    assert h3.calls[-1][1] == 400

    h4 = _FakeHandler()
    server.Handler._api_run(h4, {"id": [run.id]})
    payload4 = h4.calls[-1][2]
    assert payload4["integrity"]["status"] == "ok"