# -*- coding: utf-8 -*-
"""公开仓脱敏守门：跟踪文本文件不得残留本机用户目录路径（DS 发布前清单）。

路径字面量在运行时拼接，避免本测试文件自身被扫描命中。
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _tracked_files():
    try:
        out = subprocess.run(
            ["git", "-c", "core.quotepath=false", "ls-files", "-z"],
            cwd=str(ROOT), capture_output=True, encoding="utf-8", timeout=30)
        if out.returncode == 0:
            return [f for f in out.stdout.split("\0") if f]
    except (OSError, subprocess.SubprocessError):
        pass
    # 非 git 环境兜底：扫仓内文本文件（跳过 .git 与二进制后缀）
    skip = {".mp4", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".zip", ".bundle",
            ".bin", ".elf", ".eprj3", ".esch2", ".ico", ".pdf", ".woff", ".woff2",
            ".ttf", ".eot", ".exe", ".dll", ".jar", ".pyc"}
    return [str(p.relative_to(ROOT)).replace(os.sep, "/")
            for p in ROOT.rglob("*") if p.is_file() and p.suffix.lower() not in skip
            and ".git" not in p.parts]


def test_no_windows_user_home_leak():
    bs = chr(92)
    forbidden = [
        "C:" + bs + "Users" + bs + "Administrator",
        "C:" + bs * 2 + "Users" + bs * 2 + "Administrator",
        "C:/Users/Administrator",
    ]
    offenders = []
    for rel in _tracked_files():
        p = ROOT / rel
        try:
            text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue  # 二进制/不可读文件跳过
        for needle in forbidden:
            if needle in text:
                offenders.append((rel, needle))
    assert not offenders, "跟踪文件仍含本机用户目录路径：%r" % offenders[:10]


def test_sanitizer_redacts_home():
    sys.path.insert(0, str(ROOT / "tools"))
    import compile_advice_sweep as cas
    bs = chr(92)
    single = "C:" + bs + "Users" + bs + "Administrator" + bs + "AppData" + bs + "x.ino"
    doubled = "C:" + bs * 2 + "Users" + bs * 2 + "Administrator" + bs * 2 + "AppData"
    out = cas._sanitize_paths(single + " " + doubled)
    assert "Administrator" not in out
    assert "<HOME>" in out
