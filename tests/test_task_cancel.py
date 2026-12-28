"""第十二轮：长任务超时 / 取消 / 全局锁释放。"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pinpilot import diagnostics, jobs, server, verifier as verifier_mod
from pinpilot.verifier import VerifyResult, Verifier


class _FakeHandler:
    def __init__(self):
        self.calls = []

    def _json(self, payload, status=200):
        self.calls.append(("json", status, payload))

    def _sse(self, event, payload):
        self.calls.append(("sse", event, payload))


def _reset_state(tmp_path, monkeypatch):
    monkeypatch.setenv("PINPILOT_RUNS_DIR", str(tmp_path / "runs"))
    server.STATE.clear()
    server._end_job()


def test_job_control_timeout_raises_and_marks():
    ctl = jobs.JobControl("compile", timeout=0.05)
    time.sleep(0.09)
    with pytest.raises(jobs.JobTimeout) as ei:
        ctl.check()
    assert ei.value.code == "E_JOB_TIMEOUT"
    assert ctl.status == "timeout" and ctl.error_code == "E_JOB_TIMEOUT"
    assert ctl.effective_timeout(600) <= 1.0


def test_job_control_cancel_raises_and_summary():
    ctl = jobs.JobControl("verify")
    assert ctl.cancel() is True
    with pytest.raises(jobs.JobCancelled) as ei:
        ctl.check()
    assert ei.value.code == "E_JOB_CANCELLED"
    assert ctl.cancel() is False  # 已结束的取消不重复成功
    s = ctl.finish()
    assert s["status"] == "cancelled" and s["error_code"] == "E_JOB_CANCELLED"
    assert s["cancel_requested"] is True


def test_run_guarded_timeout_and_cancel_fail_fast():
    ctl = jobs.JobControl("slow", timeout=0.1)
    t0 = time.time()
    with pytest.raises(jobs.JobTimeout):
        jobs.run_guarded(ctl, lambda: time.sleep(2))
    assert time.time() - t0 < 1.5

    ctl2 = jobs.JobControl("slow2")
    threading.Timer(0.1, ctl2.cancel).start()
    t0 = time.time()
    with pytest.raises(jobs.JobCancelled):
        jobs.run_guarded(ctl2, lambda: time.sleep(2))
    assert time.time() - t0 < 1.5


def test_server_timeout_releases_lock_and_records_last_job(tmp_path, monkeypatch):
    _reset_state(tmp_path, monkeypatch)
    assert server._begin_job("verify", timeout=0.05) is True
    assert server._begin_job("generate") is False
    time.sleep(0.09)
    with pytest.raises(jobs.JobTimeout):
        server._check_job()
    server._end_job()
    assert server.STATE.get("busy") is None
    last = server.STATE.get("last_job")
    assert last["status"] == "timeout" and last["error_code"] == "E_JOB_TIMEOUT"
    h = _FakeHandler()
    server.Handler._api_state(h)
    assert h.calls[-1][2]["busy"] is None and h.calls[-1][2]["last_job"]["status"] == "timeout"
    # 锁已释放，可再次获取
    assert server._begin_job("generate") is True
    server._end_job()


def test_server_cancel_endpoint_and_lock_release(tmp_path, monkeypatch):
    _reset_state(tmp_path, monkeypatch)
    h = _FakeHandler()
    server.Handler._api_cancel(h, {})
    assert h.calls[-1][1] == 200 and h.calls[-1][2]["status"] == "idle"

    assert server._begin_job("verify") is True
    h2 = _FakeHandler()
    server.Handler._api_cancel(h2, {})
    payload = h2.calls[-1][2]
    assert payload["ok"] is True and payload["cancelled"] is True
    assert payload["status"] == "cancelling" and payload["error_code"] == "E_JOB_CANCELLED"
    h3 = _FakeHandler()
    server.Handler._api_state(h3)
    assert h3.calls[-1][2]["cancel_requested"] is True
    with pytest.raises(jobs.JobCancelled):
        server._check_job()
    server._end_job()
    assert server.STATE.get("busy") is None
    assert server.STATE["last_job"]["status"] == "cancelled"
    assert server._begin_job("repair") is True
    server._end_job()


def test_verifier_timeout_marks_aborted_timeout(tmp_path, monkeypatch):
    code_path = tmp_path / "blink.ino"
    code_path.write_text("void setup(){}\nvoid loop(){}\n", encoding="utf-8")
    monkeypatch.setattr(Verifier, "static_check",
                        lambda self, code, parsed: VerifyResult(True, "static"))

    def fake_run_process(cmd, timeout=None, env=None, cancel_check=None, poll=0.05):
        time.sleep(min(timeout or 0.15, 0.15))
        if cancel_check is not None:
            cancel_check()
        raise subprocess.TimeoutExpired(cmd, timeout)

    monkeypatch.setattr(jobs, "run_process", fake_run_process)
    v = Verifier(timeout=0.05)
    res = v.verify("void setup(){}", {"chip": "esp32s3", "pinmux": []}, str(code_path))
    assert res["ok"] is False and res["aborted"] == "timeout"
    assert res["error_code"] == "E_JOB_TIMEOUT"
    assert any(s["stage"] == "timeout" and s["error_code"] == "E_JOB_TIMEOUT"
               for s in res["stages"])
    assert res["rulepack_hash"]


def test_verifier_cancel_check_marks_aborted_cancelled(tmp_path):
    code_path = tmp_path / "blink.ino"
    code_path.write_text("void setup(){}\nvoid loop(){}\n", encoding="utf-8")
    ctl = jobs.JobControl("verify")
    ctl.cancel()
    v = Verifier(cancel_check=ctl.check)
    res = v.verify("void setup(){}", {"chip": "esp32s3", "pinmux": []}, str(code_path))
    assert res["ok"] is False and res["aborted"] == "cancelled"
    assert res["error_code"] == "E_JOB_CANCELLED"
    assert res["stages"][-1]["stage"] == "cancelled"


def test_diagnostics_catalog_includes_job_codes():
    assert diagnostics.describe("E_JOB_TIMEOUT")["category"] == "runtime"
    assert diagnostics.describe("E_JOB_CANCELLED")["severity"] == "error"
    assert diagnostics.from_legacy("TIMEOUT")["code"] == "E_JOB_TIMEOUT"
    assert diagnostics.from_legacy("CANCELLED")["code"] == "E_JOB_CANCELLED"
    assert diagnostics.catalog()["count"] == len(diagnostics.CATALOG) >= 18

# ------------------------- 第十三轮：子进程树清理 -------------------------

def _pid_alive(pid: int) -> bool:
    if os.name == "nt":
        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
                             capture_output=True, text=True, errors="replace", timeout=10)
        return f'"{pid}"' in (out.stdout or "")
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8") as fh:
            state = fh.read().rsplit(")", 1)[1].strip().split()[0]
        if state == "Z":
            return False
    except OSError:
        pass
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def _wait_dead(pid: int, seconds: float = 4.0) -> bool:
    deadline = time.time() + seconds
    while time.time() < deadline:
        if not _pid_alive(pid):
            return True
        time.sleep(0.1)
    return not _pid_alive(pid)


_PARENT_SPAWNS_CHILD = (
    "import subprocess, sys, time\n"
    "p = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)'])\n"
    "open(sys.argv[1], 'w').write(str(p.pid))\n"
    "time.sleep(30)\n"
)


def test_run_process_normal_returns_completed():
    res = jobs.run_process([sys.executable, "-c", "print('hello-tree')"], timeout=10)
    assert res.returncode == 0 and "hello-tree" in res.stdout


def test_run_process_timeout_kills_whole_process_tree(tmp_path):
    pidfile = tmp_path / "child.pid"
    t0 = time.time()
    with pytest.raises(subprocess.TimeoutExpired):
        jobs.run_process([sys.executable, "-c", _PARENT_SPAWNS_CHILD, str(pidfile)], timeout=1.5)
    assert time.time() - t0 < 8
    pid = int(pidfile.read_text(encoding="utf-8").strip())
    assert _wait_dead(pid), f"孙进程 {pid} 在超时后仍存活（进程树未清理）"


def test_run_process_cancel_kills_whole_process_tree(tmp_path):
    pidfile = tmp_path / "child2.pid"
    ctl = jobs.JobControl("compile")
    threading.Timer(0.5, ctl.cancel).start()
    t0 = time.time()
    with pytest.raises(jobs.JobCancelled):
        jobs.run_process([sys.executable, "-c", _PARENT_SPAWNS_CHILD, str(pidfile)],
                         timeout=20, cancel_check=ctl.check)
    assert time.time() - t0 < 8
    pid = int(pidfile.read_text(encoding="utf-8").strip())
    assert _wait_dead(pid), f"取消后孙进程 {pid} 仍存活"
    assert ctl.status == "cancelled"


def test_run_process_drains_large_output_without_pipe_deadlock():
    """大输出（>管道缓冲）不得阻塞/误判超时：stdout/stderr 并发抽干。"""
    code = "import sys; sys.stdout.write('x'*1200000); sys.stderr.write('y'*1200000); sys.stdout.flush()"
    res = jobs.run_process([sys.executable, "-c", code], timeout=15)
    assert res.returncode == 0
    assert len(res.stdout) == 1200000 and len(res.stderr) == 1200000


def test_cancel_flag_isolated_between_jobs():
    """取消不粘滞：旧 JobControl 取消后，新任务的 JobControl 正常可跑。"""
    old = jobs.JobControl("verify")
    old.cancel()
    new = jobs.JobControl("verify")
    new.check()  # 不应抛 JobCancelled
    res = jobs.run_process([sys.executable, "-c", "print('fresh')"], timeout=10,
                           cancel_check=new.check)
    assert res.returncode == 0 and "fresh" in res.stdout


def test_windows_taskkill_branch_checked(monkeypatch):
    """Windows 分支：taskkill 返回非 0 时必须回退 proc.kill（不静默放过）。"""
    called = {"kill": 0, "wait": 0}
    class P:
        pid = 43210
        def kill(self):
            called["kill"] += 1
        def wait(self, timeout=None):
            called["wait"] += 1
            return 0
    monkeypatch.setattr(jobs.os, "name", "nt")
    monkeypatch.setattr(jobs.subprocess, "run",
                        lambda *a, **k: type("R", (), {"returncode": 1})())
    monkeypatch.setattr(jobs.time, "sleep", lambda s: None)
    jobs.kill_process_tree(P())
    assert called["kill"] == 1 and called["wait"] == 1
