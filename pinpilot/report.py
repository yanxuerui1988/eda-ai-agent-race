"""report.py — 硬件在环体检报告（离线单文件 HTML）

把 Verifier.verify() 的返回结果渲染成一份可存档、可给评审复核的报告页：

    * 顶部总判定横幅：通过 / 未通过，附阻断原因
    * 四阶段时间线：静态校验 → 编译 → 烧录 → 串口回读（各带状态、耗时、错误）
    * 错误清单与原始日志折叠
    * 元信息表：芯片、代码文件、网表、环境变量、生成时间

数据全部取自真实执行结果：跳过（环境缺 arduino-cli / 未接串口）会明确标为「跳过」，
不伪装成通过，也不把未跑过的阶段写成 PASS。
"""

from __future__ import annotations

import html
import json
from datetime import datetime
from typing import Any, Dict, List

STAGE_LABEL = {
    "static": "静态校验",
    "compile": "编译",
    "upload": "烧录",
    "serial": "串口回读",
}

STAGE_HINT = {
    "static": "引脚是否越出网表、PINPilot_OK 标记是否存在",
    "compile": "arduino-cli 真实编译，产出固件",
    "upload": "固件写入板子，回读 Hash 校验",
    "serial": "串口回读 PINPilot_OK，判定功能真的跑起来了",
}


def _esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _status(stage: Dict[str, Any]) -> tuple:
    """返回 (文案, css 类) 三元组里的前两项。"""
    if stage.get("skipped"):
        return "跳过", "skip"
    return ("通过", "pass") if stage.get("ok") else ("未通过", "fail")


def _advisor_items(result: Dict[str, Any]) -> List[dict]:
    """从静态阶段 / 结果顶层提取带整改建议的违规项（兼容无该字段的旧存档）。"""
    containers = [result] + list(result.get("stages") or [])
    items: List[dict] = []
    seen = set()
    for c in containers:
        if not isinstance(c, dict):
            continue
        for key in ("violations", "suggestions", "advices"):
            seq = c.get(key)
            if not isinstance(seq, list):
                continue
            for it in seq:
                if not isinstance(it, dict):
                    continue
                sug = it.get("suggestion")
                cands = it.get("candidates")
                if not isinstance(sug, str) or not sug.strip():
                    if not isinstance(cands, list) or not cands:
                        continue
                    sug = ""
                cands = cands if isinstance(cands, list) else []
                sig = (str(it.get("pin") or ""), str(it.get("kind") or it.get("id") or ""),
                       sug, str(it.get("reason") or it.get("msg") or ""))
                if sig in seen:
                    continue
                seen.add(sig)
                items.append({
                    "pin": it.get("pin") or "",
                    "kind": it.get("kind_label") or it.get("kind") or it.get("id") or "",
                    "reason": it.get("reason") or it.get("msg") or "",
                    "suggestion": sug,
                    "candidates": cands,
                })
    return items


def _advisor_panel(items: List[dict], verification: Any = None) -> str:
    """「整改建议（Pin Advisor）」面板：违规脚 + 原因 + 推荐替代脚列表 + 静态复验行。"""
    if not items:
        return ""
    verify_line = ""
    if isinstance(verification, dict):
        before = verification.get("before") or {}
        after = verification.get("after") or {}
        b, a = before.get("violation_count"), after.get("violation_count")
        if b is not None and a is not None:
            verify_line = (f'<p class="adv-verify">建议前/后静态结果（未上板）：'
                           f'前 {_esc(b)} 条 → 后 {_esc(a)} 条</p>')
    cards = []
    for it in items:
        pin = _esc(it["pin"]) if it["pin"] else "—"
        kind = _esc(it["kind"]) if it["kind"] else "违规"
        reason = _esc(it["reason"]) if it["reason"] else ""
        sug = _esc(it["suggestion"]) if it["suggestion"] else ""
        cands_html = ""
        cands = [c for c in it["candidates"] if isinstance(c, dict)]
        if cands:
            lis = "".join(
                f"<li><b>{_esc(c.get('pin', '—'))}</b> — {_esc(c.get('reason', ''))}</li>"
                for c in cands
            )
            cands_html = f'<ul class="adv-cands">{lis}</ul>'
        elif sug:
            cands_html = f'<p class="adv-sug">{sug}</p>'
        cards.append(
            f'<div class="adv-card"><div class="adv-head">'
            f'<span class="adv-pin">{pin}</span><span class="adv-kind">{kind}</span>'
            f'</div>'
            + (f'<p class="adv-reason">{reason}</p>' if reason else "")
            + (f'<p class="adv-sug">{sug}</p>' if sug else "")
            + cands_html + '</div>'
        )
    return ('<div class="advisor-panel"><h4>整改建议（Pin Advisor）</h4>'
            + verify_line + "".join(cards) + '</div>')


def _rootcause_html(groups: List[dict]) -> str:
    """静态阶段按根因分组展示：组头含根因 / rule_ids / severity / 条数，组内列逐条明细。"""
    if not groups:
        return ""
    blocks = []
    for g in groups:
        if not isinstance(g, dict):
            continue
        sev = "error" if g.get("severity") == "error" else "warn"
        sev_txt = "阻断" if sev == "error" else "提示"
        rules_txt = "/".join(str(r) for r in (g.get("rule_ids") or [])) or "—"
        hits = [h for h in (g.get("hits") or []) if isinstance(h, dict)]
        count = g.get("count") or len(hits)
        lis = "".join(
            "<li>" + (f"[{_esc(h.get('id') or '')}] " if h.get("id") else "")
            + _esc(h.get("msg") or h.get("reason") or "")
            + (f" — {_esc(h['suggestion'])}" if h.get("suggestion") else "")
            + "</li>"
            for h in hits
        )
        blocks.append(
            f'<div class="rc-group {sev}"><div class="rc-head">'
            f'<span class="rc-sev {sev}">{sev_txt}</span>'
            f'<b>{_esc(g.get("root_cause") or "")}</b>'
            f'<span class="rc-meta">规则 {_esc(rules_txt)} · {_esc(count)} 条</span>'
            f'</div><ul class="rc-hits">{lis}</ul></div>'
        )
    return ('<div class="rc-box"><h4>根因归并（同一引脚同一违规类型）</h4>'
            + "".join(blocks) + '</div>') if blocks else ""


def _stage_card(idx: int, stage: Dict[str, Any], advisor_html: str = "") -> str:
    label = STAGE_LABEL.get(stage["stage"], stage["stage"])
    hint = STAGE_HINT.get(stage["stage"], "")
    text, cls = _status(stage)
    duration = stage.get("duration") or 0
    duration_txt = f"{duration:.2f}s" if duration else "—"
    errors = [e for e in stage.get("errors", []) if e]
    error_html = ""
    if errors:
        err_cls = "errs skip" if stage.get("skipped") else "errs"
        items = "".join(f"<li>{_esc(e)}</li>" for e in errors)
        error_html = f'<ul class="{err_cls}">{items}</ul>'
    log = (stage.get("log") or "").strip()
    log_html = ""
    if log:
        from .safety import truncate_log
        cut = truncate_log(log, 4000)
        notice = ('<p class="log-note">日志已截断，仅保留末尾；完整原文见存档 runs/&lt;id&gt;/ 或原始日志文件。</p>'
                  if cut["truncated"] else "")
        log_html = ('<details class="log"><summary>原始输出</summary>'
                    f'{notice}<pre>{_esc(cut["text"])}</pre></details>')
    warns = [w for w in (stage.get("warnings") or []) if w]
    warn_html = ""
    if warns:
        items = "".join(f"<li>{_esc(w)}</li>" for w in warns)
        warn_html = f'<ul class="warns">{items}</ul>'
    root_causes = stage.get("root_causes")
    if isinstance(root_causes, list) and root_causes:
        detail_html = _rootcause_html(root_causes)
    else:
        detail_html = error_html + warn_html  # 旧存档无 root_causes 时回退逐条展示
    return f"""
    <div class="stage {cls}">
      <div class="stage-head">
        <span class="idx">{idx}</span>
        <span class="name">{_esc(label)}</span>
        <span class="pill {cls}">{text}</span>
      </div>
      <p class="hint">{_esc(hint)}</p>
      <div class="meta-row"><span>耗时</span><b>{duration_txt}</b></div>
      {detail_html}
      {log_html}
      {advisor_html}
    </div>
    """


def build_html(result: Dict[str, Any], parsed: Dict[str, Any],
               meta: Dict[str, Any] | None = None) -> str:
    meta = meta or {}
    stages = result.get("stages", [])
    ok = result.get("ok", False)
    errors: List[str] = [e for e in result.get("errors", []) if e]

    verdict_cls = "pass" if ok else "fail"
    verdict_text = "全部通过" if ok else "未通过"
    verdict_desc = ("静态校验通过，编译/烧录/串口按实际环境执行"
                    if ok else "存在阻断项，需修版后重跑")

    verification = result.get("verification")
    if verification is None:
        verification = next((s.get("verification") for s in stages
                             if isinstance(s, dict) and s.get("verification")), None)
    advisor_html = _advisor_panel(_advisor_items(result), verification)
    has_static = any(s.get("stage") == "static" for s in stages)
    stage_cards = "".join(
        _stage_card(i + 1, s, advisor_html if s.get("stage") == "static" else "")
        for i, s in enumerate(stages)
    )
    if advisor_html and not has_static:
        stage_cards += f'<div class="panel advisor-standalone">{advisor_html}</div>'

    if errors:
        err_items = "".join(f"<li>{_esc(e)}</li>" for e in errors)
        err_block = f'<div class="panel"><h3>阻断项（{len(errors)}）</h3><ul class="blockers">{err_items}</ul></div>'
    else:
        err_block = ('<div class="panel"><h3>阻断项</h3>'
                     '<p class="ok-line">无。静态校验与已执行的硬件环节均未报错。</p></div>')

    rows = parsed.get("pinmux", [])
    pin_list = ", ".join(sorted({r["chip_pin"] for r in rows},
                                key=lambda p: (len(p), p)))
    stamp = meta.get("generated_at") or datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    info_rows = [
        ("芯片", parsed.get("chip", "—")),
        ("网表来源", meta.get("netlist", "—")),
        ("代码文件", meta.get("code", "—")),
        ("占用引脚", pin_list or "—"),
        ("arduino-cli", meta.get("arduino_cli", "未检测")),
        ("串口", meta.get("port", "未指定（烧录/串口环节跳过）")),
        ("环境指纹", meta.get("env_fingerprint") or "未记录"),
        ("规则包", (meta.get("rulepack_hash") or "未记录")[:12] or "未记录"),
        ("生成时间", stamp),
    ]
    info_html = "".join(
        f"<tr><th>{_esc(k)}</th><td>{_esc(v)}</td></tr>" for k, v in info_rows
    )

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>PinPilot · 硬件在环体检报告</title>
<style>
  :root{{
    --bg:#0b0f16; --panel:#121924; --line:#243040; --text:#c9d1d9; --muted:#7d8590;
    --accent:#2dd4bf; --err:#f85149; --warn:#d29922; --ok:#3fb950;
  }}
  *{{box-sizing:border-box}}
  body{{margin:0;background:var(--bg);color:var(--text);
       font-family:"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif}}
  header{{padding:22px 32px 14px;border-bottom:1px solid var(--line)}}
  h1{{margin:0;font-size:19px;letter-spacing:.4px}}
  h1 em{{color:var(--accent);font-style:normal}}
  .meta{{color:var(--muted);font-size:12px;margin-top:6px;
        font-family:ui-monospace,Consolas,monospace}}
  .verdict{{margin:20px 32px;border-radius:16px;padding:20px 24px;display:flex;
           align-items:center;gap:18px;border:1px solid var(--line);
           background:linear-gradient(90deg,rgba(63,185,80,.12),rgba(18,25,36,.4))}}
  .verdict.fail{{background:linear-gradient(90deg,rgba(248,81,73,.14),rgba(18,25,36,.4));
                border-color:rgba(248,81,73,.4)}}
  .verdict .big{{font-size:26px;font-weight:700;letter-spacing:.5px}}
  .verdict.pass .big{{color:var(--ok)}}
  .verdict.fail .big{{color:var(--err)}}
  .verdict p{{margin:0;color:var(--muted);font-size:13px}}
  .stages{{display:grid;grid-template-columns:repeat(auto-fit,minmax(206px,1fr));
          gap:16px;padding:0 32px}}
  .stage{{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:16px}}
  .stage.pass{{border-color:rgba(63,185,80,.35)}}
  .stage.fail{{border-color:rgba(248,81,73,.45)}}
  .stage-head{{display:flex;align-items:center;gap:10px}}
  .idx{{width:22px;height:22px;border-radius:50%;background:#1b2532;color:var(--muted);
       font-size:12px;display:flex;align-items:center;justify-content:center}}
  .name{{font-weight:700;font-size:14px}}
  .pill{{margin-left:auto;font-size:12px;padding:2px 9px;border-radius:999px}}
  .pill.pass{{background:rgba(63,185,80,.15);color:var(--ok)}}
  .pill.fail{{background:rgba(248,81,73,.15);color:var(--err)}}
  .pill.skip{{background:rgba(125,133,144,.16);color:var(--muted)}}
  .hint{{color:var(--muted);font-size:12px;line-height:1.6;margin:8px 0 12px}}
  .meta-row{{display:flex;justify-content:space-between;font-size:12px;
            color:var(--muted);border-top:1px dashed var(--line);padding-top:8px}}
  .meta-row b{{color:var(--text);font-family:ui-monospace,Consolas,monospace}}
  .errs{{margin:10px 0 0;padding-left:18px;color:var(--err);font-size:12px;line-height:1.6}}
  .errs.skip{{color:var(--muted)}}
  .warns{{margin:8px 0 0;padding-left:18px;color:var(--warn);font-size:12px;line-height:1.6}}
  .log{{margin-top:10px;font-size:12px}}
  .log summary{{cursor:pointer;color:var(--muted)}}
  .log pre{{white-space:pre-wrap;background:#0d1420;border:1px solid var(--line);
           border-radius:8px;padding:10px;color:#9aa4b2;max-height:240px;overflow:auto}}
  .log-note{{margin:8px 0 4px;color:var(--warn);font-size:11.5px}}
  .cols{{display:grid;grid-template-columns:minmax(0,1.2fr) minmax(0,1fr);
        gap:16px;padding:20px 32px 32px}}
  .panel{{background:var(--panel);border:1px solid var(--line);border-radius:14px;padding:18px}}
  .panel h3{{margin:0 0 12px;font-size:13px;color:var(--muted);letter-spacing:.6px;
            text-transform:uppercase}}
  .blockers{{margin:0;padding-left:18px;color:var(--err);font-size:13px;line-height:1.8}}
  .ok-line{{margin:0;color:var(--ok);font-size:13px}}
  table{{width:100%;border-collapse:collapse;font-size:12.5px}}
  th{{text-align:left;color:var(--muted);font-weight:500;width:96px;padding:7px 0;
     vertical-align:top}}
  td{{padding:7px 0;font-family:ui-monospace,Consolas,monospace;word-break:break-all}}
  tr+tr th,tr+tr td{{border-top:1px solid #1b2532}}
  footer{{padding:0 32px 28px;color:var(--muted);font-size:11.5px;line-height:1.7}}
  .advisor-panel{{margin-top:12px;border:1px solid rgba(45,212,191,.35);
      background:#0d1a1c;border-radius:10px;padding:12px;text-align:left}}
  .advisor-panel h4{{margin:0 0 8px;font-size:12.5px;color:var(--accent);letter-spacing:.4px;
      text-transform:none}}
  .adv-verify{{margin:0 0 8px;padding:6px 8px;border-radius:6px;background:#0b151a;
      color:var(--accent);font-size:12px;font-family:ui-monospace,Consolas,monospace}}
  .adv-card{{padding:8px 0;border-top:1px dashed #1b2d30;font-size:12px;line-height:1.6}}
  .adv-card:first-of-type{{border-top:0}}
  .adv-head{{display:flex;gap:8px;flex-wrap:wrap;align-items:center}}
  .adv-pin{{font-family:ui-monospace,Consolas,monospace;color:var(--err);font-weight:700}}
  .adv-kind{{color:var(--warn);font-size:11.5px}}
  .adv-reason,.adv-sug{{margin:3px 0 0;color:var(--text)}}
  .adv-sug{{color:var(--accent)}}
  .adv-cands{{margin:4px 0 0;padding-left:16px;color:var(--accent)}}
  .adv-cands b{{font-family:ui-monospace,Consolas,monospace}}
  .advisor-standalone{{margin:0 32px 16px}}
  .rc-box{{margin-top:10px;text-align:left}}
  .rc-box h4{{margin:0 0 6px;font-size:11.5px;color:var(--muted)}}
  .rc-group{{border:1px solid var(--line);border-radius:8px;padding:8px 10px;margin-top:6px;
      background:#0d1420;font-size:12px;line-height:1.6}}
  .rc-group.error{{border-color:rgba(248,81,73,.4)}}
  .rc-group.warn{{border-color:rgba(210,153,34,.4)}}
  .rc-head{{display:flex;gap:8px;align-items:center;flex-wrap:wrap}}
  .rc-sev{{font-size:10.5px;padding:1px 7px;border-radius:999px}}
  .rc-sev.error{{background:rgba(248,81,73,.16);color:var(--err)}}
  .rc-sev.warn{{background:rgba(210,153,34,.16);color:var(--warn)}}
  .rc-meta{{margin-left:auto;color:var(--muted);font-size:11px;
      font-family:ui-monospace,Consolas,monospace}}
  .rc-hits{{margin:6px 0 0;padding-left:18px;color:var(--text);font-size:11.5px}}
</style>
</head>
<body>
<header>
  <h1>PinPilot · <em>硬件在环体检报告</em></h1>
  <div class="meta">芯片 {_esc(parsed.get("chip", "—"))} · 代码 {_esc(meta.get("code", "—"))} · 生成 {_esc(stamp)}</div>
</header>

<div class="verdict {verdict_cls}">
  <span class="big">{verdict_text}</span>
  <p>{_esc(verdict_desc)}</p>
</div>

<section class="stages">
{stage_cards}
</section>

<div class="cols">
  {err_block}
  <div class="panel">
    <h3>本次执行信息</h3>
    <table>{info_html}</table>
  </div>
</div>

<footer>
  「跳过」表示该环节依赖的环境缺失（未装 arduino-cli、未指定串口），如实标注，不按通过计。
  静态校验由规则库（pinpilot/rules.py，编号见 docs/规则库.md）执行：红色阻断项 == error 级，黄色提示项 == warn 级（不阻断）。
  引脚编号必须来自网表，模型自行编造的引脚会被当场拦下。
  环境指纹仅记录不保证：跨机复现需同工具链版本与同实物板，未保证结果等价。
</footer>
</body>
</html>
"""


def render_report(result: Dict[str, Any], parsed: Dict[str, Any], out_path: str,
                  meta: Dict[str, Any] | None = None) -> Dict[str, Any]:
    """渲染体检报告，返回路径与汇总数据。"""
    doc = build_html(result, parsed, meta)
    with open(out_path, "w", encoding="utf-8") as fh:
        fh.write(doc)
    return {
        "out": out_path,
        "ok": result.get("ok", False),
        "stages": len(result.get("stages", [])),
        "errors": len([e for e in result.get("errors", []) if e]),
    }
