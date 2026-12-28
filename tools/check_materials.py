# -*- coding: utf-8 -*-
"""tools/check_materials.py — 参赛材料一致性自检（离线、确定性，不调模型、不接板子）。

为什么有它：
    材料一多（README / 统一数字口径表 / 提交材料清单 / 目标验收表 / docs/*.json / 规则库.md），
    最容易出的事故是「文档里的数字和 JSON 证据对不上」「引用的证据文件不存在」「规则库文档与
    rules.py 漂移」。本脚本把这几件事变成一条命令、可进 CI 的硬检查。

用法：
    python tools/check_materials.py          # 全部检查；任一失败退出码 1
    python tools/check_materials.py -v       # 同时打印每个失败项的明细

检查项（每项一个 check_* 函数，tests/test_materials_consistency.py 直接复用）：
    1. evidence_files            文档里反引号引用的仓库文件是否存在（支持 {a,b} 与 * 通配）
    2. equiv_numbers             provider_equiv.json → 11/15、3/10 与 README / 口径表一致
    3. compile_numbers           compile_case{1,2,3}.json → 各 4/5，且编译失败组 ⊂ 静态失败组
    4. rules_doc                 docs/规则库.md 与 pinpilot/rules.py 渲染结果一致、条数口径一致
    5. no_secret_like            工作树里不得出现明文令牌（判定复用 tools/check_secrets.py）
    6. readme_numbering          README「评审 3 分钟路径」编号连续不重复
    7. guard_mcp_evidence        guard_evidence.txt 3/3、mcp_smoke.txt 10 步 / 5 工具 与文档口径一致
    8. locked_numbers            只读断言冻结口径（34/11-15/3-10/12-15/9-4/3-3）未漂移
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

MD_FILES = ["README.md", "目标验收表.md"] + [
    os.path.join("docs", n) for n in
    ("统一数字口径表.md", "提交材料清单.md", "立项完成情况简述.md", "表单字段彩排清单.md",
     "真机实测记录.md", "模型实测记录.md", "传播版发布文案.md", "发布文案_EDA画板实测版.md")
]
TOP_DIRS = ("docs/", "tests/", "tools/", "samples/", "hil/", "pinpilot/", "generated_")
PATH_TOKEN = re.compile(r"`([^`\n]+?\.[A-Za-z0-9]+)`")


def _read(rel: str) -> str:
    with open(os.path.join(ROOT, rel), encoding="utf-8") as fh:
        return fh.read()


def _git_ls_files() -> set:
    """稀疏检出（部分克隆）时工作区可能少几个大文件，但 git 索引里仍能查到它们。"""
    try:
        out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True,
                             timeout=30)
        if out.returncode == 0:
            return {p for p in out.stdout.decode("utf-8", "replace").split("\0") if p}
    except Exception:
        pass
    return set()


def _expand_braces(token: str) -> list:
    m = re.search(r"\{([^{}]+)\}", token)
    if not m:
        return [token]
    out = []
    for alt in m.group(1).split(","):
        out += _expand_braces(token[:m.start()] + alt + token[m.end():])
    return out


def _path_exists(path: str, tracked: set) -> bool:
    if path in tracked:
        return True
    return os.path.exists(os.path.join(ROOT, path))


def check_evidence_files() -> list:
    """文档里反引号引用的仓库路径必须存在。只查明显是仓库内路径的（顶层目录/根文件）。

    跳过两类非「仓库文件」的引用：
      · 占位符（含 provider / vendor / chip 等模板词，如 generated_case2_{provider}.ino）；
      · 同一行已注明「不入库」的内部稿（如办公机本机的 docs/项目报告书.md）。
    """
    import glob
    tracked = _git_ls_files()
    bad, checked = [], 0
    for rel in MD_FILES:
        p = os.path.join(ROOT, rel)
        if not os.path.exists(p):
            continue
        for lineno, line in enumerate(_read(rel).splitlines(), 1):
            if "不入库" in line:
                continue
            for tok in PATH_TOKEN.findall(line):
                tok = tok.strip()
                if not tok.startswith(TOP_DIRS):
                    continue
                if any(x in tok for x in ("…", "<", ">", " ", "=", "|", "：", ":")):
                    continue
                for cand in _expand_braces(tok):
                    if any(w in cand for w in ("provider", "vendor", "_chip")):
                        continue
                    checked += 1
                    if "*" in cand:
                        if not glob.glob(os.path.join(ROOT, cand)):
                            bad.append(f"{rel}:{lineno} → {cand}")
                        continue
                    if not _path_exists(cand, tracked):
                        bad.append(f"{rel}:{lineno} → {cand}")
    return [{"name": "evidence_files", "ok": not bad,
             "detail": f"检查 {checked} 条引用" + ("" if not bad else "；缺失: " + "; ".join(bad[:8]))}]


def equiv_numbers() -> dict:
    """从 provider_equiv.json 现算：静态复评通过数、目标脚采用数。"""
    data = json.loads(_read(os.path.join("docs", "provider_equiv.json")))
    passed = total = 0
    failed = []
    goal_groups = goal_hit = 0
    for case, c in data["cases"].items():
        for prov, r in c["providers"].items():
            total += 1
            if r.get("static_ok"):
                passed += 1
            else:
                failed.append(f"{prov} {case}")
            if r.get("goal_pins"):
                goal_groups += 1
                if r.get("goal_covered"):
                    goal_hit += 1
    return {"passed": passed, "total": total, "failed": sorted(failed),
            "goal_hit": goal_hit, "goal_groups": goal_groups}


def check_equiv_numbers() -> list:
    n = equiv_numbers()
    readme, sheet = _read("README.md"), _read(os.path.join("docs", "统一数字口径表.md"))
    res = [{"name": "equiv_numbers", "ok": (n["passed"], n["total"]) == (11, 15) and (n["goal_hit"], n["goal_groups"]) == (3, 10),
            "detail": f"静态复评 {n['passed']}/{n['total']}，失败 {n['failed']}；目标脚采用 {n['goal_hit']}/{n['goal_groups']}"}]
    want_readme = [f"**{n['passed']}/{n['total']}**", f"**{n['goal_hit']}/{n['goal_groups']}**"]
    want_sheet = [f"**{n['passed']}/{n['total']} PASS**", f"**{n['goal_hit']}/{n['goal_groups']} 组**"]
    res.append({"name": "equiv_numbers.docs", "ok": all(w in readme for w in want_readme) and all(w in sheet for w in want_sheet),
                "detail": f"README 需含 {want_readme}；口径表需含 {want_sheet}"})
    return res


def compile_numbers() -> dict:
    """从 compile_case{1,2,3}.json 现算真实编译通过数；并核对编译失败组是否都被静态提前判失败。"""
    out = {}
    for case in ("case1", "case2", "case3"):
        fp = os.path.join("docs", f"compile_{case}.json")
        if not os.path.exists(os.path.join(ROOT, fp)):
            out[case] = None
            continue
        d = json.loads(_read(fp))
        ok = sum(1 for v in d["providers"].values() if v.get("ok"))
        fail = sorted(p for p, v in d["providers"].items() if not v.get("ok"))
        out[case] = {"ok": ok, "total": len(d["providers"]), "fail": fail,
                     "fqbn": d.get("fqbn", ""),
                     "flash": sorted(v["flash_bytes"] for v in d["providers"].values() if v.get("flash_bytes"))}
    return out


def check_compile_numbers() -> list:
    comp = compile_numbers()
    res = []
    missing = [c for c, v in comp.items() if v is None]
    res.append({"name": "compile_numbers", "ok": not missing,
                "detail": "缺 compile json: " + ", ".join(missing) if missing else
                "; ".join(f"{c} {v['ok']}/{v['total']} fail={v['fail']}" for c, v in comp.items())})
    if missing:
        return res
    readme, sheet, checklist = _read("README.md"), _read(os.path.join("docs", "统一数字口径表.md")), _read(os.path.join("docs", "提交材料清单.md"))

    def has_claim(text: str, case: str, ok: int, total: int) -> bool:
        # 允许加粗与中间夹注（如「case1 用 esp32:esp32:esp32s3（…）**4/5** 通过」），
        # 但要求数对出现在同一行、case 名之后 100 个字符内。
        return re.search(rf"{case}[^\n]{{0,100}}?(?<![\d/]){ok}/{total}(?![\d/])", text) is not None

    missing = []
    for c, v in comp.items():
        for label, text in (("README", readme), ("统一数字口径表", sheet), ("提交材料清单", checklist)):
            if not has_claim(text, c, v["ok"], v["total"]):
                missing.append(f"{label} 未写 {c} {v['ok']}/{v['total']}")
    res.append({"name": "compile_numbers.docs", "ok": not missing,
                "detail": "README / 口径表 / 提交材料清单 均写明三案例编译通过数" if not missing else "；".join(missing)})
    # 交差印证：编译失败组必须都已被静态规则提前判负
    n = equiv_numbers()
    static_failed = set(n["failed"])            # 形如 "qwen case1"
    compile_failed = {f"{p} {c}" for c, v in comp.items() for p in v["fail"]}
    res.append({"name": "compile_numbers.cross", "ok": compile_failed <= static_failed,
                "detail": f"编译失败 {sorted(compile_failed)} ⊆ 静态失败 {sorted(static_failed)} = {compile_failed <= static_failed}"})
    return res


def check_rules_doc() -> list:
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    import make_rules_doc  # noqa: E402
    from pinpilot import rules  # noqa: E402
    want = make_rules_doc.render().replace("\r\n", "\n")
    cur = _read(os.path.join("docs", "规则库.md")).replace("\r\n", "\n")
    cat = rules.catalog()
    n_err = sum(1 for c in cat if c["level"] == "error")
    n_warn = sum(1 for c in cat if c["level"] == "warn")
    readme = _read("README.md")
    res = [{"name": "rules_doc", "ok": cur == want,
            "detail": f"docs/规则库.md 与 rules.py 渲染一致={cur == want}（{len(cat)} 条：error {n_err} / warn {n_warn}）"}]
    res.append({"name": "rules_doc.count", "ok": (f"{len(cat)} 条" in readme) and (f"{n_err} 条阻断" in readme or f"{n_err} 阻断" in readme),
                "detail": f"README 需声明 {len(cat)} 条（error {n_err} 阻断 / warn {n_warn} 提示）"})
    return res


def check_no_secret_like() -> list:
    """工作树不得出现明文令牌；判定（含占位符放行）复用 tools/check_secrets.py，避免两套规则打架。"""
    tools_dir = os.path.join(ROOT, "tools")
    if tools_dir not in sys.path:
        sys.path.insert(0, tools_dir)
    import check_secrets  # noqa: E402  （同目录工具，按路径导入）

    hits = []
    for dirpath, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = [d for d in dirnames if d not in (".git", "__pycache__", "runs", ".pytest_cache")]
        for fn in filenames:
            if not fn.lower().endswith((".md", ".py", ".json", ".txt", ".log", ".html", ".ino", ".yml", ".yaml", ".csv", ".net")):
                continue
            p = os.path.join(dirpath, fn)
            try:
                with open(p, encoding="utf-8", errors="ignore") as fh:
                    for i, line in enumerate(fh, 1):
                        if check_secrets.find_tokens(line):
                            hits.append(f"{os.path.relpath(p, ROOT)}:{i}")
                            break
            except OSError:
                pass
    return [{"name": "no_secret_like", "ok": not hits,
             "detail": "工作树无明文令牌（含 sk- / gh*_ / AIza / xox / AKID，占位符放行）" if not hits
                       else "命中: " + "; ".join(hits[:8])}]


def check_readme_numbering() -> list:
    lines = _read("README.md").splitlines()
    nums = []
    try:
        i = next(k for k, l in enumerate(lines) if l.strip().startswith("## 评审 3 分钟路径")) + 1
    except StopIteration:
        return [{"name": "readme_numbering", "ok": False, "detail": "README 缺「评审 3 分钟路径」小节"}]
    while i < len(lines) and not lines[i].startswith("## "):
        m = re.match(r"^(\d+)\.\s", lines[i])
        if m:
            nums.append(int(m.group(1)))
        elif lines[i].startswith("只想看") or lines[i].startswith("### "):
            break
        i += 1
    ok = bool(nums) and nums == list(range(1, len(nums) + 1))
    return [{"name": "readme_numbering", "ok": ok, "detail": f"编号序列 {nums}（应为 1..{len(nums)}）"}]


def check_guard_mcp_evidence() -> list:
    guard = _read(os.path.join("docs", "guard_evidence.txt"))
    mcp = _read(os.path.join("docs", "mcp_smoke.txt"))
    steps = re.findall(r"^\[\d+\]", mcp, flags=re.M)
    tools = re.search(r"tools/list → (\d+) 个工具：(.+)", mcp)
    return [
        {"name": "guard_evidence", "ok": "3/3 符合预期" in guard,
         "detail": "docs/guard_evidence.txt 结论 3/3 符合预期"},
        {"name": "mcp_smoke", "ok": len(steps) == 10 and bool(tools) and tools.group(1) == "5",
         "detail": f"mcp_smoke.txt 记录步骤 {len(steps)} 个、tools/list 工具数 {tools.group(1) if tools else '?'}"},
    ]


# 冻结口径：只许核对，不许上调（11/15、3/10、12/15、34、10/5、3/3）
LOCKED_PHRASES = (
    "规则 34 条（error 19 阻断 / warn 15 提示）",
    "现行静态复评 11/15",
    "目标脚 3/10",
    "编译 case1/case2/case3 各 4/5（合计 12/15）",
    "MCP 10 步 / 5 工具",
    "guard 3/3",
)


def check_locked_numbers() -> list:
    """只读断言冻结口径未被漂移（文档措辞 + 规则库 + provider_equiv.json 现算）。"""
    readme, sheet = _read("README.md"), _read(os.path.join("docs", "统一数字口径表.md"))
    missing = []
    for label, text in (("README", readme), ("统一数字口径表", sheet)):
        for phrase in LOCKED_PHRASES:
            if phrase not in text:
                missing.append(f"{label} 缺「{phrase}」")
    from pinpilot import rules
    cat = rules.catalog()
    n_err = sum(1 for c in cat if c["level"] == "error")
    n_warn = sum(1 for c in cat if c["level"] == "warn")
    rules_ok = (len(cat), n_err, n_warn) == (34, 19, 15)
    n = equiv_numbers()
    equiv_ok = ((n["passed"], n["total"]) == (11, 15)
                and (n["goal_hit"], n["goal_groups"]) == (3, 10))
    ok = not missing and rules_ok and equiv_ok
    detail = (f"文档冻结口径 {len(LOCKED_PHRASES)} 项齐全；规则库 {len(cat)} 条"
              f"（error {n_err} / warn {n_warn}）；equiv 现算 {n['passed']}/{n['total']} "
              f"与 {n['goal_hit']}/{n['goal_groups']}"
              + ("" if ok else f"；漂移: {missing}"))
    return [{"name": "locked_numbers", "ok": ok, "detail": detail}]


ALL_CHECKS = [check_evidence_files, check_equiv_numbers, check_compile_numbers, check_rules_doc,
              check_no_secret_like, check_readme_numbering, check_guard_mcp_evidence,
              check_locked_numbers]


def run_all() -> list:
    results = []
    for fn in ALL_CHECKS:
        results += fn()
    return results


def main() -> int:
    try:                                   # Windows 控制台/CI 默认 cp1252，打印中文会抛 UnicodeEncodeError
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass
    verbose = "-v" in sys.argv[1:]
    results = run_all()
    bad = [r for r in results if not r["ok"]]
    for r in results:
        mark = "PASS" if r["ok"] else "FAIL"
        print(f"[{mark}] {r['name']:24} {r['detail'] if (verbose or not r['ok']) else ''}".rstrip())
    print(f"\n{len(results) - len(bad)}/{len(results)} 项通过")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())