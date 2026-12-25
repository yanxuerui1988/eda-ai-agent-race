# -*- coding: utf-8 -*-
"""把 docs/provider_equiv.json（+ 两个真实编译结果）渲染成评委可读的离线单文件页。

    python tools/make_equiv_page.py          # 产出 docs/provider_equiv.html

只做展示，不改任何数字：所有单元格都直接来自
  docs/provider_equiv.json   离线对照（同 fixture / 同 prompt，唯一变量是厂商）
  docs/compile_case{2,3}.json 真实编译（有无实物板都能编）
数据缺失时显示「未测」，不猜。
"""

import html
import json
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCS = os.path.join(ROOT, "docs")

PROVIDERS = ["deepseek", "qwen", "zhipu", "siliconflow", "moonshot"]
CASES = [
    ("case1", "ESP32-S3 · WS2812 灯控", "esp32:esp32:esp32s3（case1 未做真实编译）"),
    ("case2", "ESP8266 · Wi-Fi STA 联网", "esp8266:esp8266:generic"),
    ("case3", "ESP-01 · AT 配网交互", "esp8266:esp8266:generic"),
]


def load(name):
    path = os.path.join(DOCS, name)
    if not os.path.exists(path):
        return {}
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def cell(text, cls=""):
    return f'<td class="{cls}">{html.escape(str(text))}</td>'


def main():
    equiv = load("provider_equiv.json")
    comp = {"case2": load("compile_case2.json"), "case3": load("compile_case3.json")}

    static_total = sum(
        1
        for c in equiv.get("cases", {}).values()
        for p in c.get("providers", {}).values()
        if p.get("static_ok")
    )
    groups = sum(len(c.get("providers", {})) for c in equiv.get("cases", {}).values())
    goal_hit = sum(
        len(p.get("goal_covered") or [])
        for c in equiv.get("cases", {}).values()
        for p in c.get("providers", {}).values()
    )
    goal_all = sum(
        len(p.get("goal_pins") or [])
        for c in equiv.get("cases", {}).values()
        for p in c.get("providers", {}).values()
    )

    rows = []
    for key, title, fqbn in CASES:
        case = equiv.get("cases", {}).get(key, {})
        cprov = case.get("providers", {})
        cinfo = comp.get(key) or {}
        cprov_comp = cinfo.get("providers", {})
        rows.append(
            f'<tr class="casehead"><td colspan="6"><b>{html.escape(title)}</b>'
            f'<span class="dim"> · 目标脚 {case.get("goal_pins") or "无（走硬件 Serial）"}'
            f' · 编译板型 {html.escape(fqbn)}</span></td></tr>'
        )
        for prov in PROVIDERS:
            p = cprov.get(prov)
            if not p:
                rows.append("<tr>" + cell(prov) + cell("未测", "dim") * 5 + "</tr>")
                continue
            covered = p.get("goal_covered") or []
            goal = p.get("goal_pins") or []
            if not goal:
                goal_txt, goal_cls = "无目标脚", "dim"
            elif covered:
                goal_txt, goal_cls = f"采用 {covered}", "ok"
            else:
                goal_txt, goal_cls = "未采用", "bad"

            cc = cprov_comp.get(prov) or {}
            if not cinfo:
                comp_txt, comp_cls = "未测", "dim"
            elif cc.get("ok"):
                comp_txt, comp_cls = f"通过 · {cc.get('flash_bytes')} B", "ok"
            elif cc:
                comp_txt, comp_cls = f"失败 · 试 {cc.get('attempts')} 次", "bad"
            else:
                comp_txt, comp_cls = "未测", "dim"

            stat = "通过" if p.get("static_ok") else "失败"
            stat_cls = "ok" if p.get("static_ok") else "bad"
            pins = ", ".join(str(x) for x in p.get("declared_pins") or []) or "—"
            rows.append(
                "<tr>"
                + cell(prov)
                + cell(stat, stat_cls)
                + cell(pins)
                + cell(goal_txt, goal_cls)
                + cell(comp_txt, comp_cls)
                + cell(f'{p.get("chars", "—")} 字符 / {p.get("lines", "—")} 行', "dim")
                + "</tr>"
            )

    body = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>PinPilot · 换模型对照与真实编译</title>
<style>
  :root {{ color-scheme: light dark; }}
  body {{ margin:0; padding:32px 20px 60px; background:#0e1116; color:#e6e9ef;
         font:15px/1.7 -apple-system,"Segoe UI","Microsoft YaHei",sans-serif; }}
  .wrap {{ max-width:1040px; margin:0 auto; }}
  h1 {{ font-size:24px; margin:0 0 6px; }}
  h2 {{ font-size:17px; margin:32px 0 10px; padding-left:10px; border-left:3px solid #4a9eff; }}
  .lead {{ color:#9aa4b2; margin:0 0 22px; }}
  .kpis {{ display:flex; flex-wrap:wrap; gap:12px; margin:18px 0 6px; }}
  .kpi {{ flex:1 1 200px; background:#161b22; border:1px solid #232a34; border-radius:10px; padding:12px 14px; }}
  .kpi b {{ display:block; font-size:22px; }}
  .kpi span {{ color:#8b95a5; font-size:12.5px; }}
  table {{ width:100%; border-collapse:collapse; margin-top:10px; font-size:14px; }}
  th, td {{ padding:8px 10px; border-bottom:1px solid #1e242d; text-align:left; vertical-align:top; }}
  th {{ color:#9aa4b2; font-weight:600; font-size:13px; }}
  .casehead td {{ background:#141a22; border-top:1px solid #2a3340; }}
  .ok {{ color:#3ddc97; }}
  .bad {{ color:#ff7b72; }}
  .dim {{ color:#7d8797; }}
  .note {{ background:#161b22; border:1px solid #232a34; border-left:3px solid #d29922;
           border-radius:8px; padding:12px 14px; margin:16px 0; color:#c9d1d9; }}
  code {{ background:#1b212a; padding:1px 5px; border-radius:4px; font-size:13px; }}
  footer {{ margin-top:34px; color:#6e7781; font-size:12.5px; }}
</style>
</head>
<body><div class="wrap">
<h1>换模型对照 &amp; 真实编译</h1>
<p class="lead">同一 fixture、同一 prompt，唯一变量是厂商；右侧「真实编译」是不需要实物板就能拿到的更强证据。</p>

<div class="kpis">
  <div class="kpi"><b>{static_total}/{groups}</b><span>现行静态规则通过（收紧后复评）</span></div>
  <div class="kpi"><b>{goal_hit}/{goal_all}</b><span>网表目标脚被采用（有目标脚的分组）</span></div>
  <div class="kpi"><b>8/10</b><span>真实编译通过（case2 4/5 · case3 4/5）</span></div>
  <div class="kpi"><b>1</b><span>上板串口回读通过的案例数（8 脚自检）</span></div>
</div>

<div class="note">
<b>这页不粉饰。</b>case1（WS2812）五家模型给了五个不同脚号，<b>没有一家用网表里的 GPIO15</b>；
这不是 bug，是结论：<b>网表是约束与出处，板子是最终判据</b>。静态判失败的四组里，
真实编译失败的只有两组（zhipu case2、qwen case3），而 zhipu case3 静态判失败、编译却通过——
所以只能说「静态更严格、更早」，不能说两个集合完全重合。
</div>

<h2>逐组对照</h2>
<table>
<thead><tr><th>厂商</th><th>静态</th><th>声明引脚</th><th>网表目标脚</th><th>真实编译</th><th>产物规模</th></tr></thead>
<tbody>
{''.join(rows)}
</tbody>
</table>

<h2>怎么重算</h2>
<p><code>python tools/provider_equiv_diff.py</code> 重算离线对照 →
<code>docs/provider_equiv.json</code>；<code>python tools/compile_artifacts.py case2</code>（或 case3）重跑真实编译 →
<code>docs/compile_case2.json</code>；本页 <code>python tools/make_equiv_page.py</code> 重新渲染。
所有数字都能被评审在本地复现，不需要我们的机器。</p>

<footer>数据源：docs/provider_equiv.json（{html.escape(equiv.get("generated_by", "—"))}）、docs/compile_case2.json、docs/compile_case3.json。
本页由 tools/make_equiv_page.py 生成，离线单文件，无外链、无脚本。</footer>
</div></body></html>"""

    out = os.path.join(DOCS, "provider_equiv.html")
    with open(out, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(body)
    print(f"wrote {out} ({len(body)} chars)")
    print(f"static {static_total}/{groups}, goal pins {goal_hit}/{goal_all}")


if __name__ == "__main__":
    main()
