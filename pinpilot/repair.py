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


# ---- 修复守门：修复稿不许删掉「与报错无关」的外设符号 ---------------------
#
# 实测踩过的坑：修好 LED_PIN 未声明之后，模型顺手把没报错的按键读取和
# Wire.begin(41,42) 一起删了——编译过了，功能没了。prompt 里的"不许删减"
# 只是软约束，这里补一道确定性硬闸：修复前有、修复后没了、且报错没指向它，
# 就判违规，拒绝应用这一稿。

# 只守"删了就少功能"的东西：#define 引脚/常量名 + 外设与总线初始化调用。
_GUARD_DEFINE_RE = re.compile(r"^\s*#define\s+([A-Za-z_]\w*)", re.M)

# 带实参的外设初始化：Wire.begin(41, 42) / pinMode(LED_PIN, OUTPUT) / Serial.begin(115200)
# 只比对"函数名还在不在"会被绕过——引脚参数从 41,42 改成 4,5，编译照样通过，
# 但硬件连的是 41/42，功能静默失效。所以再守一层实参。
_GUARD_CALL_ARGS_RE = re.compile(
    r"\b(pinMode|digitalWrite|digitalRead|analogRead|analogWrite|tone|noTone"
    r"|Wire\.begin\w*|SPI\.begin|Serial\w*\.begin|ledcSetup|ledcAttach\w*"
    r"|WiFi\.begin)\s*\(([^()]*)\)"
)
_ARG_SPLIT_RE = re.compile(r"\s*,\s*")


def _norm_args(raw: str) -> List[str]:
    """把实参串规整成列表：去空白、去空项、小写化便于比对。"""
    parts = [p.strip() for p in _ARG_SPLIT_RE.split((raw or "").strip())]
    return [p for p in parts if p]


def extract_guard_symbols(code: str) -> Dict[str, set]:
    """抽出修复前后都必须存在的符号集合（defines / 外设调用名 / 调用+实参）。"""
    text = code or ""
    sigs = set()
    for fn, raw in _GUARD_CALL_ARGS_RE.findall(text):
        sigs.add(f"{fn}({', '.join(_norm_args(raw))})")
    return {
        "defines": set(_GUARD_DEFINE_RE.findall(text)),
        # calls 只留函数名，用于"整个调用被删掉"的判定
        "calls": {s.split("(", 1)[0] for s in sigs},
        "callsigs": sigs,
    }


def guard_repair(before: str, after: str,
                 diags: Optional[List[DiagError]] = None) -> Dict[str, Any]:
    """检查修复稿是否删掉/改坏了与报错无关的外设符号。

    两层判定，返回 {ok, lost:[...], kept, total}，lost 为空才算可以应用：
      1. 符号级：``#define`` 名、外设调用整个消失；
      2. 实参级：函数还在，但原本的实参组合一个都不剩（引脚被悄悄换号）。
    报错本身指向的符号/实参允许改（那是正当修复），其余一律不许动。
    """
    b = extract_guard_symbols(before)
    a = extract_guard_symbols(after)
    allowed_text = "\n".join(
        f"{d.snippet or ''} {d.message or ''}" for d in (diags or []))
    lost: List[str] = []
    for kind in ("defines", "calls"):
        for sym in sorted(b[kind] - a[kind]):
            if sym and sym in allowed_text:
                continue
            lost.append(f"{kind}:{sym}")

    # 实参级：函数名仍在、但本函数此前的实参组合全丢
    lost_funcs = {item.split(":", 1)[1] for item in lost if item.startswith("calls:")}
    orphan: Dict[str, List[str]] = {}
    for sig in sorted(b["callsigs"] - a["callsigs"]):
        fn = sig.split("(", 1)[0]
        if fn in lost_funcs:
            continue                      # 整个调用都没了，上面已记
        if fn not in a["calls"]:
            continue                      # 修复稿里该函数彻底不用了，同上由符号级兜
        args = [x for x in _norm_args(sig[len(fn) + 1:-1])]
        # 只放行"报错确实指着这条调用的实参"的改法：实参里出现报错提到的符号；
        # 无实参的调用才退回按函数名放行（否则一条 pinMode 报错会连坐所有 pinMode）
        if (any(x in allowed_text for x in args) if args else (fn in allowed_text)):
            continue
        orphan.setdefault(fn, []).append(sig)
    for fn, sigs in sorted(orphan.items()):
        lost.append(f"args:{'|'.join(sigs)}")

    kinds = ("defines", "calls", "callsigs")
    return {
        "ok": not lost,
        "lost": lost,
        "kept": {k: len(b[k] & a[k]) for k in kinds},
        "total": {k: len(b[k]) for k in kinds},
    }


def guard_retry_block(lost: List[str]) -> str:
    """违规模一次后，把这批被删掉的符号作为硬约束补进重试 prompt。"""
    syms = "、".join(item.split(":", 1)[1] for item in lost)
    return (
        "\n【补充硬约束】上一稿删掉了下列原本存在、且与报错无关的外设符号："
        f"{syms}。本稿必须把它们原样恢复并保留；只许改报错涉及的位置。"
    )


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
        chip = parsed.get("chip", "")
        new_code = generator.generate_raw(prompt, chip)
        gate = guard_repair(cur_code, new_code, diags)
        if not gate["ok"]:
            # 违规模一次：把被删掉的符号写成硬约束再要一稿
            new_code = generator.generate_raw(prompt + guard_retry_block(gate["lost"]), chip)
            gate = guard_repair(cur_code, new_code, diags)
        if not gate["ok"]:
            # 仍然删功能：拒绝应用，保留上一版（宁可继续失败，也不交付少一截的固件）
            rounds[-1]["guard"] = {"applied": False, "lost": gate["lost"],
                                   "reason": "修复稿删除了与报错无关的外设符号"}
            return {"ok": False, "code": cur_code, "code_path": code_path,
                    "rounds": rounds, "repaired": False, "guard": gate}
        rounds[-1]["guard"] = {"applied": True, "lost": [], "kept": gate["kept"]}
        cur_code = new_code
        with open(code_path, "w", encoding="utf-8") as fh:
            fh.write(cur_code)

    return {"ok": False, "code": cur_code, "code_path": code_path,
            "rounds": rounds, "repaired": len(rounds) > 1}
