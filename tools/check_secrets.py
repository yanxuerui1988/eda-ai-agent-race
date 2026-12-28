#!/usr/bin/env python
"""check_secrets.py — 明文令牌扫描（第二十五轮）

背景：本仓历史上把旧的 DeepSeek Key 明文写进过 9 个提交。2026-12-28 已用
`git filter-repo --replace-text` 重写全部历史，把该 Key 换成占位符
`REDACTED_OLD_DEEPSEEK_KEY` 后强推。本工具是这件事的事后守门，避免再犯。

两种扫描范围：
  默认        只扫当前 Git 跟踪的文件（快，CI 每次都跑）
  --history   额外扫全部提交对象（需要完整历史；CI 里 checkout 用 fetch-depth: 0）

判定：
  命中任一令牌格式 → FAIL（exit 1）；
  占位符（含 REDACTED / 全 x / 省略号 / 尖括号）视为允许，不算命中。

输出纪律：只打印掩码（前 6 位 + 后 4 位 + 长度），绝不回显完整令牌。

用法：
  python tools/check_secrets.py
  python tools/check_secrets.py --history
  python tools/check_secrets.py --json
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

# 令牌格式（保守：宁可漏报小众格式，也不要天天误报）
PATTERNS = [
    ("openai_style", re.compile(r"sk-[A-Za-z0-9_\-]{16,}")),
    ("github_pat", re.compile(r"github_pat_[A-Za-z0-9_]{20,}")),
    ("github_token", re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}")),
    ("google_api", re.compile(r"AIza[A-Za-z0-9_\-]{30,}")),
    ("slack_token", re.compile(r"xox[bpar]-[A-Za-z0-9\-]{10,}")),
    ("tencent_id", re.compile(r"AKID[A-Za-z0-9]{12,}")),
]

# 允许的占位写法
PLACEHOLDER_RE = re.compile(r"sk-[xX]+$")
PLACEHOLDER_WORDS = ("REDACTED", "PLACEHOLDER", "YOUR_KEY", "EXAMPLE", "DUMMY", "FAKE")


def mask(token: str) -> str:
    """只回显掩码：前 6 + 后 4 + 长度，绝不给出完整令牌。"""
    if len(token) <= 12:
        return "{}…{}（len={}）".format(token[:2], token[-2:], len(token))
    return "{}…{}（len={}）".format(token[:6], token[-4:], len(token))


def _is_placeholder(token: str) -> bool:
    upper = token.upper()
    if any(word in upper for word in PLACEHOLDER_WORDS):
        return True
    if PLACEHOLDER_RE.match(token):
        return True
    if any(ch in token for ch in "...<>*•·"):
        return True
    return False


def find_tokens(text: str, where: str = "") -> list:
    """在一段文本里找令牌，返回 [{where,type,masked}]；不做去重，位置保留。"""
    found = []
    for kind, pattern in PATTERNS:
        for match in pattern.finditer(text):
            token = match.group(0)
            if _is_placeholder(token):
                continue
            found.append({"where": where, "type": kind, "masked": mask(token)})
    return found


def _tracked_files(root: str) -> list:
    out = subprocess.run(
        ["git", "ls-files", "-z"], cwd=root, capture_output=True
    ).stdout.decode("utf-8", "replace")
    return [item for item in out.split("\0") if item]


def scan_paths(root: str, files=None) -> list:
    """扫工作树里的文件（默认只扫 Git 跟踪的）。读不动的当二进制跳过。"""
    if files is None:
        try:
            files = _tracked_files(root)
        except OSError:
            files = []
    findings = []
    for rel in files:
        path = os.path.join(root, rel.replace("/", os.sep))
        try:
            with open(path, "r", encoding="utf-8", errors="strict") as fh:
                text = fh.read()
        except (OSError, UnicodeDecodeError):
            continue
        findings.extend(find_tokens(text, rel))
    return findings


def _git(root: str, *args: str) -> str:
    proc = subprocess.run(["git", *args], cwd=root, capture_output=True)
    return proc.stdout.decode("utf-8", "replace")


def scan_history(root: str) -> list:
    """扫全部提交：逐个 rev 跑 git grep，命中再回 Python 复核与掩码。"""
    revs = _git(root, "rev-list", "--all").split()
    if not revs:
        return []
    expr = []
    for _, pattern in PATTERNS:
        expr.extend(["-e", pattern.pattern])
    findings = []
    for rev in revs:
        out = _git(root, "grep", "-I", "--no-color", "-n", "-E", *expr, rev, "--")
        for line in out.splitlines():
            if not line.strip():
                continue
            # 形如 <rev>:<path>:<lineno>:<content>
            parts = line.split(":", 3)
            where = "{}:{}".format(parts[0][:8], parts[1]) if len(parts) == 4 else rev[:8]
            findings.extend(find_tokens(line, where))
    return findings


def _dedupe(findings: list) -> list:
    seen = set()
    unique = []
    for item in findings:
        key = (item["where"], item["masked"])
        if key in seen:
            continue
        seen.add(key)
        unique.append(item)
    return unique


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="明文令牌扫描")
    ap.add_argument("--root", default=REPO_ROOT, help="仓库根目录")
    ap.add_argument("--history", action="store_true", help="额外扫全部提交")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args(argv)

    root = os.path.abspath(args.root)
    findings = scan_paths(root)
    files_scanned = len(_tracked_files(root))
    scope = "工作树 {} 个跟踪文件".format(files_scanned)
    if args.history:
        history = scan_history(root)
        findings.extend(history)
        scope += " + 全历史 {} 个提交".format(len(_git(root, "rev-list", "--all").split()))

    findings = _dedupe(findings)

    if args.json:
        print(json.dumps(
            {"ok": not findings, "scope": scope, "findings": findings},
            ensure_ascii=False, indent=2))
        return 0 if not findings else 1

    print("[PinPilot] 明文令牌扫描：{}".format(scope))
    if findings:
        for item in findings[:20]:
            print("  ✗ {} · {} · {}".format(item["where"], item["type"], item["masked"]))
        if len(findings) > 20:
            print("  … 另有 {} 处未列出".format(len(findings) - 20))
        print("  → FAIL（清理该处明文，或改成含 REDACTED 的占位符）")
        return 1
    print("  → PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
