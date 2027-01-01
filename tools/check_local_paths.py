# -*- coding: utf-8 -*-
"""本机用户目录路径扫描器（公开仓脱敏守门的通用版）。

背景：r33 脱敏只覆盖了已知的本机用户名形态，DeepSeek 终审指出小写盘符、
正反斜杠混用、UNC、长路径前缀、环境变量、8.3 短名、多层转义等绕过面。
本工具在匹配前做归一化与多层解码，覆盖上述形态。

两种模式：
  默认（worktree）：扫 `git ls-files` 跟踪文本文件，命中即退出码 1（CI 守门）。
  --history：只读扫全历史 blob，仅报告命中数与脱敏样例，退出码恒为 0
             （历史 blob 可能保留旧本机目录字符串；该字符串不是凭据，
              不二次 filter-repo 重写，以免再次变更全部 SHA 与已发布链接）。

输出一律脱敏：用户名替换为 <USER>，不回显完整路径；历史模式只给 blob 短 sha、
历史文件路径与命中形态。

注意：本文件源码不得出现完整具体路径字面量（否则会被 worktree 模式扫到），
正则中的环境变量名也用拼接构造；测试夹具同样在运行时拼接。
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from urllib.parse import unquote

MAX_DECODE_ROUNDS = 4

# 盘符 + Users + 用户名，可继续吞掉后续路径段（直到空白/引号/标点/括号）。
# 字符类刻意不含冒号以外的盘符写法；大小写由 re.I 处理。
# 路径段终止符同时覆盖 Markdown 反引号与中英文标点，避免把 `AppData` 这类
# 带反引号的目录名误判成非标准段。
_SEG = r"[^\\/\"'\s`\],;，；、。：:（）【】《》」』{}]+"
_TAIL = r"(?:[\\/][^\s\"')\]`;，；、。：:（）【】《》」』{}]*)?"
_DRIVE_PATH_RE = re.compile(
    r"[a-z]:[\\/]+users[\\/]+" + _SEG + _TAIL,
    re.IGNORECASE,
)
# UNC：双反斜杠 + 服务器 + 共享名 + Users + 用户名（注释不写完整样例，避免自匹配）
_UNC_PATH_RE = re.compile(
    r"\\\\[a-z0-9._$-]+[\\/]+[a-z0-9._$-]+[\\/]+users[\\/]+" + _SEG + _TAIL,
    re.IGNORECASE,
)
# 环境变量形态（源码中拼接，避免本文件自匹配）。
_ENV_NAME = "%user" + "profile%"
_ENV_RE = re.compile(re.escape(_ENV_NAME), re.IGNORECASE)
# 带后续目录段的环境变量路径；仅当首段不是 Windows 标准用户目录时才视为
# 机器相关路径（`%USERPROFILE%\AppData` 这类写法本身可移植，不构成泄露）。
_ENV_PATH_RE = re.compile(
    re.escape(_ENV_NAME) + r"[\\/]+" + "(" + _SEG + ")" + _TAIL,
    re.IGNORECASE,
)
_STANDARD_PROFILE_DIRS = frozenset({
    "appdata", "desktop", "documents", "downloads", "pictures", "music",
    "videos", "favorites", "links", "contacts", "saved games", "searches",
    "3d objects", "onedrive", "application data", "local settings",
    "my documents", "recent", "sendto", "start menu", "templates",
    "nethood", "printhood", "cookies", "themes", "printing",
})

# 归一化时用于识别“这是路径分隔符转义”的两轮替换。
_BACKSLASH_ESCAPE = "\\\\"
_SINGLE_BACKSLASH = "\\"
_SLASH_ESCAPE = "\\/"
_SLASH = "/"


def normalize(text: str) -> str:
    """多层解码：URL 编码（最多 4 轮）+ 反斜杠/斜杠 JSON 转义（最多 4 轮）。"""
    cur = text or ""
    for _ in range(MAX_DECODE_ROUNDS):
        nxt = cur
        if "%" in nxt:
            try:
                decoded = unquote(nxt)
                if decoded != nxt:
                    nxt = decoded
            except Exception:
                pass
        nxt = nxt.replace(_BACKSLASH_ESCAPE, _SINGLE_BACKSLASH)
        nxt = nxt.replace(_SLASH_ESCAPE, _SLASH)
        if nxt == cur:
            break
        cur = nxt
    return cur


def _mask(match_text: str) -> str:
    """把 Users 后的用户名段替换为 <USER>，保留其余路径结构。"""
    masked = re.sub(
        r"(?i)(users[\\/]+)[^\\/\"'\s)`\],;，；、。：:（）【】《》」』{}]+",
        lambda m: m.group(1) + "<USER>",
        match_text,
    )
    masked = _ENV_RE.sub("%USERPROFILE%", masked)
    return masked


def find_local_home_paths(text: str):
    """返回命中列表 [{kind, match(脱敏)}]，按 (kind, match) 去重。

    同时扫描原文与多层解码后的文本：原文覆盖普通/UNC/任意数量反斜杠形态
    （正则字符类本身吃掉连续分隔符），解码文本覆盖 URL 编码与多层转义。
    """
    candidates = [text or "", normalize(text)]
    hits = []
    for source in candidates:
        for rx, kind in ((_DRIVE_PATH_RE, "drive"), (_UNC_PATH_RE, "unc")):
            for m in rx.finditer(source):
                hits.append({"kind": kind, "match": _mask(m.group(0))})
        for m in _ENV_PATH_RE.finditer(source):
            first = m.group(1).strip()
            if first.lower() in _STANDARD_PROFILE_DIRS:
                continue  # 可移植的标准用户目录写法，不是机器相关路径
            masked_env = re.sub(
                r"(?i)(" + re.escape(_ENV_NAME) + r"[\\/]+)[^\\/\"'\s)]+",
                lambda mm: mm.group(1) + "<HOME>",
                m.group(0),
            )
            hits.append({"kind": "env", "match": masked_env})
    seen = set()
    out = []
    for h in hits:
        # 归一化后再去重：同一逻辑路径在原文与 JSON 转义形态下只计一次
        key = (h["kind"], normalize(h["match"]).lower())
        if key in seen:
            continue
        seen.add(key)
        out.append(h)
    return out


def _redact_raw(text: str, replacement: str) -> str:
    """用与扫描器同一组编译正则做整段替换（单一真源：find_local_home_paths
    与本函数共用 _UNC/_DRIVE/_ENV_PATH/_ENV 四个正则对象）。"""
    text = _UNC_PATH_RE.sub(replacement, text)
    text = _DRIVE_PATH_RE.sub(replacement, text)
    # 带自定义目录段的环境变量路径整段替换，避免只替换变量名而残留自定义目录名
    text = _ENV_PATH_RE.sub(replacement, text)
    # 裸环境变量名（含标准用户目录写法）按日志脱敏策略一并替换
    text = _ENV_RE.sub(replacement, text)
    return text


def sanitize_text(text: str, replacement: str = "<HOME>") -> str:
    """把可识别的本机用户目录路径替换为占位符（供编译日志落盘前调用）。

    先走本机 home 字面替换（覆盖当前用户的任意写法），再用扫描器同一组正则
    替换原文；若归一化（URL/JSON 多层转义）后才暴露的形态仍有命中，则对
    归一化文本再做一次替换并采用该结果，保证落盘日志不残留编码形态。
    """
    if not text:
        return text
    home = os.path.expanduser("~")
    if home and home != "~":
        text = text.replace(home, replacement)
        text = text.replace(home.replace(_SINGLE_BACKSLASH, _BACKSLASH_ESCAPE), replacement)
    text = _redact_raw(text, replacement)
    if find_local_home_paths(text):
        normalized = normalize(text)
        if normalized != text:
            redacted = _redact_raw(normalized, replacement)
            if not find_local_home_paths(redacted):
                text = redacted
    return text


def _git(root: str, *args: str, input_bytes: bytes | None = None):
    return subprocess.run(
        ["git", *args], cwd=root, input=input_bytes,
        capture_output=True, timeout=120,
    )


def _tracked_files(root: str):
    try:
        out = _git(root, "-c", "core.quotepath=false", "ls-files", "-z")
        if out.returncode == 0:
            return [f for f in out.stdout.decode("utf-8", "replace").split("\0") if f]
    except (OSError, subprocess.SubprocessError):
        pass
    skip = {".mp4", ".png", ".jpg", ".jpeg", ".gif", ".webp", ".zip", ".bundle",
            ".bin", ".elf", ".eprj3", ".esch2", ".ico", ".pdf", ".woff", ".woff2",
            ".ttf", ".eot", ".exe", ".dll", ".jar", ".pyc"}
    return [
        os.path.relpath(p, root).replace(os.sep, "/")
        for p in _rglob_files(root)
        if os.path.isfile(p) and os.path.splitext(p)[1].lower() not in skip
        and ".git" not in p.split(os.sep)
    ]


def _rglob_files(root: str):
    for dirpath, dirnames, filenames in os.walk(root):
        if ".git" in dirnames:
            dirnames.remove(".git")
        for name in filenames:
            yield os.path.join(dirpath, name)


def scan_worktree(root: str):
    findings = []
    for rel in _tracked_files(root):
        p = os.path.join(root, rel.replace("/", os.sep))
        try:
            with open(p, "r", encoding="utf-8") as f:
                text = f.read()
        except (UnicodeDecodeError, OSError):
            continue
        for h in find_local_home_paths(text):
            findings.append({"file": rel, **h})
    return findings


def scan_history(root: str, chunk: int = 200):
    """只读全历史（可达对象）blob 扫描；返回汇总与脱敏命中。不做 FAIL 判定。

    枚举范围是 `rev-list --objects --all` 的可达对象（新鲜 clone 即可复现），
    不使用 `cat-file --batch-all-objects`，以免把本机悬空/临时 blob 计入
    对外披露数字；非 blob 对象（tree/commit）在批量解析时跳过并正确推进偏移。
    """
    rev = _git(root, "rev-list", "--objects", "--all")
    if rev.returncode != 0:
        raise RuntimeError(rev.stderr.decode("utf-8", "replace")[:300])
    path_by_sha = {}
    for line in rev.stdout.decode("utf-8", "replace").splitlines():
        parts = line.split(" ", 1)
        if len(parts) == 2 and parts[0] not in path_by_sha:
            path_by_sha[parts[0]] = parts[1]

    findings = []
    scanned = 0
    candidates = sorted(path_by_sha)
    for start in range(0, len(candidates), chunk):
        batch = candidates[start:start + chunk]
        proc = _git(root, "cat-file", "--batch",
                    input_bytes="\n".join(batch).encode("utf-8"))
        if proc.returncode != 0:
            raise RuntimeError(proc.stderr.decode("utf-8", "replace")[:300])
        data = proc.stdout
        pos = 0
        for sha in batch:
            nl = data.find(b"\n", pos)
            if nl < 0:
                break
            header = data[pos:nl].decode("ascii", "replace").split()
            pos = nl + 1
            if len(header) < 3:
                continue  # missing object：头行后无内容
            otype, size_s = header[1], header[2]
            try:
                size = int(size_s)
            except ValueError:
                continue
            content = data[pos:pos + size]
            pos += size + 1  # 内容 + 末尾 LF
            if otype != "blob":
                continue
            scanned += 1
            try:
                text = content.decode("utf-8")
            except UnicodeDecodeError:
                continue
            for h in find_local_home_paths(text):
                findings.append({
                    "blob": sha[:10],
                    "path": path_by_sha.get(sha, ""),
                    **h,
                })

    blob_hits = sorted({f["blob"] for f in findings})
    return {
        "objects_listed": len(candidates),
        "blobs_total": scanned,
        "blobs_scanned": scanned,
        "hit_blobs": len(blob_hits),
        "hit_count": len(findings),
        "findings": findings[:200],
        "truncated": len(findings) > 200,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="本机用户目录路径扫描器")
    ap.add_argument("--root", default=None, help="仓库根目录（默认当前目录）")
    ap.add_argument("--history", action="store_true",
                    help="只读扫全历史 blob，仅报告不 FAIL")
    ap.add_argument("--json", action="store_true", help="输出 JSON（脱敏）")
    args = ap.parse_args(argv)
    root = os.path.abspath(args.root or os.getcwd())

    if args.history:
        try:
            report = scan_history(root)
        except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
            print("HISTORY_SCAN_ERROR: %s" % exc)
            return 2
        if args.json:
            print(json.dumps(report, ensure_ascii=False, indent=2))
        else:
            print("历史 blob 路径扫描（只读建议，不 FAIL）：blob 总数 %d / 扫描 %d / "
                  "命中 blob %d / 命中 %d 条%s"
                  % (report["blobs_total"], report["blobs_scanned"],
                     report["hit_blobs"], report["hit_count"],
                     "（样例截断，仅显示前 200 条）" if report["truncated"] else ""))
            for f in report["findings"][:20]:
                print("  - %s %s %s %s" % (f["blob"], f["path"] or "(无路径)",
                                           f["kind"], f["match"]))
        return 0

    findings = scan_worktree(root)
    if args.json:
        print(json.dumps({"findings": findings}, ensure_ascii=False, indent=2))
    elif findings:
        print("FAIL: 跟踪文件仍含本机用户目录路径（已脱敏，不回显用户名）：")
        for f in findings[:50]:
            print("  - %s [%s] %s" % (f["file"], f["kind"], f["match"]))
        print("共 %d 条；请替换为 <HOME> 或改用可移植路径写法。" % len(findings))
    else:
        print("OK: 跟踪文本文件未发现本机用户目录路径（含归一化/多层解码形态）。")
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
