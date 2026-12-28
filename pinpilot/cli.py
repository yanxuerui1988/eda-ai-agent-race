"""cli.py — PinPilot 命令行入口

子命令：
    parse     导出并解析网表，生成 pinmux.csv
    generate  生成固件代码
    run       端到端：接入 → 解析 → 生成 → 验证（可选错误回灌改版）
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import tempfile
import time

from .eda_bridge import EDABridge, EDABridgeError
from .netlist_parser import NetlistParser
from .codegen import CodeGenerator
from .verifier import Verifier
from .viz import render_pinmap
from .report import render_report
from .server import serve
from .repair import run_with_repair
from .runs import Run, list_runs, read_env, summarize, verify_run


def _load_netlist(args) -> dict:
    bridge = EDABridge()
    if args.netlist:
        return bridge.load_netlist(args.netlist)
    if args.project:
        return bridge.export_netlist(args.project)
    raise EDABridgeError("请提供 --project (.eprj2/.eprj3) 或 --netlist (JSON)，或 --dry-run")


def cmd_parse(args) -> int:
    nl = _load_netlist(args)
    parser = NetlistParser()
    parsed = parser.parse(nl, args.chip)
    import csv

    out = args.out or "pinmux.csv"
    with open(out, "w", newline="", encoding="utf-8-sig") as fh:
        writer = csv.writer(fh)
        writer.writerow(["net", "chip_pin", "component", "function", "direction",
                         "peripheral", "peripheral_model"])
        for p in parsed["pinmux"]:
            writer.writerow(
                [p["net"], p["chip_pin"], p["component"], p["function"], p["direction"],
                 p.get("peripheral", ""), p.get("peripheral_model", "")]
            )
    print(f"[PinPilot] 识别芯片: {parsed['chip']}")
    print(f"[PinPilot] 引脚复用表已写入: {out}")
    print(json.dumps(parsed, ensure_ascii=False, indent=2))
    return 0


def cmd_generate(args) -> int:
    nl = _load_netlist(args)
    parsed = NetlistParser().parse(nl, args.chip)
    gen = CodeGenerator(args.model)
    code = gen.generate(parsed, args.goal)
    out = args.out or "generated.ino"
    gen.save(code, out)
    print(f"[PinPilot] 代码已生成: {out} (模型: {gen.provider.name}/{gen.provider.model})")
    print("-" * 50)
    print(code)
    return 0


def cmd_viz(args) -> int:
    nl = _load_netlist(args)
    parsed = NetlistParser().parse(nl, args.chip)
    out = args.out or "pinmap.html"
    source = args.project or args.netlist or "—"
    stats = render_pinmap(parsed, out, {"source": source}, netlist=nl)
    print(f"[PinPilot] 引脚映射图已生成: {stats['out']}")
    print(f"[PinPilot] 芯片={stats['chip']} 引脚={stats['pins']} "
          f"风险={stats['issues']}（阻断 {stats['errors']} / 待确认 {stats['warnings']}）")
    return 0


def cmd_advise(args) -> int:
    """引脚冲突自动整改建议：给出替代脚；--verify 静态复验，--apply 修正副本，--record 落盘。"""
    from . import advisor, runs

    nl = _load_netlist(args)
    result = {"schema_version": "1", **advisor.advise(nl, args.chip)}
    if getattr(args, "verify", False) or getattr(args, "record", False):
        result["verification"] = advisor.verify_advice(nl, args.chip)
    verify_line = ""
    if getattr(args, "verify", False):
        v = result["verification"]
        verify_line = (f"[PinPilot] 静态复验：修正前 {v['before']['violation_count']} 条违规 → "
                       f"修正后 {v['after']['violation_count']} 条（仅静态，未编译未上板）")

    def _record():
        payload = dict(result)
        payload["source"] = args.netlist
        rec = runs.record_advice(payload, chip=result["chip"])
        print(f"[PinPilot] 已写入存档 runs/{rec['id']}/advice.json")

    if args.apply:
        out = args.out or (os.path.splitext(args.netlist)[0] + "_advised.json")
        fixed = advisor.apply_advice(nl, result["advices"])
        with open(out, "w", encoding="utf-8") as fh:
            json.dump(fixed, fh, ensure_ascii=False, indent=2)
        print(f"[PinPilot] 芯片={result['chip']} 引脚类违规 {result['violation_count']} 条，"
              f"修正副本已写入: {out}")
        for a in result["advices"]:
            dest = a["candidates"][0]["pin"] if a["candidates"] else "无可行替代脚"
            print(f"  - {a['pin']}（{a['kind_label']}）→ {dest}")
        if verify_line:
            print(verify_line)
        if getattr(args, "record", False):
            _record()
        return 0
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            json.dump(result, fh, ensure_ascii=False, indent=2)
        print(f"[PinPilot] 整改建议已写入: {args.out}")
    print(json.dumps(result, ensure_ascii=False, indent=2))
    if verify_line:
        print(verify_line)
    if getattr(args, "record", False):
        _record()
    return 0


def cmd_diff(args) -> int:
    """网表 / 引脚表 Diff 与影响分析：是否需要重新生成固件并复验。"""
    from . import diff as diff_mod

    def _load(path):
        try:
            return EDABridge.load_netlist(path)
        except EDABridgeError:
            # 兼容不含 meta 的精简网表与已解析 JSON（chip/pinmux）
            with open(path, "r", encoding="utf-8", errors="replace") as fh:
                text = fh.read()
            if text.lstrip().startswith("{"):
                obj = json.loads(text)
                if isinstance(obj, dict) and ("pinmux" in obj or
                                             ("components" in obj and "nets" in obj)):
                    return obj
            raise

    try:
        old = _load(args.old)
        new = _load(args.new)
    except (OSError, ValueError, EDABridgeError) as exc:
        print(f"[PinPilot] 错误: {exc}", file=sys.stderr)
        return 2
    result = diff_mod.diff_netlists(old, new, args.chip_old, args.chip_new)
    if args.html:
        with open(args.html, "w", encoding="utf-8") as fh:
            fh.write(diff_mod.render_diff_html(result))
        print(f"[PinPilot] Diff 影响报告已写入: {args.html}")
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        print("[PinPilot] " + result["summary"])
        print(f"[PinPilot] 重新生成: {'是' if result['need_regenerate'] else '否'}；"
              f"重新复验: {'是' if result['need_reverify'] else '否'}")
    return 0


def cmd_pins(args) -> int:
    """查芯片手册：整片摘要 / 单脚能力 / 按需求找脚。"""
    from . import datasheet as ds

    if not args.chip:
        print("[PinPilot] 已收录芯片：" + "、".join(ds.available()))
        return 0

    if args.pin:
        c = ds.caps(args.chip, args.pin)
        if not c.get("known"):
            print(f"[PinPilot] 未收录 {args.chip}，可用：{'、'.join(ds.available())}")
            return 2
        print(f"[PinPilot] {args.chip} · GPIO{c['pin']}")
        print(f"  存在: {'是' if c['exists'] else '否'}")
        print(f"  可用作普通 IO: {'是' if c['usable'] else '否 — ' + str(c['blocker'])}")
        for label, key in (("ADC", "adc"), ("DAC", "dac"), ("固定功能", "fixed"),
                           ("保留", "reserved"), ("仅输入", "input_only"),
                           ("strapping", "strapping"), ("模组差异", "conditional")):
            if c.get(key):
                print(f"  {label}: {c[key]}")
        if c.get("touch"):
            print("  触摸: 支持")
        return 0

    if args.need:
        rows = ds.find(args.chip, args.need)
        if not rows:
            print(f"[PinPilot] {args.chip} 上没有满足 {args.need} 的可用引脚")
            return 1
        print(f"[PinPilot] {args.chip} · 满足 {args.need} 的引脚（{len(rows)} 个）")
        for r in rows:
            note = f"  ← {r['note']}" if r.get("note") else ""
            print(f"  GPIO{r['pin']}  {r['capability']}{note}")
        return 0

    info = ds.describe(args.chip)
    if not info.get("known"):
        print(f"[PinPilot] 未收录 {args.chip}，可用：{'、'.join(ds.available())}")
        return 2
    print(f"[PinPilot] {info['name']}（{info['chip']}）")
    print(f"  来源: {info['source']}")
    print(f"  strapping: {', '.join('GPIO' + p for p in info['strapping']) or '无'}")
    print(f"  保留脚:    {', '.join('GPIO' + p for p in info['reserved']) or '无'}")
    print(f"  仅输入:    {', '.join('GPIO' + p for p in info['input_only']) or '无'}")
    if info["adc"]:
        adc = "、".join(f"GPIO{k}={v}" for k, v in list(info["adc"].items())[:20])
        print(f"  ADC:       {adc}")
    if info["dac"]:
        print(f"  DAC:       {', '.join('GPIO' + p for p in info['dac'])}")
    if info["touch"]:
        print(f"  触摸:      {', '.join('GPIO' + str(p) for p in info['touch'])}")
    if info["fixed"]:
        print("  固定功能:  " + "；".join(f"GPIO{k}={v}" for k, v in info["fixed"].items()))
    return 0


def cmd_fix(args) -> int:
    """带结构化错误回灌的自我修复：验证不过就把错误交回模型重写，最多 N 轮。"""
    nl = _load_netlist(args)
    parsed = NetlistParser().parse(nl, args.chip)
    with open(args.code, "r", encoding="utf-8") as fh:
        code = fh.read()

    expect = args.tag or CodeGenerator._OK_TAG.get(parsed["chip"], "GPIO")
    generator = CodeGenerator(args.model)
    verifier = Verifier(port=args.port, expect_tag=expect, timeout=getattr(args, "timeout", None))

    print(f"[PinPilot] 起始固件 {args.code}，期望标记 PINPilot_OK:{expect}，最多修复 {args.rounds} 轮")
    result = run_with_repair(generator, verifier, code, parsed, args.code, max_rounds=args.rounds)

    for r in result["rounds"]:
        marks = " ".join(
            f"{s['stage']}={'SKIP' if s.get('skipped') else ('PASS' if s['ok'] else 'FAIL')}"
            for s in r["stages"]
        )
        print(f"[PinPilot] 第 {r['index']} 轮: {marks}（结构化错误 {len(r['errors'])} 条）")
        for e in r["errors"][:4]:
            import os as _os
            loc = f"{_os.path.basename(e['file']) or '-'}:{e['line']}" if e.get("file") else "-"
            print(f"           - [{e['code']}] {loc} {e['message'][:70]}")

    with open(args.code, "w", encoding="utf-8") as fh:
        fh.write(result["code"])
    status = "通过" if result["ok"] else "未通过"
    print(f"[PinPilot] 最终{status}" + ("（经修复后通过）" if result["ok"] and result["repaired"] else ""))
    return 0 if result["ok"] else 1


def cmd_report(args) -> int:
    nl = _load_netlist(args)
    parsed = NetlistParser().parse(nl, args.chip)
    with open(args.code, "r", encoding="utf-8") as fh:
        code = fh.read()
    verifier = Verifier(port=args.port, expect_tag=args.tag, timeout=getattr(args, "timeout", None))
    result = verifier.verify(code, parsed, args.code)
    out = args.out or "report.html"
    from . import envfp
    meta = {
        "netlist": args.project or args.netlist or "—",
        "code": args.code,
        "port": args.port or "未指定",
        "arduino_cli": os.getenv("ARDUINO_CLI", "arduino-cli（从 PATH 查找）"),
        "env_fingerprint": envfp.summary_line(),
    }
    try:
        from . import rulepack
        meta["rulepack_hash"] = rulepack.current_hash()
    except Exception:  # noqa: BLE001
        pass
    stats = render_report(result, parsed, out, meta)
    print(f"[PinPilot] 体检报告已生成: {stats['out']}")
    print(f"[PinPilot] 结论={'通过' if stats['ok'] else '未通过'} "
          f"阶段={stats['stages']} 阻断={stats['errors']}")
    for stage in result["stages"]:
        flag = "SKIP" if stage["skipped"] else ("PASS" if stage["ok"] else "FAIL")
        print(f"  - {stage['stage']}: {flag} {stage['duration']:.2f}s")
    return 0 if result["ok"] else 1


def cmd_serve(args) -> int:
    serve(host=args.host, port=args.port)
    return 0


def cmd_run(args) -> int:
    nl = _load_netlist(args)
    parser = NetlistParser()
    parsed = parser.parse(nl, args.chip)
    print(f"[PinPilot] 芯片={parsed['chip']}, 引脚记录={len(parsed['pinmux'])}")

    goal = args.goal or "根据引脚复用表生成外设驱动，并打印 PINPilot_OK 验证标记"
    gen = CodeGenerator(args.model)
    # 本次运行全程存档：结束后可在 pinpilot runs 或 Web 控制台「历史」里回看
    run = Run.create(
        chip=parsed["chip"], provider=args.model,
        model=str(getattr(gen.provider, "model", "") or ""),
        goal=goal, source=args.netlist or args.project or "", entry="cli",
    )
    print(f"[PinPilot] 运行存档：runs/{run.id}")
    run.write("parsed.json", parsed)
    run.stage("parse", "pass", f"芯片 {parsed['chip']} / 引脚 {len(parsed['pinmux'])} 条")
    try:
        run.write("pinmap.html", "")  # 先占位，下面写真实内容
        render_pinmap(parsed, os.path.join(run.dir, "pinmap.html"),
                      meta={"run": run.id}, netlist=nl)
    except Exception as exc:  # noqa: BLE001 — 可视化失败不该拖垮闭环
        run.stage("pinmap", "skip", f"引脚图生成失败：{type(exc).__name__}")

    # 期望标记必须从 goal 里“提取”（形如 PINPilot_OK:GPIO），不能把整句自然语言
    # goal 直接当标记：标记是串口回读的判定锚点，把一句话当标记会让判据永远不满足，
    # 把“固件真的跑起来了”误判成“标记被改写”。
    _tag_match = re.search(r"PINPilot_OK[:\s]+([A-Za-z0-9_]+)", goal)
    expect_tag = (_tag_match.group(1) if _tag_match
                  else CodeGenerator._OK_TAG.get(parsed["chip"], "GPIO"))
    verifier = Verifier(port=args.port, expect_tag=expect_tag, timeout=getattr(args, "timeout", None))
    print(f"[PinPilot] 期望串口标记：PINPilot_OK:{expect_tag}")

    # 生成 → 验证 →（失败）错误回灌改版，最多 args.retries 次
    for attempt in range(1, args.retries + 1):
        print(f"\n[PinPilot] 第 {attempt}/{args.retries} 轮：生成代码…")
        t_gen = time.time()
        code = gen.generate(parsed, goal)
        gen_seconds = time.time() - t_gen
        usage = getattr(gen.provider, "last_usage", None)
        run.write(f"prompt_r{attempt}.txt", gen.build_prompt(parsed, goal))
        run.write(f"code_r{attempt}.ino", code)
        run.stage("generate", "pass",
                  f"第 {attempt} 轮 / {len(code)} 字符 / "
                  f"{'真实调用' if usage else 'mock'}",
                  gen_seconds, )
        print(f"[PinPilot] 生成完成：{len(code)} 字符，{gen_seconds:.1f}s")

        with tempfile.NamedTemporaryFile("w", suffix=".ino", delete=False, encoding="utf-8") as fh:
            fh.write(code)
            code_path = fh.name
        t_ver = time.time()
        result = verifier.verify(code, parsed, code_path)
        print(f"[PinPilot] 验证结果: ok={result['ok']}")
        if result.get("aborted"):
            status = result["aborted"]
            code_diag = result.get("error_code", "")
            run.meta["status"] = status
            run.meta["error_code"] = code_diag
            run.save()
            run.stage("run", status, f"长任务{('超时' if status == 'timeout' else '被取消')}：{code_diag}", time.time() - t_ver)
            run.finish(False)
            print(f"[PinPilot] 任务{status}（{code_diag}），存档 runs/{run.id} 已标注；全局锁已释放", file=sys.stderr)
            return 1
        for s in result["stages"]:
            print(f"  - {s['stage']}: {'PASS' if s['ok'] else 'FAIL'} {s['errors']}")
            run.stage(
                s["stage"], "pass" if s["ok"] else "fail",
                str(s.get("detail") or ""),
                s.get("seconds"),
                [str(e) for e in (s.get("errors") or [])],
            )
        try:
            render_report(result, parsed, os.path.join(run.dir, f"report_r{attempt}.html"),
                          meta={"run": run.id, "attempt": attempt, "model": args.model})
        except Exception as exc:  # noqa: BLE001
            run.stage("report", "skip", f"体检报告生成失败：{type(exc).__name__}")

        if result["ok"]:
            print("[PinPilot] 闭环成功 ✅")
            run.finish(True, usage)
            print(f"[PinPilot] 已存档：runs/{run.id}（pinpilot runs 可回看）")
            return 0
        # 错误回灌：把错误追加到 goal，下一轮让模型改版
        run.stage("repair", "running",
                  f"第 {attempt} 轮失败，错误回灌模型改版", time.time() - t_ver,
                  list(result["errors"]))
        goal += "\n上次验证失败，错误如下，请修正：" + "; ".join(result["errors"])
        print("[PinPilot] 错误已回灌模型，准备改版重验…")
    print("[PinPilot] 达到最大重试次数，仍未通过 ❌", file=sys.stderr)
    run.stage("run", "fail", f"达到最大重试次数 {args.retries}")
    run.finish(False)
    print(f"[PinPilot] 失败过程已存档：runs/{run.id}")
    return 1


def cmd_audit(args) -> int:
    """凭据 / 敏感信息只读扫描（脱敏审计，不修改任何文件）。"""
    from . import audit

    paths = list(getattr(args, "paths", None) or ["docs"])
    try:
        result = audit.scan_paths(paths)
    except ValueError as exc:
        print(f"[PinPilot] 错误: {exc}", file=sys.stderr)
        return 2
    if getattr(args, "json", False):
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        verdict = "通过" if result["passed"] else "未通过"
        print(f"[PinPilot] 凭据审计：扫描 {result['scanned_files']} 个文件，"
              f"命中 {result['finding_count']} 条 —— {verdict}")
        if result.get("counts"):
            print("  分类：" + "，".join(f"{k}={v}" for k, v in sorted(result["counts"].items())))
        for f in result.get("findings") or []:
            print(f"  {f['path']}:{f['line']}  [{f['kind']}]  {f['redacted']}")
        print(f"  （{result['note']}）")
    return 0 if result["passed"] else 1


def cmd_env(args) -> int:
    """打印运行环境指纹（Python/OS/arduino-cli/commit/是否 mock；不输出任何 Key 值）。"""
    from . import envfp

    env = envfp.collect()
    if getattr(args, "json", False):
        print(json.dumps(env, ensure_ascii=False, indent=2))
        return 0
    print(f"[PinPilot] 环境指纹：{envfp.summary_line(env)}")
    print(f"  PinPilot 版本: {env['pinpilot_version']}")
    print(f"  Python: {env['python']['implementation']} {env['python']['version']}")
    print(f"  系统: {env['os']['system']} {env['os']['release']} ({env['os']['machine']})")
    cli = env["arduino_cli"]
    print(f"  arduino-cli: {cli['version'] or ('已找到 ' + cli['path'] if cli['found'] else '未检测')}")
    print(f"  mock 模式: {'是' if env['mock_mode'] else '否'}")
    print(f"  已配置环境变量名: {', '.join(env['env_names']) or '无'}")
    print(f"  （{env['note']}）")
    return 0


def cmd_diagnostics(args) -> int:
    """统一诊断码字典：列全部或按 --code 查单条（schema_version=1）。"""
    from . import diagnostics

    code = getattr(args, "code", "") or ""
    if code:
        entry = diagnostics.describe(code)
        if not entry:
            print(f"[PinPilot] 未收录诊断码: {code}", file=sys.stderr)
            return 2
        if getattr(args, "json", False):
            print(json.dumps({"schema_version": diagnostics.SCHEMA_VERSION, **entry},
                             ensure_ascii=False, indent=2))
        else:
            print(f"[PinPilot] {entry['code']}（{entry['category']}/{entry['severity']}）")
            print(f"  处理建议: {entry['hint']}")
        return 0
    cat = diagnostics.catalog()
    if getattr(args, "json", False):
        print(json.dumps(cat, ensure_ascii=False, indent=2))
        return 0
    print(f"[PinPilot] 统一诊断码字典（{cat['count']} 条）")
    for item in cat["codes"]:
        print(f"  {item['code']:<20} {item['category']:<10}{item['severity']:<6}{item['hint']}")
    return 0


def cmd_reproduce(args) -> int:
    """主口径一键复现：只读派生全部冻结口径并逐项 PASS/FAIL（缺证据即 FAIL）。"""
    from . import reproduce

    if getattr(args, "matrix", False):
        from . import casepack_matrix
        root = getattr(args, "root", "") or None
        mat = casepack_matrix.build_matrix(root)
        out_path = getattr(args, "matrix_out", "")
        if out_path:
            written = casepack_matrix.write_matrix(mat, out_path)
            if not getattr(args, "json", False):
                print(f"[PinPilot] 判定矩阵已写出 {written}")
        if getattr(args, "json", False):
            print(json.dumps(mat, ensure_ascii=False, indent=2))
        else:
            for line in casepack_matrix.matrix_lines(mat):
                print("  " + line)
        return 0

    if getattr(args, "manifest", False):
        from . import casepack
        root = getattr(args, "root", "") or None
        if getattr(args, "write", False):
            res = casepack.write_manifest(root)
            print(f"[PinPilot] 已写出显式索引 {os.path.basename(res['path'])}（{res['count']} 个样本）")
        mani = casepack.load_manifest(root)
        cases = mani.get("cases") or {}
        if getattr(args, "json", False):
            print(json.dumps(mani, ensure_ascii=False, indent=2))
        else:
            print(f"[PinPilot] 失败样本显式索引（{len(cases)} 个，schema {mani.get('schema_version')}）")
            for cid in sorted(cases):
                c = cases[cid]
                print("  - {:24s} {} @{} 规则 {}".format(
                    cid, c.get("expected_stage") or "-", c.get("chip") or "-",
                    "、".join(c.get("rule_ids") or []) or "-"))
        return 0

    if getattr(args, "case", ""):
        from . import casepack
        root = getattr(args, "root", "") or None
        if not getattr(args, "fuzzy", False):
            cid = args.case
            mani_ids = (casepack.load_manifest(root).get("cases") or {})
            looks_path = cid.lower().endswith(".json") or os.path.isdir(
                os.path.join(root or ".", "runs", cid))
            if cid not in mani_ids and not looks_path:
                print(f"[PinPilot] 只接受 manifest id（{len(mani_ids)} 个，"
                      f"reproduce --manifest 查看）；关键词搜索请加 --fuzzy",
                      file=sys.stderr)
                return 2
        bundle = casepack.build_bundle(args.case, root=root,
                                       static_only=bool(getattr(args, "static", False)),
                                       fuzzy=bool(getattr(args, "fuzzy", False)))
        out_dir = getattr(args, "out", "")
        if out_dir:
            written = casepack.write_bundle(bundle, out_dir)
        else:
            written = []
        if getattr(args, "json", False):
            payload = dict(bundle)
            if written:
                payload["written"] = [w.replace("\\", "/") for w in written]
            print(json.dumps(payload, ensure_ascii=False, indent=2))
        else:
            print(f"[PinPilot] 失败复现包 case={args.case}")
            for line in casepack.bundle_lines(bundle):
                print("  " + line)
            if written:
                print("  已写出：" + "、".join(os.path.basename(w) for w in written))
        if bundle.get("status") != "ok":
            return 1
        if getattr(args, "run", False):
            from . import runner
            run_out = out_dir or os.path.join(os.getcwd(), "reproduce_run", bundle.get("case_id") or "case")
            run_res = runner.run_bundle(bundle, run_out, root=root or "")
            if getattr(args, "json", False):
                print(json.dumps(run_res, ensure_ascii=False, indent=2))
            else:
                for line in runner.lines(run_res):
                    print(line)
            return runner.status_exit(run_res)
        if getattr(args, "replay", False):
            from . import replay as replay_mod
            actual = replay_mod.run_replay(bundle, root=root)
            aout = getattr(args, "actual_out", "")
            if aout:
                path = aout if os.path.isabs(aout) else os.path.join(root or ".", aout)
                os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
                with open(path, "w", encoding="utf-8", newline="\n") as fh:
                    json.dump(actual, fh, ensure_ascii=False, indent=2)
                print(f"[PinPilot] 已写出重放结果 {path}")
            if getattr(args, "json", False):
                print(json.dumps(actual, ensure_ascii=False, indent=2))
            else:
                st = (actual.get("stages") or [{}])[0]
                print("[PinPilot] 实跑重放：static {}（{} 条 error / {} 条 warn）".format(
                    "PASS" if st.get("ok") else "FAIL",
                    len(st.get("errors") or []), len(st.get("warnings") or [])))
                if actual.get("note"):
                    print("  " + str(actual["note"]))
                print("  replay_passed 需与复现包比对后由 verify 实算，本命令不直接判 PASS")
            if not getattr(args, "check", ""):
                return 0 if (actual.get("stages") or []) else 1
        check = getattr(args, "check", "")
        if check:
            path = check if os.path.isabs(check) else os.path.join(root or ".",
                                                                   check)
            try:
                with open(path, encoding="utf-8") as fh:
                    actual = json.load(fh)
            except OSError as exc:
                print(f"[PinPilot] 读不到重放结果：{exc}", file=sys.stderr)
                return 2
            res = casepack.verify_replay(bundle, actual)
            if getattr(args, "json", False):
                print(json.dumps(res, ensure_ascii=False, indent=2))
            else:
                print(f"[PinPilot] 重放对比：{res['verdict']}（{res['note']}）")
                for d in res.get("diffs") or []:
                    print("  - " + d)
            return 0 if res["verdict"] in ("PASS", "STATIC_ONLY_MATCH") else 1
        return 0

    summary = reproduce.build_summary(root=getattr(args, "root", "") or None)
    if getattr(args, "json", False):
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    else:
        print(f"[PinPilot] 主口径复现索引（{summary['pass_count']}/{summary['total']} PASS，只读派生）")
        for line in reproduce.summary_lines(summary):
            print("  " + line)
        if summary.get("missing"):
            print("  缺证据：" + ", ".join(summary["missing"]))
        print(f"  （{summary['note']}）")
    return 0 if summary["passed"] else 1


def cmd_rulepack(args) -> int:
    """规则包版本化：--version 当前 hash / --archive 存档绑定 / diff 变更影响。"""
    from . import rulepack

    as_json = bool(getattr(args, "json", False))
    if getattr(args, "archive", ""):
        res = rulepack.check_archive(args.archive)
        if as_json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            print(f"[PinPilot] 存档 {args.archive} 规则包绑定：{res['status']}（{res['note']}）")
        return 2 if res["status"] == "not_found" else 0
    if (getattr(args, "action", "") == "diff" or getattr(args, "diff_from", "")
            or getattr(args, "diff_to", "")):
        a = rulepack.resolve(getattr(args, "diff_from", "") or "current")
        b = rulepack.resolve(getattr(args, "diff_to", "") or "current")
        if a is None or b is None:
            print("[PinPilot] 无法解析规则包版本（需为 current / 已记录 hash / 快照 JSON 路径）", file=sys.stderr)
            return 2
        res = rulepack.diff(a, b)
        if as_json:
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            print(f"[PinPilot] 规则包 diff {res['from_hash'][:12]} → {res['to_hash'][:12]}："
                  f"{'有变化' if res['changed'] else '无变化'}")
            print(f"  新增 {res['added']}；删除 {res['removed']}；修改 {[c['id'] for c in res['changed_rules']]}")
            print(f"  （{res['note']}）")
        return 0
    cur = rulepack.snapshot()
    snap = rulepack.load_file(rulepack.snapshot_path())
    in_sync = bool(snap) and snap.get("hash") == cur["hash"]
    res = {"schema_version": rulepack.SCHEMA_VERSION, "hash": cur["hash"],
           "count": cur["count"], "error": cur["error"], "warn": cur["warn"],
           "snapshot_in_sync": in_sync,
           "note": "快照与当前规则库一致" if in_sync else "快照缺失或与当前规则库不一致，请重新生成 pinpilot/rulepack.json"}
    if as_json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
    else:
        print(f"[PinPilot] 规则包 {cur['hash']}：{cur['count']} 条（error {cur['error']} / warn {cur['warn']}）")
        print(f"  快照同步：{'是' if in_sync else '否'}")
    return 0 if in_sync else 1


def cmd_runs(args) -> int:
    repro_id = getattr(args, "repro", "")
    if repro_id:
        from . import envfp
        run = Run.load(repro_id)
        if not run:
            res = {"schema_version": "1", "run_id": repro_id, "status": "not_found",
                   "repro_command": "", "env": None, "note": "未找到存档"}
            if getattr(args, "json", False):
                print(json.dumps(res, ensure_ascii=False, indent=2))
            else:
                print(f"[PinPilot] 未找到存档：{repro_id}", file=sys.stderr)
            return 2
        env = read_env(run.id)
        status = "ok" if env else "unverified"
        cmd = (env or {}).get("repro_command") or envfp.repro_command(run.meta)
        note = ("环境指纹已记录（仅记录不保证跨机等价；跨机复现需同工具链版本与同实物板）"
                if env else "旧存档无 env.json：环境指纹未记录，复现命令由 meta 推导，不保证等价")
        res = {"schema_version": "1", "run_id": run.id, "status": status,
               "repro_command": cmd, "env": env, "note": note}
        if getattr(args, "json", False):
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            print(f"[PinPilot] 存档 runs/{run.id} 环境指纹：{'已记录' if env else '未记录（旧存档）'}")
            if env:
                print(f"  {envfp.summary_line(env)}")
            print(f"  复现命令：{cmd}")
            print(f"  （{note}）")
        return 0
    verify_id = getattr(args, "verify", "")
    if verify_id:
        res = verify_run(verify_id)
        if getattr(args, "json", False):
            print(json.dumps(res, ensure_ascii=False, indent=2))
        else:
            labels = {"ok": "OK（产物与 manifest 一致）",
                      "mismatch": "FAIL（哈希不匹配，产出物被改动）",
                      "missing": "FAIL（产物缺失）",
                      "unverified": "未校验（旧存档无 manifest.json，不做篡改判断）",
                      "not_found": "未找到存档"}
            print(f"[PinPilot] 存档 runs/{verify_id} 完整性：{labels.get(res['status'], res['status'])}；"
                  f"已校验 {res['checked']} 个产物")
            for n in res.get("mismatched") or []:
                print(f"  哈希不匹配: {n}")
            for n in res.get("missing") or []:
                print(f"  缺失: {n}")
        return {"ok": 0, "unverified": 0, "mismatch": 1, "missing": 1, "not_found": 2}.get(res["status"], 1)
    runs = list_runs(getattr(args, "limit", 20) or 20)
    if not runs:
        print("[PinPilot] 暂无运行存档。跑一次 `pinpilot run` 或打开 Web 控制台即可生成。")
        return 0
    s = summarize(runs)
    print(f"[PinPilot] 存档 {s['total']} 条：PASS {s['passed']} / FAIL {s['failed']}，"
          f"平均 {s['avg_duration']}s")
    print(f"  厂商：{', '.join(s['providers']) or '—'}    芯片：{', '.join(s['chips']) or '—'}")
    print()
    for r in runs:
        ok = "—" if r.get("ok") is None else ("PASS" if r["ok"] else "FAIL")
        print(f"  {str(r.get('created_at') or '')[:19]:<19}  {str(r.get('chip') or '—'):<8}"
              f"{str(r.get('provider') or '—'):<13}{ok:<5}"
              f"{float(r.get('duration') or 0):>6.1f}s  runs/{r.get('id')}")
    target = getattr(args, "open", "")
    if target:
        run = Run.load(target)
        if not run:
            print(f"\n[PinPilot] 未找到存档：{target}", file=sys.stderr)
            return 2
        print(f"\n[PinPilot] 存档目录：{run.dir}")
        for name in run.meta.get("artifacts") or []:
            print(f"  - {name}")
        print("\n[PinPilot] 时间线：")
        for st in run.meta.get("stages") or []:
            err = ("；".join(st.get("errors") or []))[:70]
            sec = st.get("seconds")
            sec_txt = f"{sec:6.2f}s" if isinstance(sec, (int, float)) else "     —"
            line = (f"  {str(st.get('at') or '')[11:19]}  {str(st.get('name') or ''):<10}"
                    f"{str(st.get('status') or ''):<8}{sec_txt}  {(st.get('detail') or '')[:50]}")
            print(line + (("  " + err) if err else ""))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="pinpilot", description="PinPilot 嵌入式开发 AI 助手")
    sub = p.add_subparsers(dest="cmd")

    def common(sp):
        sp.add_argument("--project", help="EDA 工程路径（.eprj/.eprj2/.eprj3/.elib，真实 EDA 接入）")
        sp.add_argument("--netlist", help="已导出的网表 JSON（dry-run/fixtures）")
        sp.add_argument("--chip", help="芯片型号，如 esp32s3；不填则自动识别")
        sp.add_argument("--dry-run", action="store_true",
                        help="软件模式：跳过编译/串口等硬件在环环节")

    sp_parse = sub.add_parser("parse", help="导出并解析网表")
    common(sp_parse)
    sp_parse.add_argument("--out", default="pinmux.csv")
    sp_parse.set_defaults(func=cmd_parse)

    sp_gen = sub.add_parser("generate", help="生成固件代码")
    common(sp_gen)
    sp_gen.add_argument("--model", default="deepseek")
    sp_gen.add_argument("--goal", default="根据引脚复用表生成外设驱动")
    sp_gen.add_argument("--out", default="generated.ino")
    sp_gen.set_defaults(func=cmd_generate)

    sp_viz = sub.add_parser("viz", help="生成引脚映射可视化图（单文件 HTML）")
    common(sp_viz)
    sp_viz.add_argument("--out", default="pinmap.html")
    sp_viz.set_defaults(func=cmd_viz)

    sp_rep = sub.add_parser("report", help="生成硬件在环体检报告（单文件 HTML）")
    common(sp_rep)
    sp_rep.add_argument("--code", required=True, help="待验证的固件代码文件（.ino）")
    sp_rep.add_argument("--port", help="串口，如 COM5；不填则跳过烧录与串口环节")
    sp_rep.add_argument("--tag", default="GPIO", help="期望的串口验证标记关键字")
    sp_rep.add_argument("--out", default="report.html")
    sp_rep.add_argument("--timeout", type=float, default=None, help="长任务总超时秒数（超时记 E_JOB_TIMEOUT 并释放锁）")
    sp_rep.set_defaults(func=cmd_report)

    sp_srv = sub.add_parser("serve", help="启动本地 Web 控制台（浏览器操作全流程）")
    sp_srv.add_argument("--host", default="127.0.0.1", help="只建议用回环地址")
    sp_srv.add_argument("--port", type=int, default=8770)
    sp_srv.set_defaults(func=cmd_serve)

    from . import datasheet as _ds
    sp_adv = sub.add_parser("advise", help="引脚冲突自动整改建议（给出替代脚，可选生成修正副本）")
    sp_adv.add_argument("--netlist", required=True, help="网表 JSON（或 Protel2 文本网表）")
    sp_adv.add_argument("--chip", required=True, choices=_ds.available(), help="芯片型号")
    sp_adv.add_argument("--apply", action="store_true",
                        help="按首推候选生成修正副本（不覆盖原网表）")
    sp_adv.add_argument("--out", help="输出路径：--apply 时为修正网表 JSON，否则为建议报告 JSON")
    sp_adv.add_argument("--verify", action="store_true",
                        help="追加网表级静态复验（仅静态，未编译未上板）")
    sp_adv.add_argument("--record", action="store_true",
                        help="把建议与复验结果写入新 run 的 advice.json 存档")
    sp_adv.set_defaults(func=cmd_advise)

    sp_diff = sub.add_parser("diff", help="网表 / 引脚表 Diff 与影响分析（是否需要重生成/复验）")
    sp_diff.add_argument("--old", required=True, help="旧网表 JSON（或 Protel2 文本网表 / 已解析 JSON）")
    sp_diff.add_argument("--new", required=True, help="新网表 JSON（或 Protel2 文本网表 / 已解析 JSON）")
    sp_diff.add_argument("--chip-old", default=None, help="旧网表芯片型号，缺省自动识别")
    sp_diff.add_argument("--chip-new", default=None, help="新网表芯片型号，缺省自动识别")
    sp_diff.add_argument("--json", action="store_true", help="输出完整 JSON（含 schema_version）")
    sp_diff.add_argument("--html", help="写单文件 HTML 影响报告（内联 CSS，无外链）")
    sp_diff.set_defaults(func=cmd_diff)

    sp_audit = sub.add_parser("audit", help="凭据/敏感信息只读扫描（脱敏审计，不修改文件）")
    sp_audit.add_argument("--paths", nargs="+", default=["docs"],
                          help="要扫描的文件或目录，可多个（默认 docs）")
    sp_audit.add_argument("--json", action="store_true",
                          help="输出完整 JSON（schema_version=1，命中仅含脱敏行）")
    sp_audit.set_defaults(func=cmd_audit)

    sp_env = sub.add_parser("env", help="打印运行环境指纹与复现边界（不输出任何 Key 值）")
    sp_env.add_argument("--json", action="store_true",
                        help="输出完整 JSON（schema_version=1）")
    sp_env.set_defaults(func=cmd_env)

    sp_diag = sub.add_parser("diagnostics", help="统一诊断码字典（CLI/API/MCP/报告一致）")
    sp_diag.add_argument("--code", default="", help="查单条诊断码，如 E_INPUT_MISSING")
    sp_diag.add_argument("--json", action="store_true",
                         help="输出完整 JSON（schema_version=1）")
    sp_diag.set_defaults(func=cmd_diagnostics)

    sp_pin = sub.add_parser("pins", help="查芯片手册：引脚能力 / 按需求找脚")
    sp_pin.add_argument("--chip", default="", help="芯片型号；留空列出已收录芯片")
    sp_pin.add_argument("--pin", default="", help="查单颗脚，如 GPIO43")
    sp_pin.add_argument("--need", default="", help="按能力找脚：adc / adc1 / adc2 / dac / touch / input_only")
    sp_pin.set_defaults(func=cmd_pins)

    sp_fix = sub.add_parser("fix", help="验证不通过时带结构化错误回灌，自动修复并重验")
    sp_fix.add_argument("--netlist", help="Protel2 网表文件")
    sp_fix.add_argument("--project", help="嘉立创 EDA 工程（.eprj2/.eprj3），自动导出网表")
    sp_fix.add_argument("--chip", default=None, help="芯片型号，缺省自动识别")
    sp_fix.add_argument("--code", required=True, help="待修复的固件文件（会被原地改写为修复结果）")
    sp_fix.add_argument("--model", default="deepseek", help="deepseek/qwen/zhipu/moonshot/siliconflow/minimax/claude")
    sp_fix.add_argument("--port", default=None, help="串口，如 COM5；不传则只验到编译")
    sp_fix.add_argument("--tag", default=None, help="期望的 PINPilot_OK 后缀，缺省按芯片")
    sp_fix.add_argument("--rounds", type=int, default=2, help="最多修复轮数，默认 2")
    sp_fix.add_argument("--timeout", type=float, default=None, help="长任务总超时秒数（超时记 E_JOB_TIMEOUT）")
    sp_fix.set_defaults(func=cmd_fix)

    sp_run = sub.add_parser("run", help="端到端闭环")
    common(sp_run)
    sp_run.add_argument("--model", default="deepseek")
    sp_run.add_argument("--goal", default="根据引脚复用表生成外设驱动，并打印 PINPilot_OK 验证标记")
    sp_run.add_argument("--port", help="串口，如 COM3 / /dev/ttyUSB0")
    sp_run.add_argument("--retries", type=int, default=2)
    sp_run.add_argument("--timeout", type=float, default=None, help="长任务总超时秒数（超时/取消写入存档并释放锁）")
    sp_run.set_defaults(func=cmd_run)

    sp_runs = sub.add_parser("runs", help="列出运行存档（回溯每次生成/验证的输入、产物与结论）")
    sp_runs.add_argument("--limit", type=int, default=20, help="最多列多少条，默认 20")
    sp_runs.add_argument("--open", default="", help="展开某次存档：目录、产物清单、阶段时间线")
    sp_runs.add_argument("--verify", default="",
                         help="校验某次存档完整性（sha256 manifest）：ok / mismatch / missing / unverified")
    sp_runs.add_argument("--repro", default="",
                         help="打印某次存档的环境指纹与可复现命令（旧存档标 unverified）")
    sp_runs.add_argument("--json", action="store_true", help="配合 --verify / --repro 输出 JSON")
    sp_runs.set_defaults(func=cmd_runs)

    sp_rep2 = sub.add_parser("reproduce", help="主口径一键复现索引（只读派生 13 项，缺证据即 FAIL）")
    sp_rep2.add_argument("--summary", action="store_true", help="打印 13 项主口径汇总（默认行为）")
    sp_rep2.add_argument("--root", default="", help="仓库根目录（默认取包所在仓库；便于从任意 cwd 调用）")
    sp_rep2.add_argument("--json", action="store_true", help="输出完整 JSON（schema_version=1）")
    sp_rep2.add_argument("--case", default="",
                         help="失败复现包：runs/ 存档 id 或 docs/report_*.json 关键词（如 case2_siliconflow）")
    sp_rep2.add_argument("--run", action="store_true",
                         help="一键跑：先查 python/arduino-cli/板包，缺即 SKIPPED_ENV_MISSING（exit 3），不伪造结论")
    sp_rep2.add_argument("--replay", action="store_true",
                         help="实跑静态阶段并从产物派生 actual（只覆盖 static）")
    sp_rep2.add_argument("--actual-out", default="",
                         help="把实跑派生的 actual.json 写到指定路径")
    sp_rep2.add_argument("--fuzzy", action="store_true",
                         help="允许关键词搜索（默认只接受 manifest id 或报告路径）")
    sp_rep2.add_argument("--static", action="store_true",
                         help="配合 --case：只声明静态/编译可重放部分（板端阶段仍标需硬件）")
    sp_rep2.add_argument("--out", default="",
                         help="配合 --case：把包裹写到目录（case.json / netlist.json / code.ino / REPLAY.md）")
    sp_rep2.add_argument("--manifest", action="store_true",
                         help="打印显式索引（id → 证据 + sha256 + 预期失败阶段）")
    sp_rep2.add_argument("--write", action="store_true",
                         help="配合 --manifest：重写 pinpilot/casepack_manifest.json")
    sp_rep2.add_argument("--check", default="",
                         help="配合 --case：拿一次重放结果 JSON 实算对比（PASS/mismatch/rulepack_mismatch/unverified）")
    sp_rep2.add_argument("--matrix", action="store_true",
                         help="打印 13 个失败样本 × 五态判定矩阵（逐样本静态实跑派生，不碰硬件）")
    sp_rep2.add_argument("--matrix-out", default="",
                         help="配合 --matrix：把矩阵写成 Markdown（如 docs/casepack_matrix.md）")
    sp_rep2.set_defaults(func=cmd_reproduce)

    sp_rp = sub.add_parser("rulepack", help="规则包版本化：version / diff / --archive 存档绑定")
    sp_rp.add_argument("action", nargs="?", default="version", choices=["version", "diff"],
                       help="version（默认）或 diff --from A --to B")
    sp_rp.add_argument("--version", action="store_true", help="打印当前规则包 hash 与快照同步状态（默认行为）")
    sp_rp.add_argument("--archive", default="", help="检查某次存档绑定的 rulepack_hash：ok/drift/unverified")
    sp_rp.add_argument("--from", dest="diff_from", default="", help="diff 旧版本：current / hash / 快照 JSON 路径")
    sp_rp.add_argument("--to", dest="diff_to", default="", help="diff 新版本：current / hash / 快照 JSON 路径")
    sp_rp.add_argument("--json", action="store_true", help="输出完整 JSON（schema_version=1）")
    sp_rp.set_defaults(func=cmd_rulepack)

    return p


def main() -> int:
    parser = build_parser()
    args = parser.parse_args()
    if not getattr(args, "cmd", None):
        parser.print_help()
        return 0
    try:
        return args.func(args)
    except EDABridgeError as exc:
        print(f"[PinPilot] 错误: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
