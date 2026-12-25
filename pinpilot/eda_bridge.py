"""eda_bridge.py — 嘉立创 EDA 专业版 CLI / .eprj3 工程接入

职责：
    1. 通过内置命令行客户端 ``lceda-pro`` 打开 ``.eprj3`` 工程（真实 CLI 链路）；
    2. 在编辑器内执行 JavaScript 探针，调用扩展 API 导出 Protel2 格式网表；
    3. 把 Protel2 网表解析为统一结构 ``{meta, components, nets}``，供下游解析；
    4. 提供离线 ``load_netlist``：直接读取已导出的网表 JSON（fixtures / 复现用）。

真实 CLI 链路（依据官方文档，版本 V4.1.70+）：

    lceda-pro doctor                       # 探活，返回 {ok, value:{connected,...}}
    lceda-pro open --path <.eprj3>         # 打开工程，返回 value.sessionId
    lceda-pro invoke --session <id> --code-file <probe.js>
    lceda-pro session close --session <id> --destroy

返回信封结构统一为 ``{ok, value, logs, durationMs}``：只判顶层 ``ok``；
``invoke`` 的 ``ok:true`` 仅表示 JS 执行完毕，业务结果还要看 ``value``。

注意：
    - CLI 内置于桌面客户端，浏览器/在线版不支持；未安装客户端时本模块不会伪造结果。
    - PowerShell 直接拿不到该程序的标准输出，但 Python ``subprocess`` 直接读管道不受影响。
    - 扩展 API 的具体字段以已装客户端 ``lceda-pro doc api`` 为准；探针只调用文档列明的
      ``sch_ManufactureData.getNetlistFile`` 与 ``sch_Document.waitForAllDocsConsistent``。
"""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional


# Windows x64 默认安装路径（官方文档给出）；可被环境变量 / PATH 覆盖。
_DEFAULT_CLI_CANDIDATES = [
    r"D:\Program Files\lceda-pro\lceda-pro.exe",
    r"F:\promile\lceda-pro\lceda-pro.exe",
    r"C:\Program Files\lceda-pro\lceda-pro.exe",
    r"C:\Program Files (x86)\lceda-pro\lceda-pro.exe",
]

# Git Bash 可执行文件：本机实测直管子进程调用会挂起抓不到输出，
# 必须经 Git Bash 包装执行。可被环境变量 LCEDA_PRO_BASH 覆盖。
_DEFAULT_BASH_CANDIDATES = [
    r"F:\promile\Git\bin\bash.exe",
    r"C:\Program Files\Git\bin\bash.exe",
    r"C:\Program Files (x86)\Git\bin\bash.exe",
]

# 网表提取探针：先打开并激活原理图页（网表/DRC/图元接口仅对已激活的原理图文档有效），
# 等画布/拓扑重建完成后导出 Protel2 网表文本。
# 字段签名以本机 `lceda-pro doc api` 核对为准：
#   dmt_Schematic.getAllSchematicPagesInfo / dmt_EditorControl.openDocument /
#   dmt_EditorControl.waitForDocumentReady / dmt_EditorControl.activateDocument /
#   sch_Document.waitForAllDocsConsistent / sch_ManufactureData.getNetlistFile
_NETLIST_PROBE_JS = """\
// 真机踩坑（2026-12-25，真实 .eprj3 首次 headless 打开）：open 返回后工程树尚未就绪，
// 立刻调 getAllSchematicPagesInfo() 会拿到空数组（误报「工程内未找到原理图图页」）。
// 先 waitForReady，再对页列表做有限重试。
try { await eda.dmt_Project.waitForReady(); } catch (e) {}
let pages = null;
for (let i = 0; i < 15; i++) {
  pages = await eda.dmt_Schematic.getAllSchematicPagesInfo();
  if (pages && pages.length) break;
  await new Promise(r => setTimeout(r, 1000));
}
if (!pages || !pages.length) throw new Error('工程内未找到原理图图页');
const page = pages[0];
const tabId = await eda.dmt_EditorControl.openDocument(page.uuid);
if (!tabId) throw new Error('打开原理图图页失败: ' + page.uuid);
const ready = await eda.dmt_EditorControl.waitForDocumentReady(tabId, 60000);
if (!ready) throw new Error('原理图图页未就绪: ' + page.name);
await eda.dmt_EditorControl.activateDocument(tabId);
const wait = await eda.sch_Document.waitForAllDocsConsistent({ timeoutMs: 60000 });
if (!wait || !wait.ok) throw new Error('docs not consistent: ' + JSON.stringify(wait));
const f = await eda.sch_ManufactureData.getNetlistFile('PinPilot_NET', 'Protel2');
if (!f) throw new Error('网表文件为空（当前激活文档可能不是原理图）');
const text = await f.text();
return { name: f.name, size: f.size, text };
"""


class EDABridgeError(RuntimeError):
    """EDA 接入失败。"""


def _resolve_cli(cli_path: Optional[str] = None) -> Optional[str]:
    """定位 lceda-pro 可执行文件。

    顺序：显式参数 / 环境变量 ``LCEDA_PRO_CLI`` -> PATH -> 默认安装目录。
    找不到返回 ``None``，由上层决定报错或降级到离线网表。
    """
    if cli_path:
        return cli_path
    env = os.getenv("LCEDA_PRO_CLI")
    if env:
        return env
    on_path = shutil.which("lceda-pro")
    if on_path:
        return on_path
    for cand in _DEFAULT_CLI_CANDIDATES:
        if Path(cand).exists():
            return cand
    return None


def _resolve_bash(bash_path: Optional[str] = None) -> Optional[str]:
    """定位 Git Bash 可执行文件；找不到返回 ``None``（退回直连）。"""
    if bash_path:
        return bash_path
    env = os.getenv("LCEDA_PRO_BASH")
    if env:
        return env
    for cand in _DEFAULT_BASH_CANDIDATES:
        if Path(cand).exists():
            return cand
    return None


class EDABridge:
    """封装嘉立创 EDA 专业版 CLI 的工程打开与网表导出能力。"""

    def __init__(self, cli_path: Optional[str] = None,
                 bash_path: Optional[str] = None):
        self.cli_path = cli_path or _resolve_cli(cli_path)
        self.bash_path = bash_path or _resolve_bash(bash_path)

    # ------------------------------------------------------------------ 健康检查

    def doctor(self) -> Dict[str, Any]:
        """探测本地 CLI 与编辑器连接状态。

        Returns:
            信封里的 ``value``；CLI 缺失时返回 ``{cliFound: False, connected: False}``。
        """
        if not self.cli_path:
            return {"cliFound": False, "connected": False, "reason": "cli_not_found"}
        try:
            envelope = self._run_cli(["doctor"])
        except EDABridgeError as exc:
            return {"cliFound": True, "connected": False, "reason": str(exc)}
        value = envelope.get("value") or {}
        value["cliFound"] = True
        return value

    # ------------------------------------------------------------------ 真实导出

    def export_netlist(self, project: str) -> Dict[str, Any]:
        """打开 .eprj3 工程并导出原生网表。

        Args:
            project: .eprj3 工程文件路径。

        Returns:
            统一网表字典，含 ``meta / components / nets``。

        Raises:
            EDABridgeError: 工程不存在、CLI 缺失或 CLI 导出失败。
        """
        proj = Path(project)
        if not proj.exists():
            raise EDABridgeError(f"工程文件不存在: {project}")
        if proj.suffix.lower() not in (".eprj", ".eprj2", ".eprj3", ".elib"):
            raise EDABridgeError(f"不支持的工程文件: {project}")
        if not self.cli_path:
            raise EDABridgeError(
                "未找到 lceda-pro CLI：请先安装嘉立创 EDA 专业版 V4.1.70+ 桌面客户端"
                "（CLI 内置其中，浏览器在线版不支持）；或用 --netlist 传入已导出的网表 JSON。"
            )

        session_id: Optional[str] = None
        try:
            session_id = self._open_project(proj)
            netlist_text = self._invoke_netlist_probe(session_id)
            netlist = parse_protel2(netlist_text, source=str(proj), session=session_id)
            self._validate(netlist)
            return netlist
        finally:
            if session_id:
                self._close_session(session_id)

    # ------------------------------------------------------------------ 离线加载

    @staticmethod
    def load_netlist(path: str) -> Dict[str, Any]:
        """从已导出的网表文件加载（dry-run / fixtures / 真实导出复现模式）。

        支持两种落盘格式：

        * PinPilot 标准 JSON（``{meta, components, nets}``，fixtures 用法）
        * 立创EDA 标准版「文件 → 导出 → 导出网表 → Protel/Altium 格式」得到的
          ``.net`` 文本；元件段为位置式、引脚只有脚号，由
          :mod:`pinpilot.netlist_stdnet` 解析并按网络名反推 GPIO。
        """
        with open(path, "r", encoding="utf-8", errors="replace") as fh:
            text = fh.read()
        if text.lstrip().startswith("{"):
            netlist = json.loads(text)
        else:
            from .netlist_stdnet import parse_stdnet

            source = Path(path).name
            # 两种文本网表：专业版 Protel2（元件段含 PARTTYPE/FOOTPRINT 关键字）
            # 与标准版 Protel（位置式元件段）。先按关键字选路，解析出空结果再互换兜底
            # ——之前只走 parse_stdnet，喂 Protel2 会得到空 components。
            protel2_first = ("PARTTYPE" in text or "FOOTPRINT" in text)
            order = (("protel2", "stdnet") if protel2_first else ("stdnet", "protel2"))
            netlist = {}
            for kind in order:
                try:
                    cand = (parse_protel2(text, source) if kind == "protel2"
                            else parse_stdnet(text, source=source))
                except Exception:
                    continue
                if cand.get("components") or cand.get("nets"):
                    netlist = cand
                    break
            if not netlist:
                # 两种都空：留最后一次尝试的产物，交给 _validate 报准确原因
                netlist = (parse_protel2(text, source) if protel2_first
                           else parse_stdnet(text, source=source))
        EDABridge._validate(netlist)
        return netlist

    # ------------------------------------------------------------------ CLI 内部

    def _open_project(self, proj: Path) -> str:
        """打开工程并返回 sessionId。

        必须传**绝对路径**：经 Git Bash 调 CLI 时相对路径能「打开成功」拿到 sessionId，
        但渲染进程按自身 cwd 解析找不到工程目录，随后探针会误报「工程内未找到原理图图页」
        （2026-12-25 真实 .eprj3 踩坑，35s 超时后暴露）。
        """
        envelope = self._run_cli(["open", "--path", str(proj.resolve())])
        if not envelope.get("ok"):
            raise EDABridgeError(f"打开工程失败: {envelope.get('error')}")
        value = envelope.get("value") or {}
        session_id = value.get("sessionId")
        if not session_id:
            raise EDABridgeError(f"未拿到 sessionId: {value}")
        return session_id

    def _invoke_netlist_probe(self, session_id: str) -> str:
        """在会话内执行探针 JS，返回 Protel2 网表文本。"""
        with tempfile.NamedTemporaryFile(
            "w", suffix=".js", delete=False, encoding="utf-8"
        ) as fh:
            fh.write(_NETLIST_PROBE_JS)
            probe_path = fh.name
        try:
            envelope = self._run_cli(
                ["invoke", "--session", session_id, "--code-file", probe_path],
                timeout=120,
            )
        finally:
            try:
                os.remove(probe_path)
            except OSError:
                pass

        if not envelope.get("ok"):
            raise EDABridgeError(f"执行网表探针失败: {envelope.get('error')}")
        value = envelope.get("value") or {}
        text = value.get("text")
        if not text:
            raise EDABridgeError(f"探针未返回网表文本: {value}")
        return text

    def _close_session(self, session_id: str) -> None:
        """关闭 CLI 创建的会话（带 --destroy，避免窗口堆积）。"""
        try:
            self._run_cli(
                ["session", "close", "--session", session_id, "--destroy"],
                timeout=30,
            )
        except EDABridgeError:
            # 关闭失败不影响主流程结果，仅记录到 stderr。
            pass

    def _run_cli(self, args: List[str], timeout: int = 60) -> Dict[str, Any]:
        """执行 CLI 子命令并解析 JSON 信封。

        Raises:
            EDABridgeError: 进程无法启动、退出非零且无 JSON、或输出非法 JSON。
        """
        assert self.cli_path is not None
        if self.bash_path:
            # 本机实测：直管子进程调用会挂起且抓不到输出，必须经 Git Bash 包装。
            quoted = " ".join(f'"{a}"' for a in args)
            cmd = [self.bash_path, "-lc", f'"{self.cli_path}" {quoted}']
        else:
            cmd = [self.cli_path, *args]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=timeout,
            )
        except FileNotFoundError as exc:
            raise EDABridgeError(f"无法启动 CLI: {self.cli_path}") from exc
        except subprocess.TimeoutExpired as exc:
            raise EDABridgeError(f"CLI 超时({timeout}s): {' '.join(args)}") from exc

        stdout = (proc.stdout or "").strip()
        stderr = (proc.stderr or "").strip()
        if not stdout:
            # 个别情况下信封走 stderr；合并后兜底解析。
            stdout = stderr
        if not stdout:
            raise EDABridgeError(
                f"CLI 无输出（退出码 {proc.returncode}）: {' '.join(args)}"
            )
        try:
            envelope = json.loads(stdout)
        except json.JSONDecodeError as exc:
            raise EDABridgeError(
                f"CLI 输出不是合法 JSON: {exc}; 原始输出: {stdout[:500]}"
            ) from exc
        if not isinstance(envelope, dict):
            raise EDABridgeError("CLI 信封不是 JSON 对象")
        return envelope

    @staticmethod
    def _validate(netlist: Dict[str, Any]) -> None:
        """结构校验，防止空网表或假数据。"""
        if not isinstance(netlist, dict):
            raise EDABridgeError("网表必须是 JSON 对象")
        for key in ("meta", "components", "nets"):
            if key not in netlist:
                raise EDABridgeError(f"网表缺少字段: {key}")
        if not netlist.get("components") or not netlist.get("nets"):
            raise EDABridgeError("网表为空：components 或 nets 无数据")


# ------------------------------------------------------------------ Protel2 解析

# 元件段：方括号块，内部为交替出现的“字段名 / 字段值”行（DESIGNATOR/FOOTPRINT/PARTTYPE/Value…）。
_COMP_BLOCK_RE = re.compile(r"\[([^\]]*)\]", re.S)
# 网络段：圆括号块，首行网络名，后续行为 ``设计符-引脚 …`` 条目。
_NET_BLOCK_RE = re.compile(r"\(([^()]*)", re.S)
# 条目：设计符(字母+数字) - 引脚号，后面跟封装/类型/方向等附属字段。
_PIN_RE = re.compile(r"^\s*([A-Za-z]+\d+)-([^\s]+)")


def _pin_function(line: str) -> str:
    """取 Protel2 引脚条目的引脚功能名。

    行格式: ``U1-17 ESP-12F-IO2 Passive`` —— 第二列是「符号名-引脚名」，
    取最后一段作引脚名；电阻/电容这类符号末段就是脚号（如 ``...-1``），调用方按纯数字过滤。
    """
    parts = line.split()
    if len(parts) < 2 or "-" not in parts[1]:
        return ""
    return parts[1].rsplit("-", 1)[1].strip()


def _parse_component_block(block: str) -> Optional[Dict[str, str]]:
    """解析单个元件段方括号块，提取位号 / 型号 / 封装。"""
    lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
    fields: Dict[str, str] = {}
    i = 0
    while i + 1 < len(lines):
        fields[lines[i]] = lines[i + 1]
        i += 2
    ref = fields.get("DESIGNATOR", "")
    if not ref:
        return None
    return {
        "ref": ref,
        "value": fields.get("Value") or fields.get("PARTTYPE") or "",
        "model": fields.get("FOOTPRINT") or "",
    }


def parse_protel2(text: str, source: str, session: str = "") -> Dict[str, Any]:
    """把 Protel2 文本网表解析为统一结构。

    Protel2 分两段::

        [                                  # 元件段（方括号）
        DESIGNATOR
        DC1
        FOOTPRINT
        DC-IN-TH_DC005-T20
        PARTTYPE
        DC005-T20
        ...
        *
        ]

        (                                  # 网络段（圆括号）
        GND
        R2-2 0603WAF1002T5E-2 Input
        C1-2 ...
        )

    元件段提供位号/型号/封装；网络段首行为网络名，其余行为 ``设计符-引脚`` 条目。
    """
    components: Dict[str, Dict[str, str]] = {}
    for block in _COMP_BLOCK_RE.findall(text):
        comp = _parse_component_block(block)
        if comp:
            components[comp["ref"]] = comp

    nets: List[Dict[str, Any]] = []
    for block in _NET_BLOCK_RE.findall(text):
        lines = [ln.strip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue
        net_name = lines[0]
        pins: List[Dict[str, str]] = []
        for line in lines[1:]:
            m = _PIN_RE.match(line)
            if not m:
                continue
            ref, pin = m.group(1), m.group(2)
            entry: Dict[str, str] = {"component": ref, "pin": pin}
            # 第三列形如 ``ESP-12F-IO2``（符号名-引脚名）：Protel2 的引脚条目只有脚号，
            # 真实 .eprj3 导出时靠这一列把「U1-17」还原成符号上的 GPIO 名（IO2）。
            func = _pin_function(line)
            if func and not func.isdigit():
                entry["pinFunc"] = func
            pins.append(entry)
            components.setdefault(ref, {"ref": ref, "value": "", "model": ""})
        if pins:
            nets.append({"name": net_name, "pins": pins})

    return {
        "meta": {
            "source": f"lceda-pro CLI: {source}",
            "session": session,
            "format": "Protel2",
            "chip": "",
        },
        "components": list(components.values()),
        "nets": nets,
    }
