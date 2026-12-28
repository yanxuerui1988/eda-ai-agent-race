# -*- coding: utf-8 -*-
"""casepack.py — 失败复现包（只读派生）。

把一次真实的失败样本（运行存档 `runs/<id>/`，或板端报告 `docs/report_*.json`）
派生成一个「最小可离线重放」的包裹：

    最小网表（只留主控 GPIO 连接） + 代码（含 sha256 与摘要）
    + 复现命令 + 预期结论 + 规则/诊断码 + 复现边界

用途：答辩现场或评审核验时，不需要模型 Key、不需要板子，也能把
「为什么这条样本失败」重放一遍，而不是只给一句结论。

约束：只读派生、不写仓库、不调用模型、不接板子、不改任何冻结口径。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
from typing import Any, Dict, List, Optional

SCHEMA_VERSION = "1"
REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

NOTE = "只读派生、不新增结论；最小网表与代码均从既有证据文件取，不改任何口径"

# 阶段 → 建议排查码（全部取自既有 diagnostics.CATALOG，不新增码表）
STAGE_HINT = {
    "static": "E_STATIC_VERIFY",
    "compile": "E_COMPILE_FAILED",
    "upload": "E_TOOLCHAIN_MISSING",
    "serial": "W_STATIC_ONLY",
}

_RULE_RE = re.compile(r"\[([A-Z]\d{2})\]")
_CASE_RE = re.compile(r"case(\d+)", re.IGNORECASE)


def _read_json(path: str) -> Optional[Any]:
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None


def _sha256(path: str) -> str:
    """按规范化换行（CRLF→LF）计算，保证 Linux/Windows 检出后哈希一致。"""
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk.replace(b"\r\n", b"\n"))
    return h.hexdigest()


def _rel(path: str, root: str) -> str:
    try:
        return os.path.relpath(path, root).replace("\\", "/")
    except ValueError:
        return path.replace("\\", "/")


def _runs_root(root: str) -> str:
    return os.getenv("PINPILOT_RUNS_DIR") or os.path.join(root, "runs")


def _report_candidates(case_id: str, root: str) -> List[str]:
    """把 case_id 当关键词，在 docs/report_*.json 里模糊匹配（文件名子串）。"""
    docs = os.path.join(root, "docs")
    if not os.path.isdir(docs):
        return []
    key = str(case_id or "").strip().lower()
    if not key:
        return []
    out = []
    for name in sorted(os.listdir(docs)):
        low = name.lower()
        if not (low.startswith("report_") and low.endswith(".json")):
            continue
        core = low[len("report_"):-len(".json")]
        if key in core or all(tok in core for tok in key.split("_")):
            out.append(os.path.join(docs, name))
    return out


def resolve_case(case_id: str, root: Optional[str] = None,
                 fuzzy: bool = True) -> Dict[str, Any]:
    """定位样本：先看运行存档，再看板端报告；允许直接传 .json 路径。

    返回 status: ok / not_found / ambiguous。
    """
    root = root or REPO_ROOT
    cid = str(case_id or "").strip()
    if not cid:
        return {"status": "not_found", "kind": "", "path": "",
                "candidates": [], "note": "缺少 case id"}

    # manifest 显式索引优先：id → 固定证据文件，避免关键词歧义
    mani = load_manifest(root)
    entry = (mani.get("cases") or {}).get(cid) if isinstance(mani.get("cases"), dict) else None
    if entry:
        p = entry.get("source") or ""
        p = p if os.path.isabs(p) else os.path.join(root, p)
        if os.path.isfile(p):
            return {"status": "ok", "kind": entry.get("kind") or "hil_report", "path": p,
                    "candidates": [], "note": "命中 manifest 显式索引"}
        return {"status": "not_found", "kind": "", "path": "", "candidates": [],
                "note": f"manifest 里的证据文件不存在：{entry.get('source')}"}

    # 直接给报告路径
    if cid.lower().endswith(".json"):
        direct = cid if os.path.isabs(cid) else os.path.join(root, cid)
        if os.path.isfile(direct):
            return {"status": "ok", "kind": "hil_report", "path": direct,
                    "candidates": [], "note": ""}
        return {"status": "not_found", "kind": "", "path": "",
                "candidates": [], "note": f"报告文件不存在：{cid}"}

    meta = os.path.join(_runs_root(root), cid, "meta.json")
    if os.path.isfile(meta):
        return {"status": "ok", "kind": "run", "path": meta,
                "candidates": [], "note": ""}

    if not fuzzy:
        mani_ids = sorted((load_manifest(root).get("cases") or {}).keys())
        return {"status": "not_found", "kind": "", "path": "", "candidates": [],
                "note": ("不是 manifest id / 报告路径：{}；"
                         "reproduce --manifest 可列出 {} 个 id"
                         "（确需关键词搜索请加 --fuzzy）").format(cid, len(mani_ids))}
    cands = _report_candidates(cid, root)
    if len(cands) == 1:
        return {"status": "ok", "kind": "hil_report", "path": cands[0],
                "candidates": [], "note": ""}
    if len(cands) > 1:
        return {"status": "ambiguous", "kind": "", "path": "",
                "candidates": [_rel(p, root) for p in cands],
                "note": "关键词命中多份报告，请写更具体的 case id"}
    return {"status": "not_found", "kind": "", "path": "",
            "candidates": [],
            "note": "既不是 runs/ 下的存档 id，也没匹配到 docs/report_*.json"}


def _norm_stages(raw: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out = []
    for st in raw or []:
        if not isinstance(st, dict):
            continue
        name = str(st.get("stage") or st.get("name") or "")
        out.append({
            "stage": name,
            "ok": bool(st.get("ok", st.get("status") == "pass")),
            "skipped": bool(st.get("skipped", st.get("status") == "skip")),
            "seconds": st.get("seconds", st.get("duration")),
            "errors": [str(e)[:200] for e in (st.get("errors") or [])][:5],
            "warnings": [str(w)[:200] for w in (st.get("warnings") or [])][:8],
        })
    return out


def _failing_stage(stages: List[Dict[str, Any]]) -> str:
    for st in stages:
        if not st["skipped"] and not st["ok"]:
            return st["stage"]
    return ""


_MCU_HINT = re.compile(r"ESP-?(?:32|8266|12|01|C3|S3)|WROOM|WROVER|WIRELM", re.IGNORECASE)
_CHIP_HINTS = (
    ("esp32s3", re.compile(r"ESP32-?S3|ESP32S3", re.IGNORECASE)),
    ("esp32c3", re.compile(r"ESP32-?C3|ESP32C3", re.IGNORECASE)),
    ("esp01", re.compile(r"ESP-?01", re.IGNORECASE)),
    ("esp8266", re.compile(r"ESP-?12|ESP8266|WIRELM-SMD_ESP", re.IGNORECASE)),
    ("esp32", re.compile(r"ESP-?32|WROOM|WROVER", re.IGNORECASE)),
)


def _detect_chip(values: List[str], fallback: str = "") -> str:
    text = " ".join(v for v in values if v)
    for chip, pat in _CHIP_HINTS:
        if pat.search(text):
            return chip
    return fallback


def _minimal_netlist(path: Optional[str]) -> Dict[str, Any]:
    """从既有网表证据里只留「主控脚 + 它所在的 net」，做成最小复现网表。

    支持两种证据形态：
    - 已解析结果：{"chip", "pinmux": [...]}（运行存档的 parsed.json）
    - 原始解析网表：{"components": [...], "nets": [...]}（Case2/Case3 样例证据）
    """
    if not path or not os.path.isfile(path):
        return {"available": False, "reason": "未找到该样本的网表证据"}
    data = _read_json(path)
    if not isinstance(data, dict):
        return {"available": False, "reason": "网表证据不是可解析 JSON"}

    raw = data.get("pinmux") or data.get("pins")
    if isinstance(raw, list) and raw:
        pins = []
        for item in raw:
            if not isinstance(item, dict):
                continue
            pins.append({
                "net": item.get("net") or item.get("net_name") or "",
                "chip_pin": item.get("chip_pin") or item.get("pin") or "",
                "function": item.get("function") or "",
                "direction": item.get("direction") or "",
                "component": item.get("component") or "",
            })
        return {
            "available": True,
            "chip": data.get("chip") or "",
            "pins": pins,
            "pin_count": len(pins),
            "raw": None,
            "note": "最小复现网表：只保留主控 GPIO 连接",
        }

    comps = [c for c in (data.get("components") or []) if isinstance(c, dict)]
    nets = [n for n in (data.get("nets") or []) if isinstance(n, dict)]
    if not comps or not nets:
        return {"available": False, "reason": "网表证据里没有 components/nets 结构"}

    chip = _detect_chip([str(c.get("value") or "") + " " + str(c.get("model") or "")
                         for c in comps], str(data.get("chip") or ""))
    mcu_refs = [str(c.get("ref")) for c in comps
                if _MCU_HINT.search(str(c.get("value") or "") + " " + str(c.get("model") or ""))]
    pins: List[Dict[str, str]] = []
    kept_nets: List[Dict[str, Any]] = []
    used_refs: List[str] = [r for r in mcu_refs]
    for net in nets:
        all_pins = [p for p in (net.get("pins") or []) if isinstance(p, dict)]
        hit = [p for p in all_pins if str(p.get("component")) in mcu_refs]
        if not hit:
            continue
        for p in hit:
            pins.append({
                "net": str(net.get("name") or ""),
                "chip_pin": str(p.get("pinFunc") or p.get("pin") or ""),
                "function": "",
                "direction": "",
                "component": str(p.get("component") or ""),
            })
        # 保真：同一 net 上的非主控 pin 一并保留（否则器件/引脚判据会丢）
        kept_nets.append({"name": net.get("name"), "pins": all_pins})
        for p in all_pins:
            ref = str(p.get("component") or "")
            if ref and ref not in used_refs:
                used_refs.append(ref)
    kept_comps = [c for c in comps if str(c.get("ref")) in used_refs]
    return {
        "available": bool(pins),
        "chip": chip,
        "pins": pins,
        "pin_count": len(pins),
        "raw": {"components": kept_comps, "nets": kept_nets},
        "kept_nets": len(kept_nets),
        "pruned_nets": max(0, len(nets) - len(kept_nets)),
        "kept_components": len(kept_comps),
        "fidelity_scope": "partial_static_only",
        "reason": "" if pins else "网表里没有主控元件的连接",
        "note": ("最小复现网表：只保留主控元件与其所在 net，net 上的非主控 pin 与相关器件 ref/value "
                 "一并保留（保真）；仍属局部静态复现，不等同全量网表"),
    }


def _code_block(path: Optional[str], root: str, excerpt_lines: int = 12) -> Dict[str, Any]:
    if not path or not os.path.isfile(path):
        return {"available": False, "reason": "未找到该样本的固件代码证据"}
    try:
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
    except (OSError, UnicodeDecodeError):
        return {"available": False, "reason": "固件代码不可读（非 UTF-8）"}
    lines = text.splitlines()
    return {
        "available": True,
        "path": _rel(path, root),
        "absolute_path": path.replace("\\", "/"),
        "sha256": _sha256(path),
        "lines": len(lines),
        "chars": len(text),
        "excerpt": "\n".join(lines[:excerpt_lines]),
        "has_pinpilot_ok": "PINPilot_OK" in text,
    }


def _hil_code_path(report_path: str, root: str) -> Optional[str]:
    """report_case2_hil_esp12f_siliconflow.json → generated_case2_siliconflow.ino"""
    base = os.path.basename(report_path).lower()
    cm = _CASE_RE.search(base)
    if not cm:
        return None
    case = f"case{cm.group(1)}"
    for provider in ("deepseek", "qwen", "moonshot", "siliconflow", "zhipu",
                     "minimax", "claude"):
        if provider in base:
            cand = os.path.join(root, f"generated_{case}_{provider}.ino")
            if os.path.isfile(cand):
                return cand
    return None


def _hil_netlist_path(report_path: str, root: str) -> Optional[str]:
    base = os.path.basename(report_path).lower()
    cm = _CASE_RE.search(base)
    if not cm:
        return None
    if cm.group(1) == "2":
        for rel in ("tests/fixtures/case2_esp8266_eprj3.json",
                    "samples/eprj3_case2_esp8266"):
            p = os.path.join(root, rel)
            if p.endswith(".json") and os.path.isfile(p):
                return p
    if cm.group(1) == "3":
        for rel in ("tests/fixtures/esp01_schematic.json",):
            p = os.path.join(root, rel)
            if os.path.isfile(p):
                return p
    return None


def _rule_ids(stages: List[Dict[str, Any]]) -> List[str]:
    seen: List[str] = []
    for st in stages:
        for text in (st["errors"] + st["warnings"]):
            for rid in _RULE_RE.findall(text):
                if rid not in seen:
                    seen.append(rid)
    return seen


def _diagnostics(bundle_stages: List[Dict[str, Any]], failing: str) -> Dict[str, Any]:
    from . import diagnostics
    hint = STAGE_HINT.get(failing, "")
    entry = diagnostics.describe(hint) if hint else None
    return {
        "stage_hint_code": hint,
        "stage_hint": entry or {},
        "rule_ids": _rule_ids(bundle_stages),
        "note": "排查码取自既有诊断码字典；规则编号取自报告里的 [Cxx]/[Nxx]/[Xxx] 标记",
    }


def _verdict(ok: bool, failing: str, stages: List[Dict[str, Any]]) -> str:
    if ok:
        return "样本全链通过（作为对照样本）"
    if not failing:
        return "样本未通过，但阶段记录里没有可定位的失败阶段"
    first = ""
    for st in stages:
        if st["stage"] == failing and st["errors"]:
            first = st["errors"][0]
            break
    tail = f"：{first}" if first else ""
    return f"{failing} 阶段未通过{tail}"


def build_bundle(case_id: str, root: Optional[str] = None,
                 static_only: bool = False, fuzzy: bool = True) -> Dict[str, Any]:
    """派生失败复现包；找不到样本时返回 status=not_found/ambiguous（结构可读，不抛异常）。"""
    root = root or REPO_ROOT
    resolved = resolve_case(case_id, root, fuzzy=fuzzy)
    if resolved["status"] != "ok":
        return {
            "schema_version": SCHEMA_VERSION,
            "case_id": str(case_id or ""),
            "status": resolved["status"],
            "candidates": resolved.get("candidates") or [],
            "note": resolved.get("note", ""),
        }

    path = resolved["path"]
    kind = resolved["kind"]
    data = _read_json(path) or {}
    if kind == "run":
        meta = data if isinstance(data, dict) else {}
        raw_stages = [s for s in (meta.get("stages") or []) if isinstance(s, dict)]
        stages = _norm_stages([
            {"stage": s.get("name"), "ok": s.get("status") == "pass",
             "skipped": s.get("status") == "skip", "seconds": s.get("seconds"),
             "errors": s.get("errors") or []}
            for s in raw_stages
        ])
        ok = bool(meta.get("ok"))
        chip = str(meta.get("chip") or "")
        rdir = os.path.dirname(path)
        code_path = None
        for name in (meta.get("artifacts") or []):
            if str(name).lower().endswith((".ino", ".cpp", ".c")):
                cand = os.path.join(rdir, os.path.basename(str(name)))
                if os.path.isfile(cand):
                    code_path = cand
                    break
        if code_path is None:
            for name in sorted(os.listdir(rdir)):
                if name.lower().endswith((".ino", ".cpp", ".c")):
                    code_path = os.path.join(rdir, name)
                    break
        netlist_path = os.path.join(rdir, "parsed.json")
        if not os.path.isfile(netlist_path):
            netlist_path = None
        provider = str(meta.get("provider") or "")
        model = str(meta.get("model") or "")
        source_label = _rel(path, root)
    else:
        stages = _norm_stages(data.get("stages") or [])
        ok = bool(data.get("ok"))
        chip = str(data.get("chip") or "")
        code_path = _hil_code_path(path, root)
        netlist_path = _hil_netlist_path(path, root)
        provider = ""
        low = os.path.basename(path).lower()
        for p in ("deepseek", "qwen", "moonshot", "siliconflow", "zhipu",
                  "minimax", "claude"):
            if p in low:
                provider = p
                break
        model = provider
        source_label = _rel(path, root)

    failing = _failing_stage(stages)
    netlist = _minimal_netlist(netlist_path)
    code = _code_block(code_path, root)
    if not chip:
        chip = str(netlist.get("chip") or "")
    static_view = [{"stage": st["stage"], "ok": st["ok"], "skipped": st["skipped"]}
                   for st in stages if st["stage"] in ("static", "compile")]

    # 命令里一律用规范 id（manifest id / 报告文件名派生），不把用户传入的关键词写进命令
    canonical_id = str(case_id)
    note = str(resolved.get("note") or "")
    if "manifest" not in note and kind == "hil_report":
        base = os.path.splitext(os.path.basename(path))[0]
        canonical_id = base.replace("report_", "", 1) if base.startswith("report_") else base
    net_rel = _rel(netlist_path, root) if netlist_path else ""
    code_abs = code.get("absolute_path") or code.get("path") or ""
    net_abs = netlist_path or ""
    commands = []
    # 先落盘复现包，后续命令只引用 <out_dir> 里的文件，不指仓库内绝对路径（换机器/换 clone 也能跑）
    commands.append(
        'python -m pinpilot.cli reproduce --case "{}" --out "{}"'.format(
            canonical_id, "<out_dir>"))
    if code.get("available"):
        # report 必须有网表来源：指落盘包里的最小网表；不带 --port 即只跑到静态+编译
        commands.append(
            'python -m pinpilot.cli report --netlist "{}/netlist.json" --chip {} --code "{}/code.ino" --out "{}/report.html"'.format(
                "<out_dir>", chip or "<chip>", "<out_dir>", "<out_dir>"))
    if netlist.get("available") and code.get("available"):
        # 指落盘包里的最小网表（--out 目录），而不是全量示例网表，口径与 fidelity_scope 一致
        commands.append(
            'python -m pinpilot.cli advise --netlist "{}/netlist.json" --chip {} --verify'.format(
                "<out_dir>", chip or "<chip>"))

    needs_hw = failing in ("upload", "serial")
    bindings = _bindings(code, netlist_path, needs_hw)
    bindings["binding_scope"] = "example" if kind == "hil_report" else "actual"
    if kind == "hil_report":
        bindings["netlist_binding_note"] = (
            "网表 sha256 绑的是仓库内示例网表证据，不一定等于该次上板实际所用网表；"
            "故该样本只能作局部静态重放")
    replay_verdict = "bound"
    missing = [k for k in ("rulepack_hash", "code_sha256", "netlist_sha256")
               if not bindings.get(k)]
    if missing:
        replay_verdict = "unverified"
        bindings["missing"] = missing
    bundle: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "status": "ok",
        "case_id": canonical_id,
        "kind": kind,
        "source": {"path": source_label, "sha256": _sha256(path),
                   "case_date": str(data.get("created_at") or "")},
        "chip": chip,
        "provider": provider,
        "model": model,
        "ok": ok,
        "static_only_requested": bool(static_only),
        "failing_stage": failing,
        "expected": {"ok": ok, "failing_stage": failing,
                     "verdict": _verdict(ok, failing, stages),
                     "static_view": static_view},
        "stages": stages,
        "diagnostics": _diagnostics(stages, failing),
        "netlist": dict(netlist, source_rel=net_rel),
        "code": code,
        "bindings": bindings,
        "replay": {"verdict": replay_verdict, "passed": False,
                   "passed_note": "绑定齐全只说明可重放；是否与当初结论一致须 verify_replay 实算，未实算不得显示 PASS",
                   "commands": commands,
                   "offline_static": bool(code.get("available")),
                   "needs_hardware": needs_hw,
                   "boundary": ("该样本的失败点在板端回读，离线只能重放静态与编译部分，"
                                "不得把离线结果当成板端结论") if needs_hw else
                               "该样本失败点可在离线静态复验中重现"},
        "note": NOTE,
    }
    if static_only and needs_hw:
        bundle["expected"]["static_only_note"] = (
            "只重放静态/编译部分；" + failing + " 阶段仍需板子，故整体结论保持未通过")
    return bundle


def _bindings(code: Dict[str, Any], netlist_path: Optional[str],
              needs_hw: bool) -> Dict[str, Any]:
    """重放绑定：缺哪项就只能标 unverified，不能算 PASS。"""
    from . import rulepack
    try:
        rp_hash = rulepack.current_hash()
    except Exception:  # noqa: BLE001 - 快照缺失不应让复现包直接失败
        rp_hash = ""
    return {
        "expected_schema": SCHEMA_VERSION,
        "rulepack_hash": rp_hash,
        "code_sha256": code.get("sha256") or "",
        "netlist_sha256": _sha256(netlist_path) if netlist_path else "",
        "verification_scope": ("static+compile（离线）" if needs_hw
                               else "static+compile+upload/serial（板端可重放）"),
        "criteria": ("代码/网表 sha256 不符 → mismatch；rulepack hash 不同 → rulepack_mismatch（不可比）；"
                     "缺任一绑定 → unverified；阶段 status/ok/skip + 诊断码 + 规则编号集合全匹配；纯静态重放单列 STATIC_ONLY_MATCH（不当作全链 PASS）"
                     "且 scope 一致才 PASS"),
    }


def replay_markdown(bundle: Dict[str, Any]) -> str:
    """把复现包写成一份可直接贴进答辩材料的 Markdown。"""
    if bundle.get("status") != "ok":
        return "# 失败复现包\n\n样本未定位：{}\n\n候选：{}\n".format(
            bundle.get("note", ""), ", ".join(bundle.get("candidates") or []) or "（无）")
    exp = bundle["expected"]
    b = bundle.get("bindings") or {}
    lines = [
        f"# 失败复现包 · {bundle['case_id']}",
        "",
        f"- 样本来源：`{bundle['source']['path']}`（sha256 `{bundle['source']['sha256'][:16]}…`）",
        f"- 类型：{bundle['kind']}；芯片：`{bundle['chip'] or '未标注'}`"
        + (f"；厂商：`{bundle['provider']}`" if bundle.get("provider") else ""),
        f"- 预期结论：{'通过' if exp['ok'] else '未通过'}"
        + (f"（失败阶段 `{exp['failing_stage']}`）" if exp["failing_stage"] else ""),
        f"- 判定说明：{exp['verdict']}",
        "",
        "## 重放绑定（缺绑定只能标 unverified，不能算 PASS）",
        "",
        f"- 重放状态：`{bundle['replay'].get('verdict')}`"
        + (f"（缺 {', '.join((bundle.get('bindings') or {}).get('missing') or [])}）"
           if bundle['replay'].get("verdict") != "bound" else ""),
        f"- 预期口径版本：`{b.get('expected_schema','')}`；规则包 hash：`{(b.get('rulepack_hash') or '（缺失）')[:16]}`…",
        f"- 代码 sha256：`{(b.get('code_sha256') or '（缺失）')[:16]}`…；网表 sha256：`{(b.get('netlist_sha256') or '（缺失）')[:16]}`…",
        f"- 验证范围：{b.get('verification_scope','')}；绑定来源：`{b.get('binding_scope','')}`（example=仓库示例证据，不等于该次实测）",
        "- replay_passed：**false**（未实算对比，不得显示 PASS）",
        f"- 判定：{b.get('criteria','')}",
        "",
        "## 阶段记录",
        "",
        "| 阶段 | 结果 | 跳过 | 错误 | 告警 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for st in bundle["stages"]:
        lines.append("| {} | {} | {} | {} | {} |".format(
            st["stage"], "PASS" if st["ok"] else "FAIL",
            "是" if st["skipped"] else "否",
            len(st["errors"]), len(st["warnings"])))
    net = bundle["netlist"]
    lines += ["", "## 最小网表", ""]
    if net.get("available"):
        lines.append(f"来源：`{net.get('source_rel') or ''}`；主控 `{net.get('chip') or ''}`，"
                     f"GPIO 连接 {net.get('pin_count')} 条")
        lines += ["", "| net | 主控脚 | 功能 | 方向 |", "| --- | --- | --- | --- |"]
        for pin in net["pins"][:40]:
            lines.append("| {} | {} | {} | {} |".format(
                pin["net"], pin["chip_pin"], pin["function"], pin["direction"]))
    else:
        lines.append(net.get("reason", "无网表证据"))
    code = bundle["code"]
    lines += ["", "## 代码", ""]
    if code.get("available"):
        lines += [f"- 路径：`{code['path']}`（{code['lines']} 行，sha256 `{code['sha256'][:16]}…`）",
                  f"- 是否含 `PINPilot_OK`：{'是' if code['has_pinpilot_ok'] else '否'}",
                  "", "```cpp", code.get("excerpt", ""), "```"]
    else:
        lines.append(code.get("reason", "无代码证据"))
    lines += ["", "## 复现命令", "", "```powershell"]
    lines += bundle["replay"]["commands"] or ["（缺代码证据，无法给出静态复现命令）"]
    lines += ["```", "", "## 复现边界", "", bundle["replay"]["boundary"],
              "", "## 排查码", "",
              f"- 阶段排查码：`{bundle['diagnostics']['stage_hint_code'] or '（未映射）'}`",
              f"- 报告内规则编号：{', '.join(bundle['diagnostics']['rule_ids']) or '（无）'}",
              "", f"> {bundle['note']}", ""]
    return "\n".join(lines)


def write_bundle(bundle: Dict[str, Any], out_dir: str) -> List[str]:
    """把复现包落盘：case.json / netlist.json / code.ino / REPLAY.md。"""
    os.makedirs(out_dir, exist_ok=True)
    written: List[str] = []
    case_path = os.path.join(out_dir, "case.json")
    payload = dict(bundle)
    if isinstance(payload.get("netlist"), dict):
        payload["netlist"] = {k: v for k, v in payload["netlist"].items() if k != "raw"}
    with open(case_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=2)
    written.append(case_path)
    if bundle.get("status") == "ok" and bundle["netlist"].get("available"):
        net = bundle["netlist"]
        if net.get("raw"):
            # 纯网表证据，可直接再喂给解析器（advise / verify / diff）
            net_out = {
                "meta": {
                    "source": f"casepack 最小复现网表（{bundle['case_id']}）",
                    "format": "Protel2",
                    "chip": bundle.get("chip") or "",
                    "note": "只保留主控元件与其所在 net；由 pinpilot reproduce --case 只读派生",
                },
                "components": net["raw"].get("components") or [],
                "nets": net["raw"].get("nets") or [],
            }
        else:
            net_out = {k: v for k, v in net.items() if k not in ("raw", "source_rel")}
        net_path = os.path.join(out_dir, "netlist.json")
        with open(net_path, "w", encoding="utf-8") as fh:
            json.dump(net_out, fh, ensure_ascii=False, indent=2)
        written.append(net_path)
    if bundle.get("status") == "ok" and bundle["code"].get("available"):
        src = bundle["code"].get("absolute_path") or ""
        if src and os.path.isfile(src):
            dst = os.path.join(out_dir, "code.ino")
            with open(src, encoding="utf-8") as fh:
                text = fh.read()
            with open(dst, "w", encoding="utf-8", newline="\n") as fh:
                fh.write(text)
            written.append(dst)
    md_path = os.path.join(out_dir, "REPLAY.md")
    with open(md_path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write(replay_markdown(bundle))
    written.append(md_path)
    return written


def bundle_lines(bundle: Dict[str, Any]) -> List[str]:
    """终端速览（给 CLI 用）。"""
    if bundle.get("status") != "ok":
        out = [f"[{bundle.get('status', 'not_found')}] case={bundle.get('case_id')} "
               f"{bundle.get('note', '')}"]
        if bundle.get("candidates"):
            out.append("候选：" + "、".join(bundle["candidates"]))
        return out
    exp = bundle["expected"]
    out = [
        f"样本：{bundle['case_id']}（{bundle['kind']}） 芯片 {bundle['chip'] or '-'}"
        + (f" 厂商 {bundle['provider']}" if bundle.get("provider") else ""),
        "预期：{} {}".format("PASS" if exp["ok"] else "FAIL",
                             f"失败阶段 {exp['failing_stage']}" if exp["failing_stage"] else ""),
        f"判定：{exp['verdict']}",
    ]
    for st in bundle["stages"]:
        out.append("  - {:8s} {:4s} 错误{} 告警{}".format(
            st["stage"], "PASS" if st["ok"] else "FAIL",
            len(st["errors"]), len(st["warnings"])))
    net = bundle["netlist"]
    out.append("最小网表：{}".format(
        f"{net.get('pin_count')} 条 GPIO（{net.get('source_rel')}）；保留 net {net.get('kept_nets')} / 裁掉 {net.get('pruned_nets')}，"
        f"器件 {net.get('kept_components')}，保真范围 {net.get('fidelity_scope')}"
        if net.get("available") else net.get("reason", "无")))
    code = bundle["code"]
    out.append("代码：{}".format(
        f"{code['path']}（{code['lines']} 行，sha256 {code['sha256'][:12]}…）"
        if code.get("available") else code.get("reason", "无")))
    out.append("复现命令：")
    for cmd in bundle["replay"]["commands"]:
        out.append("  " + cmd)
    out.append("边界：" + bundle["replay"]["boundary"])
    out.append("排查码：{} 规则 {}".format(
        bundle["diagnostics"]["stage_hint_code"] or "-",
        "、".join(bundle["diagnostics"]["rule_ids"]) or "-"))
    bd = bundle.get("bindings") or {}
    out.append("重放状态：{}".format(bundle["replay"].get("verdict") or "-")
               + (f"（缺 {'、'.join(bd.get('missing') or [])}）"
                  if bundle["replay"].get("verdict") != "bound" else ""))
    out.append("replay_passed：false（未实算对比，不得显示 PASS）；绑定来源 {}".format(
        bd.get("binding_scope") or "-"))
    out.append("重放绑定：rulepack {} 代码 {} 网表 {} 范围 {}".format(
        (bd.get("rulepack_hash") or "缺失")[:12],
        (bd.get("code_sha256") or "缺失")[:12],
        (bd.get("netlist_sha256") or "缺失")[:12],
        bd.get("verification_scope") or "-"))
    out.append(bundle["note"])
    return out

MANIFEST_REL = "pinpilot/casepack_manifest.json"
MANIFEST_SCHEMA = "1"


def load_manifest(root: Optional[str] = None) -> Dict[str, Any]:
    """读显式索引；没有就返回空表（关键词兜底仍可用）。"""
    root = root or REPO_ROOT
    path = os.path.join(root, MANIFEST_REL)
    if not os.path.isfile(path):
        return {"schema_version": MANIFEST_SCHEMA, "cases": {}, "exists": False}
    data = _read_json(path)
    if not isinstance(data, dict):
        return {"schema_version": MANIFEST_SCHEMA, "cases": {}, "exists": False}
    data.setdefault("cases", {})
    data["exists"] = True
    return data


def build_manifest(root: Optional[str] = None) -> Dict[str, Any]:
    """扫描既有失败证据生成显式索引（只读派生，不含时间戳以便稳定复跑）。"""
    root = root or REPO_ROOT
    docs = os.path.join(root, "docs")
    cases: Dict[str, Any] = {}
    paths: List[str] = []
    if os.path.isdir(docs):
        for name in sorted(os.listdir(docs)):
            if name.startswith("report_case") and name.endswith(".json"):
                paths.append(os.path.join(docs, name))
    for p in paths:
        b = build_bundle(p, root=root)
        if b.get("status") != "ok":
            continue
        cid = os.path.splitext(os.path.basename(p))[0].replace("report_", "", 1)
        if cid in cases:  # 同 id 取更"不利"的一份（FAIL 优先）
            if cases[cid].get("ok") is False:
                continue
        bind = b.get("bindings") or {}
        cases[cid] = {
            "source": b["source"]["path"],
            "source_sha256": b["source"]["sha256"],
            "kind": b["kind"],
            "chip": b["chip"],
            "provider": b.get("provider") or "",
            "ok": b["ok"],
            "failing_stage": b["failing_stage"],
            "expected_stage": b["failing_stage"],
            "code": b["code"].get("path") or "",
            "code_sha256": bind.get("code_sha256") or "",
            "netlist": b["netlist"].get("source_rel") or "",
            "netlist_sha256": bind.get("netlist_sha256") or "",
            "rule_ids": (b.get("diagnostics") or {}).get("rule_ids") or [],
        }
    return {"schema_version": MANIFEST_SCHEMA, "cases": cases,
            "note": "id → 证据文件 + sha256 + 预期失败阶段；由 reproduce --manifest --write 生成"}


def write_manifest(root: Optional[str] = None) -> Dict[str, Any]:
    root = root or REPO_ROOT
    mani = build_manifest(root)
    path = os.path.join(root, MANIFEST_REL)
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        json.dump(mani, fh, ensure_ascii=False, indent=2)
        fh.write("\n")
    return {"path": path, "count": len(mani["cases"])}


def verify_replay(bundle: Dict[str, Any], actual: Dict[str, Any]) -> Dict[str, Any]:
    """把一次真实重放结果与复现包的预期对比：PASS / mismatch / rulepack_mismatch / unverified。"""
    if not isinstance(bundle, dict) or bundle.get("status") != "ok":
        return {"verdict": "unverified", "diffs": [], "note": "复现包本身未就绪"}
    if not isinstance(actual, dict):
        return {"verdict": "unverified", "diffs": [], "note": "缺少重放结果"}
    bind = bundle.get("bindings") or {}
    diffs: List[str] = []
    if not bind.get("rulepack_hash") or not bind.get("code_sha256"):
        return {"verdict": "unverified", "diffs": [],
                "note": "复现包缺重放绑定，无法判定一致性"}
    # 缺口A：actual 必须自报三哈希，否则无从证明"跑的就是这份样本"
    need = [k for k in ("rulepack_hash", "code_sha256", "netlist_sha256")
            if bind.get(k)]
    lack = [k for k in need if not str(actual.get(k) or "")]
    if lack:
        return {"verdict": "unverified", "diffs": [],
                "note": "重放结果未声明绑定：" + ",".join(lack) + "（不得据未绑定结果判 PASS）"}
    rp = str(actual.get("rulepack_hash") or "")
    if rp and rp != bind["rulepack_hash"]:
        return {"verdict": "rulepack_mismatch", "diffs": [f"rulepack {rp[:12]} != {bind['rulepack_hash'][:12]}"],
                "note": "规则包版本不同，两次结论不可比"}
    for key in ("code_sha256", "netlist_sha256"):
        got = str(actual.get(key) or "")
        want = str(bind.get(key) or "")
        if want and got and got != want:
            diffs.append(f"{key} {got[:12]} != {want[:12]}")
    if diffs:
        return {"verdict": "mismatch", "diffs": diffs, "note": "代码/网表与复现包不一致，不是同一份样本"}
    raw = actual.get("stages")
    if not isinstance(raw, list) or not raw:
        return {"verdict": "unverified", "diffs": [], "note": "重放结果里没有阶段记录"}
    got_stages = {st["stage"]: st for st in _norm_stages(raw)}
    want_stages = {st["stage"]: st for st in bundle.get("stages") or []}
    scope = str(actual.get("verification_scope") or "")
    static_scope = scope.startswith("static")
    expected_fail = str((bundle.get("expected") or {}).get("failing_stage") or "")
    if static_scope:
        if expected_fail and expected_fail != "static":
            return {"verdict": "unverified", "diffs": [],
                    "note": ("样本失败点在 {} 阶段，纯静态重放无法复核该结论"
                             "（不得以静态一致冒充全链一致）").format(expected_fail)}
        want_stages = {k: v for k, v in want_stages.items() if k == "static"}
    # 只要求"预期里真正跑过"的阶段必须复现；预期就是 skip 的阶段可以被重放器省略
    missing = [k for k, v in want_stages.items() if not v["skipped"] and k not in got_stages]
    if missing:
        return {"verdict": "unverified", "diffs": [f"缺阶段 {','.join(missing)}"],
                "note": "关键失败阶段未重放，不能判一致性"}
    # 实际多给的阶段不算错；共有的阶段才比 ok/skip
    for name, want in want_stages.items():
        if name not in got_stages:
            continue
        got = got_stages[name]
        if bool(got["ok"]) != bool(want["ok"]):
            diffs.append(f"{name}: ok {got['ok']} != {want['ok']}")
        if bool(got["skipped"]) != bool(want["skipped"]):
            diffs.append(f"{name}: skipped {got['skipped']} != {want['skipped']}")
    got_rules = set(_rule_ids([got_stages[k] for k in got_stages]))
    want_rules = set((bundle.get("diagnostics") or {}).get("rule_ids") or [])
    if want_rules != got_rules:
        lack_r = sorted(want_rules - got_rules)
        more_r = sorted(got_rules - want_rules)
        if lack_r:
            diffs.append("规则编号缺失：" + ",".join(lack_r))
        if more_r:
            diffs.append("规则编号多出：" + ",".join(more_r))
    # 告警条数也要一致：同一份代码+同一规则包下静态告警应可复现
    for name, want in want_stages.items():
        if name not in got_stages:
            continue
        gw, ww = len(got_stages[name]["warnings"]), len(want["warnings"])
        if gw != ww:
            diffs.append(f"{name}: warnings {gw} != {ww}")
    # 失败阶段与硬件依赖属于结论本身，不能只比阶段 ok
    if actual.get("failing_stage") not in (None, ""):
        if str(actual["failing_stage"]) != str((bundle.get("expected") or {}).get("failing_stage")):
            diffs.append("failing_stage {} != {}".format(
                actual["failing_stage"],
                (bundle.get("expected") or {}).get("failing_stage")))
    if "needs_hardware" in actual:
        if bool(actual["needs_hardware"]) != bool((bundle.get("replay") or {}).get("needs_hardware")):
            diffs.append("needs_hardware {} != {}".format(
                actual["needs_hardware"], (bundle.get("replay") or {}).get("needs_hardware")))
    # 诊断码不同 = 结论性质不同（例如 E_COMPILE_FAILED vs E_TOOLCHAIN_MISSING）
    diag = actual.get("diagnostics") or {}
    if isinstance(diag, dict) and diag.get("stage_hint_code"):
        want_code = (bundle.get("diagnostics") or {}).get("stage_hint_code")
        if diag["stage_hint_code"] != want_code:
            diffs.append("diagnostic.code {} != {}".format(diag["stage_hint_code"], want_code))
    if diffs:
        return {"verdict": "mismatch", "diffs": diffs, "note": "阶段/规则/诊断与预期不一致"}
    if static_scope:
        # 名字里不出现 PASS：静态一致 ≠ 全链通过，避免被读成"样本已通过"
        static_stage = got_stages.get("static") or {}
        if bool(static_stage.get("ok")):
            note = "静态阶段一致（compile/板端未重放，不作为全链 PASS）"
        else:
            note = "静态阶段复现了预期失败（compile/板端未重放，不作为全链失败结论）"
        return {"verdict": "STATIC_ONLY_MATCH", "diffs": [], "note": note}
    return {"verdict": "PASS", "diffs": [],
            "note": "阶段 ok/skip 与规则编号集合全部匹配（scope: {}）".format(
                bind.get("verification_scope") or "-")}
