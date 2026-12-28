# -*- coding: utf-8 -*-
"""第十四轮：失败复现包（reproduce --case）——最小网表 + 代码 + 命令 + 预期 + 诊断码。"""
from __future__ import annotations

import json
import os
import subprocess
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pinpilot import casepack

REPO = casepack.REPO_ROOT


def _cli(args, cwd=None, timeout=180):
    env = dict(os.environ, PYTHONIOENCODING="utf-8", PINPILOT_MOCK="1", PYTHONPATH=REPO)
    return subprocess.run([sys.executable, "-m", "pinpilot.cli"] + args,
                          cwd=str(cwd or REPO), capture_output=True, text=True,
                          encoding="utf-8", errors="replace", env=env, timeout=timeout)


def _fake_run(runs_root, run_id="20260101-000000-esp32s3-mock"):
    rdir = os.path.join(str(runs_root), run_id)
    os.makedirs(rdir, exist_ok=True)
    meta = {
        "id": run_id, "created_at": "2026-01-01T00:00:00+08:00", "chip": "esp32s3",
        "provider": "deepseek", "model": "deepseek-chat", "ok": False,
        "artifacts": ["code_r1.ino", "parsed.json"],
        "stages": [
            {"name": "static", "status": "pass", "errors": [], "seconds": 0.01},
            {"name": "compile", "status": "fail", "seconds": 3.2,
             "errors": ["[E_COMPILE_FAILED] error: 'GPIO99' was not declared"]},
            {"name": "serial", "status": "skip", "errors": [], "seconds": None},
        ],
    }
    with open(os.path.join(rdir, "meta.json"), "w", encoding="utf-8") as fh:
        json.dump(meta, fh, ensure_ascii=False)
    pinmux = {"chip": "esp32s3", "pinmux": [
        {"net": "NET_LED", "chip_pin": "GPIO2", "component": "U1",
         "function": "GPIO_OUTPUT", "direction": "output"},
        {"net": "NET_KEY", "chip_pin": "GPIO3", "component": "U1",
         "function": "GPIO_INPUT", "direction": "input"},
    ]}
    with open(os.path.join(rdir, "parsed.json"), "w", encoding="utf-8") as fh:
        json.dump(pinmux, fh, ensure_ascii=False)
    with open(os.path.join(rdir, "code_r1.ino"), "w", encoding="utf-8") as fh:
        fh.write("void setup(){ Serial.begin(115200); }\nvoid loop(){ Serial.println(\"PINPilot_OK\"); }\n")
    return run_id


def test_bundle_from_run_archive(tmp_path, monkeypatch):
    monkeypatch.setenv("PINPILOT_RUNS_DIR", str(tmp_path / "runs"))
    rid = _fake_run(tmp_path / "runs")
    b = casepack.build_bundle(rid, root=REPO)
    assert b["status"] == "ok" and b["kind"] == "run"
    assert b["ok"] is False and b["failing_stage"] == "compile"
    assert b["chip"] == "esp32s3"
    assert b["diagnostics"]["stage_hint_code"] == "E_COMPILE_FAILED"
    assert b["netlist"]["available"] and b["netlist"]["pin_count"] == 2
    assert b["code"]["available"] and b["code"]["has_pinpilot_ok"] is True
    assert len(b["code"]["sha256"]) == 64
    assert "compile 阶段未通过" in b["expected"]["verdict"]
    assert b["replay"]["needs_hardware"] is False


def test_bundle_from_hil_report_serial_fail():
    """siliconflow 串口 0 字节（真机不利样本）：失败点在板端，离线只能重放静态部分。"""
    b = casepack.build_bundle("case2_siliconflow", root=REPO)
    assert b["status"] == "ok" and b["kind"] == "hil_report"
    assert b["ok"] is False and b["failing_stage"] == "serial"
    assert b["replay"]["needs_hardware"] is True
    assert b["code"]["path"].endswith("generated_case2_siliconflow.ino")
    assert b["netlist"]["available"] and b["netlist"]["pin_count"] >= 3
    assert "C09" in b["diagnostics"]["rule_ids"]
    assert b["diagnostics"]["stage_hint_code"] == "W_STATIC_ONLY"
    assert all(s["ok"] for s in b["expected"]["static_view"])
    assert "不得把离线结果当成板端结论" in b["replay"]["boundary"]


def test_bundle_static_only_keeps_overall_fail():
    b = casepack.build_bundle("case2_siliconflow", root=REPO, static_only=True)
    assert b["static_only_requested"] is True
    assert b["ok"] is False and "static_only_note" in b["expected"]


def test_bundle_static_fail_sample():
    """zhipu 产物静态就不过（幻觉脚 + UART0 当普通 IO）。"""
    b = casepack.build_bundle("case3_zhipu", root=REPO)
    assert b["status"] == "ok"
    assert b["failing_stage"] == "static"
    assert b["diagnostics"]["stage_hint_code"] == "E_STATIC_VERIFY"
    assert b["replay"]["needs_hardware"] is False
    assert "可在离线静态复验中重现" in b["replay"]["boundary"]


def test_unknown_and_ambiguous_case():
    b = casepack.build_bundle("no_such_case_xyz", root=REPO)
    assert b["status"] == "not_found" and b["candidates"] == []
    amb = casepack.build_bundle("case3", root=REPO)
    assert amb["status"] == "ambiguous" and len(amb["candidates"]) > 1
    p = _cli(["reproduce", "--case", "no_such_case_xyz"])
    assert p.returncode == 2 and "manifest id" in (p.stderr + p.stdout)
    # 关键词搜索收敛为显式开关
    p2 = _cli(["reproduce", "--case", "no_such_case_xyz", "--fuzzy"])
    assert p2.returncode == 1 and "not_found" in p2.stdout


def test_write_bundle_files(tmp_path):
    b = casepack.build_bundle("case2_siliconflow", root=REPO)
    out = tmp_path / "pack"
    files = casepack.write_bundle(b, str(out))
    names = sorted(os.path.basename(f) for f in files)
    assert names == ["REPLAY.md", "case.json", "code.ino", "netlist.json"]
    md = (out / "REPLAY.md").read_text(encoding="utf-8")
    assert "复现命令" in md and "串口" in md and b["code"]["sha256"][:16] in md
    case = json.loads((out / "case.json").read_text(encoding="utf-8"))
    assert case["schema_version"] == "1" and case["case_id"] == "case2_hil_esp12f_siliconflow"
    net = json.loads((out / "netlist.json").read_text(encoding="utf-8"))
    assert set(["meta", "components", "nets"]).issubset(net.keys())
    assert net["meta"]["note"].startswith("只保留主控元件")


def test_minimal_netlist_keeps_non_mcu_pins():
    """保真：同一 net 上的非主控 pin 与相关器件必须保留，否则器件/引脚判据会丢。"""
    b = casepack.build_bundle("case2_siliconflow", root=REPO)
    net = b["netlist"]
    assert net["fidelity_scope"] == "partial_static_only"
    assert net["kept_nets"] >= 1 and net["pruned_nets"] >= 1
    assert net["kept_components"] >= 2      # 主控 + 至少一个电阻/LED
    raw = net["raw"]
    refs = [c["ref"] for c in raw["components"]]
    assert "U1" in refs and len(refs) > 1
    # 保留的 net 里必须既有主控脚也有非主控脚
    mixed = [n for n in raw["nets"]
             if any(p["component"] == "U1" for p in n["pins"])
             and any(p["component"] != "U1" for p in n["pins"])]
    assert mixed, "同 net 的非主控 pin 被裁掉了"


def test_bindings_gate_pass():
    """重放绑定：缺哈希只能标 unverified，不能算 PASS。"""
    b = casepack.build_bundle("case2_siliconflow", root=REPO)
    bd = b["bindings"]
    assert bd["expected_schema"] == "1"
    assert len(bd["rulepack_hash"]) == 64 and len(bd["code_sha256"]) == 64
    assert len(bd["netlist_sha256"]) == 64
    assert "mismatch" in bd["criteria"] and "unverified" in bd["criteria"]
    # ready→bound：绑定齐全只代表可重放，绝不能显示 PASS
    assert b["replay"]["verdict"] == "bound" and b["replay"]["passed"] is False
    assert bd["binding_scope"] == "example"
    assert "离线" in bd["verification_scope"]
    run_ok = casepack.build_bundle("case3_zhipu", root=REPO)
    assert "可重放" in run_ok["bindings"]["verification_scope"]


def test_missing_code_binding_is_unverified():
    """无代码产物的样本不能自称 ready：必须标 unverified 并列出缺失绑定。"""
    b = casepack.build_bundle("case2_hil_esp01", root=REPO)
    assert b["status"] == "ok"
    assert b["replay"]["verdict"] == "unverified"
    assert "code_sha256" in (b["bindings"].get("missing") or [])
    assert b["bindings"]["netlist_binding_note"].startswith("网表 sha256 绑的是")
    # 命令必须是绝对路径，从任意 cwd 都能跑
    for cmd in b["replay"]["commands"]:
        if "reproduce --case" in cmd:
            continue
        assert "<out_dir>" in cmd or os.path.isabs(cmd.split('"')[1])


def test_cli_case_json_contract(tmp_path):
    p = _cli(["reproduce", "--case", "case2_hil_esp12f_siliconflow", "--json"], cwd=tmp_path)
    assert p.returncode == 0, p.stderr
    data = json.loads(p.stdout)
    assert data["schema_version"] == "1" and data["status"] == "ok"
    assert data["expected"]["failing_stage"] == "serial"
    assert data["source"]["sha256"]

def _actual_from(bundle, **over):
    stages = []
    for st in bundle["stages"]:
        stages.append({"stage": st["stage"],
                       "status": "skip" if st["skipped"] else ("pass" if st["ok"] else "fail"),
                       "errors": st["errors"], "warnings": st["warnings"]})
    bd = bundle["bindings"]
    data = {"rulepack_hash": bd["rulepack_hash"], "code_sha256": bd["code_sha256"],
            "netlist_sha256": bd["netlist_sha256"], "stages": stages}
    data.update(over)
    return data


def test_manifest_ids_are_explicit():
    mani = casepack.load_manifest(REPO)
    assert mani.get("exists") is True
    cases = mani["cases"]
    assert len(cases) >= 10
    key = "case2_hil_esp12f_siliconflow"
    assert cases[key]["expected_stage"] == "serial"
    assert len(cases[key]["source_sha256"]) == 64
    # id 命中 manifest 时不再走关键词，自然不歧义
    res = casepack.resolve_case(key, root=REPO)
    assert res["status"] == "ok" and "manifest" in res["note"]


def test_verify_replay_four_verdicts():
    b = casepack.build_bundle("case2_siliconflow", root=REPO)
    assert casepack.verify_replay(b, _actual_from(b))["verdict"] == "PASS"
    assert casepack.verify_replay(b, _actual_from(b, code_sha256="0" * 64))["verdict"] == "mismatch"
    assert casepack.verify_replay(
        b, _actual_from(b, rulepack_hash="f" * 64))["verdict"] == "rulepack_mismatch"
    assert casepack.verify_replay(b, {"stages": []})["verdict"] == "unverified"
    # 阶段 ok 翻转也是 mismatch
    bad = _actual_from(b)
    bad["stages"][-1]["status"] = "pass"
    assert casepack.verify_replay(b, bad)["verdict"] == "mismatch"


def test_cli_check_exit_codes(tmp_path):
    b = casepack.build_bundle("case2_siliconflow", root=REPO)
    ok = tmp_path / "actual.json"
    ok.write_text(json.dumps(_actual_from(b), ensure_ascii=False), encoding="utf-8")
    p = _cli(["reproduce", "--case", "case2_hil_esp12f_siliconflow", "--check", str(ok)])
    assert p.returncode == 0 and "PASS" in p.stdout
    bad = tmp_path / "bad.json"
    bad.write_text(json.dumps(_actual_from(b, code_sha256="1" * 64), ensure_ascii=False),
                   encoding="utf-8")
    p2 = _cli(["reproduce", "--case", "case2_hil_esp12f_siliconflow", "--check", str(bad)])
    assert p2.returncode == 1 and "mismatch" in p2.stdout

def test_manifest_freshness_tool():
    r = subprocess.run([sys.executable, os.path.join(REPO, "tools", "check_casepack_manifest.py")],
                       cwd=REPO, capture_output=True, text=True, encoding="utf-8",
                       errors="replace", timeout=120)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "PASS" in r.stdout


def test_verify_replay_stricter_fields():
    b = casepack.build_bundle("case2_siliconflow", root=REPO)
    # 告警条数漂移 = mismatch
    fewer = _actual_from(b)
    fewer["stages"][0]["warnings"] = fewer["stages"][0]["warnings"][:-1]
    assert casepack.verify_replay(b, fewer)["verdict"] == "mismatch"
    # 诊断码不同 = mismatch
    wrong = _actual_from(b)
    wrong["diagnostics"] = {"stage_hint_code": "E_COMPILE_FAILED"}
    assert casepack.verify_replay(b, wrong)["verdict"] == "mismatch"
    # 失败阶段不同 = mismatch
    st = _actual_from(b, failing_stage="compile")
    assert casepack.verify_replay(b, st)["verdict"] == "mismatch"

def test_verify_replay_rejects_unbound_actual(tmp_path):
    """缺口A：actual 不自报三哈希时不得判 PASS。"""
    b = casepack.build_bundle("case2_hil_esp12f_siliconflow", root=REPO)
    naked = _actual_from(b)
    for k in ("rulepack_hash", "code_sha256", "netlist_sha256"):
        naked.pop(k, None)
    res = casepack.verify_replay(b, naked)
    assert res["verdict"] == "unverified" and "未声明绑定" in res["note"]
    f = tmp_path / "naked.json"
    f.write_text(json.dumps(naked, ensure_ascii=False), encoding="utf-8")
    p = _cli(["reproduce", "--case", "case2_hil_esp12f_siliconflow", "--check", str(f)],
             cwd=REPO)
    assert p.returncode == 1


def test_verify_replay_rule_set_equality():
    """多出规则编号同样算 mismatch（不只查缺失）。"""
    b = casepack.build_bundle("case3_zhipu", root=REPO)
    a = _actual_from(b)
    a["stages"][0]["errors"].append("[C99] extra")
    res = casepack.verify_replay(b, a)
    assert res["verdict"] == "mismatch"
    assert any("多出" in d for d in res["diffs"])

def test_replay_static_only_pass(tmp_path):
    """执行器真跑规则库：静态失败样本应复现，且只能给 STATIC_ONLY_MATCH。"""
    from pinpilot import replay as replay_mod
    b = casepack.build_bundle("case3_hil_esp01_zhipu", root=REPO)
    a = replay_mod.run_replay(b, root=REPO)
    assert a["stages"] and a["stages"][0]["stage"] == "static"
    assert all(a.get(k) for k in ("rulepack_hash", "code_sha256", "netlist_sha256"))
    res = casepack.verify_replay(b, a)
    assert res["verdict"] == "STATIC_ONLY_MATCH"
    f = tmp_path / "actual.json"
    f.write_text(json.dumps(a, ensure_ascii=False), encoding="utf-8")
    p = _cli(["reproduce", "--case", "case3_hil_esp01_zhipu", "--replay",
              "--check", str(f)], cwd=REPO)
    assert p.returncode == 0 and "STATIC_ONLY_MATCH" in p.stdout


def test_replay_refuses_board_sample():
    """失败点在板端的样本，静态重放必须判 unverified，不能冒充全链一致。"""
    from pinpilot import replay as replay_mod
    b = casepack.build_bundle("case2_hil_esp12f_siliconflow", root=REPO)
    a = replay_mod.run_replay(b, root=REPO)
    assert a["stages"][0]["stage"] == "static"
    res = casepack.verify_replay(b, a)
    assert res["verdict"] == "unverified" and "serial" in res["note"]


def test_replay_without_code_is_empty():
    from pinpilot import replay as replay_mod
    b = casepack.build_bundle("case3_hil_esp01", root=REPO)
    if not b["code"]["available"]:
        a = replay_mod.run_replay(b, root=REPO)
        assert a["stages"] == [] and "没有代码" in a["note"]

def test_replay_commands_use_canonical_id():
    """命令文本必须写规范 id，且 advise 指向落盘包里的最小网表。"""
    b = casepack.build_bundle("case2_siliconflow", root=REPO)  # 关键词输入
    assert b["case_id"] == "case2_hil_esp12f_siliconflow"
    cmds = b["replay"]["commands"]
    assert any('reproduce --case "case2_hil_esp12f_siliconflow"' in c for c in cmds)
    assert any("<out_dir>/netlist.json" in c for c in cmds)
    assert not any('"case2_siliconflow"' in c for c in cmds)

def test_replay_verdict_name_has_no_pass():
    """判定名不得含 PASS：静态一致不等于样本通过（DeepSeek 第十八轮意见）。"""
    from pinpilot import replay as replay_mod
    for cid in ("case3_hil_esp01_zhipu", "case2_hil_esp12f_moonshot"):
        b = casepack.build_bundle(cid, root=REPO)
        a = replay_mod.run_replay(b, root=REPO)
        res = casepack.verify_replay(b, a)
        assert res["verdict"] == "STATIC_ONLY_MATCH"
        assert "PASS" not in res["verdict"]
        assert "未重放" in res["note"]


def test_replay_note_distinguishes_static_pass_and_static_fail():
    """静态阶段过 / 静态阶段复现失败，note 要能区分，不能都写成“一致”。"""
    from pinpilot import replay as replay_mod
    b_fail = casepack.build_bundle("case3_hil_esp01_zhipu", root=REPO)
    r_fail = casepack.verify_replay(b_fail, replay_mod.run_replay(b_fail, root=REPO))
    b_ok = casepack.build_bundle("case2_hil_esp12f_moonshot", root=REPO)
    r_ok = casepack.verify_replay(b_ok, replay_mod.run_replay(b_ok, root=REPO))
    assert "复现了预期失败" in r_fail["note"]
    assert "静态阶段一致" in r_ok["note"]


def test_replay_commands_point_into_out_dir_only():
    """commands 只引用 <out_dir>，不把仓库绝对路径写进可交付命令（WorkBuddy 第十八轮观察）。"""
    b = casepack.build_bundle("case2_hil_esp12f_siliconflow", root=REPO)
    cmds = b["replay"]["commands"]
    assert cmds[0].startswith("python -m pinpilot.cli reproduce --case")
    assert "<out_dir>" in cmds[0]
    assert any("<out_dir>/code.ino" in c for c in cmds)
    assert any("--netlist \"<out_dir>/netlist.json\"" in c and "--code" in c for c in cmds)
    assert not any(REPO in c for c in cmds)

def test_runner_skips_when_prereq_missing(tmp_path):
    """缺前置（arduino-cli）必须 SKIPPED_ENV_MISSING，一条命令都不跑、不给任何判定。"""
    from pinpilot import runner
    b = casepack.build_bundle("case3_hil_esp01_zhipu", root=REPO)
    env = {"python": sys.executable, "arduino_cli": "", "missing": ["arduino-cli"],
           "cores": [], "hint": ["未找到 arduino-cli"]}
    res = runner.run_bundle(b, str(tmp_path / "out"), root=REPO, env=env)
    assert res["status"] == runner.STATUS_SKIP
    assert res["steps"] == [] and res["verdict"] is None
    assert "arduino-cli" in res["note"]
    assert runner.status_exit(res) == 3


def test_runner_probe_reports_missing_arduino_cli():
    """探针要如实报缺失，并把安装提示带出来。"""
    from pinpilot import runner
    info = runner.probe_env(python=sys.executable, arduino_cli="C:/definitely/not/here.exe")
    assert "arduino-cli" in info["missing"]
    assert info["hint"]


def test_runner_cli_run_exit_3_when_env_missing(tmp_path):
    """CLI --run 在缺前置时退出码必须是 3，不能是 0（否则会被读成跑通了）。"""
    env = dict(os.environ)
    env["ARDUINO_CLI"] = str(tmp_path / "no-such-arduino-cli.exe")
    p = subprocess.run([sys.executable, "-m", "pinpilot.cli", "reproduce",
                        "--case", "case3_hil_esp01_zhipu", "--run",
                        "--out", str(tmp_path / "b")],
                       cwd=REPO, capture_output=True, text=True, env=env, timeout=180)
    assert p.returncode == 3, p.stdout + p.stderr
    assert "SKIPPED_ENV_MISSING" in p.stdout


def test_runner_ok_path_runs_commands_in_order(monkeypatch, tmp_path):
    """前置齐全时按 materialize→replay→verify→report→advise 顺序跑，判定只认 verify。"""
    from pinpilot import runner
    seen = []

    def fake_step(py, args, root, timeout):
        seen.append(args[0])
        text = ""
        if args[0] == "reproduce" and "--check" in args:
            text = json.dumps({"verdict": "STATIC_ONLY_MATCH"})
        return {"cmd": " ".join(args), "exit": 0, "stdout": text,
                "stdout_tail": [text] if text else [], "stderr_tail": []}

    out_dir = tmp_path / "b"
    out_dir.mkdir()
    for name in ("case.json", "netlist.json", "code.ino"):
        (out_dir / name).write_text("{}", encoding="utf-8")
    orig_exists = runner.os.path.exists
    monkeypatch.setattr(runner.os.path, "exists",
                        lambda p: True if "actual.json" in str(p) else orig_exists(p))
    monkeypatch.setattr(runner, "_step", fake_step)
    b = casepack.build_bundle("case3_hil_esp01_zhipu", root=REPO)
    env = {"python": sys.executable, "arduino_cli": "x", "missing": [],
           "cores": ["esp8266:esp8266"], "hint": [], "arduino_cli_version": "0.36.0"}
    res = runner.run_bundle(b, str(out_dir), root=REPO, env=env)
    assert res["status"] == runner.STATUS_OK
    assert res["verdict"] == "STATIC_ONLY_MATCH"
    assert seen == ["reproduce", "reproduce", "reproduce", "report", "advise"]
    assert runner.status_exit(res) == 0


# ---------- 第二十轮：跨样本判定矩阵（DeepSeek 选 B） ----------

def test_matrix_covers_all_manifest_ids():
    """矩阵必须覆盖 manifest 全部样本，且判定只落在五态里。"""
    from pinpilot import casepack_matrix
    mat = casepack_matrix.build_matrix(REPO)
    ids = set((casepack.load_manifest(REPO).get("cases") or {}).keys())
    got = {r["case_id"] for r in mat["rows"]}
    assert ids and ids == got
    assert mat["total"] == len(ids)
    for row in mat["rows"]:
        assert row["verdict"] in casepack_matrix.VERDICTS, row
        assert sum(mat["counts"].values()) == mat["total"]


def test_matrix_known_verdicts_are_honest():
    """静态过的样本只能给 STATIC_ONLY_MATCH；缺代码/失败在板端的必须是 unverified。"""
    from pinpilot import casepack_matrix
    rows = {r["case_id"]: r for r in casepack_matrix.build_matrix(REPO)["rows"]}
    assert rows["case3_hil_esp01_zhipu"]["verdict"] == "STATIC_ONLY_MATCH"
    assert rows["case2_hil_esp12f_moonshot"]["verdict"] == "STATIC_ONLY_MATCH"
    # 缺代码证据：不能判成任何"一致"
    assert rows["case2_hil"]["verdict"] == "unverified"
    assert not rows["case2_hil"]["replayed"]
    # 失败点在 serial：纯静态重放无法复核
    assert rows["case2_hil_esp12f_siliconflow"]["verdict"] == "unverified"


def test_matrix_markdown_has_header_and_every_row(tmp_path):
    """Markdown 必须带表头且每个样本一行，便于评委直接核对。"""
    from pinpilot import casepack_matrix
    mat = casepack_matrix.build_matrix(REPO)
    md = casepack_matrix.matrix_markdown(mat)
    assert md.startswith("# PinPilot 失败样本判定矩阵")
    table = [ln for ln in md.splitlines() if ln.startswith("| ")]
    assert len(table) == mat["total"] + 2  # 表头 + 分隔行 + 每样本一行
    for row in mat["rows"]:
        assert row["case_id"] in md
    assert "不当作全链通过" in md


def test_cli_matrix_writes_file(tmp_path):
    """CLI --matrix --matrix-out 必须 exit 0 且落出可读 Markdown。"""
    out = tmp_path / "matrix.md"
    p = _cli(["reproduce", "--matrix", "--matrix-out", str(out)])
    assert p.returncode == 0, p.stdout + p.stderr
    text = out.read_text(encoding="utf-8")
    assert "失败样本判定矩阵" in text and text.count("| case") == 13

def test_commands_use_canonical_id_and_out_dir():
    """命令里不许出现用户传的关键词，也不许指仓库绝对路径。"""
    b = casepack.build_bundle("case2_siliconflow", root=REPO, fuzzy=True)
    cmds = " ".join(b["replay"]["commands"])
    assert "case2_hil_esp12f_siliconflow" in cmds
    assert "case2_siliconflow\"" not in cmds
    assert REPO.replace("\\", "/") not in cmds
    assert "<out_dir>" in cmds

def test_matrix_scope_column_and_no_pass_word():
    """矩阵必须带可复现范围列，且整张表不出现 PASS 字样（防被读成通过清单）。"""
    from pinpilot import casepack_matrix

    m = casepack_matrix.build_matrix(root=REPO)
    rows = m["rows"]
    assert rows and all(r.get("scope") for r in rows)
    assert {r["scope"].split("（")[0] for r in rows} <= {"static_only", "needs_board", "unverified"}
    md = casepack_matrix.matrix_markdown(m)
    assert "PASS" not in md
    assert "可复现范围" in md and "本表不是通过清单" in md


def test_matrix_snapshot_is_fresh():
    """入库快照必须等于实时派生结果：跑一次 CI 用的同一校验命令，必须 exit 0。"""
    p = subprocess.run([sys.executable, os.path.join(REPO, "tools", "check_casepack_matrix.py")],
                       cwd=REPO, capture_output=True, text=True,
                       env={**os.environ, "PINPILOT_MOCK": "1"})
    assert p.returncode == 0, p.stdout + p.stderr
    assert "PASS" in p.stdout

def test_matrix_unverified_reason_enum():
    """unverified 行必须给出枚举原因；有代码但失败在 serial 的不能算 no_code_binding。"""
    from pinpilot import casepack_matrix

    m = casepack_matrix.build_matrix(root=REPO)
    rows = {r["case_id"]: r for r in m["rows"]}
    allowed = {"no_code_binding", "failed_stage_non_static", "env_missing", ""}
    for r in m["rows"]:
        assert (r.get("unverified_reason") or "").split("（")[0] in allowed
    assert rows["case2_hil_esp12f_siliconflow"]["unverified_reason"].startswith("failed_stage_non_static")
    assert rows["case3_hil_esp01_moonshot"]["unverified_reason"].startswith("failed_stage_non_static")
    assert rows["case2_hil"]["unverified_reason"].startswith("no_code_binding")
    assert rows["case3_hil_esp01_zhipu"]["unverified_reason"] == ""
    total = sum((m.get("unverified_reasons") or {}).values())
    assert total == m["counts"]["unverified"]
    md = casepack_matrix.matrix_markdown(m)
    assert "未复算原因" in md and "unverified_reason" not in md

def test_matrix_scope_separates_missing_from_board():
    """范围列不得被 unverified 一刀切：有代码但失败在 serial 的应是 needs_board，不是缺证据。"""
    from pinpilot import casepack_matrix

    m = casepack_matrix.build_matrix(root=REPO)
    rows = {r["case_id"]: r for r in m["rows"]}
    assert rows["case2_hil_esp12f_siliconflow"]["scope"].startswith("needs_board")
    assert rows["case3_hil_esp01_moonshot"]["scope"].startswith("needs_board")
    assert rows["case2_hil"]["scope"].startswith("unverified")
    assert rows["case3_hil_esp01_zhipu"]["scope"].startswith("static_only")
    md = casepack_matrix.matrix_markdown(m)
    assert "可复现范围分布" in md and "needs_board 2" in md
