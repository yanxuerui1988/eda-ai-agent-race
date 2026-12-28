# -*- coding: utf-8 -*-
"""凭据/敏感信息只读扫描（pinpilot/audit.py）与 CLI audit 回归。

注意：样例密钥一律运行时拼接，源码里不出现任何完整密钥形态字符串。
"""

from __future__ import annotations

import json
from pathlib import Path

from pinpilot import audit
from pinpilot.cli import build_parser, cmd_audit

ROOT = Path(__file__).resolve().parent.parent


def _s(*parts):
    return "".join(parts)


# (kind, 含明文凭据的一行文本, 明文值)
SAMPLES = [
    ("deepseek_key", "key = " + _s("sk-", "a1b2c3d4e5f6g7h8i9j0k1l2"), _s("sk-", "a1b2c3d4e5f6g7h8i9j0k1l2")),
    ("github_token", "gh = " + _s("ghp_", "A1b2C3d4E5f6G7h8I9j0K1l2M3n4"), _s("ghp_", "A1b2C3d4E5f6G7h8I9j0K1l2M3n4")),
    ("aws_access_key", "aws = " + _s("AKIA", "Q7XK9M2P4R6T8V0W"), _s("AKIA", "Q7XK9M2P4R6T8V0W")),
    ("aliyun_access_key", "ali = " + _s("LTAI", "5tAbCdEfGhIjKlMn"), _s("LTAI", "5tAbCdEfGhIjKlMn")),
    ("private_key", _s("-----BEGIN ", "RSA PRIVATE KEY-----"), _s("-----BEGIN ", "RSA PRIVATE KEY-----")),
    ("bearer_token", "Authorization: " + _s("Bearer ", "AbCdEfGhIjKlMnOpQrStUvWx"), _s("Bearer ", "AbCdEfGhIjKlMnOpQrStUvWx")),
    ("generic_secret", 'api_key = "' + _s("Zx9Yw8Vu7Ts6Rq5Po4Nm3Lk2") + '"', _s("Zx9Yw8Vu7Ts6Rq5Po4Nm3Lk2")),
    ("wifi_password", "wifi_password: " + _s("MyHomePass2026"), _s("MyHomePass2026")),
    ("wifi_ssid", "SSID: " + _s("MyHomeWiFi2026"), _s("MyHomeWiFi2026")),
    ("url_basic_auth", "https://admin:" + _s("S3cretPass") + "@192.168.1.1/", _s("S3cretPass")),
]


def test_ten_leak_kinds_all_detected_and_redacted():
    for kind, line, raw in SAMPLES:
        findings = audit.scan_text(line, "sample.txt")
        kinds = {f["kind"] for f in findings}
        assert kind in kinds, f"{kind} 未命中: {findings}"
        dumped = json.dumps(findings, ensure_ascii=False)
        assert raw not in dumped, f"{kind} 原始值泄露进结果: {dumped}"
        assert any("***" in f["redacted"] for f in findings if f["kind"] == kind)


def test_clean_text_no_findings():
    clean = "void setup() { Serial.begin(115200); }\nPINPILOT_OK\nIP: 192.168.1.4\n"
    assert audit.scan_text(clean, "clean.ino") == []


def test_placeholders_env_and_code_not_flagged():
    text = "\n".join([
        'api_key = os.getenv("DEEPSEEK_API_KEY")',
        "api_key = your_api_key_here",
        "sk-***",
        "占位示例：wifi_password: xxx",
        "def f(ssid: str, password: str):",
        "String ssid = line.trim();",
        "Authorization: Bearer <token>",
    ])
    assert audit.scan_text(text, "notes.md") == []


def test_scan_paths_is_read_only(tmp_path):
    p = tmp_path / "leak.txt"
    content = "key = " + _s("sk-", "q1w2e3r4t5y6u7i8o9p0a1s2")
    p.write_text(content, encoding="utf-8")
    before = p.read_bytes()
    res = audit.scan_paths([str(tmp_path)])
    assert res["passed"] is False
    assert res["schema_version"] == "1"
    assert p.read_bytes() == before
    assert res["finding_count"] >= 1
    assert res["counts"].get("deepseek_key") == 1


def test_binary_file_skipped(tmp_path):
    (tmp_path / "blob.bin").write_bytes(b"\x00\x01sk-" + b"A" * 30)
    res = audit.scan_paths([str(tmp_path)])
    assert res["passed"] is True
    assert res["skipped_binary"] == 1


def test_cli_audit_json_and_exit_codes(tmp_path, capsys):
    clean = tmp_path / "clean"
    clean.mkdir()
    (clean / "ok.txt").write_text("nothing secret here", encoding="utf-8")
    args = build_parser().parse_args(["audit", "--paths", str(clean), "--json"])
    assert cmd_audit(args) == 0
    out = json.loads(capsys.readouterr().out)
    assert out["schema_version"] == "1" and out["passed"] is True

    dirty = tmp_path / "dirty"
    dirty.mkdir()
    (dirty / "leak.py").write_text(
        'password = "' + _s("Zx9Yw8Vu7Ts6Rq5Po4Nm3Lk2") + '"\n', encoding="utf-8")
    args2 = build_parser().parse_args(["audit", "--paths", str(dirty), "--json"])
    assert cmd_audit(args2) == 1
    out2 = json.loads(capsys.readouterr().out)
    assert out2["passed"] is False
    assert out2["counts"].get("generic_secret") == 1
    assert "Zx9Yw8Vu7Ts6Rq5Po4Nm3Lk2" not in json.dumps(out2)


def test_cli_audit_missing_path_exit_2(tmp_path, capsys):
    args = build_parser().parse_args(["audit", "--paths", str(tmp_path / "nope")])
    assert cmd_audit(args) == 2
    assert "路径不存在" in capsys.readouterr().err


def test_repo_docs_scan_passes():
    res = audit.scan_paths([str(ROOT / "docs"), str(ROOT / "README.md")])
    assert res["passed"] is True, res["findings"][:5]
    assert res["scanned_files"] > 10


def test_redact_text_masks_values():
    raw = "api_key = " + _s("Zx9Yw8Vu7Ts6Rq5Po4Nm3Lk2")
    red = audit.redact_text(raw)
    assert "Zx9Yw8Vu7Ts6Rq5Po4Nm3Lk2" not in red
    assert "***" in red


def test_scan_paths_tolerates_cross_drive_relpath_error(tmp_path, monkeypatch):
    """Windows 下仓库在 D:、临时目录在 C: 时 os.path.relpath 会抛 ValueError，扫描不应崩溃。"""
    (tmp_path / "ok.txt").write_text("nothing secret here", encoding="utf-8")

    def _boom(path, start=None):
        raise ValueError("path is on mount 'C:', start on mount 'D:'")

    monkeypatch.setattr(audit.os.path, "relpath", _boom)
    res = audit.scan_paths([str(tmp_path)])
    assert res["passed"] is True
    assert res["scanned_files"] == 1
    assert res["findings"] == []