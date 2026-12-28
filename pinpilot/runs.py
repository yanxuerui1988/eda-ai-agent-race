"""运行存档：把每次「解析 → 生成 → 校验 → 烧录 → 串口」全过程落盘，支持回溯与复现。

三个目标：
1. **可回溯**：任何一次运行都能回看输入（网表、需求）、中间产物（引脚表、提示词、固件代码）、
   结论（分阶段耗时与错误），不依赖当时终端窗口是否还在。
2. **可复现**：meta.json 记录入口、芯片、厂商、模型、git commit，照着能重跑。
3. **零依赖**：只用标准库，目录即数据库（`runs/<id>/meta.json`），评审可直接翻文件夹核对。

目录布局：
    runs/
      20261225-103045-esp32s3-deepseek/
        meta.json      # 元信息 + 分阶段时间线
        parsed.json    # 网表解析结果（含引脚复用表）
        pinmap.html    # 引脚映射可视化
        prompt.txt     # 真正发给模型的 prompt
        code.ino       # 模型生成的固件
        report.html    # 体检报告
        serial.log     # 串口回读原始输出
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import subprocess
import time
from datetime import datetime
from typing import Any, Dict, List, Optional

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_META = "meta.json"
_MANIFEST = "manifest.json"
# run_id 只允许安全字符，杜绝 ../ 之类的路径穿越
_ID_RE = re.compile(r"^[0-9A-Za-z_.-]{4,80}$")

_META_KEYS = (
    "id", "created_at", "chip", "provider", "model", "ok", "duration",
    "source", "entry", "stages_count",
)


def runs_root() -> str:
    """存档根目录，可用 PINPILOT_RUNS_DIR 覆盖（放进仓库外的盘）。"""
    root = os.getenv("PINPILOT_RUNS_DIR") or os.path.join(REPO_ROOT, "runs")
    os.makedirs(root, exist_ok=True)
    return root


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _git_commit() -> str:
    try:
        out = subprocess.run(
            ["git", "-C", REPO_ROOT, "rev-parse", "--short", "HEAD"],
            capture_output=True, text=True, timeout=5,
        )
        return out.stdout.strip() if out.returncode == 0 else ""
    except Exception:  # noqa: BLE001 — 没有 git 也不影响存档
        return ""


class Run:
    """一次运行的存档句柄：目录 + meta.json + 产物文件。"""

    def __init__(self, run_id: str, root: Optional[str] = None) -> None:
        if not _ID_RE.match(run_id or ""):
            raise ValueError(f"非法 run id: {run_id!r}")
        self.id = run_id
        self.root = root or runs_root()
        self.dir = os.path.join(self.root, run_id)
        os.makedirs(self.dir, exist_ok=True)
        self.meta: Dict[str, Any] = {
            "id": run_id, "created_at": _now(), "updated_at": _now(),
            "entry": "", "chip": "", "provider": "", "model": "",
            "goal": "", "source": "", "ok": None, "commit": "",
            "duration": 0.0, "stages": [], "tokens": None, "artifacts": [],
        }
        meta_path = os.path.join(self.dir, _META)
        if os.path.isfile(meta_path):
            try:
                with open(meta_path, encoding="utf-8") as fh:
                    self.meta.update(json.load(fh))
            except Exception:  # noqa: BLE001 — 损坏的 meta 不阻塞新运行
                pass
        # 计时基准：接着上次的 duration 继续累计，重新打开也说得通
        self._t0 = time.time() - float(self.meta.get("duration") or 0.0)

    # -- 创建 / 载入 ---------------------------------------------------
    @classmethod
    def create(cls, chip: str = "", provider: str = "", model: str = "",
               goal: str = "", source: str = "", entry: str = "web") -> "Run":
        root = runs_root()
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        base = "-".join(
            x for x in (stamp, chip or "auto", provider or entry or "run") if x
        )
        run_id, n = base, 1
        while os.path.exists(os.path.join(root, run_id)):
            n += 1
            run_id = f"{base}-{n}"
        run = cls(run_id, root)
        run.meta.update({
            "id": run_id, "entry": entry, "chip": chip, "provider": provider,
            "model": model, "goal": goal, "source": source, "commit": _git_commit(),
        })
        # 规则包版本绑定：旧存档无该字段 → 标 unverified，不误报漂移
        try:
            from . import rulepack
            run.meta["rulepack_hash"] = rulepack.current_hash()
        except Exception:  # noqa: BLE001
            pass
        run.save()
        # 环境指纹 + 可复现命令随存档落盘（采集失败不影响主流程）
        try:
            from . import envfp
            payload = envfp.collect()
            payload["repro_command"] = envfp.repro_command(run.meta)
            run.write("env.json", payload)
        except Exception:  # noqa: BLE001
            pass
        return run

    @classmethod
    def load(cls, run_id: str) -> Optional["Run"]:
        if not _ID_RE.match(run_id or ""):
            return None
        path = os.path.join(runs_root(), run_id, _META)
        if not os.path.isfile(path):
            return None
        return cls(run_id)

    # -- 写入 -----------------------------------------------------------
    def save(self) -> None:
        self.meta["updated_at"] = _now()
        self.meta["stages_count"] = len(self.meta.get("stages") or [])
        path = os.path.join(self.dir, _META)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(self.meta, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, path)

    def stage(self, name: str, status: str, detail: str = "",
              seconds: Optional[float] = None,
              errors: Optional[List[str]] = None) -> Dict[str, Any]:
        """追加一个阶段事件。status: pass / fail / skip / running。"""
        entry = {
            "name": name,
            "status": status,
            "detail": detail,
            "seconds": round(seconds, 2) if seconds is not None else None,
            "errors": [e for e in (errors or []) if e][:20],
            "at": _now(),
        }
        self.meta.setdefault("stages", []).append(entry)
        self.meta["duration"] = round(time.time() - self._t0, 2)
        self.save()
        return entry

    def write(self, name: str, data: Any) -> str:
        """写产物文件；dict/list 自动存 JSON。文件名取 basename 防穿越。"""
        safe = os.path.basename(name)
        if not safe:
            raise ValueError("产物文件名不能为空")
        path = os.path.join(self.dir, safe)
        if isinstance(data, (bytes, bytearray)):
            with open(path, "wb") as fh:
                fh.write(data)
        else:
            with open(path, "w", encoding="utf-8") as fh:
                if isinstance(data, (dict, list)):
                    json.dump(data, fh, ensure_ascii=False, indent=2)
                else:
                    fh.write(data)
        arts = self.meta.setdefault("artifacts", [])
        if safe not in arts:
            arts.append(safe)
        self.save()
        return path

    def finish(self, ok: bool, tokens: Optional[Dict[str, Any]] = None) -> Dict[str, Any]:
        self.meta["ok"] = bool(ok)
        if tokens:
            self.meta["tokens"] = tokens
        self.meta["duration"] = round(time.time() - self._t0, 2)
        self._write_manifest()
        self.save()
        return self.meta

    def _write_manifest(self) -> None:
        """给本次存档的全部产物写 sha256 清单（manifest.json，不含 meta 自身）。"""
        files: Dict[str, str] = {}
        for name in (self.meta.get("artifacts") or []):
            safe = os.path.basename(name)
            path = os.path.join(self.dir, safe)
            if os.path.isfile(path):
                files[safe] = _file_sha256(path)
        manifest = {"schema_version": "1", "algo": "sha256",
                    "created_at": _now(), "files": files}
        target = os.path.join(self.dir, _MANIFEST)
        tmp = target + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(manifest, fh, ensure_ascii=False, indent=2)
        os.replace(tmp, target)
        self.meta["integrity"] = {"schema_version": "1", "algo": "sha256",
                                  "manifest": _MANIFEST, "files": len(files)}

    def read(self, name: str) -> Optional[str]:
        safe = os.path.basename(name)
        path = os.path.join(self.dir, safe)
        if not os.path.isfile(path):
            return None
        try:
            with open(path, encoding="utf-8") as fh:
                return fh.read()
        except (UnicodeDecodeError, OSError):
            return None


def _file_sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b""):
            h.update(chunk)
    return h.hexdigest()


def verify_run(run_id: str, root: Optional[str] = None) -> Dict[str, Any]:
    """校验一次存档的产物完整性（对照 manifest.json 的 sha256）。

    返回 status: ok / mismatch / missing / unverified（旧存档无 manifest，不误报）/ not_found。
    """
    base = root or runs_root()
    out: Dict[str, Any] = {
        "run_id": run_id, "schema_version": "1", "status": "not_found",
        "checked": 0, "mismatched": [], "missing": [], "files": {},
    }
    if not _ID_RE.match(run_id or "") or not os.path.isfile(
            os.path.join(base, run_id, _META)):
        return out
    rdir = os.path.join(base, run_id)
    mpath = os.path.join(rdir, _MANIFEST)
    if not os.path.isfile(mpath):
        out["status"] = "unverified"
        out["note"] = "旧存档无 manifest.json，无法校验（不做篡改判断）"
        return out
    try:
        with open(mpath, encoding="utf-8") as fh:
            manifest = json.load(fh)
    except (OSError, json.JSONDecodeError):
        out["status"] = "mismatch"
        out["mismatched"] = [_MANIFEST]
        out["note"] = "manifest.json 损坏"
        return out
    files = manifest.get("files") or {}
    out["checked"] = len(files)
    for name, digest in files.items():
        safe = os.path.basename(str(name))
        path = os.path.join(rdir, safe)
        if not os.path.isfile(path):
            out["missing"].append(safe)
            out["files"][safe] = "missing"
        elif _file_sha256(path) != digest:
            out["mismatched"].append(safe)
            out["files"][safe] = "mismatch"
        else:
            out["files"][safe] = "ok"
    if out["mismatched"]:
        out["status"] = "mismatch"
    elif out["missing"]:
        out["status"] = "missing"
    else:
        out["status"] = "ok"
    return out


def read_env(run_id: str, root: Optional[str] = None) -> Optional[Dict[str, Any]]:
    """读取存档的 env.json（环境指纹 + 可复现命令）；旧存档无该文件返回 None。"""
    if not _ID_RE.match(run_id or ""):
        return None
    path = os.path.join(root or runs_root(), run_id, "env.json")
    if not os.path.isfile(path):
        return None
    try:
        with open(path, encoding="utf-8") as fh:
            obj = json.load(fh)
        return obj if isinstance(obj, dict) else None
    except (OSError, json.JSONDecodeError):
        return None


def record_advice(payload: Dict[str, Any], chip: str = "") -> Dict[str, Any]:
    """把一次 Pin Advisor 建议（含静态复验）落盘为新 run 的 advice.json 存档。"""
    p = payload or {}
    v = p.get("verification") or {}
    before = (v.get("before") or {}).get("violation_count")
    after = (v.get("after") or {}).get("violation_count")
    cnt = p.get("violation_count", 0)
    goal = (f"Pin Advisor 整改建议：{cnt} 条引脚类违规；静态复验 {before} → {after}（仅静态，未上板）"
            if before is not None else f"Pin Advisor 整改建议：{cnt} 条引脚类违规")
    run = Run.create(entry="advise", chip=chip or p.get("chip") or "",
                     goal=goal, source=p.get("source") or "")
    path = run.write("advice.json", p)
    detail = (f"静态复验 {before} → {after}（仅静态，未编译未上板）"
              if before is not None else f"{cnt} 条引脚类违规建议")
    run.stage("advise", "pass", detail)
    meta = run.finish(True)
    return {"id": run.id, "path": path, "meta": meta}


def list_runs(limit: int = 80) -> List[Dict[str, Any]]:
    """按时间倒序列出存档摘要（只读 meta，不碰大文件）。"""
    root = runs_root()
    items: List[Dict[str, Any]] = []
    try:
        names = os.listdir(root)
    except OSError:
        return items
    for name in names:
        path = os.path.join(root, name, _META)
        if not os.path.isfile(path):
            continue
        try:
            with open(path, encoding="utf-8") as fh:
                meta = json.load(fh)
        except (OSError, json.JSONDecodeError):
            continue
        view = {k: meta.get(k) for k in _META_KEYS}
        view["goal"] = (meta.get("goal") or "")[:120]
        items.append(view)
    items.sort(key=lambda x: x.get("created_at") or "", reverse=True)
    return items[:limit]


def summarize(runs: Optional[List[Dict[str, Any]]] = None) -> Dict[str, Any]:
    """存档总览：总数、通过数、覆盖的厂商与芯片（给 UI 顶部与文档用）。"""
    runs = list_runs(500) if runs is None else runs
    providers = sorted({r.get("provider") for r in runs if r.get("provider")})
    chips = sorted({r.get("chip") for r in runs if r.get("chip")})
    done = [r for r in runs if r.get("ok") is not None]
    return {
        "total": len(runs),
        "passed": sum(1 for r in done if r.get("ok")),
        "failed": sum(1 for r in done if r.get("ok") is False),
        "providers": providers,
        "chips": chips,
        "avg_duration": round(
            sum(float(r.get("duration") or 0) for r in done) / len(done), 2
        ) if done else 0.0,
    }
