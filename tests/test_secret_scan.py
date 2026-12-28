"""tools/check_secrets.py 的离线回归（第二十五轮）

守门对象：2026-12-28 用 `git filter-repo` 清理过的旧 Key 事件。
这里全部用字符串拼接构造假令牌，测试文件本身不得出现明文令牌，
否则扫描器会把自己扫出来——这是本文件自证的第一条约束。
"""

import importlib.util
import os
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOOL = os.path.join(ROOT, "tools", "check_secrets.py")


def _load():
    spec = importlib.util.spec_from_file_location("check_secrets", TOOL)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _fake_sk():
    return "sk-" + "a1b2c3d4" * 4


def _fake_gh():
    return "ghp_" + "0123456789abcdef" * 2


def test_detects_openai_style_token():
    mod = _load()
    found = mod.find_tokens('DEEPSEEK_API_KEY = "{}"'.format(_fake_sk()), "cfg.py")
    assert len(found) == 1
    assert found[0]["type"] == "openai_style"
    assert found[0]["where"] == "cfg.py"


def test_detects_github_token():
    mod = _load()
    found = mod.find_tokens(_fake_gh(), "ci.sh")
    assert [item["type"] for item in found] == ["github_token"]


@pytest.mark.parametrize("text", [
    "sk-" + "x" * 40,
    "sk-" + "x" * 20,
    "sk-...",
    "sk-<your-key-here>",
    "REDACTED_OLD_DEEPSEEK_KEY",
    "export DEEPSEEK_API_KEY=sk-REDACTED",
])
def test_placeholder_tokens_are_allowed(text):
    mod = _load()
    assert mod.find_tokens(text, "doc.md") == []


def test_mask_never_returns_full_token():
    mod = _load()
    token = _fake_sk()
    masked = mod.mask(token)
    assert token not in masked
    assert token[:6] in masked
    assert token[-4:] in masked
    assert "len={}".format(len(token)) in masked


def test_clean_repo_worktree_has_no_token():
    mod = _load()
    findings = mod.scan_paths(ROOT)
    assert findings == [], "工作树出现明文令牌：{}".format(findings[:3])


@pytest.fixture()
def git_repo(tmp_path):
    if shutil.which("git") is None:
        pytest.skip("没有 git")
    repo = tmp_path / "repo"
    repo.mkdir()

    def run(*args):
        subprocess.run(["git", *args], cwd=str(repo), check=True,
                       capture_output=True)

    run("init", "-q")
    run("config", "user.email", "t@example.com")
    run("config", "user.name", "t")
    (repo / "notes.md").write_text("no secret here\n", encoding="utf-8")
    run("add", "notes.md")
    run("commit", "-q", "-m", "clean")
    (repo / "notes.md").write_text("KEY={}\n".format(_fake_sk()), encoding="utf-8")
    run("add", "notes.md")
    run("commit", "-q", "-m", "leak")
    (repo / "notes.md").write_text("KEY=REDACTED_OLD_DEEPSEEK_KEY\n", encoding="utf-8")
    run("add", "notes.md")
    run("commit", "-q", "-m", "clean again")
    return repo


def test_history_scan_catches_secret_removed_from_head(git_repo):
    mod = _load()
    assert mod.scan_paths(str(git_repo)) == []
    history = mod.scan_history(str(git_repo))
    assert len(history) >= 1
    assert all("len=" in item["masked"] for item in history)


def test_cli_exit_codes(git_repo, capsys):
    mod = _load()
    assert mod.main(["--root", str(git_repo)]) == 0
    assert mod.main(["--root", str(git_repo), "--history"]) == 1
    out = capsys.readouterr().out
    assert "PASS" in out and "FAIL" in out
    assert _fake_sk() not in out


# ---- 第二十六轮加固：按 DeepSeek 交叉评审补的四个真实绕过路径 ----

def test_split_literal_detected():
    """KEY = "sk-" + "a1b2..." 跨行拼接不能逃过扫描。"""
    mod = _load()
    text = 'DEEPSEEK_API_KEY = "sk-" +\n    "{}"\n'.format("a1b2c3d4" * 4)
    found = mod.find_tokens(text, "cfg.py")
    assert [item["type"] for item in found] == ["split_literal"]
    assert _fake_sk() not in found[0]["masked"]


@pytest.mark.parametrize("token", [
    "sk-REDACTED",
    "sk-REDACTED_OLD_DEEPSEEK_KEY",
    "sk-xxxxxxxxxxxxxxxxxxxx",
])
def test_anchored_placeholder_is_allowed(token):
    mod = _load()
    assert mod.find_tokens(token, "doc.md") == []


def test_placeholder_lookalike_still_hits():
    """占位符外观但尾部是长随机段：仍然命中（旧的"包含即放行"漏洞）。"""
    mod = _load()
    token = "sk-" + "e8a1" + "x" * 20
    assert [item["type"] for item in mod.find_tokens(token, "cfg.py")] == ["openai_style"]


def _git_repo_with(tmp_path, writer):
    repo = tmp_path / "repo2"
    repo.mkdir()

    def run(*args, data=None):
        subprocess.run(["git", *args], cwd=str(repo), check=True,
                       capture_output=True, input=data)

    run("init", "-q")
    run("config", "user.email", "t@example.com")
    run("config", "user.name", "t")
    writer(repo)
    run("add", "-A")
    run("commit", "-q", "-m", "only")
    return repo


def test_binary_blob_is_scanned(tmp_path):
    """二进制文件里的 Key 不能被 git grep -I 的文本判定跳过。"""
    if shutil.which("git") is None:
        pytest.skip("没有 git")

    def writer(repo):
        payload = b"\x00\x01\x02 KEY=" + _fake_sk().encode() + b"\x00\xff"
        (repo / "blob.bin").write_bytes(payload)

    repo = _git_repo_with(tmp_path, writer)
    mod = _load()
    history = mod.scan_history(str(repo))
    assert len(history) >= 1
    assert history[0]["type"] == "openai_style"


def test_backslash_continuation_split_detected():
    """反斜杠续行的拼接（WorkBuddy 实测旧版 0 命中）也要抓到。"""
    mod = _load()
    text = 'KEY = "sk-" + \\\n    "{}"\n'.format("a1b2c3d4" * 4)
    found = mod.find_tokens(text, "cfg.py")
    assert [item["type"] for item in found] == ["split_literal"]


def test_coverage_shortfall_is_not_pass(git_repo, monkeypatch, capsys):
    """cat-file 输出被截断时必须 FAIL，而不是"零命中即 PASS"（WorkBuddy 实测过的漏扫面）。"""
    mod = _load()
    real_run = subprocess.run

    def fake_run(cmd, *args, **kwargs):
        proc = real_run(cmd, *args, **kwargs)
        if (isinstance(cmd, list) and "cat-file" in cmd
                and "--batch" in cmd and "--batch-check" not in cmd):
            proc.stdout = proc.stdout[: max(0, len(proc.stdout) // 4)]
        return proc

    monkeypatch.setattr(mod.subprocess, "run", fake_run)
    with pytest.raises(mod.HistoryCoverageError):
        mod.scan_history(str(git_repo))
    code = mod.main(["--root", str(git_repo), "--history"])
    out = capsys.readouterr().out
    assert code == 1
    assert "覆盖不足" in out


def test_missing_object_is_not_pass(git_repo, monkeypatch, capsys):
    """rev-list 列出的对象在对象库里查不到时必须 FAIL，而不是被当非 blob 跳过。"""
    mod = _load()
    real_run = subprocess.run

    def fake_run(cmd, *args, **kwargs):
        proc = real_run(cmd, *args, **kwargs)
        if isinstance(cmd, list) and "rev-list" in cmd:
            proc.stdout = proc.stdout + b"deadbeefdeadbeefdeadbeefdeadbeefdeadbeef ghost.txt\n"
        return proc

    monkeypatch.setattr(mod.subprocess, "run", fake_run)
    with pytest.raises(mod.HistoryCoverageError) as exc:
        mod.scan_history(str(git_repo))
    assert "MISSING_OBJECT" in str(exc.value)


def test_revlist_omission_cannot_hide_secret(git_repo, monkeypatch):
    """rev-list 漏列某文件时，对象表仍由 --batch-all-objects 独立枚举，Key 照样命中。"""
    mod = _load()
    real_run = subprocess.run

    def fake_run(cmd, *args, **kwargs):
        proc = real_run(cmd, *args, **kwargs)
        if isinstance(cmd, list) and "rev-list" in cmd:
            keep = [ln for ln in proc.stdout.splitlines() if b"notes.md" not in ln]
            proc.stdout = b"\n".join(keep) + b"\n"
        return proc

    monkeypatch.setattr(mod.subprocess, "run", fake_run)
    history = mod.scan_history(str(git_repo))
    assert any(item["type"] == "openai_style" for item in history)


def test_lfs_repo_is_rejected(tmp_path, capsys):
    """.gitattributes 启用 filter=lfs 时库里只有指针，必须 FAIL 而不是 PASS。"""
    if shutil.which("git") is None:
        pytest.skip("没有 git")

    def writer(repo):
        (repo / ".gitattributes").write_text("*.bin filter=lfs\n", encoding="utf-8")
        (repo / "blob.bin").write_text("pointer only\n", encoding="utf-8")

    repo = _git_repo_with(tmp_path, writer)
    mod = _load()
    assert mod.find_lfs_pointers(str(repo)) == [".gitattributes"]
    code = mod.main(["--root", str(repo)])
    out = capsys.readouterr().out
    assert code == 1
    assert "LFS_UNSCANNED" in out


def test_allowlist_never_blanks_a_whole_file(tmp_path):
    """白名单必须精确命中掩码；只写路径（哪怕通配）不能放掉同文件里的其它真 Key。"""
    mod = _load()
    allow_dir = tmp_path / "tools"
    allow_dir.mkdir()
    real = _fake_sk()
    (allow_dir / "secret_allowlist.txt").write_text(
        "tests/\tsk-" + real[-6:] + "\t旧桩\n", encoding="utf-8")
    findings = [{"type": "openai_style", "where": "tests/test_x.py",
                 "masked": real[:6] + "…" + real[-4:] + f"(len={len(real)})"}]
    allow = mod.load_allowlist(str(tmp_path))
    kept, skipped = mod._apply_allowlist(findings, allow)
    assert skipped == []
    assert len(kept) == 1


def test_allowlist_row_without_reason_does_not_allow(tmp_path):
    """缺理由（或缺掩码）的白名单行必须不生效——WorkBuddy 实测：无掩码行曾直接放行 + exit 0。"""
    mod = _load()
    real = _fake_sk()
    (tmp_path / "secret.txt").write_text("KEY={}\n".format(real), encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=str(tmp_path), check=True)
    subprocess.run(["git", "add", "-A"], cwd=str(tmp_path), check=True)
    tools = tmp_path / "tools"
    tools.mkdir()
    (tools / "secret_allowlist.txt").write_text(
        "secret.txt\t\t旧桩无理由\n".format(), encoding="utf-8")
    assert mod.load_allowlist(str(tmp_path)) == {}
    code = mod.main(["--root", str(tmp_path)])
    assert code == 1


def test_shallow_clone_is_rejected(tmp_path):
    """浅克隆下历史扫描必须显式 FAIL，而不是零命中即通过。"""
    mod = _load()
    if shutil.which("git") is None:
        pytest.skip("没有 git")

    def writer(repo):
        (repo / "a.txt").write_text("hello\n", encoding="utf-8")

    repo = _git_repo_with(tmp_path, writer)
    (repo / "a.txt").write_text("hello2\n", encoding="utf-8")
    subprocess.run(["git", "add", "-A"], cwd=str(repo), check=True)
    subprocess.run(["git", "commit", "-q", "-m", "second"], cwd=str(repo), check=True)
    shallow = tmp_path / "shallow"
    subprocess.run(["git", "clone", "-q", "--depth", "1",
                    "file:///" + str(repo).replace("\\", "/").lstrip("/"),
                    str(shallow)], check=True, capture_output=True)
    assert (shallow / ".git" / "shallow").exists(), "克隆未真正变浅，测试前提不成立"
    with pytest.raises(mod.ShallowHistoryError):
        mod.scan_history(str(shallow))
    assert mod.main(["--root", str(shallow), "--history"]) == 1

