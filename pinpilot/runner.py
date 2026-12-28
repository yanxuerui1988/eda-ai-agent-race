"""复现包一键跑（评委视角）：先声明环境前置，缺就明说 SKIPPED_ENV_MISSING。

设计底线（DeepSeek 第十八/十九轮互证的结论）：
- 前置（python / arduino-cli / 板包）缺任一，**一条命令都不跑**，直接返回
  SKIPPED_ENV_MISSING 并退出非 0，绝不给出 PASS 或"看起来通过"的空结论；
- 前置齐全时按复现包 `replay.commands` 的顺序真跑，记录每条命令的退出码与产物
  是否存在；最终判定只认 `verify_replay` 的结论，report 阶段失败不当作"包写错"；
- 全程只写 `<out_dir>`，不改仓库、不联网。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from typing import Any, Dict, List, Optional

SCHEMA_VERSION = "1"
STATUS_OK = "OK"
STATUS_SKIP = "SKIPPED_ENV_MISSING"
STATUS_STEP_FAILED = "STEP_FAILED"
EXIT_OK = 0
EXIT_NOT_MATCH = 1
EXIT_SKIPPED = 3


def _exists(path: str) -> bool:
    if not path:
        return False
    if os.path.isabs(path) or os.sep in path:
        return os.path.exists(path)
    return shutil.which(path) is not None


def probe_env(python: Optional[str] = None,
              arduino_cli: Optional[str] = None,
              timeout: int = 20) -> Dict[str, Any]:
    """探测跑复现包需要的前置；返回 missing 列表（空=齐备）。"""
    py = python or sys.executable or ""
    ac = arduino_cli or os.getenv("ARDUINO_CLI", "") or shutil.which("arduino-cli") or ""
    info: Dict[str, Any] = {
        "python": py,
        "arduino_cli": ac,
        "arduino_cli_version": "",
        "cores": [],
        "missing": [],
        "hint": [],
    }
    if not _exists(py):
        info["missing"].append("python")
        info["hint"].append("python 解释器不可用：改用 python -m pinpilot.cli 所在解释器的绝对路径")
    if not _exists(ac):
        info["missing"].append("arduino-cli")
        info["hint"].append("未找到 arduino-cli：装好后把路径写进 ARDUINO_CLI 环境变量")
        return info
    try:
        out = subprocess.run([ac, "version"], capture_output=True, text=True,
                             timeout=timeout, encoding="utf-8", errors="replace")
        info["arduino_cli_version"] = (out.stdout or out.stderr).strip().splitlines()[0][:120]
    except (OSError, subprocess.SubprocessError) as exc:  # noqa: BLE001
        info["missing"].append("arduino-cli")
        info["hint"].append(f"arduino-cli 无法执行：{exc}")
        return info
    try:
        out = subprocess.run([ac, "core", "list"], capture_output=True, text=True,
                             timeout=max(timeout, 40), encoding="utf-8", errors="replace")
        for line in (out.stdout or "").splitlines():
            parts = line.split()
            if len(parts) >= 2 and ":" in parts[0]:
                info["cores"].append(parts[0])
    except (OSError, subprocess.SubprocessError) as exc:  # noqa: BLE001
        info["hint"].append(f"core list 读取失败（不影响静态重放）：{exc}")
    if not info["cores"]:
        info["missing"].append("board-core")
        info["hint"].append("没有已安装的板包：arduino-cli core install esp8266:esp8266（或 esp32:esp32）")
    return info


def _step(py: str, args: List[str], root: str, timeout: int) -> Dict[str, Any]:
    cmd = [py, "-m", "pinpilot.cli"] + args
    try:
        p = subprocess.run(cmd, cwd=root or ".", capture_output=True, text=True,
                           timeout=timeout, encoding="utf-8", errors="replace")
        text = p.stdout or ""
        return {"cmd": " ".join(["python", "-m", "pinpilot.cli"] + args),
                "exit": p.returncode,
                "stdout": text,
                "stdout_tail": text.strip().splitlines()[-3:],
                "stderr_tail": (p.stderr or "").strip().splitlines()[-2:]}
    except subprocess.TimeoutExpired:
        return {"cmd": " ".join(["python", "-m", "pinpilot.cli"] + args),
                "exit": None, "timeout": True, "stdout": "",
                "stdout_tail": [], "stderr_tail": ["超时"]}


def _verdict_from(text: str) -> Optional[str]:
    """从 verify 步的 --json 输出里取 verdict；取不到就返回 None（不猜）。"""
    text = (text or "").strip()
    if not text:
        return None
    try:
        return (json.loads(text) or {}).get("verdict")
    except ValueError:
        start = text.rfind("{")
        while start != -1:
            try:
                return (json.loads(text[start:]) or {}).get("verdict")
            except ValueError:
                start = text.rfind("{", 0, start)
    return None


def run_bundle(bundle: Dict[str, Any], out_dir: str, root: str = "",
               env: Optional[Dict[str, Any]] = None,
               timeout: int = 900) -> Dict[str, Any]:
    """按复现包跑一遍。缺前置直接 SKIPPED_ENV_MISSING，不跑任何命令。"""
    env = env or probe_env()
    cid = str(bundle.get("case_id") or "")
    chip = str((bundle.get("netlist") or {}).get("chip") or "")
    result: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "case_id": cid,
        "out_dir": out_dir,
        "status": STATUS_SKIP,
        "verdict": None,
        "note": "",
        "env": env,
        "steps": [],
        "artifacts": {},
    }
    if env.get("missing"):
        result["note"] = ("前置缺失：" + "、".join(env["missing"])
                          + "；按设计一条命令都不跑，也不给任何 PASS/一致性结论")
        return result
    if not cid:
        result["status"] = STATUS_STEP_FAILED
        result["note"] = "复现包缺 case_id，无法跑"
        return result
    if not bundle.get("code", {}).get("available"):
        result["status"] = STATUS_STEP_FAILED
        result["note"] = "该样本没有可复现的代码证据（无代码），不能跑命令链"
        return result

    os.makedirs(out_dir, exist_ok=True)
    py = env["python"]
    actual = os.path.join(out_dir, "actual.json")
    steps = [
        ("materialize", ["reproduce", "--case", cid, "--out", out_dir]),
        ("replay", ["reproduce", "--case", cid, "--replay", "--actual-out", actual]),
        ("verify", ["reproduce", "--case", cid, "--check", actual, "--json"]),
        ("report", ["report", "--netlist", os.path.join(out_dir, "netlist.json"),
                    "--chip", chip or "esp8266", "--code", os.path.join(out_dir, "code.ino"),
                    "--out", os.path.join(out_dir, "report.html")]),
        ("advise", ["advise", "--netlist", os.path.join(out_dir, "netlist.json"),
                    "--chip", chip or "esp8266", "--verify"]),
    ]
    for name, args in steps:
        res = _step(py, args, root, timeout)
        res["name"] = name
        result["steps"].append(res)
        if name == "verify":
            result["verdict"] = _verdict_from(res.get("stdout") or "")
        if name == "materialize" and res["exit"] not in (0, None):
            result["status"] = STATUS_STEP_FAILED
            result["note"] = "落盘复现包失败，后续命令不再跑"
            return result

    artifacts = {
        "case.json": os.path.join(out_dir, "case.json"),
        "netlist.json": os.path.join(out_dir, "netlist.json"),
        "code.ino": os.path.join(out_dir, "code.ino"),
        "actual.json": actual,
    }
    result["artifacts"] = {k: {"path": v, "exists": os.path.exists(v)}
                           for k, v in artifacts.items()}
    missing_art = [k for k, v in result["artifacts"].items() if not v["exists"]]
    if missing_art:
        result["status"] = STATUS_STEP_FAILED
        result["note"] = "缺产物：" + "、".join(missing_art) + "（命令链未真正跑通）"
        return result
    result["status"] = STATUS_OK
    result["note"] = ("命令链跑通；判定只认 verify_replay 的结论（{}）。"
                      "report 阶段失败可能是样本本身或板包环境，不作为包写错的判据").format(
        result["verdict"] or "未取到")
    return result


def status_exit(result: Dict[str, Any]) -> int:
    st = result.get("status")
    if st == STATUS_SKIP:
        return EXIT_SKIPPED
    if st != STATUS_OK:
        return EXIT_NOT_MATCH
    return EXIT_OK if result.get("verdict") in ("PASS", "STATIC_ONLY_MATCH") else EXIT_NOT_MATCH


def lines(result: Dict[str, Any]) -> List[str]:
    out = ["[PinPilot] 一键复现：{}（{}）".format(result.get("case_id") or "-",
                                                 result.get("status"))]
    envv = result.get("env") or {}
    out.append("  环境：python={} arduino-cli={} 板包={}".format(
        envv.get("python") or "-", envv.get("arduino_cli_version") or "-",
        "、".join(envv.get("cores") or []) or "-"))
    for hint in envv.get("hint") or []:
        out.append("    hint: " + hint)
    for st in result.get("steps") or []:
        flag = "timeout" if st.get("timeout") else st.get("exit")
        out.append("  - {:12s} exit={}".format(st.get("name") or "-", flag))
    if result.get("artifacts"):
        out.append("  产物：" + "、".join(
            k for k, v in result["artifacts"].items() if v["exists"]) or "无")
    out.append("  " + str(result.get("note") or ""))
    return out
