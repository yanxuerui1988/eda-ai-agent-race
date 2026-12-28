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
