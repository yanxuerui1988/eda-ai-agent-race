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
