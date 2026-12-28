# -*- coding: utf-8 -*-
"""网表 / 引脚表 Diff 与影响分析（pinpilot/diff.py）离线回归。"""

from __future__ import annotations

import json

from pinpilot import diff
from pinpilot.cli import build_parser
from pinpilot.netlist_parser import NetlistParser
from tests.test_advisor import _netlist


def test_schema_version_and_no_change():
    nl = _netlist("esp32s3", [("NET_LED", "GPIO2"), ("NET_KEY", "GPIO4")])
    d = diff.diff_netlists(nl, json.loads(json.dumps(nl)))
    assert d["schema_version"] == "1"
    assert d["chip_old"] == d["chip_new"] == "esp32s3"
    assert not d["chip_changed"] and not d["changed"]
    assert not d["need_regenerate"] and not d["need_reverify"]
    assert all(not d[k] for k in ("pins_added", "pins_removed", "pins_changed",
                                  "nets_added", "nets_removed", "nets_changed",
                                  "new_violations", "resolved_violations"))
    assert "无变化" in d["summary"]


def test_pin_added():
    old = _netlist("esp32s3", [("NET_LED", "GPIO2")])
    new = _netlist("esp32s3", [("NET_LED", "GPIO2"), ("NET_KEY", "GPIO4")])
    d = diff.diff_netlists(old, new)
    assert d["pins_added"] == [{"pin": "GPIO4", "net": "NET_KEY"}]
    assert not d["pins_removed"] and not d["pins_changed"]
    assert d["nets_added"] == ["NET_KEY"]
    assert d["changed"] and d["need_regenerate"] and d["need_reverify"]


def test_pin_removed():
    old = _netlist("esp32s3", [("NET_LED", "GPIO2"), ("NET_KEY", "GPIO4")])
    new = _netlist("esp32s3", [("NET_LED", "GPIO2")])
    d = diff.diff_netlists(old, new)
    assert d["pins_removed"] == [{"pin": "GPIO4", "net": "NET_KEY"}]
    assert not d["pins_added"] and not d["pins_changed"]
    assert d["nets_removed"] == ["NET_KEY"]
    assert d["need_regenerate"]


def test_pin_reassigned_and_net_moved():
    # 同一脚换网络 → pins_changed
    old = _netlist("esp32s3", [("NET_LED", "GPIO2")])
    other = _netlist("esp32s3", [("NET_KEY", "GPIO2")])
    d = diff.diff_netlists(old, other)
    assert d["pins_changed"] == [{"pin": "GPIO2", "old_net": "NET_LED", "new_net": "NET_KEY"}]
    assert not d["pins_added"] and not d["pins_removed"]
    assert d["need_regenerate"] and d["need_reverify"]
    # 同一网络换脚 → nets_changed
    new = _netlist("esp32s3", [("NET_LED", "GPIO4")])
    d2 = diff.diff_netlists(old, new)
    assert d2["nets_changed"] == [{"net": "NET_LED", "old_pin": "GPIO2", "new_pin": "GPIO4"}]
    assert d2["pins_added"] == [{"pin": "GPIO4", "net": "NET_LED"}]
    assert d2["pins_removed"] == [{"pin": "GPIO2", "net": "NET_LED"}]
    assert d2["need_regenerate"] and d2["need_reverify"]


def test_chip_changed():
    old = _netlist("esp32", [("NET_LED", "GPIO2")])
    new = _netlist("esp32s3", [("NET_LED", "GPIO2")])
    d = diff.diff_netlists(old, new)
    assert d["chip_changed"] and d["chip_old"] == "esp32" and d["chip_new"] == "esp32s3"
    assert not d["changed"]  # pinmux 引脚表本身没变
    assert d["need_regenerate"] and d["need_reverify"]
    assert "芯片由 esp32 变为 esp32s3" in d["summary"]


def test_new_and_resolved_violations_with_related_rule_ids():
    old = _netlist("esp32s3", [("NET_LED", "GPIO43"), ("NET_KEY", "GPIO4")])
    new = _netlist("esp32s3", [("NET_LED", "GPIO2"), ("NET_KEY", "GPIO4")])
    d = diff.diff_netlists(old, new)
    assert [(v["pin"], v["kind"]) for v in d["resolved_violations"]] == [("43", "fixed_function")]
    assert not d["new_violations"]
    assert not d["related_rule_ids"]

    d2 = diff.diff_netlists(new, old)
    assert [(v["pin"], v["kind"]) for v in d2["new_violations"]] == [("43", "fixed_function")]
    assert "GPIO43:fixed_function" in d2["related_rule_ids"]
    ids = d2["related_rule_ids"]["GPIO43:fixed_function"]
    assert "C08" in ids and "N03" in ids and "N04" in ids
    assert len(ids) == len(set(ids))


def test_parsed_json_input_accepted():
    nl = _netlist("esp32s3", [("NET_LED", "GPIO2")])
    parsed = NetlistParser().parse(nl, "esp32s3")
    d = diff.diff_netlists(nl, parsed)
    assert not d["changed"] and d["chip_old"] == d["chip_new"] == "esp32s3"
    assert d["schema_version"] == "1"


def test_cli_diff_default_and_json(tmp_path):
    old = _netlist("esp32s3", [("NET_LED", "GPIO43")])
    new = _netlist("esp32s3", [("NET_LED", "GPIO2")])
    pa, pb = tmp_path / "old.json", tmp_path / "new.json"
    pa.write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8")
    pb.write_text(json.dumps(new, ensure_ascii=False), encoding="utf-8")
    parser = build_parser()

    args = parser.parse_args(["diff", "--old", str(pa), "--new", str(pb)])
    assert args.func(args) == 0

    args = parser.parse_args(["diff", "--old", str(pa), "--new", str(pb), "--json"])
    assert args.func(args) == 0


def test_cli_diff_html_artifact(tmp_path, capsys):
    old = _netlist("esp32s3", [("NET_LED", "GPIO43")])
    new = _netlist("esp32s3", [("NET_LED", "GPIO2")])
    pa, pb = tmp_path / "old.json", tmp_path / "new.json"
    pa.write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8")
    pb.write_text(json.dumps(new, ensure_ascii=False), encoding="utf-8")
    out = tmp_path / "impact.html"
    args = build_parser().parse_args(
        ["diff", "--old", str(pa), "--new", str(pb), "--html", str(out)])
    assert args.func(args) == 0
    doc = out.read_text(encoding="utf-8")
    assert "<!DOCTYPE html>" in doc and "<style>" in doc
    assert "http://" not in doc and "https://" not in doc  # 无外链
    assert "GPIO43" in doc and "GPIO2" in doc
    assert "需重新生成" in doc or "重新生成" in doc
    assert "关联规则" in doc
    assert "Diff 影响报告已写入" in capsys.readouterr().out


def test_cli_diff_chip_override(tmp_path, capsys):
    old = _netlist("esp32", [("NET_LED", "GPIO2")])
    new = _netlist("esp32", [("NET_LED", "GPIO2")])
    pa, pb = tmp_path / "a.json", tmp_path / "b.json"
    pa.write_text(json.dumps(old, ensure_ascii=False), encoding="utf-8")
    pb.write_text(json.dumps(new, ensure_ascii=False), encoding="utf-8")
    args = build_parser().parse_args(
        ["diff", "--old", str(pa), "--new", str(pb),
         "--chip-old", "esp32", "--chip-new", "esp32s3", "--json"])
    assert args.func(args) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["chip_changed"] and data["need_regenerate"]
