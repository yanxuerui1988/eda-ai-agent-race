# -*- coding: utf-8 -*-
"""参赛材料一致性自检（tools/check_materials.py）的离线回归。

守的是「文档数字 ↔ 证据 JSON ↔ 规则库 ↔ 文件引用」不漂移：
只要哪天改了规则库、重跑了编译 / 对照却没回填文档，或 README 里引用了不存在的证据文件，
这几条会在 `PINPILOT_MOCK=1 pytest tests -q` 里直接红。
"""

import importlib.util
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "check_materials.py")


def _load():
    spec = importlib.util.spec_from_file_location("check_materials", TOOL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_evidence_files_exist():
    res = _load().check_evidence_files()
    assert all(r["ok"] for r in res), res


def test_equiv_numbers_match_docs():
    res = _load().check_equiv_numbers()
    assert all(r["ok"] for r in res), res


def test_compile_numbers_match_docs_and_static():
    res = _load().check_compile_numbers()
    assert all(r["ok"] for r in res), res
    comp = _load().compile_numbers()
    assert set(comp) == {"case1", "case2", "case3"}
    assert all(v["total"] == 5 for v in comp.values())


def test_rules_doc_in_sync():
    res = _load().check_rules_doc()
    assert all(r["ok"] for r in res), res


def test_no_secret_like_string_in_tree():
    res = _load().check_no_secret_like()
    assert all(r["ok"] for r in res), res


def test_readme_review_path_numbering_contiguous():
    res = _load().check_readme_numbering()
    assert all(r["ok"] for r in res), res


def test_guard_and_mcp_evidence():
    res = _load().check_guard_mcp_evidence()
    assert all(r["ok"] for r in res), res


def test_locked_numbers():
    res = _load().check_locked_numbers()
    assert all(r["ok"] for r in res), res


def test_all_checks_pass_together():
    res = _load().run_all()
    bad = [r for r in res if not r["ok"]]
    assert not bad, bad