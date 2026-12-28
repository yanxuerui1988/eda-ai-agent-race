"""本地控制台核心状态与复跑/并发保护回归（不监听端口，纯进程内调用）。

参赛话题: #嘉立创EDA AI生态热身赛
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pinpilot import server

FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures",
                       "xiaozhi_compact_wifi_8pin.json")
CONFLICT_FIXTURE = os.path.join(os.path.dirname(__file__), "fixtures",
                                "esp32s3_uart_conflict.json")


class _FakeHandler:
    """只实现 server.Handler 用到的输出方法，避免起真实 socket。"""

    def __init__(self):
        self.calls = []

    def _json(self, payload, status=200):
        self.calls.append(("json", status, payload))

    def _html(self, doc, status=200):
        self.calls.append(("html", status, doc))


def _reset_state(tmp_path, monkeypatch):
    monkeypatch.setenv("PINPILOT_RUNS_DIR", str(tmp_path / "runs"))
    server.STATE.clear()


def test_parse_and_replay_from_archive(tmp_path, monkeypatch):
    _reset_state(tmp_path, monkeypatch)
    h = _FakeHandler()
    server.Handler._api_parse(h, {"netlist": [FIXTURE]})
    kind, status, payload = h.calls[-1]
    assert kind == "json" and status == 200
    assert payload["chip"] == "esp32s3" and payload["pins"] == 8
    run_id = payload["run"]

    # 复跑：直接复用存档里的 parsed.json，开一条新存档，不重新解析网表
    h2 = _FakeHandler()
    server.Handler._api_replay(h2, {"id": [run_id]})
    kind, status, payload = h2.calls[-1]
    assert kind == "json" and status == 200
    assert payload["chip"] == "esp32s3" and payload["pins"] == 8
    assert payload["run"] != run_id
    assert payload["source"].startswith("replay:")


def test_state_reports_busy_and_replay_missing(tmp_path, monkeypatch):
    _reset_state(tmp_path, monkeypatch)
    h = _FakeHandler()
    server.Handler._api_state(h)
    assert h.calls[-1][2]["busy"] is None

    assert server._begin_job("generate") is True
    assert server._begin_job("verify") is False  # 并发占用保护
    server.Handler._api_state(h)
    assert h.calls[-1][2]["busy"] == "generate"
    server._end_job()
    assert server._begin_job("verify") is True
    server._end_job()

    server.Handler._api_replay(h, {"id": ["nonexistent-run"]})
    assert h.calls[-1][1] == 404


def test_api_advise_returns_advices(tmp_path, monkeypatch):
    """最近一次 parse 的网表有引脚冲突时，/api/advise 给出违规脚与替代脚（无需模型/板子）。"""
    _reset_state(tmp_path, monkeypatch)
    h = _FakeHandler()
    server.Handler._api_parse(h, {"netlist": [CONFLICT_FIXTURE]})
    assert h.calls[-1][1] == 200

    h2 = _FakeHandler()
    server.Handler._api_advise(h2, {})
    kind, status, payload = h2.calls[-1]
    assert kind == "json" and status == 200
    assert payload["chip"] == "esp32s3"
    assert payload["violation_count"] >= 1
    assert payload["advices"]
    bad = payload["advices"][0]
    assert bad["pin"] == "GPIO43" and bad["kind"] == "fixed_function"
    assert bad["reason"] and bad["candidates"]
    assert all(c.get("pin") and c.get("reason") for c in bad["candidates"])

    # 显式 chip 参数同样生效
    h3 = _FakeHandler()
    server.Handler._api_advise(h3, {"chip": ["esp32s3"]})
    assert h3.calls[-1][1] == 200 and h3.calls[-1][2]["advices"]


def test_api_advise_returns_400_before_parse(tmp_path, monkeypatch):
    """还没 parse 时给出 400 与清晰 error，不崩。"""
    _reset_state(tmp_path, monkeypatch)
    h = _FakeHandler()
    server.Handler._api_advise(h, {})
    kind, status, payload = h.calls[-1]
    assert kind == "json" and status == 400
    assert "解析" in payload["error"]
