"""diff.py — 网表 / 引脚复用表 Diff 与影响分析。

回答「改了网表之后要不要重新生成固件、要不要重新复验」：

    diff_netlists(old, new, chip_old=None, chip_new=None)
        输入同时兼容原始网表（components/nets）与已解析 JSON（chip/pinmux），
        各自解析出 pinmux，按同一口径比对增删脚 / 换脚 / 违规增减 /
        关联规则编号，给出 need_regenerate / need_reverify 与中文摘要。

违规口径完全复用 ``advisor._normalize_violations(None, chip, pinmux)``，
不新增规则、不改判定；关联规则通过 ``advisor._RULE_KIND`` 反查（一对多全列）。
"""

from __future__ import annotations

import html
from typing import Any, Dict, List, Optional, Tuple

from . import advisor

SCHEMA_VERSION = "1"


def _pin_map(obj: Any, chip_override: Optional[str] = None) -> Tuple[str, Dict[str, dict], List[dict]]:
    """统一取出 (chip, {canonical_key: row}, pinmux)，chip 缺省自动识别。"""
    if not isinstance(obj, dict):
        return "", {}, []
    chip = advisor._chip_of(obj, chip_override)
    pinmux = advisor._pinmux_of(obj, chip)
    rows: Dict[str, dict] = {}
    for r in pinmux:
        if not isinstance(r, dict):
            continue
        raw = r.get("chip_pin") or r.get("pin") or ""
        key = advisor._resolve_key(chip, raw)
        if not key:
            continue
        rows[key] = {
            "pin": f"GPIO{key}",
            "net": str(r.get("net") or ""),
            "direction": str(r.get("direction") or ""),
            "function": str(r.get("function") or ""),
        }
    return chip, rows, pinmux


def _signature(rows: Dict[str, dict]) -> Tuple[Tuple[str, str, str, str], ...]:
    return tuple(sorted((k, r["net"], r["direction"], r["function"])
                        for k, r in rows.items()))


def _violation_signature(pinmux: List[dict], chip: str) -> Dict[Tuple[str, str], dict]:
    out: Dict[Tuple[str, str], dict] = {}
    for v in advisor._normalize_violations(None, chip, pinmux):
        out.setdefault((v["pin"], v["kind"]), v)
    return out


def _related_rules(new_violations: List[dict]) -> Dict[str, List[str]]:
    """按 (pin,kind) 反查全部关联规则 ID（一对多全列，保序去重）。"""
    by_kind: Dict[str, List[str]] = {}
    for rule_id, kind in advisor._RULE_KIND.items():
        by_kind.setdefault(kind, []).append(rule_id)
    out: Dict[str, List[str]] = {}
    for v in new_violations:
        pin = str(v["pin"])
        pin = pin if pin.upper().startswith("GPIO") else f"GPIO{pin}"
        key = f"{pin}:{v['kind']}"
        ids = by_kind.get(v["kind"], [])
        out[key] = list(dict.fromkeys(ids))
    return out


def diff_netlists(old: Any, new: Any, chip_old: Optional[str] = None,
                  chip_new: Optional[str] = None) -> Dict[str, Any]:
    """比对两份网表 / 引脚复用表，输出机器可读的影响分析。"""
    c_old, rows_old, pm_old = _pin_map(old, chip_old)
    c_new, rows_new, pm_new = _pin_map(new, chip_new)
    chip_changed = bool(c_old and c_new and c_old != c_new)

    keys_old, keys_new = set(rows_old), set(rows_new)
    pins_added = [{"pin": rows_new[k]["pin"], "net": rows_new[k]["net"]}
                  for k in sorted(keys_new - keys_old, key=lambda x: int(x) if x.isdigit() else 9999)]
    pins_removed = [{"pin": rows_old[k]["pin"], "net": rows_old[k]["net"]}
                    for k in sorted(keys_old - keys_new, key=lambda x: int(x) if x.isdigit() else 9999)]
    pins_changed = [
        {"pin": rows_new[k]["pin"], "old_net": rows_old[k]["net"],
         "new_net": rows_new[k]["net"]}
        for k in sorted(keys_old & keys_new, key=lambda x: int(x) if x.isdigit() else 9999)
        if rows_old[k]["net"] != rows_new[k]["net"]
    ]

    def _net_pins(rows: Dict[str, dict]) -> Dict[str, List[str]]:
        out: Dict[str, List[str]] = {}
        for k, r in rows.items():
            if r["net"]:
                out.setdefault(r["net"], []).append(r["pin"])
        return out

    np_old, np_new = _net_pins(rows_old), _net_pins(rows_new)
    nets_added = sorted(set(np_new) - set(np_old))
    nets_removed = sorted(set(np_old) - set(np_new))
    nets_changed: List[dict] = []
    for net in sorted(set(np_old) & set(np_new)):
        old_set, new_set = set(np_old[net]), set(np_new[net])
        if old_set == new_set:
            continue
        left = sorted(old_set - new_set)
        right = sorted(new_set - old_set)
        nets_changed.append({
            "net": net,
            "old_pin": ", ".join(left) if left else ", ".join(sorted(old_set)),
            "new_pin": ", ".join(right) if right else ", ".join(sorted(new_set)),
        })

    v_old = _violation_signature(pm_old, c_old)
    v_new = _violation_signature(pm_new, c_new)
    new_violations = [v_new[k] for k in sorted(set(v_new) - set(v_old))]
    resolved_violations = [v_old[k] for k in sorted(set(v_old) - set(v_new))]
    related_rule_ids = _related_rules(new_violations)

    changed = _signature(rows_old) != _signature(rows_new)
    need_regenerate = changed or chip_changed
    need_reverify = need_regenerate or bool(new_violations or resolved_violations)

    parts = []
    if chip_changed:
        parts.append(f"芯片由 {c_old} 变为 {c_new}")
    if not changed and not chip_changed:
        parts.append("引脚复用表无变化")
    else:
        parts.append(f"新增脚 {len(pins_added)} / 删除脚 {len(pins_removed)} / 换接网络 {len(pins_changed)}")
        parts.append(f"新增网络 {len(nets_added)} / 移除网络 {len(nets_removed)} / 换脚网络 {len(nets_changed)}")
    parts.append(f"新增违规 {len(new_violations)} / 消除违规 {len(resolved_violations)}")
    parts.append("需重新生成并复验" if need_reverify else "无需重新生成或复验")
    return {
        "schema_version": SCHEMA_VERSION,
        "chip_old": c_old,
        "chip_new": c_new,
        "chip_changed": chip_changed,
        "pins_added": pins_added,
        "pins_removed": pins_removed,
        "pins_changed": pins_changed,
        "nets_added": nets_added,
        "nets_removed": nets_removed,
        "nets_changed": nets_changed,
        "new_violations": new_violations,
        "resolved_violations": resolved_violations,
        "related_rule_ids": related_rule_ids,
        "changed": changed,
        "need_regenerate": need_regenerate,
        "need_reverify": need_reverify,
        "summary": "；".join(parts) + "。",
    }


def _esc(value: Any) -> str:
    return html.escape(str(value), quote=True)


def _table(headers: List[str], rows: List[List[Any]]) -> str:
    head = "".join(f"<th>{_esc(h)}</th>" for h in headers)
    body = "".join("<tr>" + "".join(f"<td>{_esc(c)}</td>" for c in r) + "</tr>"
                   for r in rows)
    return f"<table><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table>"


def render_diff_html(d: Dict[str, Any]) -> str:
    """单文件 HTML 影响报告（内联 CSS，不引外链）。"""
    pin_rows = (
        [["新增脚", x["pin"], x["net"]] for x in d["pins_added"]]
        + [["删除脚", x["pin"], x["net"]] for x in d["pins_removed"]]
        + [["换接网络", x["pin"], f"{x['old_net']} → {x['new_net']}"]
           for x in d["pins_changed"]]
    )
    net_rows = (
        [["新增网络", n, "—"] for n in d["nets_added"]]
        + [["移除网络", n, "—"] for n in d["nets_removed"]]
        + [["换脚", x["net"], f"{x['old_pin']} → {x['new_pin']}"]
           for x in d["nets_changed"]]
    )
    viol_rows = (
        [["新增违规", f"GPIO{v['pin']}", v["kind"],
          ", ".join(d["related_rule_ids"].get(f"GPIO{v['pin']}:{v['kind']}", [])) or "—",
          v.get("msg", "")]
         for v in d["new_violations"]]
        + [["消除违规", f"GPIO{v['pin']}", v["kind"], "—", v.get("msg", "")]
           for v in d["resolved_violations"]]
    )
    conclusion = ("需要重新生成固件并复验" if d["need_reverify"]
                  else "无需重新生成或复验")
    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8">
<title>PinPilot · 网表 Diff 影响分析</title>
<style>
  :root{{--bg:#0d1117;--panel:#161b22;--line:#30363d;--text:#c9d1d9;
        --muted:#8b949e;--accent:#2dd4bf;--err:#f85149;--ok:#3fb950}}
  *{{box-sizing:border-box}}
  body{{margin:0;padding:24px 32px;background:var(--bg);color:var(--text);
       font-family:"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif;font-size:13px}}
  h1{{margin:0;font-size:19px;color:var(--accent)}}
  h2{{margin:24px 0 8px;font-size:14px;color:var(--muted)}}
  .meta,.summary{{color:var(--muted);line-height:1.7}}
  .summary{{margin-top:12px;padding:12px 14px;background:var(--panel);
            border:1px solid var(--line);border-radius:10px;color:var(--text)}}
  .verdict{{display:inline-block;margin-top:10px;padding:5px 12px;border-radius:999px;
            background:rgba(248,81,73,.15);color:var(--err);font-weight:700}}
  .verdict.ok{{background:rgba(63,185,80,.15);color:var(--ok)}}
  table{{width:100%;border-collapse:collapse;background:var(--panel);
         border:1px solid var(--line);border-radius:8px;overflow:hidden}}
  th,td{{text-align:left;padding:8px 10px;border-bottom:1px solid var(--line);
         vertical-align:top;word-break:break-all}}
  th{{color:var(--muted);font-weight:600;width:110px}}
  tr:last-child td{{border-bottom:0}}
  .empty{{color:var(--muted);padding:8px 10px;background:var(--panel);
          border:1px solid var(--line);border-radius:8px}}
  code{{font-family:ui-monospace,Consolas,monospace;color:var(--accent)}}
</style>
</head>
<body>
<h1>PinPilot · 网表 / 引脚表 Diff 影响分析</h1>
<div class="meta">芯片：<code>{_esc(d['chip_old'] or '—')}</code>
  → <code>{_esc(d['chip_new'] or '—')}</code> ·
  变更：{'是' if d['changed'] else '否'} ·
  schema_version={_esc(d['schema_version'])}</div>
<div class="summary">{_esc(d['summary'])}<br>
  <span class="verdict{' ok' if not d['need_reverify'] else ''}">{_esc(conclusion)}</span></div>

<h2>引脚变化（增删脚 / 换脚）</h2>
{_table(['类型', '引脚', '网络'], pin_rows) if pin_rows else '<div class="empty">无引脚变化</div>'}

<h2>网络变化</h2>
{_table(['类型', '网络', '引脚'], net_rows) if net_rows else '<div class="empty">无网络变化</div>'}

<h2>违规影响（与网表级静态复验同口径）</h2>
{_table(['影响', '引脚', '类型', '关联规则', '说明'], viol_rows) if viol_rows else '<div class="empty">违规无变化</div>'}
</body>
</html>
"""
