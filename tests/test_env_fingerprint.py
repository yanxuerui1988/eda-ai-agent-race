# -*- coding: utf-8 -*-
"""第十一轮：运行环境指纹 + 可复现命令清单（envfp.py / runs env.json / CLI env / runs --repro）。"""

from __future__ import annotations

import json

from pinpilot import envfp, server
from pinpilot.cli import build_parser, cmd_env, cmd_runs
from pinpilot.runs import Run, read_env, verify_run
from tests.test_server_api import _FakeHandler


def test_collect_schema_and_no_secret_values(monkeypatch):
    # 用整段占位形态的假 Key（全 x），避免把随机串写进仓库被明文令牌守门拦住
    secret = "sk-" + "x" * 32
    monkeypatch.setenv("DEEPSEEK_API_KEY", secret)
    monkeypatch.setenv("DASHSCOPE_API_KEY", "sk-" + "x" * 28)
    env = envfp.collect()
    assert env["schema_version"] == "1"
    assert env["python"]["version"]
    assert env["os"]["system"]
    assert "DEEPSEEK_API_KEY" in env["env_names"]
    dumped = json.dumps(env, ensure_ascii=False)
    assert secret not in dumped
    assert "DASHSCOPE_API_KEY" in env["env_names"]
    assert "x" * 28 not in dumped
    assert "不保证" in env["note"]
    assert envfp.summary_line(env).startswith("Python ")


def test_run_create_writes_env_and_manifest_verifies(monkeypatch, tmp_path):
    monkeypatch.setenv("PINPILOT_RUNS_DIR", str(tmp_path))
    run = Run.create(chip="esp32s3", provider="mock", model="mock-1",
                     goal="点亮 LED", source="tests/fixtures/esp32s3_schematic.json",
                     entry="cli")
    assert "env.json" in run.meta["artifacts"]
    env = read_env(run.id)
    assert env and env["schema_version"] == "1"
    assert "pinpilot.cli run" in env["repro_command"]
    assert "tests/fixtures/esp32s3_schematic.json" in env["repro_command"]
    assert "点亮 LED" in env["repro_command"]
    run.write("code.ino", "void setup(){}\nvoid loop(){}\n")
    run.finish(True)
    res = verify_run(run.id)
    assert res["status"] == "ok"
    assert "env.json" in res["files"] and res["files"]["env.json"] == "ok"


def test_repro_command_variants_and_quoting():
    cmd = envfp.repro_command({"entry": "advise", "chip": "esp32s3",
                               "source": 'a "b".json'})
    assert "pinpilot.cli advise" in cmd and "--verify" in cmd and "--record" in cmd
    assert 'a \\"b\\".json' in cmd
    cmd2 = envfp.repro_command({"entry": "web", "chip": "", "source": ""})
    assert "<网表或工程路径>" in cmd2
    assert "--model deepseek" in cmd2


def test_cli_env_json(capsys):
    args = build_parser().parse_args(["env", "--json"])
    assert cmd_env(args) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["schema_version"] == "1" and "python" in out and "env_names" in out


def test_runs_repro_ok_and_legacy_unverified(monkeypatch, tmp_path, capsys):
    monkeypatch.setenv("PINPILOT_RUNS_DIR", str(tmp_path))
    run = Run.create(chip="esp32s3", provider="mock", source="demo.json", entry="cli")
    args = build_parser().parse_args(["runs", "--repro", run.id, "--json"])
    assert cmd_runs(args) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["status"] == "ok" and out["env"] and out["repro_command"]
    assert out["schema_version"] == "1"

    # 旧存档无 env.json：不误报，标 unverified，并从 meta 推导命令
    legacy = tmp_path / "20261225-000000-esp32s3-legacy"
    legacy.mkdir(parents=True)
    (legacy / "meta.json").write_text(json.dumps({
        "id": legacy.name, "chip": "esp32s3", "provider": "mock",
        "source": "old.json", "entry": "cli", "goal": "旧目标"}), encoding="utf-8")
    args2 = build_parser().parse_args(["runs", "--repro", legacy.name, "--json"])
    assert cmd_runs(args2) == 0
    out2 = json.loads(capsys.readouterr().out)
    assert out2["status"] == "unverified" and out2["env"] is None
    assert "old.json" in out2["repro_command"] and "旧存档" in out2["note"]

    args3 = build_parser().parse_args(["runs", "--repro", "20990101-000000-x-nope", "--json"])
    assert cmd_runs(args3) == 2
    out3 = json.loads(capsys.readouterr().out)
    assert out3["status"] == "not_found"


def test_server_api_run_exposes_env_and_repro(monkeypatch, tmp_path):
    monkeypatch.setenv("PINPILOT_RUNS_DIR", str(tmp_path))
    run = Run.create(chip="esp32s3", provider="mock", source="s.json", entry="web")
    h = _FakeHandler()
    server.Handler._api_run(h, {"id": [run.id]})
    payload = h.calls[-1][2]
    assert payload["env"] and payload["env"]["schema_version"] == "1"
    assert "pinpilot.cli run" in payload["repro_command"]
    assert payload["integrity"]["status"] == "unverified"  # 未 finish 无 manifest，如实标注