# -*- coding: utf-8 -*-
"""公开仓脱敏守门：跟踪文本文件不得残留本机用户目录路径（DS 发布前清单）。

路径字面量在运行时拼接，避免本测试文件自身被扫描命中。
注意：本文件被 git 跟踪后会被 test_no_windows_user_home_leak 扫描，
因此所有完整路径形态（含正斜杠形态）都必须经 _forbidden_needles() 运行时拼接；
test_guard_file_self_clean 再从文件系统直接扫描本文件，保证未 git add 时也能本地拦截。
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _forbidden_needles():
    """运行时拼接，避免在源码中留下完整路径字面量（本文件自身会被扫描）。"""
    bs = chr(92)
    fs = "/"
    return [
        "C:" + bs + "Users" + bs + "Administrator",
        "C:" + bs * 2 + "Users" + bs * 2 + "Administrator",
        "C:" + fs + "Users" + fs + "Administrator",
    ]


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
    needles = _forbidden_needles()
    offenders = []
    for rel in _tracked_files():
        p = ROOT / rel
        try:
            text = p.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue  # 二进制/不可读文件跳过
        for needle in needles:
            if needle in text:
                offenders.append((rel, needle))
    assert not offenders, "跟踪文件仍含本机用户目录路径：%r" % offenders[:10]


def test_guard_file_self_clean():
    # 不依赖 git 跟踪状态：直接读自身源码，任何完整路径字面量都不允许出现。
    text = Path(__file__).read_text(encoding="utf-8")
    for needle in _forbidden_needles():
        assert needle not in text, "守门测试自身不得包含完整本机路径字面量：%r" % needle


def test_sanitizer_redacts_home(monkeypatch):
    # 跨平台：Windows 上 expanduser 对本机 home 的字面替换会掩盖正则对
    # JSON 双反斜杠/UNC 形态的缺口；统一把 home 置为不匹配值，强制走平台无关正则。
    monkeypatch.setattr("os.path.expanduser", lambda *a, **k: "/nonexistent-home")
    sys.path.insert(0, str(ROOT / "tools"))
    import compile_advice_sweep as cas
    bs = chr(92)
    single = "C:" + bs + "Users" + bs + "Administrator" + bs + "AppData" + bs + "x.ino"
    doubled = "C:" + bs * 2 + "Users" + bs * 2 + "Administrator" + bs * 2 + "AppData"
    unc = bs * 2 + "srv" + bs + "share" + bs + "Users" + bs + "Administrator" + bs + "x.txt"
    out = cas._sanitize_paths(single + " " + doubled + " " + unc)
    assert "Administrator" not in out
    assert "share" not in out
    assert out.count("<HOME>") == 3
