# -*- coding: utf-8 -*-
"""diagnostics.py — 统一诊断码字典（跨 CLI / API / MCP / 报告一致）。

目标：所有错误/告警都有稳定的 ``code`` + ``category`` + ``severity`` + ``hint``，
MCP 旧 ``error_code``（如 MISSING_INPUT）继续保留，并映射到统一诊断码，
不破坏既有客户端；不新增依赖。
"""
from __future__ import annotations

from typing import Any, Dict, List, Optional

SCHEMA_VERSION = "1"

CATEGORIES = ("input", "io", "verify", "toolchain", "runtime", "security")
SEVERITIES = ("error", "warn", "info")

# 统一诊断码字典（>= 12 条；code 唯一）
CATALOG: List[Dict[str, str]] = [
    {"code": "E_INPUT_MISSING", "category": "input", "severity": "error",
     "hint": "补全必填参数后重试（如 netlist_path / project_path / code / id）"},
    {"code": "E_INPUT_ARGUMENT", "category": "input", "severity": "error",
     "hint": "检查参数类型与取值：arguments 需为 JSON 对象，路径与型号需合法"},
    {"code": "E_NETLIST_READ", "category": "io", "severity": "error",
     "hint": "确认网表/工程文件存在、可读且后缀为 .json/.net/.eprj/.eprj2/.eprj3/.elib"},
    {"code": "E_NETLIST_PARSE", "category": "input", "severity": "error",
     "hint": "网表需包含主控芯片与至少一个 GPIO 连接；缺字段请回到 EDA 重新导出"},
    {"code": "E_CODE_READ", "category": "io", "severity": "error",
     "hint": "确认固件文件存在且为 UTF-8 可读文本"},
    {"code": "E_TOOL_UNKNOWN", "category": "input", "severity": "error",
     "hint": "只支持 pinpilot_parse / pinpilot_generate / pinpilot_verify / pinpilot_pins"},
    {"code": "E_TOOL_ARGUMENTS", "category": "input", "severity": "error",
     "hint": "arguments 必须是 JSON 对象（dict），不要传数组或字符串"},
    {"code": "E_STATIC_VERIFY", "category": "verify", "severity": "error",
     "hint": "按 violations/root_causes 逐条修正引脚分配或补 PINPilot_OK 标记后重新静态复验"},
    {"code": "E_RUN_NOT_FOUND", "category": "io", "severity": "error",
     "hint": "确认 run id 正确（runs/ 目录下存在该存档，且不含路径分隔符）"},
    {"code": "E_ARTIFACT_MISSING", "category": "io", "severity": "error",
     "hint": "该存档缺少对应产物文件，检查存档是否完整或被手工删除"},
    {"code": "E_RUN_MISMATCH", "category": "security", "severity": "error",
     "hint": "存档产物与 manifest.json 哈希不一致，疑似被改动；请核对来源或重新生成"},
    {"code": "E_TOOLCHAIN_MISSING", "category": "toolchain", "severity": "error",
     "hint": "安装 arduino-cli 并配置 esp32/esp8266 板包，或设置 ARDUINO_CLI 环境变量"},
    {"code": "E_COMPILE_FAILED", "category": "toolchain", "severity": "error",
     "hint": "查看编译错误首条并修正代码/板包版本；可运行 fix 走结构化错误回灌"},
    {"code": "E_JOB_CANCELLED", "category": "runtime", "severity": "error",
     "hint": "长任务收到取消请求（POST /api/cancel 或中断），全局锁已释放，可重新发起任务"},
    {"code": "E_JOB_TIMEOUT", "category": "runtime", "severity": "error",
     "hint": "长任务超过 --timeout / timeout 参数时限被终止，全局锁已释放；可放宽超时后重试"},
    {"code": "E_INTERNAL", "category": "runtime", "severity": "error",
     "hint": "工具内部异常（已兜底不崩服务），请保留错误原文与 run id 以便排查"},
    {"code": "W_RUN_UNVERIFIED", "category": "security", "severity": "warn",
     "hint": "旧存档无 manifest.json / env.json，不做篡改判断，也不保证环境可复现"},
    {"code": "W_STATIC_ONLY", "category": "verify", "severity": "warn",
     "hint": "仅静态复验，未编译未上板，不得作为可交付结论"},
]

_BY_CODE: Dict[str, Dict[str, str]] = {item["code"]: item for item in CATALOG}

# MCP / 旧字段错误码 → 统一诊断码
LEGACY_MAP: Dict[str, str] = {
    "MISSING_INPUT": "E_INPUT_MISSING",
    "NETLIST_READ_FAILED": "E_NETLIST_READ",
    "CODE_READ_FAILED": "E_CODE_READ",
    "UNKNOWN_TOOL": "E_TOOL_UNKNOWN",
    "INVALID_ARGUMENTS": "E_INPUT_ARGUMENT",
    "TOOL_ERROR": "E_INTERNAL",
    "INTERNAL_ERROR": "E_INTERNAL",
    "EDABridgeError": "E_NETLIST_READ",
    "CANCELLED": "E_JOB_CANCELLED",
    "TIMEOUT": "E_JOB_TIMEOUT",
}


def _as_entry(item: Dict[str, Any], **extra: Any) -> Dict[str, Any]:
    out: Dict[str, Any] = {
        "code": item["code"],
        "category": item["category"],
        "severity": item["severity"],
        "hint": item["hint"],
    }
    out.update({k: v for k, v in extra.items() if v is not None})
    return out


def describe(code: str) -> Optional[Dict[str, str]]:
    """按诊断码取条目（只读副本）；未收录返回 None。"""
    item = _BY_CODE.get(str(code or "").strip())
    return dict(item) if item else None


def make(code: str, detail: str = "", message: str = "") -> Dict[str, Any]:
    """构造一条诊断（未收录的码归入 E_INTERNAL，不抛异常）。"""
    item = _BY_CODE.get(str(code or "").strip())
    if item is None:
        item = _BY_CODE["E_INTERNAL"]
        detail = (detail + f"（未收录诊断码: {code}）").strip()
    return _as_entry(item, detail=detail or None, message=message or None)


def from_legacy(legacy_code: str, detail: str = "") -> Dict[str, Any]:
    """把 MCP / 旧字段错误码映射为统一诊断（旧码保留在 legacy_code）。"""
    legacy = str(legacy_code or "").strip()
    mapped = LEGACY_MAP.get(legacy)
    if mapped is None:
        out = make("E_INTERNAL", detail=detail)
    else:
        out = make(mapped, detail=detail)
    out["legacy_code"] = legacy
    return out


def catalog() -> Dict[str, Any]:
    """返回整本诊断码字典（机器可读，schema_version=1）。"""
    return {
        "schema_version": SCHEMA_VERSION,
        "count": len(CATALOG),
        "categories": list(CATEGORIES),
        "codes": [dict(x) for x in CATALOG],
    }