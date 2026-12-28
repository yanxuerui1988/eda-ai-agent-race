#!/usr/bin/env python
"""check_secrets.py — 明文令牌扫描（第二十五/二十六轮）

背景：本仓历史上把旧的 DeepSeek Key 明文写进过 9 个提交。2026-12-28 已用
`git filter-repo --replace-text` 重写全部历史，把该 Key 换成占位符
`REDACTED_OLD_DEEPSEEK_KEY` 后强推。本工具是这件事的事后守门，避免再犯。

两种扫描范围：
  默认        只扫当前 Git 跟踪的文件（快，CI 每次都跑）
  --history   额外扫全部 blob（不看 Git 文本判定，直接读对象字节流）

第二十六轮按 DeepSeek 交叉评审加固了三处真实绕过路径：
  1. `git grep` 会按文本判定跳过二进制/被 .gitattributes 标 binary 的文件，
     且跨行拼接（"sk-" + "xxxx"）永远抓不到 → 历史与工作树都改走 blob 字节流，
     并加跨行字符串拼接启发式；
  2. 浅克隆下 `rev-list` 近乎为空，历史扫描会"零命中即通过" → 检测
     `.git/shallow`，有则直接 FAIL（SHALLOW_CLONE）；
  3. 占位符放行原先"包含 REDACTED 即放行"，真实 Key 里塞个 x 也能蒙混 →
     改为整段锚定：只有 sk- 之后**整段**都是占位形态才放行。

判定：
  命中任一令牌格式 → FAIL（exit 1）；
  整段占位形态（REDACTED / REDACTED_XXX / 全 x / 省略号 / 尖括号 / 星号）视为允许。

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

# 令牌格式（固定前缀白名单：误报低，不靠熵检测）
PATTERNS = [
    ("openai_style", re.compile(r"sk-[A-Za-z0-9_\-]{16,}")),
    ("github_pat", re.compile(r"github_pat_[A-Za-z0-9_]{20,}")),
    ("github_token", re.compile(r"gh[pousr]_[A-Za-z0-9]{20,}")),
    ("google_api", re.compile(r"AIza[A-Za-z0-9_\-]{30,}")),
    ("aws_key_id", re.compile(r"AKIA[A-Z0-9]{16}")),
    ("gitlab_token", re.compile(r"glpat-[A-Za-z0-9_\-]{20,}")),
    ("hf_token", re.compile(r"hf_[A-Za-z0-9]{30,}")),
    ("slack_token", re.compile(r"xox[bpar]-[A-Za-z0-9\-]{10,}")),
    ("tencent_id", re.compile(r"AKID[A-Za-z0-9]{12,}")),
]

# 跨行/字符串拼接：KEY = "sk-" + "a1b2c3d4..." / 反斜杠续行 / 两段字面量紧挨着
SPLIT_PATTERN = re.compile(
    r"""sk-\s*["']\s*[+\\\s]{0,20}["']\s*[A-Za-z0-9_\-]{16,}""")

# 整段占位形态（锚定，不允许"包含即放行"）
PLACEHOLDER_SUFFIX_RE = re.compile(r"^(?:REDACTED(?:[_A-Z0-9]*)?|[xX]+|[*.\u2026<>·]+)$")
PLACEHOLDER_WORDS = ("REDACTED", "PLACEHOLDER", "YOUR_KEY", "YOUR-KEY", "EXAMPLE")


def mask(token: str) -> str:
    """只回显掩码：前 6 + 后 4 + 长度，绝不给出完整令牌。"""
    if len(token) <= 12:
        return "{}…{}（len={}）".format(token[:2], token[-2:], len(token))
    return "{}…{}（len={}）".format(token[:6], token[-4:], len(token))


def _is_placeholder(token: str) -> bool:
    if token.startswith("sk-"):
        suffix = token[3:]
        return bool(PLACEHOLDER_SUFFIX_RE.match(suffix))
    upper = token.upper()
    if any(word in upper for word in PLACEHOLDER_WORDS):
        # 非 sk- 前缀的固定格式（ghp_/AIza/AKIA…）只允许整段就是占位标签
        stripped = token
        for prefix in ("github_pat_", "gh", "AIza", "AKIA", "glpat-", "hf_",
                       "xoxb-", "xoxp-", "xoxa-", "xoxr-", "AKID"):
            if token.startswith(prefix):
                stripped = token[len(prefix):]
                break
        return bool(re.match(r"^[_\-]*(?:REDACTED|PLACEHOLDER|YOUR_KEY|YOUR-KEY|EXAMPLE)[_\-]*$",
                             stripped.upper()))
    return False


def find_tokens(text: str, where: str = "") -> list:
    """在一段文本里找令牌，返回 [{where,type,masked}]；位置保留。"""
    found = []
    for kind, pattern in PATTERNS:
        for match in pattern.finditer(text):
            token = match.group(0)
            if _is_placeholder(token):
                continue
            found.append({"where": where, "type": kind, "masked": mask(token)})
    for match in SPLIT_PATTERN.finditer(text):
        found.append({"where": where, "type": "split_literal",
                      "masked": mask(match.group(0))})
    return found


def _tracked_files(root: str) -> list:
    out = subprocess.run(
        ["git", "ls-files", "-z"], cwd=root, capture_output=True
    ).stdout.decode("utf-8", "replace")
    return [item for item in out.split("\0") if item]


def scan_paths(root: str, files=None) -> list:
    """扫工作树里的文件（默认只扫 Git 跟踪的）。二进制也按字节解码后扫。"""
    if files is None:
        try:
            files = _tracked_files(root)
        except OSError:
            files = []
    findings = []
    for rel in files:
        path = os.path.join(root, rel.replace("/", os.sep))
        try:
            with open(path, "rb") as fh:
                raw = fh.read()
        except OSError:
            continue
        findings.extend(find_tokens(raw.decode("utf-8", "replace"), rel))
    return findings


def _git(root: str, *args: str) -> bytes:
    return subprocess.run(["git", *args], cwd=root, capture_output=True).stdout


class ShallowHistoryError(RuntimeError):
    """浅克隆：历史不完整，扫出来的"零命中"不可信。"""


class HistoryCoverageError(RuntimeError):
    """blob 覆盖不足：对象没解析完就结束，扫出来的"零命中"不可信。"""


class LfsUnscannedError(RuntimeError):
    """仓库启用 Git LFS：库里只有指针，真实字节不在对象库，扫了也不算覆盖。"""


def find_lfs_pointers(root: str) -> list:
    """返回启用 filter=lfs 的 .gitattributes 路径（这些文件的真实内容无法被本工具覆盖）。"""
    hits = []
    for rel in _tracked_files(root):
        if os.path.basename(rel) != ".gitattributes":
            continue
        try:
            with open(os.path.join(root, rel), "r", encoding="utf-8", errors="replace") as fh:
                body = fh.read()
        except OSError:
            continue
        if "filter=lfs" in body.replace(" ", ""):
            hits.append(rel)
    return hits


def scan_history(root: str, chunk: int = 200) -> list:
    """扫全部历史 blob（按字节流，不跳二进制、不受 .gitattributes 影响）。"""
    shallow = os.path.join(root, ".git", "shallow")
    if os.path.exists(shallow):
        raise ShallowHistoryError("SHALLOW_CLONE")
    out = _git(root, "rev-list", "--objects", "--all").decode("utf-8", "replace")
    mapping = {}
    shas = []
    for line in out.splitlines():
        parts = line.split(" ", 1)
        if len(parts) != 2:
            continue
        sha, path = parts
        if sha not in mapping:
            mapping[sha] = path
            shas.append(sha)
    if not shas:
        raise ShallowHistoryError("NO_OBJECTS")

    types = {}
    raw = subprocess.run(
        ["git", "cat-file", "--batch-all-objects",
         "--batch-check=%(objectname) %(objecttype)"],
        cwd=root, capture_output=True,
    ).stdout.decode("utf-8", "replace")
    for line in raw.splitlines():
        parts = line.split()
        if len(parts) >= 2:
            types[parts[0]] = parts[1]
    # 对象表用 --batch-all-objects 独立枚举：rev-list 自己漏项时，覆盖率不会跟着一起漏（自证陷阱）
    unknown = [sha for sha in shas if sha not in types]
    if unknown:
        raise HistoryCoverageError(
            "MISSING_OBJECT {}".format(unknown[0][:8]))
    blob_shas = sorted(sha for sha, kind in types.items() if kind == "blob")

    findings = []
    parsed = 0
    for start in range(0, len(blob_shas), chunk):
        batch = blob_shas[start:start + chunk]
        proc = subprocess.run(
            ["git", "cat-file", "--batch"],
            cwd=root, input="\n".join(batch).encode(), capture_output=True)
        data = proc.stdout
        pos = 0
        for sha in batch:
            nl = data.find(b"\n", pos)
            if nl < 0:
                break
            header = data[pos:nl].decode("utf-8", "replace").split()
            pos = nl + 1
            if len(header) < 3 or header[1] != "blob":
                continue
            size = int(header[2])
            body = data[pos:pos + size]
            pos += size + 1
            parsed += 1
            text = body.decode("utf-8", "replace")
            where = "history:{}".format(mapping.get(sha, sha[:8]))
            findings.extend(find_tokens(text, where))
    # 覆盖断言：解析到的 blob 数必须等于 rev-list 给出的 blob 数，
    # 否则"零命中"只是没扫完，不能当 PASS（WorkBuddy 实测过的静默漏扫面）。
    if parsed != len(blob_shas):
        raise HistoryCoverageError(
            "覆盖不足 parsed {}/{}".format(parsed, len(blob_shas)))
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


ALLOWLIST_NAME = os.path.join("tools", "secret_allowlist.txt")


def load_allowlist(root: str) -> dict:
    """白名单：只按 (路径后缀, 掩码) 精确放行，且必须写理由；默认空。"""
    path = os.path.join(root, ALLOWLIST_NAME)
    entries = {}
    if not os.path.exists(path):
        return entries
    with open(path, "r", encoding="utf-8") as fh:
        for line in fh:
            line = line.rstrip("\n")
            if not line.strip() or line.lstrip().startswith("#"):
                continue
            parts = line.split("\t")
            if len(parts) < 2:
                continue
            suffix, masked = parts[0].strip(), parts[1].strip()
            reason = parts[2].strip() if len(parts) > 2 else ""
            # 缺理由或缺掩码的行一律不生效（WorkBuddy 实测：一行无掩码行就能放行+exit 0）
            if not masked or not reason or not suffix:
                continue
            entries[(suffix, masked)] = reason
    return entries


def _apply_allowlist(findings: list, allowlist: dict):
    kept, skipped = [], []
    for item in findings:
        matched = None
        for (suffix, masked), reason in allowlist.items():
            if item["masked"] == masked and item["where"].endswith(suffix):
                matched = reason
                break
        if matched:
            skipped.append((item, matched))
        else:
            kept.append(item)
    return kept, skipped


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="明文令牌扫描")
    ap.add_argument("--root", default=REPO_ROOT, help="仓库根目录")
    ap.add_argument("--history", action="store_true", help="额外扫全部 blob")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args(argv)

    root = os.path.abspath(args.root)
    lfs = find_lfs_pointers(root)
    if lfs:
        if args.json:
            print(json.dumps({"ok": False, "code": "LFS_UNSCANNED", "files": lfs},
                             ensure_ascii=False, indent=2))
        else:
            print("[PinPilot] 明文令牌扫描：{}".format(args.root))
            print("  ✗ LFS_UNSCANNED：{} 启用 filter=lfs，库里只有指针，真实字节不在对象库".format(
                "、".join(lfs)))
            print("  → FAIL（本工具不解析 LFS；请先 git lfs checkout 或改用非 LFS 存放）")
        return 1
    findings = scan_paths(root)
    try:
        files_scanned = len(_tracked_files(root))
    except OSError:
        files_scanned = 0
    scope = "工作树 {} 个跟踪文件".format(files_scanned)
    if args.history:
        try:
            history = scan_history(root)
        except ShallowHistoryError as exc:
            if args.json:
                print(json.dumps({"ok": False, "code": str(exc), "scope": scope},
                                 ensure_ascii=False, indent=2))
            else:
                print("[PinPilot] 明文令牌扫描：{}（全历史）".format(scope))
                print("  ✗ {}：历史不完整，扫出的零命中不可信".format(exc))
                print("  → FAIL（CI 用 fetch-depth: 0；本地先 git fetch --unshallow）")
            return 1
        except HistoryCoverageError as exc:
            if args.json:
                print(json.dumps({"ok": False, "code": str(exc), "scope": scope},
                                 ensure_ascii=False, indent=2))
            else:
                print("[PinPilot] 明文令牌扫描：{}（全历史）".format(scope))
                print("  ✗ {}：blob 没解析完，零命中不可信".format(exc))
                print("  → FAIL（重跑一次；持续出现请查 git cat-file --batch 输出）")
            return 1
        findings.extend(history)
        blobs = len(_git(root, "rev-list", "--objects", "--all").splitlines())
        scope += " + 全历史 {} 个对象（按字节流扫 blob）".format(blobs)

    findings = _dedupe(findings)
    kept, skipped = _apply_allowlist(findings, load_allowlist(root))
    findings = kept

    if args.json:
        print(json.dumps(
            {"ok": not findings, "scope": scope, "findings": findings,
             "allowlisted": [{"where": it["where"], "masked": it["masked"],
                              "reason": why} for it, why in skipped]},
            ensure_ascii=False, indent=2))
        return 0 if not findings else 1

    print("[PinPilot] 明文令牌扫描：{}".format(scope))
    if skipped:
        print("  · 白名单放行 {} 处（tools/secret_allowlist.txt，均须写理由）".format(
            len(skipped)))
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
