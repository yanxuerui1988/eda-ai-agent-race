# -*- coding: utf-8 -*-
"""envfp.py — 运行环境指纹与可复现命令清单（零依赖，只记录不保证等价）。

记录内容：Python/OS/架构、PinPilot 版本、git commit、arduino-cli 版本、
是否 mock 模式、相关环境变量**名称**（绝不记录 Key 值）、可直接复制的复现命令。

语义边界：环境指纹只说明「当时在什么环境跑的」，不保证跨机结果等价；
跨机复现需要同工具链版本与同实物板。
"""
from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from datetime import datetime
from typing import Any, Dict, List, Optional

SCHEMA_VERSION = "1"
_ENV_NAMES = ("DEEPSEEK_API_KEY", "DASHSCOPE_API_KEY", "DASHSCOPE_BASE_URL",
              "ARDUINO_CLI", "PINPILOT_MOCK", "PINPILOT_RUNS_DIR", "PINPILOT_PORT")
_BOUNDARY_NOTE = "仅记录环境指纹，不保证跨机等价；跨机复现需同工具链版本与同实物板；不记录任何 API Key 值"


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _git_commit() -> str:
    try:
        out = subprocess.run(
            ["git", "-C", os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
             "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, timeout=5,
        )
        return out.stdout.strip() if out.returncode == 0 else ""
    except Exception:  # noqa: BLE001
        return ""


def _run_version(args: List[str], timeout: int = 6) -> str:
    try:
        out = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
        text = (out.stdout or out.stderr or "").strip()
        return text.splitlines()[0].strip() if text else ""
    except Exception:  # noqa: BLE001
        return ""


def _arduino_info() -> Dict[str, Any]:
    exe = os.getenv("ARDUINO_CLI") or shutil.which("arduino-cli") or ""
    if not exe or not os.path.exists(exe):
        return {"found": False, "path": "", "version": ""}
    return {"found": True, "path": exe, "version": _run_version([exe, "version"])}


def collect() -> Dict[str, Any]:
    """采集当前环境指纹（不读任何 Key 值，只记名称）。"""
    from . import __version__

    return {
        "schema_version": SCHEMA_VERSION,
        "captured_at": _now(),
        "pinpilot_version": __version__,
        "python": {
            "version": platform.python_version(),
            "implementation": platform.python_implementation(),
        },
        "os": {
            "system": platform.system(),
            "release": platform.release(),
            "machine": platform.machine(),
        },
        "git_commit": _git_commit(),
        "arduino_cli": _arduino_info(),
        "mock_mode": bool(os.getenv("PINPILOT_MOCK")),
        "env_names": [k for k in _ENV_NAMES if k in os.environ],
        "argv": list(sys.argv)[:20],
        "note": _BOUNDARY_NOTE,
    }


def _q(value: Any) -> str:
    return '"' + str(value).replace('"', '\\"') + '"'


def repro_command(meta: Optional[Dict[str, Any]]) -> str:
    """根据 run 的 meta 生成可复制的复现命令。"""
    m = meta or {}
    entry = str(m.get("entry") or "")
    chip = str(m.get("chip") or "").strip()
    source = str(m.get("source") or "").strip() or "<网表或工程路径>"
    goal = str(m.get("goal") or "根据引脚复用表生成外设驱动，并打印 PINPilot_OK 验证标记")
    model = str(m.get("provider") or m.get("model") or "deepseek").strip() or "deepseek"
    if entry == "advise":
        parts = ["python -m pinpilot.cli advise", "--netlist", _q(source)]
        if chip:
            parts += ["--chip", chip]
        parts += ["--verify", "--record"]
        return " ".join(parts)
    parts = ["python -m pinpilot.cli run", "--netlist", _q(source)]
    if chip:
        parts += ["--chip", chip]
    parts += ["--model", model, "--goal", _q(goal)]
    return " ".join(parts)


def summary_line(env: Optional[Dict[str, Any]] = None) -> str:
    """一行摘要，用于报告与控制台 meta 行。"""
    e = env if env is not None else collect()
    py = (e.get("python") or {}).get("version") or "?"
    osi = e.get("os") or {}
    os_txt = f"{osi.get('system', '?')}-{osi.get('release', '')}".rstrip("-")
    ard = e.get("arduino_cli") or {}
    ard_txt = ("arduino-cli " + (ard.get("version") or "found")) if ard.get("found") else "arduino-cli 未检测"
    commit = e.get("git_commit") or "no-git"
    mock = " · PINPILOT_MOCK=1" if e.get("mock_mode") else ""
    return f"Python {py} · {os_txt} · {ard_txt} · commit {commit}{mock}"