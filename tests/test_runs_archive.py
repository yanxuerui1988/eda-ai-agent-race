"""运行存档（可回溯化）回归：写入 → 列表 → 载入 → 产物读写 → 路径安全。

存档是「事后能复现」的地基，坏了不会让主流程报错，因此必须单独测。
"""

from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from pinpilot.runs import Run, list_runs, summarize


def test_run_roundtrip(tmp_path, monkeypatch):
    monkeypatch.setenv("PINPILOT_RUNS_DIR", str(tmp_path))

    run = Run.create(chip="esp32s3", provider="mock", model="mock-1",
                     goal="点亮 LED", source="tests/fixtures/esp32s3_schematic.json",
                     entry="test")
    run.write("code.ino", "#include <Arduino.h>\nvoid setup(){}\n")
    run.write("parsed.json", {"chip": "esp32s3", "pinmux": [{"net": "NET_LED"}]})
    run.stage("parse", "pass", "4 引脚", 0.01)
    run.stage("compile", "fail", "编译失败", 12.5, ["'Wire' was not declared"])
    meta = run.finish(False, {"total_tokens": 42})

    assert meta["ok"] is False
    assert meta["stages_count"] == 2
    assert set(meta["artifacts"]) == {"env.json", "code.ino", "parsed.json"}

    # 重新载入：结论、阶段、产物都要能读回来
    back = Run.load(run.id)
    assert back is not None
    assert back.meta["chip"] == "esp32s3"
    assert back.meta["stages"][1]["status"] == "fail"
    assert back.meta["stages"][1]["errors"] == ["'Wire' was not declared"]
    assert back.read("code.ino").startswith("#include <Arduino.h>")

    items = list_runs()
    assert len(items) == 1 and items[0]["id"] == run.id
    assert items[0]["ok"] is False

    stats = summarize()
    assert stats["total"] == 1
    assert stats["failed"] == 1
    assert stats["providers"] == ["mock"]


def test_run_id_rejects_path_traversal(tmp_path, monkeypatch):
    monkeypatch.setenv("PINPILOT_RUNS_DIR", str(tmp_path))
    for bad in ("../../etc/passwd", "..\\..\\windows", "", "a"):
        with pytest.raises(ValueError):
            Run(bad)
        assert Run.load(bad) is None


def test_artifact_name_is_basename_only(tmp_path, monkeypatch):
    monkeypatch.setenv("PINPILOT_RUNS_DIR", str(tmp_path))
    run = Run.create(chip="esp01", provider="mock", entry="test")
    path = run.write("../../evil.txt", "x")
    # 只允许写进本次存档目录内
    assert os.path.dirname(path) == run.dir
    assert os.path.basename(path) == "evil.txt"
