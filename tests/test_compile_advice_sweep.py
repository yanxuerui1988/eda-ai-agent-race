# -*- coding: utf-8 -*-
"""tools/compile_advice_sweep.py 回归（不依赖 arduino-cli：编译过程用假 runner 注入）。"""

from __future__ import annotations

import io
import json
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tools"))

import compile_advice_sweep as cas  # noqa: E402
import advice_sweep                # noqa: E402
from pinpilot import codefix       # noqa: E402


def _sample(case="case1", provider="qwen"):
    return {"case": case, "provider": provider}


def _meta(case="case1"):
    return advice_sweep._load_case(case)


def test_fqbn_mapping():
    assert cas.fqbn_for("esp32s3") == "esp32:esp32:esp32s3"
    assert cas.fqbn_for("esp8266") == "esp8266:esp8266:nodemcuv2"
    assert cas.fqbn_for("esp01") == "esp8266:esp8266:generic:eesz=1M"
    assert cas.fqbn_for("unknown") == ""


def test_static_record_matches_codefix():
    meta = _meta("case1")
    rec = cas.static_record(_sample(), meta)
    code = advice_sweep._read(advice_sweep._code_path("case1", "qwen"))
    fix = codefix.fix_code(code, meta["parsed"])
    assert rec["code_sha256"] == cas._sha256(fix["patched_code"])
    assert rec["original_sha256"] == cas._sha256(code)
    assert rec["after_static_ok"] is True
    assert rec["fqbn"] == "esp32:esp32:esp32s3"


def _ok_runner(cmd, **kw):
    return SimpleNamespace(returncode=0, stdout="Sketch uses 123456 bytes", stderr="")


def _fail_runner(cmd, **kw):
    return SimpleNamespace(returncode=1, stdout="", stderr="error: 'GPIO2' was not declared")


def _timeout_runner(cmd, **kw):
    raise subprocess.TimeoutExpired(cmd=cmd, timeout=kw.get("timeout", 1))


def test_attach_compile_success(tmp_path):
    rec = cas.static_record(_sample(), _meta())
    cas.attach_compile(rec, "void setup(){}", str(tmp_path), runner=_ok_runner, timeout_s=5)
    assert rec["compile_ok"] is True and rec["returncode"] == 0
    assert rec["fail_reason"] == "" and rec["attempts"] == 1
    assert rec["duration_s"] >= 0
    assert Path(rec["sketch"]).name  # 临时目录已建


def test_attach_compile_failure_records_error(tmp_path):
    rec = cas.static_record(_sample("case2", "zhipu"), _meta("case2"))
    cas.attach_compile(rec, "void setup(){}", str(tmp_path), runner=_fail_runner, timeout_s=5)
    assert rec["compile_ok"] is False and rec["returncode"] == 1
    assert rec["fail_reason"] == "compile_error"
    assert "GPIO2" in rec["error_tail"]
    assert any("GPIO2" in line for line in rec["error_lines"])


def test_attach_compile_elf2bin_flake_retries_clean(tmp_path):
    calls = []

    def flaky(cmd, **kw):
        calls.append(list(cmd))
        if len(calls) == 1:
            return SimpleNamespace(
                returncode=1, stdout="",
                stderr='Elf2BinException: Unable to find size and start point in file "x.elf" for ".text"')
        return SimpleNamespace(returncode=0, stdout="Sketch uses 100 bytes", stderr="")

    rec = cas.static_record(_sample("case2", "zhipu"), _meta("case2"))
    cas.attach_compile(rec, "void setup(){}", str(tmp_path), runner=flaky, timeout_s=5)
    assert rec["compile_ok"] is True and rec["attempts"] == 2
    assert rec["retry_reasons"] and "elf2bin" in rec["retry_reasons"][0]
    assert "--clean" not in calls[0] and "--clean" in calls[1]


def test_attach_compile_real_code_error_no_retry(tmp_path):
    calls = []

    def hard_fail(cmd, **kw):
        calls.append(list(cmd))
        return SimpleNamespace(returncode=1, stdout="",
                               stderr="error: 'PIN_RX' was not declared in this scope")

    rec = cas.static_record(_sample("case3", "qwen"), _meta("case3"))
    cas.attach_compile(rec, "void setup(){}", str(tmp_path), runner=hard_fail, timeout_s=5)
    assert rec["compile_ok"] is False and rec["attempts"] == 1
    assert rec["fail_reason"] == "compile_error"
    assert rec["retry_reasons"] == []
    assert any("PIN_RX" in line for line in rec["error_lines"])


def test_attach_compile_persistent_flake_classified_postprocess(tmp_path):
    def always_flaky(cmd, **kw):
        return SimpleNamespace(
            returncode=1, stdout="",
            stderr='__main__.Elf2BinException: Unable to find size and start point in file "x.elf" for ".irom0.text"')

    rec = cas.static_record(_sample("case2", "zhipu"), _meta("case2"))
    cas.attach_compile(rec, "void setup(){}", str(tmp_path),
                       runner=always_flaky, timeout_s=5)
    assert rec["compile_ok"] is False
    assert rec["fail_reason"] == "postprocess_flake"
    assert rec["attempts"] == 3
    assert len(rec["attempts_log"]) == 3
    assert all(a["postprocess_flake"] for a in rec["attempts_log"])
    assert rec["attempts_log"][1]["clean"] is True


def test_version_string_key_parsed(monkeypatch):
    def fake_runner(cmd, **kw):
        return SimpleNamespace(returncode=0,
                               stdout=json.dumps({"VersionString": "1.6.1", "Commit": "abc"}),
                               stderr="")
    assert cas._arduino_version(fake_runner) == "1.6.1"


def test_attach_compile_timeout(tmp_path):
    rec = cas.static_record(_sample("case3", "zhipu"), _meta("case3"))
    cas.attach_compile(rec, "void setup(){}", str(tmp_path),
                       runner=_timeout_runner, timeout_s=1)
    assert rec["compile_ok"] is False and rec["fail_reason"] == "timeout"
    assert rec["returncode"] is None


def test_attach_compile_env_missing_for_unknown_chip(tmp_path):
    rec = {"case": "x", "provider": "y", "sketch": "x_y", "chip": "mystery", "fqbn": ""}
    cas.attach_compile(rec, "void setup(){}", str(tmp_path), runner=_ok_runner)
    assert rec["compile_ok"] is False and rec["fail_reason"] == "env_missing"


def test_verify_payload_detects_drift():
    payload = cas.build_payload(run_compile=False)
    assert cas.verify_payload(payload) == []
    # 篡改一个确定性字段
    payload["samples"][0]["code_sha256"] = "deadbeef"
    problems = cas.verify_payload(payload)
    assert any("code_sha256" in p for p in problems)
    # 篡改汇总计数
    payload2 = cas.build_payload(run_compile=False)
    payload2["summary"]["static_turned_pass"] = 4
    assert any("static_turned_pass" in p for p in cas.verify_payload(payload2))


def test_verify_requires_compile_record_shape():
    payload = cas.build_payload(run_compile=False)
    # check 模式下 compile_ok=None 是允许的；但真实落盘文件缺字段要报
    for s in payload["samples"]:
        s.pop("error_tail", None)
    problems = cas.verify_payload(payload)
    assert any("error_tail" in p for p in problems)


def test_main_check_missing_file(monkeypatch, tmp_path):
    monkeypatch.setattr(cas, "OUT", str(tmp_path / "nope.json"))
    assert cas.main(["--check"]) == 1
