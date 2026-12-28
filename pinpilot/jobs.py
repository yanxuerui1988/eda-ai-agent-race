# -*- coding: utf-8 -*-
"""jobs.py — 长任务超时 / 取消控制（与 server 全局锁配合，零依赖）。

目标：
  - 任何长任务（编译/烧录/串口回读）可设截止时间，超时抛 JobTimeout（诊断码 E_JOB_TIMEOUT）；
  - 外部可请求取消（POST /api/cancel 或 CLI 超时），取消抛 JobCancelled（E_JOB_CANCELLED）；
  - 任务结束（正常/异常/超时/取消）都由上层 finally 释放全局锁，不把服务卡死；
  - 提供 `guarded` 上下文，测试可用假慢任务确定性验证超时与锁释放（不依赖真硬件）。
"""
from __future__ import annotations

import os
import signal
import subprocess
import threading
import time
from typing import Any, Callable, Dict, List, Optional, Sequence


class JobAbort(Exception):
    """长任务被中止的基类；code 为统一诊断码。"""

    code = "E_INTERNAL"


class JobTimeout(JobAbort):
    code = "E_JOB_TIMEOUT"


class JobCancelled(JobAbort):
    code = "E_JOB_CANCELLED"


class JobControl:
    """单次长任务的控制对象：截止时间 + 取消事件 + 最终状态。"""

    def __init__(self, name: str = "job", timeout: Optional[float] = None) -> None:
        self.name = name
        self.started = time.time()
        self.timeout = float(timeout) if timeout and timeout > 0 else None
        self.deadline = (self.started + self.timeout) if self.timeout else None
        self.cancel_event = threading.Event()
        self.status = "running"      # running / done / timeout / cancelled / error
        self.error_code = ""
        self.finished = 0.0

    def remaining(self) -> Optional[float]:
        if self.deadline is None:
            return None
        return max(0.0, self.deadline - time.time())

    def expired(self) -> bool:
        return self.deadline is not None and time.time() >= self.deadline

    def cancel(self) -> bool:
        if self.status != "running":
            return False
        self.cancel_event.set()
        return True

    def check(self) -> None:
        """在阶段边界/循环内调用：已取消或已超时则抛对应异常。"""
        if self.cancel_event.is_set():
            self.status = "cancelled"
            self.error_code = JobCancelled.code
            raise JobCancelled(f"任务已取消（{self.name}），全局锁将释放")
        if self.expired():
            self.status = "timeout"
            self.error_code = JobTimeout.code
            raise JobTimeout(f"任务超时（{self.name} > {self.timeout:g}s）已终止，全局锁将释放")

    def effective_timeout(self, base: Optional[float] = None) -> Optional[float]:
        """把任务剩余时间与阶段自身超时合并为子进程可用超时（至少 1 秒）。"""
        rem = self.remaining()
        cands = [x for x in (base, rem) if x is not None]
        if not cands:
            return None
        return max(1.0, min(cands))

    def finish(self, status: Optional[str] = None) -> Dict[str, Any]:
        self.finished = time.time()
        if status:
            self.status = status
        if self.status == "running":
            self.status = "done"
        if self.status == "timeout":
            self.error_code = JobTimeout.code
        elif self.status == "cancelled":
            self.error_code = JobCancelled.code
        return self.summary()

    def summary(self) -> Dict[str, Any]:
        end = self.finished or time.time()
        return {
            "job": self.name,
            "status": self.status,
            "error_code": self.error_code,
            "elapsed": round(end - self.started, 3),
            "timeout": self.timeout,
            "cancel_requested": self.cancel_event.is_set(),
        }


def run_guarded(control: JobControl, fn: Callable[[], Any],
                poll: float = 0.05) -> Any:
    """在后台线程跑 fn 并轮询超时/取消；用于无法在内部插检查点的阻塞任务。

    返回 fn 的结果；被取消/超时抛 JobCancelled / JobTimeout（不等待卡死线程，
    线程为 daemon，锁由调用方 finally 释放）。
    """
    box: Dict[str, Any] = {}

    def _target() -> None:
        try:
            box["value"] = fn()
        except BaseException as exc:  # noqa: BLE001
            box["error"] = exc

    th = threading.Thread(target=_target, daemon=True)
    th.start()
    while th.is_alive():
        try:
            control.check()
        except JobAbort:
            raise
        th.join(poll)
    if "error" in box:
        raise box["error"]
    return box.get("value")


def _decode(data: Any) -> str:
    if data is None:
        return ""
    if isinstance(data, bytes):
        return data.decode("utf-8", errors="replace")
    return str(data)


def kill_process_tree(proc: Any) -> None:
    """终止子进程及其整棵进程树（Windows 用 taskkill /T，POSIX 用进程组 SIGKILL）。"""
    pid = getattr(proc, "pid", None)
    if not pid:
        return
    killed = False
    if os.name == "nt":
        try:
            res = subprocess.run(["taskkill", "/F", "/T", "/PID", str(pid)],
                                 capture_output=True, timeout=10)
            killed = (res.returncode == 0)
        except Exception:  # noqa: BLE001
            pass
    else:
        try:
            pgid = os.getpgid(pid)
            # 只杀独立会话/进程组，绝不误杀父进程所在组
            if pgid != os.getpgrp():
                os.killpg(pgid, signal.SIGKILL)
                killed = True
            else:
                os.kill(pid, signal.SIGKILL)
                killed = True
        except Exception:  # noqa: BLE001
            try:
                os.kill(pid, signal.SIGKILL)
                killed = True
            except Exception:  # noqa: BLE001
                pass
    if not killed:
        try:
            proc.kill()
        except Exception:  # noqa: BLE001
            pass
    try:
        proc.wait(timeout=3)
    except Exception:  # noqa: BLE001
        pass


def _drain_stream(stream: Any, buf: "bytearray") -> None:
    try:
        while True:
            chunk = stream.read(65536)
            if not chunk:
                break
            buf.extend(chunk)
    except Exception:  # noqa: BLE001
        pass
    finally:
        try:
            stream.close()
        except Exception:  # noqa: BLE001
            pass


def run_process(cmd: Sequence[str], timeout: Optional[float] = None,
                env: Optional[Dict[str, str]] = None,
                cancel_check: Optional[Callable[[], None]] = None,
                poll: float = 0.05) -> "subprocess.CompletedProcess":
    """带整棵进程树清理 + 并发管道抽干的子进程执行器（替代裸 subprocess.run）。

    - 双线程持续抽干 stdout/stderr：避免大输出填满管道导致子进程阻塞、误判超时或死锁；
    - 超时：先杀整棵进程树再抛 subprocess.TimeoutExpired，避免孙进程残留继续写存档/占串口；
    - 取消：轮询 cancel_check（可抛 JobCancelled/JobTimeout），命中同样先杀树再抛；
    - 输出：bytes 按 UTF-8 解码（errors=replace），返回 CompletedProcess。
    """
    kwargs: Dict[str, Any] = {
        "stdout": subprocess.PIPE, "stderr": subprocess.PIPE,
        "stdin": subprocess.DEVNULL, "env": env,
    }
    if os.name == "nt":
        kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    else:
        kwargs["start_new_session"] = True
    proc = subprocess.Popen(list(cmd), **kwargs)
    out_buf, err_buf = bytearray(), bytearray()
    readers: List[threading.Thread] = []
    for stream, buf in ((proc.stdout, out_buf), (proc.stderr, err_buf)):
        t = threading.Thread(target=_drain_stream, args=(stream, buf), daemon=True)
        t.start()
        readers.append(t)

    def _join() -> None:
        for t in readers:
            t.join(timeout=2)

    def _abort() -> None:
        kill_process_tree(proc)
        _join()

    deadline = (time.time() + timeout) if timeout else None
    try:
        while True:
            rc = proc.poll()
            if rc is not None:
                break
            if cancel_check is not None:
                try:
                    cancel_check()
                except BaseException:
                    _abort()
                    raise
            if deadline is not None and time.time() >= deadline:
                _abort()
                raise subprocess.TimeoutExpired(list(cmd), timeout,
                                                output=bytes(out_buf),
                                                stderr=bytes(err_buf))
            time.sleep(poll)
        _join()
        return subprocess.CompletedProcess(list(cmd), proc.returncode,
                                           _decode(bytes(out_buf)),
                                           _decode(bytes(err_buf)))
    except BaseException:
        if proc.poll() is None:
            _abort()
        else:
            _join()
        raise