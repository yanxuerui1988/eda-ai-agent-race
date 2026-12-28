# -*- coding: utf-8 -*-
"""audit.py — 凭据 / 敏感信息只读扫描与脱敏审计（不修改任何文件）。

回答「仓库、文档、存档里有没有明文凭据」：
- 10 类常见凭据形态：DeepSeek/OpenAI 风格 sk- Key、GitHub Token、AWS AccessKey、
  阿里云 AccessKey、私钥头、Bearer Token、通用 api_key/secret/password 赋值、
  Wi-Fi 密码、Wi-Fi SSID、URL 内嵌口令；
- 只读扫描，命中结果**只保留脱敏行**（原始值不进入返回值）；
- 占位符/环境变量名/文档示例词自动白名单，避免把 ``os.getenv("API_KEY")`` 这类代码误报。
"""
from __future__ import annotations

import os
import re
from typing import Any, Dict, Iterable, List, Tuple

SCHEMA_VERSION = "1"

SKIP_DIRS = {".git", "__pycache__", "node_modules", ".venv", "venv",
             ".mypy_cache", ".pytest_cache", ".idea", ".vscode"}
MAX_FILE_BYTES = 2 * 1024 * 1024
_PLACEHOLDER_HINTS = ("***", "xxx", "xxx", "示例", "占位", "redacted", "<", "your_",
                      "your-", "getenv", "os.environ", "env:", "replace_me", "todo")

_PATTERNS: List[Tuple[str, "re.Pattern[str]"]] = [
    ("deepseek_key", re.compile(r"sk-[A-Za-z0-9]{16,}")),
    ("github_token", re.compile(r"(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,}")),
    ("aws_access_key", re.compile(r"(?:AKIA|ASIA)[0-9A-Z]{16}")),
    ("aliyun_access_key", re.compile(r"LTAI[A-Za-z0-9]{12,20}")),
    ("private_key", re.compile(r"-----BEGIN (?:RSA |EC |DSA |OPENSSH |ENCRYPTED )?PRIVATE KEY-----")),
    ("bearer_token", re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-]{16,}")),
    ("generic_secret", re.compile(
        r"(?i)\b(?:api[_-]?key|secret[_-]?key|access[_-]?token|auth[_-]?token|"
        r"access[_-]?key(?:_secret)?|password|passwd)\b\s*[:=]\s*[\"']?([A-Za-z0-9_\-.]{12,})[\"']?")),
    ("wifi_password", re.compile(
        r"(?i)(?:wifi[_ -]?pass(?:word)?|wifi密码|Wi-?Fi\s*密码|热点密码)\s*(?:[:=：]|是|为)\s*[\"']?([^\s\"'，。;；]{6,})")),
    ("wifi_ssid", re.compile(
        r"(?i)(?:wifi[_ -]?ssid|\bssid\b|热点名(?:称)?|Wi-?Fi\s*名称|无线名称)\s*(?:[:=：]|是|为)\s*[\"']?([A-Za-z0-9_\-\u4e00-\u9fa5.]{2,32})[\"']?")),
    ("url_basic_auth", re.compile(r"://[^/\s:@]+:[^@\s/]{4,}@")),
]


def _is_placeholder(value: str) -> bool:
    low = (value or "").lower()
    return any(h in low for h in _PLACEHOLDER_HINTS)


_CODE_LINE_PREFIXES = ("def ", "String ", "const ", "char ", "static ", "return ",
                       "let ", "var ", "for ", "if ", "self.", "async def ")
_TYPE_WORDS = {"str", "string", "int", "char", "bool", "none", "null", "const char"}


def _looks_like_code(line: str, value: str) -> bool:
    """避免把类型注解/变量名当成凭据值（代码行、类型词或含括号的值一律跳过）。"""
    s = (line or "").lstrip(' \t"\'-')
    if s.startswith(_CODE_LINE_PREFIXES):
        return True
    if (value or "").strip().lower() in _TYPE_WORDS:
        return True
    return any(ch in (value or "") for ch in "(){};,")


def _mask(value: str) -> str:
    v = value or ""
    if len(v) <= 6:
        return "***"
    return v[:3] + "***" + v[-2:]


def scan_text(text: str, path: str = "") -> List[Dict[str, Any]]:
    """扫描一段文本，返回脱敏命中列表（只含脱敏行，不含原始值）。"""
    findings: List[Dict[str, Any]] = []
    seen: set = set()
    for lineno, line in enumerate((text or "").splitlines(), 1):
        for kind, rx in _PATTERNS:
            for m in rx.finditer(line):
                g = 1 if (m.lastindex or 0) >= 1 else 0
                s, e = m.span(g)
                value = line[s:e]
                if _is_placeholder(value):
                    continue
                if kind in ("wifi_ssid", "wifi_password") and _looks_like_code(line, value):
                    continue
                key = (lineno, kind)
                if key in seen:
                    continue
                seen.add(key)
                redacted = (line[:s] + _mask(value) + line[e:]).strip()
                findings.append({
                    "path": path,
                    "line": lineno,
                    "kind": kind,
                    "redacted": redacted[:160],
                })
    return findings


def redact_text(text: str) -> str:
    """把文本中命中的凭据值替换为脱敏形态（供报告/日志使用）。"""
    out = text or ""
    for kind, rx in _PATTERNS:
        def _sub(m: "re.Match[str]", _kind: str = kind) -> str:
            g = 1 if (m.lastindex or 0) >= 1 else 0
            s, e = m.span(g)
            value = m.group(g)
            if _is_placeholder(value):
                return m.group(0)
            whole = m.group(0)
            start_in_whole = s - m.start()
            end_in_whole = e - m.start()
            return whole[:start_in_whole] + _mask(value) + whole[end_in_whole:]
        out = rx.sub(_sub, out)
    return out


def _display_path(path: str) -> str:
    """尽量返回相对 cwd 的展示路径；Windows 跨盘符（如仓库在 D:、临时目录在 C:）时退回绝对路径。"""
    try:
        return os.path.relpath(path, os.getcwd())
    except ValueError:
        return path


def _iter_files(paths: Iterable[str]) -> Iterable[Tuple[str, str]]:
    for raw in paths or []:
        p = os.path.abspath(raw)
        if os.path.isfile(p):
            yield raw, p
        elif os.path.isdir(p):
            for root, dirs, files in os.walk(p):
                dirs[:] = sorted(d for d in dirs if d not in SKIP_DIRS)
                for name in sorted(files):
                    full = os.path.join(root, name)
                    yield _display_path(full), full
        else:
            raise ValueError(f"路径不存在: {raw}")


def scan_paths(paths: Iterable[str]) -> Dict[str, Any]:
    """只读扫描路径（文件或目录），返回摘要 JSON（schema_version=1）。"""
    scanned = 0
    findings: List[Dict[str, Any]] = []
    counts: Dict[str, int] = {}
    skipped_binary = 0
    for display, path in _iter_files(paths):
        try:
            if os.path.getsize(path) > MAX_FILE_BYTES:
                continue
            with open(path, "rb") as fh:
                raw = fh.read()
        except OSError:
            continue
        if b"\x00" in raw[:8192]:
            skipped_binary += 1
            continue
        text = raw.decode("utf-8", errors="ignore")
        scanned += 1
        for f in scan_text(text, display):
            findings.append(f)
            counts[f["kind"]] = counts.get(f["kind"], 0) + 1
    return {
        "schema_version": SCHEMA_VERSION,
        "passed": not findings,
        "scanned_files": scanned,
        "skipped_binary": skipped_binary,
        "finding_count": len(findings),
        "counts": counts,
        "findings": findings[:200],
        "note": "只读扫描，不修改任何文件；命中仅保留脱敏行，不返回原始值",
    }