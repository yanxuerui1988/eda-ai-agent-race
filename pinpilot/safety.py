# -*- coding: utf-8 -*-
"""safety.py — 报告/控制台输出安全与健壮性工具（零依赖）。

- ``esc``：统一 HTML 转义（含引号），用于用户/模型文本进入 HTML 前；
- ``json_for_script``：安全嵌入 ``<script type="application/json">``，转义 ``< > &`` 等；
- ``truncate_log``：超长日志截断（保留末尾/开头），并显式写明原长与完整原文位置；
- ``is_safe_artifact_name``：只允许单层安全文件名，拒绝 ``../``、绝对路径、分隔符。
"""
from __future__ import annotations

import html
import json
import os
import re
from typing import Any, Dict

_DEFAULT_LIMIT = 4000
_EXTERNAL_REF_RE = re.compile(r"""(?:src|href)\s*=\s*["']\s*(?:https?:)?//""", re.I)


def esc(value: Any) -> str:
    """HTML 转义（None 视为空串）。"""
    return html.escape("" if value is None else str(value), quote=True)


def json_for_script(obj: Any) -> str:
    """把对象序列化为可安全放进 <script> 的 JSON 文本。"""
    raw = json.dumps(obj, ensure_ascii=False)
    return (raw.replace("&", "\\u0026").replace("<", "\\u003c")
               .replace(">", "\\u003e").replace("\u2028", "\\u2028")
               .replace("\u2029", "\\u2029"))


def truncate_log(text: Any, limit: int = _DEFAULT_LIMIT, keep: str = "tail") -> Dict[str, Any]:
    """日志超长截断并保留完整原文提示（不静默丢弃长度信息）。"""
    raw = "" if text is None else str(text)
    limit = max(1, int(limit))
    if len(raw) <= limit:
        return {"text": raw, "truncated": False, "original_len": len(raw), "kept": len(raw)}
    part = raw[-limit:] if keep == "tail" else raw[:limit]
    where = "末尾" if keep == "tail" else "开头"
    notice = (f"[日志已截断：原长 {len(raw)} 字符，仅保留{where} {limit} 字符；"
              "完整原文见存档 runs/<id>/ 或原始日志文件]\n")
    return {"text": notice + part, "truncated": True,
            "original_len": len(raw), "kept": len(part)}


def is_safe_artifact_name(name: Any) -> bool:
    """判断产物名是否安全：非空、单层文件名、无路径分隔符、无 ``..``。"""
    n = "" if name is None else str(name)
    if not n or n in (".", ".."):
        return False
    if "\x00" in n or "/" in n or "\\" in n:
        return False
    if ".." in n:
        return False
    if os.path.basename(n) != n:
        return False
    return True


def has_external_ref(doc: str) -> bool:
    """文档中是否存在外部资源引用（http(s):// 或 // 的 src/href）。"""
    return bool(_EXTERNAL_REF_RE.search(doc or ""))