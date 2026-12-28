# -*- coding: utf-8 -*-
"""第十一轮：报告/控制台输出安全与健壮性（转义、日志截断、路径穿越、无外链）。"""

from __future__ import annotations

import json

from pinpilot import diff, report, server, viz
from pinpilot.runs import Run
from pinpilot.safety import (esc, has_external_ref, is_safe_artifact_name,
                             json_for_script, truncate_log)
from tests.test_server_api import _FakeHandler

XSS = '<script>alert("x")</script>'
IMG = '<img src=x onerror=alert(1)>'


def test_esc_and_json_for_script():
    assert esc(XSS) == "&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt;"
    assert esc(None) == ""
    raw = json_for_script({"net": XSS})
    assert "<" not in raw and ">" not in raw
    assert json.loads(raw)["net"] == XSS


def test_truncate_log_tail_head_and_small():
    small = truncate_log("abc", 10)
    assert small["truncated"] is False and small["original_len"] == 3
    big = "A" * 5000 + "TAIL"
    t = truncate_log(big, 100, "tail")
    assert t["truncated"] is True and t["original_len"] == 5004
    assert t["text"].endswith("TAIL") and "日志已截断" in t["text"] and "5004" in t["text"]
    h = truncate_log(big, 100, "head")
    assert h["text"].splitlines()[-1].startswith("AAAA")


def test_is_safe_artifact_name_rejects_traversal():
    for ok in ("code.ino", "report.html", "meta.json", "env.json"):
        assert is_safe_artifact_name(ok) is True
    for bad in ("../meta.json", "..\\meta.json", "a/b.txt", ".", "..", "",
                "/etc/passwd", "x..y", None):
        assert is_safe_artifact_name(bad) is False


def test_report_escapes_injected_text_and_truncates_log():
    huge_log = "L" * 6000
    result = {
        "ok": False,
        "errors": [XSS],
        "stages": [{
            "stage": "static", "ok": False, "duration": 0.1,
            "errors": [XSS], "warnings": [IMG], "log": huge_log,
            "root_causes": [{"root_cause": XSS, "severity": "error",
                             "rule_ids": ["R-1"], "count": 1,
                             "hits": [{"id": "R-1", "msg": IMG, "suggestion": XSS}]}],
        }],
        "verification": {"before": {"violation_count": 1}, "after": {"violation_count": 0}},
    }
    parsed = {"chip": XSS, "pinmux": [{"chip_pin": 'GPIO1"><svg onload=1>',
                                       "net": XSS}]}
    meta = {"code": XSS, "netlist": IMG, "env_fingerprint": "Python 3.13 · test"}
    doc = report.build_html(result, parsed, meta)
    assert XSS not in doc and IMG not in doc
    assert "<svg onload" not in doc
    assert "&lt;script&gt;" in doc
    assert "日志已截断" in doc and "6000" in doc


def test_report_shows_env_fingerprint_and_boundary():
    doc = report.build_html({"ok": True, "stages": [], "errors": []},
                            {"chip": "esp32s3", "pinmux": []},
                            {"env_fingerprint": "Python 3.13 · Win"})
    assert "环境指纹" in doc and "Python 3.13 · Win" in doc
    assert "未保证结果等价" in doc


def test_report_advisor_panel_escapes_suggestion():
    result = {"ok": False, "errors": [XSS], "stages": [{
        "stage": "static", "ok": False, "duration": 0.1, "errors": [XSS],
        "violations": [{"pin": "GPIO1", "kind": "pin_conflict",
                        "msg": IMG, "suggestion": XSS,
                        "candidates": [{"pin": "GPIO2", "reason": XSS}]}],
    }]}
    doc = report.build_html(result, {"chip": "esp32s3", "pinmux": []}, {})
    assert XSS not in doc and IMG not in doc
    assert "&lt;script&gt;" in doc


def test_viz_escapes_script_breakout_and_has_no_external_refs():
    parsed = {"chip": XSS, "pinmux": [{
        "net": "</script><script>alert(1)</script>", "chip_pin": "GPIO1",
        "component": IMG, "function": "GPIO", "direction": "in",
        "peripheral": "LED", "peripheral_model": "MOD", "net_ok": True,
    }]}
    doc = viz.build_html(parsed, [], {"source": XSS})
    assert "</script><script>alert(1)" not in doc
    assert "\\u003c/script" in doc
    assert "function eh(" in doc and "eh(d.net)" in doc
    assert has_external_ref(doc) is False
    assert "<script src" not in doc


def test_diff_html_escapes_and_self_contained():
    d = diff.diff_netlists(
        {"chip": "esp32s3", "pinmux": [{"chip_pin": "GPIO1", "net": XSS}]},
        {"chip": "esp32s3", "pinmux": [{"chip_pin": "GPIO1", "net": IMG}]},
    )
    doc = diff.render_diff_html(d)
    assert XSS not in doc and IMG not in doc
    assert "&lt;script&gt;" in doc
    assert has_external_ref(doc) is False


def test_console_ui_has_no_external_resources():
    assert has_external_ref(server.UI_HTML) is False
    assert "<script src" not in server.UI_HTML
    assert "<link " not in server.UI_HTML


def test_server_run_file_rejects_path_traversal(monkeypatch, tmp_path):
    monkeypatch.setenv("PINPILOT_RUNS_DIR", str(tmp_path))
    run = Run.create(chip="esp32s3", provider="mock", entry="test")
    run.write("code.ino", "void setup(){}")
    h = _FakeHandler()
    server.Handler._api_run_file(h, {"id": [run.id], "name": ["../meta.json"]})
    kind, status, payload = h.calls[-1]
    assert kind == "json" and status == 400
    assert "非法产物名" in payload["error"]

    h2 = _FakeHandler()
    server.Handler._api_run_file(h2, {"id": [run.id], "name": ["..\\env.json"]})
    assert h2.calls[-1][1] == 400

    class _BinHandler(_FakeHandler):
        def __init__(self):
            super().__init__()
            self.sent = []
            self.wfile = __import__("io").BytesIO()

        def send_response(self, code, message=None):
            self.sent.append(code)

        def send_header(self, k, v):
            return None

        def end_headers(self):
            return None

    h3 = _BinHandler()
    server.Handler._api_run_file(h3, {"id": [run.id], "name": ["code.ino"]})
    assert h3.sent == [200]
    assert h3.wfile.getvalue() == b"void setup(){}"