"""rules.py — 静态规则库（编号 / 分级 / 逐条可单测）。

设计原则：
    1. 每条规则有稳定编号（C=代码约定，N=网表/芯片手册，X=代码×网表交叉），
       文档 `docs/规则库.md` 与本文件一一对应；
    2. 每条规则必须能说出**依据**：芯片手册（`pinpilot/datasheets/*.json`）、
       编译器实测（`docs/compile_case*.json`）、Arduino 内核行为，或本项目的硬约束；
    3. 级别只有两档：
         - ``error`` 阻断：static 阶段判 FAIL，进入结构化错误回灌；
         - ``warn``  提示：记入 ``warnings``，不阻断（工程上可运行，但有已知风险）。
    4. 只做确定性规则（正则 / 查表），不做语义分析——语义/时序问题交给编译与串口回读。

对外入口：
    evaluate(code, parsed) -> {"errors": [...], "warnings": [...], "hits": [...]}
    catalog()             -> [{"id","name","level","scope","source"}, ...]
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from . import datasheet

# 串口回读默认窗口（verifier.serial_verify 默认 timeout=15s）
_SERIAL_WINDOW_MS = 15000
# 需要模拟采样的网络名 / 功能关键词（与 datasheet 保持一致）
_ANALOG_HINTS = ("ADC", "ANALOG", "电位器", "电压采样", "分压", "BATTERY", "VBAT", "NTC")

# ESP-IDF 原生 API：混进 .ino 会与 Arduino 内核的引脚管理打架，prompt 已明令禁止
_ESPIDF_API_RE = re.compile(
    r"\b(gpio_set_level|gpio_set_direction|gpio_get_level|gpio_reset_pin|"
    r"gpio_config|gpio_pullup_en|gpio_pullup_dis|gpio_set_pull_mode|"
    r"app_main|vTaskDelay)\s*\(")

# Arduino 引脚操作调用：第一个参数是脚
_PIN_CALL_RE = re.compile(
    r"\b(pinMode|digitalWrite|digitalRead|analogWrite|analogRead|tone)\s*\(\s*"
    r"([A-Za-z_]\w*|\d+)")
_PINMODE_RE = re.compile(
    r"\bpinMode\s*\(\s*([A-Za-z_]\w*|\d+)\s*,\s*([A-Za-z_0-9]+)\s*\)")
_ANALOGWRITE_RE = re.compile(r"\b(?:analogWrite|ledcAttach|ledcWrite)\s*\(\s*([A-Za-z_]\w*|\d+)")
_ANALOGREAD_RE = re.compile(r"\banalogRead\s*\(\s*([A-Za-z_]\w*|\d+)")
_DELAY_RE = re.compile(r"\bdelay\s*\(\s*(\d+)\s*\)")

_DEFINE_LINE = re.compile(r"^\s*#define\s+([A-Za-z_]\w*)[ \t]+([^\n]+)$", re.M)
_PIN_MACRO_NAME = re.compile(r"\w*(?:PIN|LED|KEY|GPIO)\w*")
# 名字里带 PIN/LED 但其实是数量/参数的宏（LED_COUNT、NUMPIXELS、FREQ 之类），不算引脚
_COUNT_LIKE = re.compile(r"(COUNT|NUM|LEN|SIZE|FREQ|TIME|_MS$|HZ$|BAUD|SPEED|DELAY|TIMEOUT)")
_CONST_PIN_RE = re.compile(
    r"(?:const|static)\s+(?:int|uint8_t|uint16_t|byte)\s+"
    r"(\w*(?:PIN|LED|KEY)\w*)\s*=\s*(\d+)")
_GPIO_NUM_RE = re.compile(r"GPIO_NUM_(\d+)")
_SYMBOLIC_VALUE_RE = re.compile(
    r"^#define\s+\w*(?:PIN|LED|KEY|GPIO)\w*\s+(GPIO\d+|IO\d+)\s*(?://.*)?$", re.M)
_BARE_GPIO_ARG_RE = re.compile(
    r"(?:pinMode|digitalWrite|digitalRead|analogWrite|analogRead|tone)\(\s*GPIO(\d+)")
_UNQUOTED_MARKER_RE = re.compile(r'"[^"\n]*PINPilot_OK')


def _strip_comments(code: str) -> str:
    code = re.sub(r"/\*.*?\*/", "", code, flags=re.S)
    return re.sub(r"//[^\n]*", "", code)


@dataclass
class RuleContext:
    code: str
    parsed: Dict[str, Any]
    chip: str
    chip_name: str
    sheet: Optional[dict]
    pinmux: List[dict]
    macros: Dict[str, str] = field(default_factory=dict)
    macro_dups: List[str] = field(default_factory=list)
    allowed: Set[str] = field(default_factory=set)
    bare: str = ""                                  # 去掉注释后的代码
    calls: List[Tuple[str, str]] = field(default_factory=list)  # (调用名, 展开后的脚号)
    reads: List[str] = field(default_factory=list)  # analogRead 的脚号
    writes: List[str] = field(default_factory=list)  # analogWrite/ledcAttach 的脚号
    modes: List[Tuple[str, str]] = field(default_factory=list)  # (脚号, 模式)
    pin_macros: List[Tuple[str, str]] = field(default_factory=list)  # (名字, 原始值)

    @property
    def wifi(self) -> bool:
        if re.search(r"\bWiFi\.begin\b", self.bare):
            return True
        for row in self.pinmux:
            blob = ((row.get("net") or "") + " " + (row.get("function") or "")).upper()
            if "WIFI" in blob or "WI-FI" in blob:
                return True
        return False

    def pin_of(self, arg: str) -> Optional[str]:
        """把调用里的实参（数字 / 宏名）换成脚号字符串；换不出返回 None。"""
        arg = (arg or "").strip()
        if arg.isdigit():
            return arg
        if arg.startswith("GPIO_NUM_"):
            return arg.rsplit("_", 1)[-1]
        val = self.macros.get(arg)
        if val is not None and val.strip().isdigit():
            return val.strip()
        return None

    def caps_rows(self) -> List[Tuple[dict, dict]]:
        """[(pinmux 行, 手册能力)]，只保留手册认得的脚。"""
        out = []
        for row in self.pinmux:
            raw = row.get("chip_pin") or row.get("pin") or ""
            c = datasheet.caps(self.chip, raw)
            if c.get("known"):
                out.append((row, c))
        return out


def build_context(code: str, parsed: Dict[str, Any]) -> RuleContext:
    chip = str(parsed.get("chip", "") or "")
    pinmux = list(parsed.get("pinmux") or [])
    sheet = datasheet.load(chip)
    ctx = RuleContext(code=code, parsed=parsed, chip=chip, chip_name=chip.lower(),
                      sheet=sheet, pinmux=pinmux, bare=_strip_comments(code))

    # 网表允许集（含 UART 符号脚映射：ESP8266/ESP-01 的 TX/RX 对应数字 1/3）
    allowed = {p["chip_pin"].upper().replace("GPIO", "")
               for p in pinmux if p.get("chip_pin")}
    if ctx.chip_name in ("esp8266", "esp01") and allowed & {"TX", "RX"}:
        allowed |= {"1", "3"}
    ctx.allowed = allowed

    # #define 宏表
    for m in _DEFINE_LINE.finditer(ctx.bare):
        name, val = m.group(1), m.group(2).strip()
        if name in ctx.macros:
            ctx.macro_dups.append(name)
        ctx.macros[name] = val
        if _PIN_MACRO_NAME.fullmatch(name) and not _COUNT_LIKE.search(name):
            ctx.pin_macros.append((name, val))

    # 常量声明（const int LED_PIN = 15）也视为引脚宏，参与同脚冲突检测与展开
    for m in _CONST_PIN_RE.finditer(ctx.bare):
        if m.group(1) not in ctx.macros:
            ctx.macros[m.group(1)] = m.group(2)

    for m in _PIN_CALL_RE.finditer(ctx.bare):
        pin = ctx.pin_of(m.group(2))
        if pin:
            ctx.calls.append((m.group(1), pin))
    for m in _ANALOGREAD_RE.finditer(ctx.bare):
        pin = ctx.pin_of(m.group(1))
        if pin:
            ctx.reads.append(pin)
    for m in _ANALOGWRITE_RE.finditer(ctx.bare):
        pin = ctx.pin_of(m.group(1))
        if pin:
            ctx.writes.append(pin)
    for m in _PINMODE_RE.finditer(ctx.bare):
        pin = ctx.pin_of(m.group(1))
        if pin:
            ctx.modes.append((pin, m.group(2)))
    return ctx


# ====================================================================== 代码约定 C

def _c01_nonempty(ctx: RuleContext) -> List[str]:
    return [] if ctx.code.strip() else ["生成代码为空"]


def _c02_marker_present(ctx: RuleContext) -> List[str]:
    if "PINPilot_OK" not in ctx.code:
        return ["缺少 PINPilot_OK 验证标记，无法做硬件在环判定"]
    return []


def _c03_marker_quoted(ctx: RuleContext) -> List[str]:
    if "PINPilot_OK" in ctx.code and not _UNQUOTED_MARKER_RE.search(ctx.code):
        # 标记必须落在字符串字面量里：`Serial.println(PINPilot_OK:WIFI)`
        # 少了引号就是 C++ 语法错，但按子串查会误判成"标记齐全"（智谱 case2 实测）
        return ["PINPilot_OK 未写在字符串字面量里（少引号会导致编译失败）"]
    return []


def _c04_no_symbolic_macro(ctx: RuleContext) -> List[str]:
    if not ctx.chip.startswith("esp32"):
        return []
    out = []
    for sym in sorted(set(re.findall(
            r"#define\s+\w*(?:PIN|LED|KEY|GPIO)\w*\s+(GPIO\d+|IO\d+)\s*(?://.*)?$",
            ctx.code, re.M))):
        out.append(f"引脚宏被写成符号名 {sym}（ESP32 内核未定义该宏），必须写成数字")
    return out


def _c05_no_bare_gpio_arg(ctx: RuleContext) -> List[str]:
    if not (ctx.chip_name.startswith("esp32") or ctx.chip_name in ("esp8266", "esp01")):
        return []
    # GPIO2 直接当脚号写进 pinMode/digitalWrite：ESP32 与 ESP8266 3.1.2 内核都没有
    # GPIO2 这种宏（只有 GPIO_NUM_2 或数字），编译实测报 "'GPIO2' was not declared"
    # （智谱 case2、通义 case3 各中一次）
    return [f"把 GPIO{bad} 当脚号直接用（内核未定义该宏，实测编译失败），应写 {bad}"
            for bad in sorted(set(_BARE_GPIO_ARG_RE.findall(ctx.bare)))]


def _c06_netlist_only_pins(ctx: RuleContext) -> List[str]:
    declared = re.findall(r"#define\s+\w*(?:PIN|LED|KEY|GPIO)\w*\s+(\d+)", ctx.code)
    declared += re.findall(
        r"(?:const|static)\s+(?:int|uint8_t|uint16_t|byte)\s+"
        r"\w*(?:PIN|LED|KEY)\w*\s*=\s*(\d+)", ctx.code)
    used = set(declared)
    used |= set(_GPIO_NUM_RE.findall(ctx.code))
    used |= set(re.findall(r"(?:pinMode|digitalWrite|digitalRead)\(\s*(\d+)", ctx.code))
    out = []
    for pin in sorted(used, key=lambda x: int(x)):
        if ctx.allowed and pin not in ctx.allowed:
            out.append(f"引脚 GPIO{pin} 不在网表允许引脚 {sorted(ctx.allowed)} 中（疑似幻觉）")
    return out


def _c07_no_espidf_api(ctx: RuleContext) -> List[str]:
    names = sorted(set(_ESPIDF_API_RE.findall(ctx.bare)))
    if not names:
        return []
    return [f"混用了 ESP-IDF 原生 API（{', '.join(names)}）；.ino 统一用 Arduino API "
            f"（pinMode/digitalWrite/digitalRead/analogWrite/delay）"]


def _uart0_pins(ctx: RuleContext) -> Set[str]:
    """手册里标为 UART0 串口固定功能的脚（数字形式）。"""
    out: Set[str] = set()
    for pin, why in ((ctx.sheet or {}).get("fixed_function") or {}).items():
        text = str(why).upper()
        if any(k in text for k in ("U0TX", "U0RX", "TXD", "RXD", "TXD0", "RXD0")):
            out.add(str(pin))
    return out


def _c08_uart_pin_not_gpio(ctx: RuleContext) -> List[str]:
    uart = _uart0_pins(ctx)
    if not uart:
        return []
    hits = sorted({f"{call}({pin})" for call, pin in ctx.calls if pin in uart})
    if not hits:
        return []
    return [f"对 UART0 串口脚做了 GPIO 操作：{', '.join(hits)}；这些脚被 Serial 占用，"
            f"当普通 IO 用会让串口回读拿不到 PINPilot_OK"]


def _c09_serial_begin(ctx: RuleContext) -> List[str]:
    if "PINPilot_OK" in ctx.code and not re.search(r"\bSerial\.begin\s*\(", ctx.bare):
        return ["打印 PINPilot_OK 前未调用 Serial.begin —— 串口可能没有输出，回读会超时"]
    return []


def _marker_index(ctx: RuleContext) -> int:
    return ctx.code.find("PINPilot_OK")


def _c10_delay_before_marker(ctx: RuleContext) -> List[str]:
    idx = _marker_index(ctx)
    if idx < 0:
        return []
    if not _DELAY_RE.search(ctx.code[:idx]):
        return ["打印 PINPilot_OK 前没有任何 delay()：板子复位后 USB CDC 常未就绪，"
                "首帧标记容易丢（实测踩过）"]
    return []


def _c11_delay_budget(ctx: RuleContext) -> List[str]:
    idx = _marker_index(ctx)
    if idx < 0:
        return []
    total = sum(int(n) for n in _DELAY_RE.findall(ctx.code[:idx]))
    if total > _SERIAL_WINDOW_MS:
        return [f"打印 PINPilot_OK 前累计延时 {total} ms，超过串口回读窗口 "
                f"{_SERIAL_WINDOW_MS} ms，回读会先超时"]
    return []


def _c12_two_macros_same_pin(ctx: RuleContext) -> List[str]:
    by_pin: Dict[str, List[str]] = {}
    for name, val in ctx.pin_macros:
        if name.startswith("GPIO_NUM_") or not val.strip().isdigit():
            continue
        by_pin.setdefault(val.strip(), []).append(name)
    for m in _CONST_PIN_RE.finditer(ctx.bare):
        if m.group(1) not in ctx.macros:
            by_pin.setdefault(m.group(2), []).append(m.group(1))
    out = []
    for pin, names in sorted(by_pin.items(), key=lambda kv: int(kv[0])):
        if len(set(names)) > 1:
            out.append(f"GPIO{pin} 被多个引脚宏指向：{', '.join(sorted(set(names)))}（占用冲突）")
    return out


def _c13_macro_redefined(ctx: RuleContext) -> List[str]:
    return [f"引脚宏 {name} 被重复 #define，后者会覆盖前者（先确认不是笔误）"
            for name in sorted(set(ctx.macro_dups))]


def _c14_macro_value_literal(ctx: RuleContext) -> List[str]:
    aliases = set(((ctx.sheet or {}).get("aliases") or {}).keys())
    extra = {"A0"} if ctx.chip_name in ("esp8266", "esp01") else set()
    ok_values = aliases | extra | {"HIGH", "LOW"}
    out = []
    for name, val in ctx.pin_macros:
        v = val.strip()
        if not v or v.isdigit() or v in ok_values:
            continue
        if re.fullmatch(r"GPIO\d+|IO\d+", v):
            continue  # 由 C04 负责（且只对 ESP32 生效）
        if v.startswith('"') or v.startswith("'"):
            continue
        out.append(f"引脚宏 {name} 的值 {v!r} 不是数字字面量，静态引脚比对覆盖不到它")
    return out


def _c15_input_only_as_output(ctx: RuleContext) -> List[str]:
    sheet = ctx.sheet or {}
    input_only = {str(k) for k in (sheet.get("input_only") or {})}
    if not input_only:
        return []
    hits = []
    for pin, mode in ctx.modes:
        if pin in input_only and mode in ("OUTPUT", "OUTPUT_OPEN_DRAIN"):
            hits.append(f"GPIO{pin} 仅输入，被 pinMode 成 {mode}")
    for call, pin in ctx.calls:
        if pin in input_only and call in ("digitalWrite", "tone"):
            hits.append(f"GPIO{pin} 仅输入，被 {call} 当输出写")
    return [f"{h}（手册：仅输入，无内部上下拉）" for h in sorted(set(hits))]


def _c16_input_only_pwm(ctx: RuleContext) -> List[str]:
    sheet = ctx.sheet or {}
    input_only = {str(k) for k in (sheet.get("input_only") or {})}
    hits = sorted({p for p in ctx.writes if p in input_only})
    return [f"GPIO{p} 仅输入，不能输出 PWM（analogWrite/ledc）" for p in hits]


def _c17_analogread_needs_adc(ctx: RuleContext) -> List[str]:
    sheet = ctx.sheet
    if not sheet:
        return []
    adc = {str(k) for k in (sheet.get("adc") or {})}
    if ctx.chip_name in ("esp8266", "esp01"):
        adc |= {"A0", "0", "17"}
    out = []
    for pin in sorted(set(ctx.reads)):
        if pin not in adc:
            out.append(f"GPIO{pin} 没有 ADC 通道，不能 analogRead"
                       + (f"（可用 ADC 引脚：{', '.join(sorted(adc))}）" if adc
                          else "（该芯片无可用 ADC）"))
    return out


def _c18_esp8266_gpio16_pwm(ctx: RuleContext) -> List[str]:
    sheet = ctx.sheet or {}
    cond = str((sheet.get("conditional_notes") or {}).get("16") or "")
    if "PWM" not in cond.upper():
        return []
    if "16" in ctx.writes or any(call == "analogWrite" and pin == "16"
                                 for call, pin in ctx.calls):
        return ["ESP8266 GPIO16 不支持 PWM（手册：仅能 GPIO16 唤醒 Deep-sleep），"
                "analogWrite 到 16 无效"]
    return []


def _c19_setup_loop(ctx: RuleContext) -> List[str]:
    miss = [fn for fn in ("setup", "loop")
            if not re.search(rf"\bvoid\s+{fn}\s*\(", ctx.bare)]
    if miss:
        return [f"缺少 {' / '.join(f'{m}()' for m in miss)}，Arduino 框架不会调用它"]
    return []


# ============================================================== 网表 / 芯片手册 N

def _audit_of(ctx: RuleContext, kind: str, level: Optional[str] = None) -> List[dict]:
    out = []
    for issue in datasheet.audit(ctx.chip, ctx.pinmux):
        if issue.get("kind") != kind:
            continue
        if level and issue.get("level") != level:
            continue
        out.append(issue)
    return out


def _n01_nonexistent(ctx: RuleContext) -> List[str]:
    return [f"[手册] {i['msg']}" for i in _audit_of(ctx, "nonexistent")]


def _n02_reserved(ctx: RuleContext) -> List[str]:
    return [f"[手册] {i['msg']}" for i in _audit_of(ctx, "reserved")]


def _n03_fixed_uart(ctx: RuleContext) -> List[str]:
    return [f"[手册] {i['msg']}" for i in _audit_of(ctx, "fixed_function", "error")]


def _n04_fixed_other(ctx: RuleContext) -> List[str]:
    return [f"[手册] {i['msg']}" for i in _audit_of(ctx, "fixed_function", "warn")]


def _n05_input_only_net(ctx: RuleContext) -> List[str]:
    return [f"[手册] {i['msg']}" for i in _audit_of(ctx, "input_only")]


def _n06_needs_adc(ctx: RuleContext) -> List[str]:
    return [f"[手册] {i['msg']}" for i in _audit_of(ctx, "no_adc")]


def _n07_strapping(ctx: RuleContext) -> List[str]:
    return [f"[手册] {i['msg']}" for i in _audit_of(ctx, "strapping")]


def _n08_module_variant(ctx: RuleContext) -> List[str]:
    return [f"[手册] {i['msg']}" for i in _audit_of(ctx, "module_variant")]


def _resolved_key(ctx: RuleContext, row: dict) -> str:
    key = datasheet.pin_key(row.get("chip_pin") or row.get("pin") or "")
    aliases = (ctx.sheet or {}).get("aliases") or {}
    return str(aliases.get(key.upper(), key))


def _n09_netlist_duplicate_pin(ctx: RuleContext) -> List[str]:
    seen: Dict[str, str] = {}
    out = []
    for row in ctx.pinmux:
        key = _resolved_key(ctx, row)
        if not key:
            continue
        if key in seen:
            out.append(f"[网表] GPIO{key} 同时出现在网络 {seen[key]} 与 {row.get('net')}，"
                       f"同一颗脚被两个网络占用")
        else:
            seen[key] = str(row.get("net"))
    return out


def _n10_i2c_same_pin(ctx: RuleContext) -> List[str]:
    sda = {_resolved_key(ctx, r) for r in ctx.pinmux
           if "SDA" in str(r.get("function", "")).upper()
           or "SDA" in str(r.get("net", "")).upper()}
    scl = {_resolved_key(ctx, r) for r in ctx.pinmux
           if "SCL" in str(r.get("function", "")).upper()
           or "SCL" in str(r.get("net", "")).upper()}
    both = sorted(sda & scl)
    return [f"[网表] I2C 的 SDA 与 SCL 都指向 GPIO{p}，总线不可能工作" for p in both]


def _n11_uart_same_pin(ctx: RuleContext) -> List[str]:
    tx = {_resolved_key(ctx, r) for r in ctx.pinmux
          if "TX" in str(r.get("function", "")).upper()}
    rx = {_resolved_key(ctx, r) for r in ctx.pinmux
          if "RX" in str(r.get("function", "")).upper()}
    both = sorted(tx & rx)
    return [f"[网表] UART 的 TX 与 RX 都指向 GPIO{p}，无法收发" for p in both]


def _n12_adc2_with_wifi(ctx: RuleContext) -> List[str]:
    if not ctx.wifi:
        return []
    out = []
    for row, cap in ctx.caps_rows():
        adc_txt = str(cap.get("adc") or "")
        if not adc_txt.upper().startswith("ADC2"):
            continue
        blob = (str(row.get("function", "")) + " " + str(row.get("net", ""))).upper()
        if any(h in blob for h in _ANALOG_HINTS):
            out.append(f"[手册] {row.get('chip_pin')} 走 {adc_txt}，而 ADC2 与 Wi-Fi 共用，"
                       f"开 Wi-Fi 时读数不可靠（{row.get('net')}）")
    return out


def _n13_empty_pinmux(ctx: RuleContext) -> List[str]:
    if not ctx.pinmux:
        return ["[网表] 未解析到任何主控引脚（pinmux 为空），引脚规则无法生效"]
    return []


def _n14_no_datasheet(ctx: RuleContext) -> List[str]:
    if ctx.sheet is None and ctx.chip:
        return [f"[手册] 未收录 {ctx.chip} 的引脚手册，手册级规则（N01-N12）不生效"]
    return []


# ============================================================ 代码 × 网表 交叉 X

def _x01_function_pins_used(ctx: RuleContext) -> List[str]:
    """网表里带外设器件的功能脚，代码里应当能看到（声明为宏或在调用里出现）。"""
    declared = {v for v in re.findall(r"#define\s+\w+\s+(\d+)", ctx.code)}
    used = set(declared) | {pin for _, pin in ctx.calls} | set(ctx.reads) | set(ctx.writes)
    used |= set(_GPIO_NUM_RE.findall(ctx.code))
    out = []
    for row in ctx.pinmux:
        model = str(row.get("peripheral_model") or "")
        func = str(row.get("function") or "").upper()
        net = str(row.get("net") or "").upper()
        if not model:
            continue
        # 排针/排母/连接器不算"外设器件"：它们只是把脚引出来，代码里不必出现
        if any(k in model.upper() for k in ("HDR", "CONNECTOR", "CONN", "HEADER", "排针", "排母")):
            continue
        if "UART" in func or "UART" in model.upper() or net.endswith("TX") or net.endswith("RX"):
            continue  # 串口走 Serial，不按脚号出现
        pin = datasheet.pin_key(row.get("chip_pin") or "")
        if pin.isdigit() and pin not in used:
            out.append(f"[交叉] 网表外设脚 GPIO{pin}（{model} / {row.get('net')}）"
                       f"在生成代码里没有出现，对应功能可能未实现")
    return out


# ====================================================================== 规则表

@dataclass(frozen=True)
class Rule:
    id: str
    name: str
    level: str          # "error" 阻断 | "warn" 提示
    scope: str          # 代码 | 网表/手册 | 交叉
    source: str         # 依据（可追溯）
    check: Callable[[RuleContext], List[str]]


RULES: List[Rule] = [
    # ---- 代码约定 C ----
    Rule("C01", "生成代码非空", "error", "代码", "空输出无法进入任何验证",
         _c01_nonempty),
    Rule("C02", "PINPilot_OK 验证标记存在", "error", "代码",
         "串口回读锚点：verifier.serial_verify 按它判 PASS", _c02_marker_present),
    Rule("C03", "标记写在字符串字面量里", "error", "代码",
         "智谱 case2 实测 `Serial.println(PINPilot_OK:WIFI)` 少引号编译失败",
         _c03_marker_quoted),
    Rule("C04", "引脚宏必须是数字（禁止 GPIO21/IO21）", "error", "代码",
         "通义 case1 实测 `#define LED_PIN GPIO21`：ESP32 内核未定义该宏，编译失败",
         _c04_no_symbolic_macro),
    Rule("C05", "Arduino API 的脚参数必须是数字（禁止 GPIO2）", "error", "代码",
         "智谱 case2、通义 case3 实测 `pinMode(GPIO2,…)` 编译报未声明",
         _c05_no_bare_gpio_arg),
    Rule("C06", "声明的引脚必须在网表允许集内", "error", "代码",
         "立项核心目标；模型幻觉 GPIO500 实测被当场拦下", _c06_netlist_only_pins),
    Rule("C07", "不得混用 ESP-IDF 原生 GPIO API", "error", "代码",
         "生成 prompt 硬约束；.ino 与 Arduino 内核引脚管理混用会打架",
         _c07_no_espidf_api),
    Rule("C08", "不得对 UART0 串口脚做 GPIO 操作", "error", "代码",
         "芯片手册 fixed_function（UART0）；占用后串口回读必断",
         _c08_uart_pin_not_gpio),
    Rule("C09", "打印标记前调用 Serial.begin", "warn", "代码",
         "Arduino 框架未 begin 时串口未初始化，回读可能超时", _c09_serial_begin),
    Rule("C10", "打印标记前有 delay（USB CDC 就绪）", "warn", "代码",
         "S3 原生 USB 复位后 CDC 未枚举完，首帧标记会丢", _c10_delay_before_marker),
    Rule("C11", "打印标记前累计延时不超过串口回读窗口", "warn", "代码",
         "verifier.serial_verify 默认 timeout=15s，延时过长必超时", _c11_delay_budget),
    Rule("C12", "不同引脚宏不得指向同一 GPIO", "warn", "代码",
         "两个宏同脚 = 外设互抢同一颗脚，功能会互相打架", _c12_two_macros_same_pin),
    Rule("C13", "同名引脚宏不得重复 #define", "warn", "代码",
         "C 预处理后者覆盖前者，先定义的那份静默失效", _c13_macro_redefined),
    Rule("C14", "引脚宏的值必须是数字字面量", "warn", "代码",
         "表达式/别名值让静态引脚比对失效（ESP8266 A0、TX/RX 别名除外）",
         _c14_macro_value_literal),
    Rule("C15", "仅输入脚不得配置为输出", "error", "代码",
         "ESP32 手册：GPIO34-39 仅输入、无内部上下拉，pinMode OUTPUT/digitalWrite 无效",
         _c15_input_only_as_output),
    Rule("C16", "仅输入脚不得用于 PWM", "error", "代码",
         "ESP32 手册 pwm_note：LEDC 可映射到任意输出脚，34-39 不可",
         _c16_input_only_pwm),
    Rule("C17", "analogRead 的脚必须有 ADC 通道", "error", "代码",
         "芯片手册 adc 表；ESP8266 仅 A0、ESP-01 无 ADC", _c17_analogread_needs_adc),
    Rule("C18", "ESP8266 GPIO16 不得用于 PWM", "warn", "代码",
         "ESP8266 手册 conditional_notes：GPIO16 不支持中断/PWM", _c18_esp8266_gpio16_pwm),
    Rule("C19", "具备 setup() 与 loop()", "warn", "代码",
         "Arduino 框架只调用这两个入口，缺失则固件什么也不做", _c19_setup_loop),
    # ---- 网表 / 芯片手册 N ----
    Rule("N01", "网表脚必须存在于芯片", "error", "网表/手册",
         "芯片手册 gpio_range / absent_gpio；模型编造引脚号时触发", _n01_nonexistent),
    Rule("N02", "不得占用 Flash/PSRAM 保留脚", "error", "网表/手册",
         "芯片手册 reserved（ESP32 GPIO6-11、ESP32-S3 GPIO26-32）", _n02_reserved),
    Rule("N03", "不得占用 UART0 固定串口脚", "error", "网表/手册",
         "芯片手册 fixed_function（UART0）；占用后 PINPilot_OK 回读必失败",
         _n03_fixed_uart),
    Rule("N04", "占用其它固定功能脚（USB D+/D-）需确认", "warn", "网表/手册",
         "ESP32-S3 手册 fixed_function（GPIO19/20 原生 USB）", _n04_fixed_other),
    Rule("N05", "仅输入脚不得当输出（网表方向）", "error", "网表/手册",
         "芯片手册 input_only；网表把 input_only 脚标成 output/bidirectional 即拦",
         _n05_input_only_net),
    Rule("N06", "需要模拟采样的网络必须接 ADC 脚", "error", "网表/手册",
         "芯片手册 adc 表；网络名/功能含 ADC/分压/电池/NTC 等关键词即判需要采样",
         _n06_needs_adc),
    Rule("N07", "strapping 脚占用提示", "warn", "网表/手册",
         "芯片手册 strapping（上电电平决定启动模式/电压），作输出有启动风险",
         _n07_strapping),
    Rule("N08", "模组差异提示", "warn", "网表/手册",
         "芯片手册 conditional_notes（Octal PSRAM 占 33-37、DevKit 灯脚 48 等）",
         _n08_module_variant),
    Rule("N09", "网表内同一 GPIO 不得被多个网络占用", "error", "网表/手册",
         "网表自检：同一颗脚出现两行，必然有一路外设接错", _n09_netlist_duplicate_pin),
    Rule("N10", "I2C 的 SDA 与 SCL 不得同脚", "error", "网表/手册",
         "I2C 基本约束：时钟与数据同脚，总线不可能工作", _n10_i2c_same_pin),
    Rule("N11", "UART 的 TX 与 RX 不得同脚", "error", "网表/手册",
         "UART 基本约束：发送与接收同脚，无法收发", _n11_uart_same_pin),
    Rule("N12", "ADC2 脚做模拟采样且工程有 Wi-Fi 时告警", "warn", "网表/手册",
         "ESP32 手册 adc_note：ADC2 与 Wi-Fi 共用，开 Wi-Fi 时读数不可靠",
         _n12_adc2_with_wifi),
    Rule("N13", "网表解析到主控引脚（pinmux 非空）", "warn", "网表/手册",
         "pinmux 为空时所有引脚规则失效，必须先查主控识别", _n13_empty_pinmux),
    Rule("N14", "芯片手册已收录", "warn", "网表/手册",
         "datasheets/ 未收录该芯片时，N01-N12 全部不生效，需明示",
         _n14_no_datasheet),
    # ---- 交叉 X ----
    Rule("X01", "网表外设功能脚在生成代码里出现", "warn", "交叉",
         "对应多厂商实测的「目标脚采用率」：case1 五家都没用 GPIO15，由此条抓出",
         _x01_function_pins_used),
]


def catalog() -> List[Dict[str, str]]:
    """规则清单（给文档 / 页面 / 测试用）。"""
    return [{"id": r.id, "name": r.name, "level": r.level,
             "scope": r.scope, "source": r.source} for r in RULES]


def evaluate(code: str, parsed: Dict[str, Any]) -> Dict[str, Any]:
    """跑全量静态规则，返回阻断项、提示项与逐条命中明细（含 suggestion / root_causes）。"""
    from . import advisor, rootcause  # 延迟导入，避免与规则构建阶段的模块耦合

    ctx = build_context(code or "", parsed or {})
    errors: List[str] = []
    warnings: List[str] = []
    hits: List[Dict[str, str]] = []
    for rule in RULES:
        for msg in rule.check(ctx) or []:
            hits.append({"id": rule.id, "name": rule.name,
                         "level": rule.level, "msg": msg})
            if rule.level == "error":
                errors.append(msg)
            else:
                warnings.append(f"[{rule.id}] {msg}")
    # 只附加 suggestion 字段，不改规则条数、级别与判定口径
    final_hits = advisor.attach_suggestions(hits, parsed or {})
    try:  # 评估结果绑定规则包 hash（只读派生，不改变判定）
        from . import rulepack
        rp_hash = rulepack.canonical_hash(catalog())
    except Exception:  # noqa: BLE001
        rp_hash = ""
    return {"errors": errors, "warnings": warnings, "hits": final_hits,
            "root_causes": rootcause.group_root_causes(final_hits),
            "rulepack_hash": rp_hash}