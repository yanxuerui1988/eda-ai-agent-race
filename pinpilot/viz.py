"""viz.py — 引脚映射可视化（离线单文件 HTML，零外部依赖）

输入：NetlistParser.parse() 的 parsed 结构 ``{chip, pinmux:[...]}``
输出：一张可直接双击打开的 HTML，内含：

    * 芯片引脚框 + 外设节点 + 网络连线（服务端渲染成 SVG）
    * 引脚风险标注：重复占用 / strapping 用作输出 / 保留脚 / 仅输入脚被当输出
    * 交互：悬停高亮所在链路、点击看详情、按方向/风险筛选

设计约束：
    - 不联网、不引 CDN，评审和录屏环境随时可打开；
    - 数据全部来自网表，不做任何推测性补全（图上看不到的就是网表里没有的）。
"""

from __future__ import annotations

import html
import json
from datetime import datetime
from typing import Any, Dict, List

from . import datasheet

COLOR = {
    "output": "#58a6ff",
    "input": "#d29922",
    "bidirectional": "#a371f7",
}
RISK_COLOR = "#f85149"


def _pin_num(pin: str) -> str:
    """从 GPIO2 / PA0 / D4 这类引脚名里取数字部分，取不到返回原串。"""
    digits = "".join(ch for ch in str(pin) if ch.isdigit())
    return digits or str(pin)


def _esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


# 功能 → 外设端应当出现的引脚名（用于网表两端引脚语义对账）
_EXPECTED_PERIPH_PINS = {
    "I2C_DATA": {"SDA", "SDA1", "DATA"},
    "I2C_CLOCK": {"SCL", "SCL1", "CLK"},
    "I2S_WS": {"WS", "LRCK", "L/R"},
    "I2S_SCK": {"SCK", "BCLK", "CLK"},
    "I2S_BCLK": {"BCLK", "SCK"},
    "I2S_LRCK": {"LRC", "LRCK", "WS"},
    "I2S_MIC_DIN": {"SD", "DOUT", "DATA"},
    "I2S_SPK_DOUT": {"DIN", "SDIN", "DATA"},
}


def detect_issues(parsed: Dict[str, Any],
                  netlist: Dict[str, Any] | None = None) -> List[Dict[str, Any]]:
    """按网表与芯片约束找出引脚风险，返回结构化列表。

    只吃 parsed 时能查「引脚是否属于该芯片 / strapping / 重复占用」；
    传入原始 netlist 时额外查「同一网络短接主控两脚」「总线两端引脚语义对不上」
    这类只有看网表原文才能发现的冲突。
    """
    chip = (parsed.get("chip") or "").lower()
    rows = parsed.get("pinmux", [])
    issues: List[Dict[str, Any]] = []

    # 0) 网表级校验：同一网络上的主控引脚与外设引脚语义对账
    if netlist:
        from .netlist_parser import NetlistParser

        masters = NetlistParser._master_refs(netlist)  # noqa: SLF001 同包内部约定
        by_row = {(r["net"], r["chip_pin"]): r for r in rows}
        for net in netlist.get("nets", []):
            name = net.get("name", "")
            pins = net.get("pins", [])
            master_pins = [p for p in pins if p.get("component", "") in masters]
            if len(master_pins) > 1:
                ref_list = "/".join(f"{p['component']}-{p['pin']}" for p in master_pins)
                issues.append({
                    "level": "error", "kind": "net_short",
                    "pin": _pin_num(master_pins[0]["pin"]),
                    "nets": [name],
                    "msg": f"网络 {name} 直接把主控多个脚短接在一起：{ref_list}",
                })
            periph = [p for p in pins if p.get("component", "") and p.get("component", "") not in masters]
            if len(master_pins) == 1 and len(periph) == 1:
                row = by_row.get((name, master_pins[0]["pin"]))
                if row:
                    func = row.get("function", "")
                    expected = _EXPECTED_PERIPH_PINS.get(func)
                    ppin = periph[0].get("pin", "").strip().upper()
                    if expected and ppin not in expected and ppin not in ("", "1", "2"):
                        issues.append({
                            "level": "warn", "kind": "pin_mismatch",
                            "pin": _pin_num(row["chip_pin"]), "nets": [name],
                            "msg": f"网络 {name} 两端语义不符：主控侧判为 {func}，"
                                   f"外设 {periph[0]['component']} 侧引脚却是 {ppin}",
                        })

    # 1) 同一 GPIO 被多个网络占用（网表自相矛盾或原理图重复标注）
    by_pin: Dict[str, List[Dict[str, Any]]] = {}
    for row in rows:
        by_pin.setdefault(_pin_num(row["chip_pin"]), []).append(row)
    for num, items in by_pin.items():
        if len(items) > 1:
            nets = " / ".join(i["net"] for i in items)
            issues.append({
                "level": "error", "kind": "conflict", "pin": num,
                "nets": [i["net"] for i in items],
                "msg": f"GPIO{num} 被 {len(items)} 个网络同时占用：{nets}",
            })

    # 2) 逐条引脚对照芯片手册（数据源 pinpilot/datasheets/*.json）
    for row in rows:
        num = _pin_num(row["chip_pin"])
        net = row["net"]
        direction = row.get("direction", "bidirectional")
        c = datasheet.caps(chip, num)
        if not c.get("known"):
            continue
        if not c.get("exists"):
            issues.append({
                "level": "error", "kind": "nonexistent", "pin": num, "nets": [net],
                "msg": f"{chip} 上没有 GPIO{num} 这颗脚（{net}），网表或模型给出的引脚号不存在",
            })
            continue
        if c.get("reserved"):
            issues.append({
                "level": "error", "kind": "reserved", "pin": num, "nets": [net],
                "msg": f"GPIO{num} 保留给 {c['reserved']}（{net}），普通 GPIO 不可用",
            })
        if c.get("fixed"):
            is_uart = any(k in c["fixed"] for k in ("U0TX", "U0RX", "TXD", "RXD"))
            uart_net = any(k in net.upper() for k in ("TX", "RX", "UART"))
            if not (is_uart and uart_net):
                issues.append({
                    "level": "error" if is_uart else "warn", "kind": "fixed_function",
                    "pin": num, "nets": [net],
                    "msg": f"GPIO{num} 是 {c['fixed']}（{net}）"
                           + ("，占用后串口回读拿不到 PINPilot_OK" if is_uart else ""),
                })
        if c.get("input_only") and direction in ("output", "bidirectional"):
            issues.append({
                "level": "error", "kind": "input_only", "pin": num, "nets": [net],
                "msg": f"GPIO{num} 在 {chip} 上只支持输入（{net}），不能驱动输出",
            })
        if c.get("strapping"):
            if direction in ("output", "bidirectional"):
                issues.append({
                    "level": "warn", "kind": "strapping", "pin": num, "nets": [net],
                    "msg": f"GPIO{num} 是 strapping 引脚（{c['strapping']}，{net}），作输出/双向时"
                           f"上电瞬间电平会被外部电路决定，需确认不会把板子带进下载模式",
                })
            else:
                issues.append({
                    "level": "warn", "kind": "strapping", "pin": num, "nets": [net],
                    "msg": f"GPIO{num} 是 strapping 引脚（{c['strapping']}，{net}），作输入时同样要"
                           f"确认上电电平，外接上拉/下拉会改变启动模式判定",
                })
    return issues


def _group_by_component(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """按元件聚合引脚，保持网表里的出现顺序。"""
    order: List[str] = []
    bucket: Dict[str, List[Dict[str, Any]]] = {}
    for row in rows:
        comp = row.get("peripheral") or row.get("component") or "—"
        if comp not in bucket:
            bucket[comp] = []
            order.append(comp)
        bucket[comp].append(row)
    out = []
    for comp in order:
        pins = bucket[comp]
        models = sorted({p.get("peripheral_model", "") for p in pins if p.get("peripheral_model")})
        out.append({
            "component": comp,
            "model": " · ".join(models),
            "pins": pins,
            "functions": sorted({p.get("function", "") for p in pins}),
        })
    return out


def _build_svg(parsed: Dict[str, Any], issues: List[Dict[str, Any]]) -> str:
    rows = parsed.get("pinmux", [])
    chip = parsed.get("chip", "chip")
    risk_pins = {i["pin"] for i in issues}

    row_h = 56
    pad_top = 100
    width = 1180
    pin_box = (72, 500)          # 芯片框左右
    node_box = (704, 1108)       # 外设节点左右
    rows_n = max(len(rows), 1)
    height = pad_top + rows_n * row_h + 72

    # 引脚行坐标（按 GPIO 数字排序，图上看得出引脚分布）
    ordered = sorted(rows, key=lambda r: (len(_pin_num(r["chip_pin"])),
                                          _pin_num(r["chip_pin"])))
    pin_y: Dict[int, float] = {}
    for idx, row in enumerate(ordered):
        pin_y[id(row)] = pad_top + idx * row_h + row_h / 2

    parts: List[str] = []
    add = parts.append

    add(f'<svg id="pinmap" viewBox="0 0 {width} {height}" width="100%" height="{height}" '
        f'style="width:100%;height:auto;display:block" preserveAspectRatio="xMidYMin meet" '
        f'xmlns="http://www.w3.org/2000/svg">')

    # 芯片外框
    add(f'<rect x="{pin_box[0]}" y="{pad_top - 16}" width="{pin_box[1] - pin_box[0]}" '
        f'height="{rows_n * row_h + 32}" rx="16" fill="#121924" stroke="#2b3646" stroke-width="1.5"/>')
    add(f'<text x="{pin_box[0] + 22}" y="{pad_top - 38}" fill="#7d8590" '
        f'font-size="13" font-family="ui-monospace,Menlo,Consolas,monospace">MCU · {_esc(chip.upper())}</text>')

    # 外设节点：每个引脚一行，连线精确指到对应网络行
    groups = _group_by_component(ordered)
    total_h = sum(56 + len(g["pins"]) * 20 for g in groups) + 20 * max(len(groups) - 1, 0)
    node_y = max(pad_top - 6, (height - total_h) / 2)
    anchor: Dict[int, tuple] = {}

    for grp in groups:
        pins = grp["pins"]
        box_h = 56 + len(pins) * 20
        add(f'<rect x="{node_box[0]}" y="{node_y:.1f}" width="{node_box[1] - node_box[0]}" '
            f'height="{box_h}" rx="14" fill="#141d29" stroke="#2b3646" stroke-width="1.2"/>')
        add(f'<text x="{node_box[0] + 20}" y="{node_y + 26:.1f}" fill="#c9d1d9" font-size="15" '
            f'font-weight="700" font-family="ui-monospace,Menlo,Consolas,monospace">'
            f'{_esc(grp["component"])}'
            + (f'<tspan fill="#7d8590" font-size="11.5" font-weight="400">'
               f'  {_esc(grp.get("model", ""))}</tspan>' if grp.get("model") else "")
            + '</text>')
        add(f'<text x="{node_box[0] + 20}" y="{node_y + 45:.1f}" fill="#7d8590" font-size="11" '
            f'font-family="ui-monospace,Menlo,Consolas,monospace">'
            f'{_esc(" · ".join(grp["functions"]))}</text>')
        for i, p in enumerate(pins):
            ly = node_y + 45 + 18 + i * 20
            breached = _pin_num(p["chip_pin"]) in risk_pins
            ncolor = RISK_COLOR if breached else "#9aa4b2"
            add(f'<circle cx="{node_box[0] + 12}" cy="{ly - 4:.1f}" r="3.6" fill="{ncolor}"/>')
            add(f'<text x="{node_box[0] + 24}" y="{ly:.1f}" fill="{ncolor}" font-size="11.5" '
                f'font-family="ui-monospace,Menlo,Consolas,monospace">'
                f'{_esc(p["net"])} · {_esc(p["chip_pin"])}</text>')
            anchor[id(p)] = (node_box[0], ly - 4)
        node_y += box_h + 20

    # 连线（先画线，避免盖住文字）
    for idx, row in enumerate(ordered):
        x1, y1 = pin_box[1], pin_y[id(row)]
        x2, y2 = anchor.get(id(row), (node_box[0], y1))
        breached = _pin_num(row["chip_pin"]) in risk_pins
        color = RISK_COLOR if breached else COLOR.get(row.get("direction", ""), "#8b949e")
        dash = ' stroke-dasharray="7 5"' if breached else ""
        add(f'<path class="wire" data-idx="{idx}" d="M {x1} {y1:.1f} '
            f'C {x1 + 130} {y1:.1f}, {x2 - 130} {y2:.1f}, {x2} {y2:.1f}" '
            f'fill="none" stroke="{color}" stroke-width="2"{dash} opacity="0.8"/>')

    # 引脚行
    for idx, row in enumerate(ordered):
        y = pin_y[id(row)]
        num = _pin_num(row["chip_pin"])
        breached = num in risk_pins
        color = RISK_COLOR if breached else COLOR.get(row.get("direction", ""), "#8b949e")
        add(f'<g class="pinrow" data-idx="{idx}">')
        add(f'<rect x="{pin_box[0] + 6}" y="{y - row_h / 2 + 3:.1f}" '
            f'width="{pin_box[1] - pin_box[0] - 12}" height="{row_h - 6}" rx="9" '
            f'fill="transparent" class="hit"/>')
        add(f'<text x="{pin_box[0] + 24}" y="{y + 5:.1f}" fill="{color}" font-size="16" '
            f'font-weight="700" font-family="ui-monospace,Menlo,Consolas,monospace">'
            f'{_esc(row["chip_pin"])}</text>')
        add(f'<text x="{pin_box[1] - 30}" y="{y + 4:.1f}" fill="#8b949e" font-size="11.5" '
            f'text-anchor="end" font-family="ui-monospace,Menlo,Consolas,monospace">'
            f'{_esc(row.get("function", ""))}</text>')
        add(f'<circle cx="{pin_box[1]}" cy="{y:.1f}" r="5.5" fill="{color}"/>')
        if breached:
            add(f'<circle cx="{pin_box[1]}" cy="{y:.1f}" r="11" fill="none" '
                f'stroke="{RISK_COLOR}" stroke-width="1.4" opacity="0.55"/>')
        add('</g>')

    add('</svg>')

    # 交互数据（点击详情用）
    payload = []
    for idx, row in enumerate(ordered):
        num = _pin_num(row["chip_pin"])
        mine = [i for i in issues if i["pin"] == num]
        top = next((i for i in mine if i["level"] == "error"), mine[0] if mine else None)
        payload.append({
            "index": idx,
            "pin": row["chip_pin"],
            "net": row["net"],
            "component": row.get("component", ""),
            "peripheral": row.get("peripheral", ""),
            "peripheral_model": row.get("peripheral_model", ""),
            "function": row.get("function", ""),
            "direction": row.get("direction", ""),
            "risk": top["msg"] if top else "",
            "level": top["level"] if top else "",
        })
    from .safety import json_for_script
    add(f'<script id="pindata" type="application/json">{json_for_script(payload)}</script>')
    return "\n".join(parts)


def build_html(parsed: Dict[str, Any], issues: List[Dict[str, Any]],
               meta: Dict[str, Any] | None = None,
               netlist: Dict[str, Any] | None = None) -> str:
    """拼装完整 HTML 文档（内联样式与脚本，无外部请求）。"""
    meta = meta or {}
    rows = parsed.get("pinmux", [])
    if netlist is not None:
        # 与原始网表合查：把「同一网络短接主控两脚」「总线两端语义不符」并进风险区
        known = {(i["kind"], i["pin"], tuple(i.get("nets") or [])) for i in issues}
        issues = issues + [i for i in detect_issues(parsed, netlist)
                           if (i["kind"], i["pin"], tuple(i.get("nets") or [])) not in known]
    svg = _build_svg(parsed, issues)

    err_n = sum(1 for i in issues if i["level"] == "error")
    warn_n = sum(1 for i in issues if i["level"] == "warn")
    stamp = meta.get("generated_at") or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    source = meta.get("source") or "—"

    risk_cards = []
    for item in issues:
        badge = "阻断" if item["level"] == "error" else "确认"
        risk_cards.append(
            f'<div class="risk {item["level"]}">'
            f'<span class="badge">{badge}</span>'
            f'<span class="risk-pin">GPIO{item["pin"]}</span>'
            f'<span class="risk-msg">{_esc(item["msg"])}</span></div>'
        )
    if not risk_cards:
        risk_cards.append('<div class="risk ok"><span class="badge">通过</span>'
                          '<span class="risk-msg">未发现重复占用、strapping 冲突或保留脚误用</span></div>')

    template = """<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>PinPilot · 引脚映射 · __CHIP__</title>
<style>
  :root{
    --bg:#0b0f16; --panel:#121924; --line:#243040; --text:#c9d1d9;
    --muted:#7d8590; --accent:#2dd4bf; --err:#f85149; --warn:#d29922;
    --out:#58a6ff; --in:#d29922; --bi:#a371f7;
  }
  *{box-sizing:border-box}
  body{margin:0;background:var(--bg);color:var(--text);
       font-family:"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif}
  header{padding:22px 32px 12px;border-bottom:1px solid var(--line);
         display:flex;align-items:baseline;gap:18px;flex-wrap:wrap}
  h1{margin:0;font-size:19px;letter-spacing:.5px}
  h1 em{color:var(--accent);font-style:normal}
  .meta{color:var(--muted);font-size:12px;font-family:ui-monospace,Consolas,monospace}
  .stats{display:flex;gap:12px;padding:16px 32px;flex-wrap:wrap}
  .stat{background:var(--panel);border:1px solid var(--line);border-radius:10px;
        padding:10px 16px;min-width:120px}
  .stat b{display:block;font-size:22px;line-height:1.2}
  .stat span{color:var(--muted);font-size:12px}
  .toolbar{display:flex;gap:8px;padding:0 32px 12px;flex-wrap:wrap}
  .toolbar button{background:#16202c;color:var(--text);border:1px solid var(--line);
        border-radius:999px;padding:7px 15px;font-size:13px;cursor:pointer}
  .toolbar button.on{border-color:var(--accent);color:var(--accent)}
  main{display:grid;grid-template-columns:1fr;gap:16px;padding:0 32px 28px}
  .canvas{background:#0e131b;border:1px solid var(--line);border-radius:14px;padding:12px}
  .canvas svg{display:block;width:100%;height:auto}
  .lower{display:grid;grid-template-columns:minmax(0,1.25fr) minmax(0,1fr) minmax(0,.7fr);
         gap:16px;align-items:start}
  aside{display:flex;flex-direction:column;gap:12px}
  .panel{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:16px}
  .panel h3{margin:0 0 10px;font-size:13px;color:var(--muted);font-weight:600;
        letter-spacing:.6px;text-transform:uppercase}
  .risk{display:flex;gap:8px;align-items:flex-start;padding:9px 10px;border-radius:8px;
        background:#0f1620;margin-bottom:8px;font-size:12.5px;line-height:1.55}
  .risk:last-child{margin-bottom:0}
  .risk .badge{flex:0 0 auto;font-size:11px;padding:1px 7px;border-radius:6px}
  .risk.error .badge{background:rgba(248,81,73,.16);color:var(--err)}
  .risk.warn .badge{background:rgba(210,153,34,.16);color:var(--warn)}
  .risk.ok .badge{background:rgba(45,212,191,.14);color:var(--accent)}
  .risk-pin{font-family:ui-monospace,Consolas,monospace;color:var(--text);flex:0 0 auto}
  .detail dl{margin:0;display:grid;grid-template-columns:78px 1fr;gap:6px 10px;font-size:12.5px}
  .detail dt{color:var(--muted)}
  .detail dd{margin:0;font-family:ui-monospace,Consolas,monospace;word-break:break-all}
  .legend{display:flex;gap:14px;flex-wrap:wrap;font-size:12px;color:var(--muted)}
  .legend i{display:inline-block;width:9px;height:9px;border-radius:50%;margin-right:6px}
  #pinmap .pinrow{cursor:pointer;transition:opacity .12s}
  #pinmap .pinrow:hover .hit{fill:rgba(45,212,191,.08)}
  #pinmap.dim .pinrow,#pinmap.dim .wire{opacity:.22}
  #pinmap.dim .pinrow.active,#pinmap.dim .wire.active{opacity:1}
  #pinmap .wire.active{stroke-width:3}
  .empty{color:var(--muted);font-size:12.5px}
</style>
</head>
<body>
<header>
  <h1>PinPilot · <em>引脚映射图</em></h1>
  <div class="meta">芯片 __CHIP__ · 来源 __SOURCE__ · 生成 __STAMP__</div>
</header>

<div class="stats">
  <div class="stat"><b>__NETS__</b><span>网络</span></div>
  <div class="stat"><b>__PINS__</b><span>占用引脚</span></div>
  <div class="stat"><b>__COMPS__</b><span>外设节点</span></div>
  <div class="stat"><b style="color:__RISK_COLOR__">__RISKS__</b><span>风险项（阻断 __ERR__ / 待确认 __WARN__）</span></div>
</div>

<div class="toolbar">
  <button class="on" data-filter="all">全部</button>
  <button data-filter="output">输出</button>
  <button data-filter="input">输入</button>
  <button data-filter="bidirectional">双向</button>
  <button data-filter="risk">仅风险</button>
</div>

<main>
  <section class="canvas">__SVG__</section>
  <section class="lower">
    <div class="panel">
      <h3>校验结论</h3>
      __RISK_CARDS__
    </div>
    <div class="panel detail">
      <h3>引脚详情</h3>
      <div id="detail"><span class="empty">点击左侧任一引脚查看网表原始记录</span></div>
    </div>
    <div class="panel">
      <h3>图例</h3>
      <div class="legend">
        <span><i style="background:var(--out)"></i>输出</span>
        <span><i style="background:var(--in)"></i>输入</span>
        <span><i style="background:var(--bi)"></i>双向</span>
        <span><i style="background:var(--err)"></i>风险</span>
      </div>
      <p class="empty" style="margin:12px 0 0">连线指到节点里具体那一行网络；红虚线＝阻断项。</p>
    </div>
  </section>
</main>

<script>
(function(){
  var data = JSON.parse(document.getElementById('pindata').textContent || '[]');
  var svg = document.getElementById('pinmap');
  var detail = document.getElementById('detail');
  var rows = Array.prototype.slice.call(svg.querySelectorAll('.pinrow'));
  var wires = Array.prototype.slice.call(svg.querySelectorAll('.wire'));
  var current = -1;

  function clearActive(){
    rows.forEach(function(r){ r.classList.remove('active'); });
    wires.forEach(function(w){ w.classList.remove('active'); });
    svg.classList.remove('dim');
  }

  function eh(v){
    return String(v == null ? '' : v).replace(/[&<>"']/g, function(c){
      return {'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c];
    });
  }
  function showDetail(idx){
    var d = data[idx];
    if(!d){ return; }
    detail.innerHTML =
      '<dl>' +
      '<dt>网表网络</dt><dd>' + eh(d.net) + '</dd>' +
      '<dt>芯片引脚</dt><dd>' + eh(d.pin) + '</dd>' +
      '<dt>元件</dt><dd>' + eh(d.component || '—') + '</dd>' +
      '<dt>外设</dt><dd>' + eh((d.peripheral || '—') +
        (d.peripheral_model ? '（' + d.peripheral_model + '）' : '')) + '</dd>' +
      '<dt>推断功能</dt><dd>' + eh(d.function) + '</dd>' +
      '<dt>方向</dt><dd>' + eh(d.direction) + '</dd>' +
      '<dt>风险</dt><dd style="color:' +
      (d.level === 'error' ? '#f85149' : (d.level === 'warn' ? '#d29922' : '#7d8590')) + '">' +
      eh(d.risk || '无') + '</dd>' +
      '</dl>';
  }

  rows.forEach(function(row){
    var idx = Number(row.getAttribute('data-idx'));
    row.addEventListener('mouseenter', function(){
      svg.classList.add('dim');
      row.classList.add('active');
      if(wires[idx]) wires[idx].classList.add('active');
    });
    row.addEventListener('mouseleave', function(){ clearActive(); });
    row.addEventListener('click', function(){
      current = idx;
      showDetail(idx);
    });
  });

  document.querySelectorAll('.toolbar button').forEach(function(btn){
    btn.addEventListener('click', function(){
      document.querySelectorAll('.toolbar button').forEach(function(b){ b.classList.remove('on'); });
      btn.classList.add('on');
      var f = btn.getAttribute('data-filter');
      rows.forEach(function(row, i){
        var d = data[i] || {};
        var keep = f === 'all'
          || (f === 'risk' && !!d.risk)
          || (f !== 'risk' && d.direction === f);
        row.style.display = keep ? '' : 'none';
        if(wires[i]) wires[i].style.display = keep ? '' : 'none';
      });
    });
  });

  if(data.length){ showDetail(0); }
})();
</script>
</body>
</html>
"""

    body = template
    replacements = {
        "__CHIP__": _esc(parsed.get("chip", "—")),
        "__SOURCE__": _esc(source),
        "__STAMP__": _esc(stamp),
        "__NETS__": str(len({r["net"] for r in rows})),
        "__PINS__": str(len(rows)),
        "__COMPS__": str(len({(r.get("peripheral") or r.get("component")) for r in rows})),
        "__RISKS__": str(len(issues)),
        "__ERR__": str(err_n),
        "__WARN__": str(warn_n),
        "__RISK_COLOR__": RISK_COLOR if issues else "#2dd4bf",
        "__RISK_CARDS__": "\n".join(risk_cards),
        "__SVG__": svg,
    }
    for key, value in replacements.items():
        body = body.replace(key, value)
    return body


def render_pinmap(parsed: Dict[str, Any], out_path: str,
                  meta: Dict[str, Any] | None = None,
                  netlist: Dict[str, Any] | None = None) -> Dict[str, Any]:
    """生成引脚映射 HTML，返回已写入的路径与统计信息。

    传入 netlist 时联查网表原文级冲突（主控多脚短接、总线两端语义不符）。
    """
    issues = detect_issues(parsed, netlist)
    doc = build_html(parsed, issues, meta)  # 已含网表级风险，无需重复合并
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(doc)
    return {
        "out": out_path,
        "chip": parsed.get("chip"),
        "pins": len(parsed.get("pinmux", [])),
        "issues": len(issues),
        "errors": sum(1 for i in issues if i["level"] == "error"),
        "warnings": sum(1 for i in issues if i["level"] == "warn"),
    }
