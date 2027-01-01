# -*- coding: utf-8 -*-
"""tools/check_local_paths.py 的离线测试（r35 DS 终审建议）。

所有具体路径片段在运行时拼接，避免测试文件自身被 worktree 扫描命中
（与 tests/test_no_local_paths.py 同一教训：扫描器会扫描测试自身）。
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import check_local_paths as clp  # noqa: E402

BS = chr(92)
FS = "/"
USERS = "Users"
FAKE_USER = "alice"


def _drive_path(user=FAKE_USER, sep=BS, drive="C", prefix=""):
    return prefix + drive + ":" + sep + USERS + sep + user


def _kinds(text):
    return [h["kind"] for h in clp.find_local_home_paths(text)]


def test_drive_backslash_hit_and_mask():
    text = _drive_path() + BS + "AppData" + BS + "x.ino"
    hits = clp.find_local_home_paths(text)
    assert len(hits) == 1
    assert hits[0]["kind"] == "drive"
    assert FAKE_USER not in hits[0]["match"]
    assert "<USER>" in hits[0]["match"]


def test_lowercase_drive_and_forward_slash():
    assert "drive" in _kinds(_drive_path(sep=FS, drive="c"))
    assert "drive" in _kinds(_drive_path(sep=FS))


def test_mixed_separators():
    text = "C:" + FS + USERS + BS + FAKE_USER + FS + "AppData"
    assert "drive" in _kinds(text)


def test_unc_path():
    text = BS * 2 + "srv01" + BS + "share" + BS + USERS + BS + FAKE_USER
    assert "unc" in _kinds(text)


def test_long_path_prefix():
    text = BS * 2 + "?" + BS + _drive_path()
    assert "drive" in _kinds(text)


def test_env_profile():
    # 运行时拼接，避免源码出现连续的环境变量名
    token = "%USER" + "PROFILE%"
    # 自定义目录段（如本机工具目录）视为机器相关路径，命中并掩码
    hits = clp.find_local_home_paths(token + BS + "WorkBuddy" + BS + "x")
    assert "env" in [h["kind"] for h in hits]
    assert "WorkBuddy" not in hits[0]["match"]
    # 标准用户目录写法可移植，不误报；裸变量名也不报错
    assert clp.find_local_home_paths(token + BS + "AppData" + BS + "Local") == []
    assert clp.find_local_home_paths(token) == []


def test_short_name_83():
    text = _drive_path(user="ADMINI~1")
    assert "drive" in _kinds(text)
    assert "ADMINI~1" not in clp.find_local_home_paths(text)[0]["match"]


def test_json_escaped_four_layers():
    # 每层 JSON 转义把一个反斜杠翻倍；4 层后每个分隔符是 16 个反斜杠
    sep = BS * (2 ** 4)
    text = _drive_path(sep=sep)
    hits = clp.find_local_home_paths(text)
    assert hits and hits[0]["kind"] == "drive"


def test_url_encoded_and_double_encoded():
    # 片段拼接，避免解码后在测试源码里形成连续路径
    one = "C" + "%3A" + "%5C" + USERS + "%5C" + FAKE_USER
    two = "C" + "%253A" + "%255C" + USERS + "%255C" + FAKE_USER
    assert "drive" in _kinds(one)
    assert "drive" in _kinds(two)


def test_clean_prose_no_false_positive():
    assert clp.find_local_home_paths("see the Users guide and userspace docs") == []
    # 只有 Users 目录但没有用户名段，不命中（无法确定用户）
    assert clp.find_local_home_paths("C:" + BS + USERS + BS) == []


def test_sanitize_text_replaces():
    text = _drive_path() + BS + "AppData"
    out = clp.sanitize_text(text)
    assert FAKE_USER not in out
    assert "<HOME>" in out
    # DS r37 终审建议的补充形态：小写盘符/正斜杠、8.3 短名、长路径前缀、
    # URL 多层编码、JSON 双反斜杠，均须在落盘脱敏阶段整段替换
    cases = [
        "c:" + FS + USERS + FS + FAKE_USER + FS + "x.ino",
        "C:" + BS + USERS + BS + "ADMINI~1" + BS + "x",
        BS * 2 + "?" + BS + _drive_path() + BS + "x",
        "C" + "%3A" + "%5C" + USERS + "%5C" + FAKE_USER + "%5C" + "x.ino",
        "C:" + BS * 2 + USERS + BS * 2 + FAKE_USER + BS * 2 + "x",
    ]
    for item in cases:
        redacted = clp.sanitize_text(item)
        assert FAKE_USER not in redacted and "ADMINI~1" not in redacted, item
        assert "<HOME>" in redacted, item
    # 环境变量自定义目录段整段替换，不能只替换变量名而残留自定义目录名
    token = "%USER" + "PROFILE%"
    env_out = clp.sanitize_text(token + BS + "WorkBuddy" + BS + "x.log")
    assert "WorkBuddy" not in env_out and "%USERPROFILE%" not in env_out
    assert "<HOME>" in env_out
    # 标准用户目录写法在日志脱敏策略下同样被占位（比扫描守门更激进）
    std_out = clp.sanitize_text(token + BS + "AppData" + BS + "Local")
    assert "%USERPROFILE%" not in std_out and "<HOME>" in std_out


def test_worktree_scan_clean_in_real_repo():
    findings = clp.scan_worktree(str(ROOT))
    assert findings == [], "跟踪文件仍有本机路径：%r" % findings[:5]


def test_history_advisory_on_temp_git_repo(tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t",
                    "commit", "--allow-empty", "-qm", "init"], cwd=tmp_path, check=True)
    secret_like = _drive_path(user="bob") + BS + "secret.txt"
    (tmp_path / "notes.txt").write_text("path=" + secret_like + "\n", encoding="utf-8")
    subprocess.run(["git", "add", "notes.txt"], cwd=tmp_path, check=True)
    subprocess.run(["git", "-c", "user.email=t@t", "-c", "user.name=t",
                    "commit", "-qm", "add note"], cwd=tmp_path, check=True)

    report = clp.scan_history(str(tmp_path))
    assert report["hit_count"] >= 1
    assert report["hit_blobs"] >= 1
    # 历史模式是只读建议：即使有命中，CLI 也返回 0
    code = clp.main(["--history", "--root", str(tmp_path)])
    assert code == 0
