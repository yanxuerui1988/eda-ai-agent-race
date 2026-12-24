"""repair.py — 结构化错误回灌

把编译 / 烧录 / 串口三个阶段的失败原因从原始日志里抽成结构化条目
（错误类别 + 文件 + 行 + 列 + 原始报错 + 出错那行源码），再拼成一份
"只修这些错、别动其他东西"的修复 prompt 交回模型。

为什么要结构化而不是直接把日志甩给模型：
    编译器日志动辄上百行，里面既有真正的 error 也有无害的 warning 和进度行，
    整段丢过去模型容易抓错重点、甚至把没问题的代码也重写一遍，把原本正确的
    引脚改坏。这里只挑 error，并把行号、原文、类别分离出来。
"""

from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

# 编译器诊断行：  path/to/sketch.ino:12:5: error: 'LED_PIN' was not declared in this scope
_DIAG_RE = re.compile(
    r"^(?P<file>[^\s].*?):(?P<line>\d+):(?P<col>\d+):\s*"
    r"(?P<sev>fatal error|error|warning|note):\s*(?P<msg>.+)$"
)
# 没有列号的简写诊断
_DIAG_SIMPLE_RE = re.compile(
    r"^(?P<file>[^\s].*?):(?P<line>\d+):\s*(?P<sev>fatal error|error):\s*(?P<msg>.+)$"
)

# 报错文本 → 错误类别（代码里可直接判断，也方便统计“模型最常犯哪类错”）
_CLASSIFIERS = [
    ("missing_include", ("No such file or directory", "not found in include")),
    ("undeclared_symbol", ("was not declared in this scope", "not declared", "undeclared")),
    ("no_member", ("has no member named", "no member named")),
    ("wrong_arg_count", ("too many arguments", "too few arguments", "no matching function")),
    ("type_mismatch", ("invalid conversion", "cannot convert", "no matching function for call")),
    ("redefinition", ("redefinition of", "previous definition")),
    ("missing_semicolon", ("expected ';'", "expected ')'", "expected '}'", "expected ','")),
    ("undefined_reference", ("undefined reference to",)),
    ("port_busy", ("Access is denied", "could not open port", "Permission denied")),
    ("upload_connect", ("Failed to connect", "A fatal error occurred", "wrong boot mode")),
    ("upload_port", ("no upload port", "Upload port not found", "board not found")),
    ("no_verify_tag", ("未在串口输出中读到", "PINPilot_OK")),
]


def classify(message: str) -> str:
    text = message or ""
    for name, keys in _CLASSIFIERS:
        if any(k in text for k in keys):
            return name
    return "other"


@dataclass
class DiagError:
    stage: str
    code: str
    message: str
    file: str = ""
    line: int = 0
    col: int = 0
    snippet: str = ""          # 出错那一行的源码
    detail: List[str] = field(default_factory=list)   # 模型给的修复建议等附加行

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)

    def one_line(self) -> str:
        loc = f"{self.file}:{self.line}" + (f":{self.col}" if self.col else "") if self.file else ""
        return f"[{self.stage}/{self.code}] {loc} {self.message}".strip()


def _read_snippet(path: str, line: int) -> str:
    """取报错那一行的源码，供模型对照（读不到就留空，不影响主流程）。"""
    if not path or line <= 0:
        return ""
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            lines = fh.readlines()
    except OSError:
        return ""
    if 1 <= line <= len(lines):
        return lines[line - 1].rstrip("\n")
    return ""


def parse_compile_log(log: str, sketch_dir: str = "") -> List[DiagError]:
    """从 arduino-cli 编译输出里抽出所有 error（忽略 warning）。"""
    out: List[DiagError] = []
    for raw in (log or "").splitlines():
        line_txt = raw.strip()
        if not line_txt:
            continue
        m = _DIAG_RE.match(line_txt) or _DIAG_SIMPLE_RE.match(line_txt)
        if not m:
            continue
        if m.group("sev") not in ("error", "fatal error"):
            continue
        msg = m.group("msg").strip()
        fpath = m.group("file").strip()
        lineno = int(m.group("line"))
        col = int(m.groupdict().get("col") or 0)
        out.append(DiagError(
            stage="compile",
            code=classify(msg),
            message=msg,
            file=fpath,
            line=lineno,
            col=col,
            snippet=_read_snippet(fpath, lineno),
        ))
    # 同一条错误可能被重复打印，按 (message, line) 去重
    seen = set()
    uniq = []
    for e in out:
        key = (e.message, e.line)
        if key in seen:
            continue
        seen.add(key)
        uniq.append(e)
    return uniq


def parse_stage_logs(stages: List[Dict[str, Any]]) -> List[DiagError]:
    """把 verify() 的四个阶段结果统一整理成结构化错误清单。"""
    errors: List[DiagError] = []
    for st in stages or []:
        if st.get("ok") or st.get("skipped"):
            continue
        stage = st.get("stage", "")
        log = st.get("log", "") or ""
        stage_errors = st.get("errors") or []

        if stage == "compile":
            parsed = parse_compile_log(log)
            if parsed:
                errors.extend(parsed)
                continue
        # 其它阶段（或编译日志里没解析出诊断行）：按阶段整体记一条
        for msg in stage_errors:
            errors.append(DiagError(stage=stage, code=classify(msg), message=msg))
        if not stage_errors and log:
            tail = [ln for ln in log.strip().splitlines() if ln.strip()][-6:]
            errors.append(DiagError(
                stage=stage, code=classify(log), message="；".join(tail)[:400],
                detail=tail,
            ))
    return errors


def build_repair_prompt(code: str, errors: List[DiagError],
                        parsed: Dict[str, Any], max_errors: int = 8,
                        expect_tag: str = "") -> str:
    """拼一份“只修这些错”的修复 prompt。"""
    from . import datasheet

    chip = parsed.get("chip", "")
    pins = "、".join(p["chip_pin"] for p in parsed.get("pinmux", []))
    lines = [
        "你上一次生成的下述固件没有通过验证，请只修正下面列出的问题，其余正确部分原样保留。",
        f"目标芯片: {chip}",
        f"网表确认的可用引脚: {pins}",
        "",
        "【结构化错误清单】",
    ]
    for idx, e in enumerate(errors[:max_errors], 1):
        loc = f"{e.file}:{e.line}" + (f":{e.col}" if e.col else "") if e.file else "—"
        lines.append(f"{idx}. 阶段={e.stage} 类别={e.code}")
        lines.append(f"   位置={loc}")
        lines.append(f"   报错={e.message}")
        if e.snippet:
            lines.append(f"   该行原文={e.snippet.strip()}")

    sheet = datasheet.prompt_block(chip, parsed.get("pinmux", []))
    if sheet:
        lines += ["", sheet]

    # 验证标记是整条闭环的锚点，明确锁死后缀，避免模型顺手改成 :SETUP / :BOOT 之类。
    # 优先用调用方给的期望 tag（原文可能压根写错成 PINPILOT_OK 之类），再退回从原文猜。
    m = re.search(r"PINPilot_OK:([A-Za-z_]+)", code)
    tag = expect_tag or (m.group(1) if m else "")
    tag_rule = (f'Serial.println 必须输出 "PINPilot_OK:{tag}"（注意大小写与后缀），一个字都不许改。'
                if tag else "保留 Serial.println 打印 PINPilot_OK 标记。")

    lines += [
        "",
        "【修复要求】",
        "1. 只针对上面的报错做最小改动；不要顺手重排、重命名或删掉无关逻辑。",
        "2. 必须保留原代码里的每一个 #define 和每一个网络对应的功能逻辑，不许为了"
        "“让它能编译”而删减未报错的外设代码（按键、总线、传感器等）。",
        "3. 保持既有引脚定义不变；确需换脚时只能用上面列出的引脚。",
        "4. 缺头文件就补 #include；符号未声明先确认是否漏了 #define；类型/参数错误按报错逐处对齐。",
        "5. " + tag_rule,
        # 回灌时原 prompt 的写法约束必须重申，否则模型会退回 ESP-IDF 原生 API
        "6. 仍然只能用这套 Arduino API：pinMode / digitalWrite / digitalRead / delay；"
        "不要改用 gpio_set_level、gpio_set_direction、gpio_get_level 等 ESP-IDF 原生函数。",
        "7. TX/RX 引脚走硬件 Serial，不要对其 pinMode，也不要把它们换算成 GPIO 编号。",
        "只输出完整代码，不要解释。",
    ]
    return "\n".join(lines)


def run_with_repair(generator, verifier, code: str, parsed: Dict[str, Any],
                    code_path: str, max_rounds: int = 2) -> Dict[str, Any]:
    """生成 → 验证 → 带结构化错误回灌重写 → 再验，最多 max_rounds 轮。

    返回 {ok, code, code_path, rounds:[{index, ok, errors, stages}], repaired}
    """
    rounds: List[Dict[str, Any]] = []
    cur_code = code

    for i in range(max_rounds + 1):
        result = verifier.verify(cur_code, parsed, code_path)
        diags = parse_stage_logs(result.get("stages", []))
        rounds.append({
            "index": i,
            "ok": result.get("ok", False),
            "errors": [d.to_dict() for d in diags],
            "stages": [
                {"stage": s.get("stage"), "ok": s.get("ok"),
                 "skipped": s.get("skipped"), "duration": s.get("duration")}
                for s in result.get("stages", [])
            ],
        })
        if result.get("ok"):
            return {"ok": True, "code": cur_code, "code_path": code_path,
                    "rounds": rounds, "repaired": i > 0}
        if i >= max_rounds or not diags:
            return {"ok": False, "code": cur_code, "code_path": code_path,
                    "rounds": rounds, "repaired": i > 0}

        # 带着结构化错误回灌，让模型重写
        prompt = build_repair_prompt(
            cur_code, diags, parsed, expect_tag=getattr(verifier, "expect_tag", ""))
        cur_code = generator.generate_raw(prompt, parsed.get("chip", ""))
        with open(code_path, "w", encoding="utf-8") as fh:
            fh.write(cur_code)

    return {"ok": False, "code": cur_code, "code_path": code_path,
            "rounds": rounds, "repaired": len(rounds) > 1}
