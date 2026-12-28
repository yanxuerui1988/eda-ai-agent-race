"""mcp_server.py — 把 PinPilot 暴露成 MCP（Model Context Protocol）工具

为什么要有这一层：
    PinPilot 的能力（网表→引脚表→生成→验证）原来是 CLI + 本地控制台两套入口，
    别的 AI 客户端（Claude Desktop / Cursor / 各类 Agent 宿主）想用只能自己拼命令行。
    MCP 是这类宿主通用的工具接入协议，走 stdio 传换行分隔的 JSON-RPC 2.0，
    不依赖任何第三方包：宿主拉起 ``python -m pinpilot.mcp_server`` 就能看到五个工具。

暴露的工具：
    pinpilot_parse     网表 / EDA 工程 → 芯片识别 + 引脚复用表 + 手册审计问题
    pinpilot_generate  引脚复用表 → 外设固件代码（指定厂商模型）
    pinpilot_verify    固件代码 → 静态校验（可选真实编译），返回逐条问题
    pinpilot_pins      芯片手册检索：查单脚能力 / 按需求找脚
    pinpilot_advise    引脚冲突整改：候选替代脚 + 排除理由 + 可选修正副本与静态复验

用法（在宿主里配置）::

    {"command": "python", "args": ["-m", "pinpilot.mcp_server"],
     "cwd": "<项目根>"}

自检（不需要宿主、不需要 Key、不需要板子）::

    python tools/mcp_smoke.py
"""

from __future__ import annotations

import json
import os
import sys
from typing import Any, Dict, List, Optional

PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "pinpilot"
SERVER_VERSION = "0.6.0"

# ---------------------------------------------------------------- 工具 schema
_TOOLS: List[Dict[str, Any]] = [
    {
        "name": "pinpilot_parse",
        "description": (
            "解析嘉立创 EDA 网表（Protel2 .net 文本或 PinPilot 标准 JSON），"
            "识别主控芯片、输出引脚复用表（网表/芯片脚/器件/功能/方向/外设型号），"
            "并用内置芯片手册做一次引脚能力审计。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "netlist_path": {"type": "string", "description": "网表文件路径（.net 或 .json）"},
                "project_path": {"type": "string", "description": "嘉立创 EDA 工程（.eprj2/.eprj3/.elib），与 netlist_path 二选一"},
                "chip": {"type": "string", "description": "芯片型号（如 esp32s3）；留空自动识别"},
                "max_rows": {"type": "integer", "description": "最多返回多少条引脚行，默认 40"},
            },
        },
    },
    {
        "name": "pinpilot_generate",
        "description": (
            "根据网表解析出的引脚复用表生成 Arduino 固件（外设初始化 + 串口打印 PINPilot_OK 验证标记）。"
            "可指定厂商模型做同题对比：deepseek/qwen/zhipu/siliconflow/moonshot。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "netlist_path": {"type": "string", "description": "网表文件路径（.net 或 .json）"},
                "project_path": {"type": "string", "description": "嘉立创 EDA 工程路径"},
                "chip": {"type": "string", "description": "芯片型号；留空自动识别"},
                "model": {"type": "string", "description": "厂商模型，默认 deepseek"},
                "goal": {"type": "string", "description": "生成目标（自然语言）"},
                "out_path": {"type": "string", "description": "把代码另存到该路径（可选）"},
            },
            "required": [],
        },
    },
    {
        "name": "pinpilot_verify",
        "description": (
            "验证固件：默认只做静态校验（引脚是否都在网表里、标记是否写在字符串字面量里、"
            "是否把裸 GPIOx 当脚号）；compile=true 时再调 arduino-cli 真实编译。"
            "不做烧录与串口回读（那需要指定 port 与实物板）。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "netlist_path": {"type": "string", "description": "网表文件路径"},
                "code_path": {"type": "string", "description": "待验证的 .ino 文件路径"},
                "code": {"type": "string", "description": "直接给代码文本（与 code_path 二选一）"},
                "chip": {"type": "string", "description": "芯片型号；留空自动识别"},
                "compile": {"type": "boolean", "description": "是否真实编译，默认 false"},
            },
        },
    },
    {
        "name": "pinpilot_pins",
        "description": "查内置芯片手册：列已收录芯片 / 查单脚能力（ADC/DAC/触摸/strapping/保留脚）/ 按需求找可用脚。",
        "inputSchema": {
            "type": "object",
            "properties": {
                "chip": {"type": "string", "description": "芯片型号；留空列出已收录芯片"},
                "pin": {"type": "string", "description": "查单脚，如 GPIO43"},
                "need": {"type": "string", "description": "按能力找脚：adc / adc1 / adc2 / dac / touch / input_only"},
            },
        },
    },
    {
        "name": "pinpilot_advise",
        "description": (
            "引脚冲突整改（不只是报错）：对每条引脚类违规给出最多 3 个候选替代脚与排除理由，"
            "给出可执行整改方案。apply=true 时返回修正后的引脚替换对照（不改原文件）；"
            "verify=true 时附静态复验 before/after（仅静态，未编译未上板）。"
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "netlist_path": {"type": "string", "description": "网表文件路径（.net 或 .json）"},
                "project_path": {"type": "string", "description": "嘉立创 EDA 工程路径，与 netlist_path 二选一"},
                "chip": {"type": "string", "description": "芯片型号；留空自动识别"},
                "violations": {
                    "type": "array",
                    "description": "可选：外部静态检查给出的违规列表（缺省则用内置静态复验收敛违规）",
                    "items": {"type": "object"},
                },
                "apply": {"type": "boolean", "description": "是否返回修正副本的引脚替换对照，默认 false"},
                "verify": {"type": "boolean", "description": "是否附静态复验 before/after，默认 false"},
            },
        },
    },
]


SCHEMA_VERSION = "1"


class ToolError(Exception):
    """工具执行失败（回成 MCP 的 isError 内容，不炸掉整个服务）。"""

    def __init__(self, message: str, code: str = "TOOL_ERROR") -> None:
        super().__init__(message)
        self.code = code


# ------------------------------------------------------------------ 工具实现
def _load_parsed(netlist_path: str, project_path: str, chip: str) -> Dict[str, Any]:
    from .eda_bridge import EDABridge, EDABridgeError
    from .netlist_parser import NetlistParser

    if not netlist_path and not project_path:
        raise ToolError("需要 netlist_path 或 project_path", "MISSING_INPUT")
    bridge = EDABridge()
    try:
        netlist = (bridge.load_netlist(netlist_path) if netlist_path
                   else bridge.export_netlist(project_path))
    except (OSError, EDABridgeError) as exc:
        raise ToolError(f"读网表失败：{exc}", "NETLIST_READ_FAILED") from exc
    return NetlistParser().parse(netlist, chip or None)


def tool_parse(args: Dict[str, Any]) -> Dict[str, Any]:
    from . import datasheet

    parsed = _load_parsed(args.get("netlist_path", ""), args.get("project_path", ""),
                          args.get("chip", ""))
    rows = parsed.get("pinmux", [])
    limit = int(args.get("max_rows") or 40)
    return {
        "chip": parsed.get("chip", ""),
        "pin_count": len(rows),
        "pins": rows[:limit],
        "truncated": len(rows) > limit,
        "datasheet_issues": datasheet.audit(parsed.get("chip", ""), rows),
    }


def tool_generate(args: Dict[str, Any]) -> Dict[str, Any]:
    from .codegen import CodeGenerator

    parsed = _load_parsed(args.get("netlist_path", ""), args.get("project_path", ""),
                          args.get("chip", ""))
    model = args.get("model") or "deepseek"
    goal = args.get("goal") or "根据引脚复用表生成外设驱动，并打印 PINPilot_OK 验证标记"
    gen = CodeGenerator(model)
    code = gen.generate(parsed, goal)
    out_path = args.get("out_path") or ""
    if out_path:
        gen.save(code, out_path)
    return {
        "chip": parsed.get("chip", ""),
        "provider": gen.provider.name,
        "model": gen.provider.model,
        "out_path": out_path,
        "code": code,
    }


def tool_verify(args: Dict[str, Any]) -> Dict[str, Any]:
    from .verifier import Verifier

    code = args.get("code") or ""
    code_path = args.get("code_path") or ""
    if not code and code_path:
        try:
            with open(code_path, "r", encoding="utf-8", errors="replace") as fh:
                code = fh.read()
        except OSError as exc:
            raise ToolError(f"读代码失败：{exc}", "CODE_READ_FAILED") from exc
    if not code:
        raise ToolError("需要 code 或 code_path", "MISSING_INPUT")

    parsed = _load_parsed(args.get("netlist_path", ""), args.get("project_path", ""),
                          args.get("chip", ""))
    verifier = Verifier()
    static = verifier.static_check(code, parsed)
    out: Dict[str, Any] = {
        "chip": parsed.get("chip", ""),
        "static_ok": bool(static.ok),
        "static_errors": list(static.errors or []),
    }
    if args.get("compile"):
        tmp_path = code_path
        if not tmp_path:
            import tempfile

            fd, tmp_path = tempfile.mkstemp(suffix=".ino")
            os.close(fd)
            with open(tmp_path, "w", encoding="utf-8") as fh:
                fh.write(code)
        comp = verifier.compile(tmp_path, parsed.get("chip", ""))
        out["compile_ok"] = bool(comp.ok)
        out["compile_errors"] = list(comp.errors or [])
        out["compile_seconds"] = round(comp.duration, 2)
    return out


def tool_pins(args: Dict[str, Any]) -> Dict[str, Any]:
    from . import datasheet

    chip = (args.get("chip") or "").strip()
    if not chip:
        return {"chips": datasheet.available()}
    pin = (args.get("pin") or "").strip()
    need = (args.get("need") or "").strip()
    if pin:
        return {"chip": chip, "pin": pin, "caps": datasheet.caps(chip, pin)}
    if need:
        return {"chip": chip, "need": need, "pins": datasheet.find(chip, need)}
    return {"chip": chip, "describe": datasheet.describe(chip)}


def _load_raw(netlist_path: str, project_path: str) -> Dict[str, Any]:
    """取原始网表对象（advise / apply_advice 需要 nets 结构，不能只给解析后的 pinmux）。"""
    from .eda_bridge import EDABridge, EDABridgeError

    if not netlist_path and not project_path:
        raise ToolError("需要 netlist_path 或 project_path", "MISSING_INPUT")
    bridge = EDABridge()
    try:
        return (bridge.load_netlist(netlist_path) if netlist_path
                else bridge.export_netlist(project_path))
    except (OSError, EDABridgeError) as exc:
        raise ToolError(f"读网表失败：{exc}", "NETLIST_READ_FAILED") from exc


def tool_advise(args: Dict[str, Any]) -> Dict[str, Any]:
    from . import advisor

    nl = _load_raw(args.get("netlist_path", ""), args.get("project_path", ""))
    violations = args.get("violations")
    if violations is not None and not isinstance(violations, list):
        raise ToolError("violations 需要是数组", "INVALID_ARGUMENT")
    result = advisor.advise(nl, args.get("chip") or None, violations=violations)
    out: Dict[str, Any] = {
        "chip": result["chip"],
        "violation_count": result["violation_count"],
        "suggested_count": result["suggested_count"],
        "advices": result["advices"],
    }
    if args.get("apply"):
        fixed = advisor.apply_advice(nl, result["advices"])
        before = advisor._pinmux_of(nl, result["chip"])
        after = advisor._pinmux_of(fixed, result["chip"])
        changes = []
        for a, b in zip(before, after):
            if a.get("chip_pin") != b.get("chip_pin"):
                changes.append({"net": a.get("net") or "", "from": a.get("chip_pin") or "",
                                "to": b.get("chip_pin") or ""})
        out["applied"] = {"changed": len(changes), "changes": changes,
                          "note": "只返回对照，未写回原网表文件"}
    if args.get("verify"):
        out["verification"] = advisor.verify_advice(nl, args.get("chip") or None)
    return out


_HANDLERS = {
    "pinpilot_parse": tool_parse,
    "pinpilot_generate": tool_generate,
    "pinpilot_verify": tool_verify,
    "pinpilot_pins": tool_pins,
    "pinpilot_advise": tool_advise,
}


def _structured(ok: bool, tool: str, code: str = "", payload: Any = None,
                error: str = "") -> Dict[str, Any]:
    """统一机器可读结构化结果（MCP structuredContent 扩展；旧 content/isError 保留）。"""
    sc: Dict[str, Any] = {"schema_version": SCHEMA_VERSION, "tool": tool,
                          "ok": bool(ok), "error_code": "" if ok else (code or "TOOL_ERROR")}
    if ok:
        sc["result"] = payload
    else:
        sc["error"] = error
        from . import diagnostics
        diag = diagnostics.from_legacy(sc["error_code"], detail=str(error or ""))
        sc["diagnostic"] = {
            "code": diag["code"], "category": diag["category"],
            "severity": diag["severity"], "hint": diag["hint"],
            "legacy_code": diag.get("legacy_code", sc["error_code"]),
        }
    return sc


def call_tool(name: str, args: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """执行一个工具，返回 MCP ``tools/call`` 的 result 结构。

    保留旧字段 ``content`` / ``isError``；新增 ``structuredContent``：
    ``{"schema_version":"1","tool":...,"ok":bool,"error_code":...,"result"|"error"}``。
    """
    handler = _HANDLERS.get(name)
    if handler is None:
        msg = f"未知工具：{name}"
        return {"content": [{"type": "text", "text": msg}], "isError": True,
                "structuredContent": _structured(False, name, "UNKNOWN_TOOL", error=msg)}
    if args is not None and not isinstance(args, dict):
        msg = "arguments 必须是对象（dict）"
        return {"content": [{"type": "text", "text": msg}], "isError": True,
                "structuredContent": _structured(False, name, "INVALID_ARGUMENTS", error=msg)}
    try:
        payload = handler(args or {})
    except ToolError as exc:
        msg = str(exc)
        return {"content": [{"type": "text", "text": msg}], "isError": True,
                "structuredContent": _structured(False, name, getattr(exc, "code", "TOOL_ERROR"),
                                                 error=msg)}
    except Exception as exc:                       # 兜底：工具崩了也不能崩服务
        msg = f"{type(exc).__name__}: {exc}"
        return {"content": [{"type": "text", "text": msg}], "isError": True,
                "structuredContent": _structured(False, name, "INTERNAL_ERROR", error=msg)}
    text = json.dumps(payload, ensure_ascii=False, indent=2)
    return {"content": [{"type": "text", "text": text}], "isError": False,
            "structuredContent": _structured(True, name, payload=payload)}


# ------------------------------------------------------------------ JSON-RPC
def handle_message(msg: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """处理一条 JSON-RPC 消息；通知类消息返回 None（不回包）。"""
    method = msg.get("method")
    msg_id = msg.get("id")
    is_notification = msg_id is None

    def ok(result: Any) -> Dict[str, Any]:
        return {"jsonrpc": "2.0", "id": msg_id, "result": result}

    def err(code: int, message: str) -> Dict[str, Any]:
        return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}

    if method == "initialize":
        return ok({
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION},
        })
    if method in ("notifications/initialized", "initialized"):
        return None
    if method == "ping":
        return None if is_notification else ok({})
    if method == "tools/list":
        return ok({"tools": _TOOLS})
    if method == "tools/call":
        params = msg.get("params") or {}
        name = params.get("name") or ""
        if name not in _HANDLERS:
            return err(-32602, f"未知工具：{name}")
        return ok(call_tool(name, params.get("arguments") or {}))
    if is_notification:
        return None
    return err(-32601, f"未实现的方法：{method}")


def main() -> int:
    """stdio 主循环：一行一条 JSON-RPC 消息（MCP stdio 传输）。"""
    for raw in sys.stdin:
        line = raw.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError as exc:
            sys.stdout.write(json.dumps(
                {"jsonrpc": "2.0", "id": None,
                 "error": {"code": -32700, "message": f"JSON 解析失败：{exc}"}},
                ensure_ascii=False) + "\n")
            sys.stdout.flush()
            continue
        reply = handle_message(msg)
        if reply is None:
            continue
        sys.stdout.write(json.dumps(reply, ensure_ascii=False) + "\n")
        sys.stdout.flush()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
