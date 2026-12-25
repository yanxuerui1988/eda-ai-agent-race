"""matrix.py — 多厂商 × 三案例横向实测可视化（离线单文件 HTML，零外部依赖）

数据源：docs/provider_bench.json（同一 prompt / 同一 fixture / 同一校验器跑出的真实结果）。
既可由 `python tools/make_provider_matrix.py` 生成静态页，也可被控制台 `/api/matrix`
直接渲染，评审无需联网即可核对 5 家厂商的耗时、token 与静态校验结论。
"""

from __future__ import annotations

import html
import json
import os
from datetime import datetime
from typing import Any, Dict, List

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DEFAULT_BENCH = os.path.join(REPO_ROOT, "docs", "provider_bench.json")

VENDOR_LABELS = {
    "qwen": "阿里百炼 · 通义千问",
    "moonshot": "月之暗面 · Kimi",
    "zhipu": "智谱 · GLM",
    "siliconflow": "硅基流动",
    "deepseek": "DeepSeek",
}
CASE_LABELS = {
    "case1": "Case1 · ESP32-S3 GPIO",
    "case2": "Case2 · ESP8266 Wi-Fi",
    "case3": "Case3 · ESP-01 AT",
}


def _esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def load_bench(path: str | None = None) -> Dict[str, Any]:
    with open(path or DEFAULT_BENCH, encoding="utf-8") as fh:
        return json.load(fh)


def summarize_bench(bench: Dict[str, Any]) -> List[Dict[str, Any]]:
    """按平均耗时升序汇总每家厂商。"""
    rows: List[Dict[str, Any]] = []
    for vendor, cases in bench.items():
        items = [cases.get(k) for k in ("case1", "case2", "case3")]
        items = [x for x in items if isinstance(x, dict)]
        if not items:
            continue
        secs = [float(x.get("seconds") or 0) for x in items]
        toks = [int((x.get("usage") or {}).get("total_tokens") or 0) for x in items]
        rows.append({
            "vendor": vendor,
            "label": VENDOR_LABELS.get(vendor, vendor),
            "model": items[0].get("model", ""),
            "passed": sum(1 for x in items if x.get("ok")),
            "total": len(items),
            "seconds": round(sum(secs), 1),
            "avg": round(sum(secs) / len(secs), 1),
            "tokens": sum(toks),
            "cases": {k: cases.get(k, {}) for k in CASE_LABELS},
        })
    rows.sort(key=lambda r: r["avg"])
    return rows


def build_html(bench: Dict[str, Any] | None = None,
               stamp: str | None = None) -> str:
    bench = bench if bench is not None else load_bench()
    rows = summarize_bench(bench)
    stamp = stamp or datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    total_groups = sum(r["total"] for r in rows)
    total_pass = sum(r["passed"] for r in rows)
    max_avg = max((r["avg"] for r in rows), default=1.0) or 1.0
    fastest = rows[0] if rows else None

    # 每家厂商的三案例耗时条（按顺序堆叠，颜色区隔）
    seg_colors = ["#58a6ff", "#2dd4bf", "#a371f7"]
    chart_rows = []
    for r in rows:
        segs = []
        for idx, key in enumerate(("case1", "case2", "case3")):
            c = r["cases"].get(key) or {}
            s = float(c.get("seconds") or 0)
            if s <= 0:
                continue
            w = s / max_avg * 100
            title = f"{CASE_LABELS[key]} {s:.1f}s"
            segs.append(
                f'<span class="seg" style="width:{w:.2f}%;background:{seg_colors[idx]}" '
                f'title="{_esc(title)}"></span>'
            )
        chart_rows.append(
            f'<div class="bar-row">'
            f'<div class="bar-label"><b>{_esc(r["label"])}</b>'
            f'<small>{_esc(r["model"])}</small></div>'
            f'<div class="bar-track">{"".join(segs)}</div>'
            f'<div class="bar-val">{r["avg"]:.1f}s<small>均</small></div>'
            f'</div>'
        )

    # 明细表
    table_rows = []
    for r in sorted(rows, key=lambda x: x["vendor"]):
        cells = []
        for key in ("case1", "case2", "case3"):
            c = r["cases"].get(key) or {}
            tok = int((c.get("usage") or {}).get("total_tokens") or 0)
            art = c.get("artifact") or ""
            link = (f'<a href="{_esc(art)}">{_esc(art)}</a>' if art else "—")
            cells.append(
                f'<td>{"PASS" if c.get("ok") else "FAIL"} '
                f'<b>{float(c.get("seconds") or 0):.1f}s</b>'
                f'<small>{tok} tok</small><br>{link}</td>'
            )
        table_rows.append(
            f'<tr><td><b>{_esc(r["label"])}</b><small>{_esc(r["model"])}</small></td>'
            + "".join(cells)
            + f'<td><b>{r["passed"]}/{r["total"]}</b></td></tr>'
        )

    doc = f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>PinPilot · 多厂商横向实测矩阵</title>
<style>
  :root{{--bg:#0b0f16;--panel:#121924;--line:#243040;--text:#c9d1d9;--muted:#7d8590;
        --accent:#2dd4bf;--ok:#3fb950;--err:#f85149}}
  *{{box-sizing:border-box}}
  body{{margin:0;background:var(--bg);color:var(--text);
       font-family:"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;font-size:13px}}
  header{{padding:24px 32px 14px;border-bottom:1px solid var(--line)}}
  h1{{margin:0 0 6px;font-size:20px}}
  h1 em{{color:var(--accent);font-style:normal}}
  .meta{{color:var(--muted);font-size:12px;font-family:ui-monospace,Consolas,monospace}}
  .stats{{display:flex;gap:12px;padding:18px 32px;flex-wrap:wrap}}
  .stat{{background:var(--panel);border:1px solid var(--line);border-radius:10px;
        padding:12px 18px;min-width:150px}}
  .stat b{{display:block;font-size:24px;line-height:1.2}}
  .stat span{{color:var(--muted);font-size:12px}}
  main{{padding:0 32px 32px;display:grid;gap:16px}}
  .panel{{background:var(--panel);border:1px solid var(--line);border-radius:12px;padding:18px 20px}}
  h2{{margin:0 0 14px;font-size:14px;color:var(--text);letter-spacing:.3px}}
  .bar-row{{display:grid;grid-template-columns:250px minmax(0,1fr) 72px;
            gap:14px;align-items:center;margin-bottom:12px}}
  .bar-label b{{display:block;font-size:13px}}
  .bar-label small,.bar-val small{{color:var(--muted);font-size:11px;
        font-family:ui-monospace,Consolas,monospace}}
  .bar-track{{display:flex;height:26px;border-radius:7px;background:#0b111a;overflow:hidden}}
  .seg{{display:block;height:100%;border-right:2px solid #121924}}
  .bar-val{{text-align:right;font-family:ui-monospace,Consolas,monospace;font-size:14px}}
  .legend{{display:flex;gap:18px;color:var(--muted);font-size:12px;margin-top:8px}}
  .legend i{{display:inline-block;width:10px;height:10px;border-radius:3px;margin-right:6px}}
  table{{width:100%;border-collapse:collapse;font-size:12.5px}}
  th,td{{padding:10px 12px;border-bottom:1px solid var(--line);text-align:left;vertical-align:top}}
  th{{color:var(--muted);font-weight:600;font-size:12px}}
  td small{{display:block;color:var(--muted);font-family:ui-monospace,Consolas,monospace}}
  td b{{font-family:ui-monospace,Consolas,monospace}}
  a{{color:var(--accent);text-decoration:none;font-family:ui-monospace,Consolas,monospace;font-size:11.5px}}
  a:hover{{text-decoration:underline}}
  .note{{color:var(--muted);font-size:12px;line-height:1.7}}
  code{{background:#0b111a;padding:2px 6px;border-radius:5px;color:#9ecbff}}
  @media(max-width:860px){{.bar-row{{grid-template-columns:150px minmax(0,1fr) 60px}}}}
</style>
</head>
<body>
<header>
  <h1>PinPilot · <em>多厂商横向实测矩阵</em></h1>
  <div class="meta">同 prompt / 同 fixture / 同校验器 · 数据源 docs/provider_bench.json · 生成 {_esc(stamp)} · #嘉立创EDA AI生态热身赛</div>
</header>
<div class="stats">
  <div class="stat"><b style="color:var(--ok)">{total_pass}/{total_groups}</b><span>静态校验 PASS</span></div>
  <div class="stat"><b>{len(rows)}</b><span>实测厂商</span></div>
  <div class="stat"><b>3</b><span>每家测试案例</span></div>
  <div class="stat"><b>{fastest["avg"] if fastest else 0:.1f}s</b><span>最快均耗时 · {_esc(fastest["label"] if fastest else "—")}</span></div>
</div>
<main>
  <section class="panel">
    <h2>三案例耗时对比（按平均耗时升序，越短越快）</h2>
    {"".join(chart_rows)}
    <div class="legend">
      <span><i style="background:#58a6ff"></i>Case1 ESP32-S3 GPIO</span>
      <span><i style="background:#2dd4bf"></i>Case2 ESP8266 Wi-Fi</span>
      <span><i style="background:#a371f7"></i>Case3 ESP-01 AT</span>
    </div>
  </section>
  <section class="panel">
    <h2>逐组明细（点击产物文件名可看真实生成的 .ino）</h2>
    <table>
      <thead><tr><th>厂商 / 模型</th><th>Case1</th><th>Case2</th><th>Case3</th><th>通过</th></tr></thead>
      <tbody>{"".join(table_rows)}</tbody>
    </table>
  </section>
  <section class="panel note">
    <b>复现方式</b>：<code>python tools/bench_providers.py deepseek qwen zhipu siliconflow moonshot</code><br>
    所有 15 组产物已入库为 <code>generated_case{{1,2,3}}_&lt;provider&gt;.ino</code>；429 / 5xx 自带指数退避。
    静态校验通过只说明引脚与语法约束满足，Case1 的板端闭环另见 <code>docs/report_yuzuki_esp32s3.html</code> 与 8 脚全外设实测存档。
  </section>
</main>
</body>
</html>
"""
    return doc


def render_matrix(out_path: str, bench_path: str | None = None) -> Dict[str, Any]:
    bench = load_bench(bench_path)
    doc = build_html(bench)
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(doc)
    rows = summarize_bench(bench)
    return {
        "out": out_path,
        "vendors": len(rows),
        "groups": sum(r["total"] for r in rows),
        "passed": sum(r["passed"] for r in rows),
    }
