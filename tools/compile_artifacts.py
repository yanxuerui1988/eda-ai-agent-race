# -*- coding: utf-8 -*-
"""把已落盘的模型产物放进真实板包编译（不需要实物板）。

用途：给「无实物板的芯片」补一档比静态校验更强的证据——真实编译通过。
    python tools/compile_artifacts.py case2                    # 默认 esp8266:esp8266:generic
    python tools/compile_artifacts.py case2 esp8266:esp8266:generic
    python tools/compile_artifacts.py case3 esp8266:esp8266:generic

产出：docs/compile_<case>.json（每组：ok / 固件大小 / 耗时 / 报错首行 / 日志文件名）
日志：docs/compile_<case>_<provider>.log
说明：编译通过 ≠ 功能验证。无实物板就是无上板回读，结论只能写到"编译通过"。
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROVIDERS = ["deepseek", "qwen", "zhipu", "siliconflow", "moonshot"]
ARDUINO_CLI = os.environ.get("ARDUINO_CLI", r"C:\Program Files\arduino-cli\arduino-cli.exe")


def sketch_dir(tmp: str, provider: str, code: str) -> str:
    name = f"case_{provider}"
    d = os.path.join(tmp, name)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, name + ".ino"), "w", encoding="utf-8") as fh:
        fh.write(code)
    return d


def _run(cmd):
    return subprocess.run(cmd, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")


def compile_one(d: str, fqbn: str) -> dict:
    """编译一个 sketch；遇到 cc1plus 内存不足这类环境问题自动退避重试。

    注意：重试只在**没有代码级错误**时发生，避免把真正的编译错误重试掩盖掉。
    """
    attempts = 0
    retry_reasons: list[str] = []
    build_dir = os.path.join(d, "build")
    while True:
        attempts += 1
        t0 = time.time()
        # 固定 --build-path：不共用 arduino-cli 的全局构建缓存，
        # 否则上一次不同代码留下的中间产物会让 elf2bin 报 .rodata 找不到（实测踩过）
        proc = _run([ARDUINO_CLI, "compile", "--fqbn", fqbn, "--build-path", build_dir,
                     "--format", "json", d])
        cost = round(time.time() - t0, 2)
        out = proc.stdout or ""
        err = proc.stderr or ""
        payload, log = {}, out + "\n" + err
        try:
            payload = json.loads(out[out.index("{"):out.rindex("}") + 1])
            log = (payload.get("compiler_out") or "") + (payload.get("compiler_err") or "")
        except (ValueError, json.JSONDecodeError):
            pass

        oom = "out of memory" in log.lower()
        # 有 文件:行:列 的 error 才是代码问题；没有报错行的失败按环境问题重试
        code_err = bool(re.search(r"\.(ino|h|cpp|c):\d+(:\d+)?:\s*(fatal )?error:", log))
        env_fail = proc.returncode != 0 and not code_err
        if (oom or env_fail) and attempts < 6:
            retry_reasons.append(
                "cc1plus 内存不足" if oom else f"环境类失败（退出码 {proc.returncode}，日志无 文件:行:列 error）")
            time.sleep(6 * attempts)
            shutil.rmtree(build_dir, ignore_errors=True)
            continue

        res = payload.get("builder_result") or {}
        sizes = res.get("executable_sections_size") or {}
        flash = sizes.get("text") if isinstance(sizes, dict) else None
        ram = ((sizes.get("data") or 0) + (sizes.get("bss") or 0)) \
            if isinstance(sizes, dict) else None
        # arduino-cli 1.6.1 的 json 里没有体积字段，退回到文本摘要里取
        if not flash:
            m = (re.search(r"Code in flash[^\n]*?used (\d+) /", log)
                 or re.search(r"Sketch uses (\d+) bytes", log)
                 or re.search(r"Flash:\s*\[[^\]]*\]\s*[\d.]+%\s*\(used (\d+) bytes", log))
            flash = int(m.group(1)) if m else None
        if not ram:
            m = (re.search(r"Variables and constants in RAM[^\n]*?used (\d+) /", log)
                 or re.search(r"Global variables use (\d+) bytes", log)
                 or re.search(r"RAM:\s*\[[^\]]*\]\s*[\d.]+%\s*\(used (\d+) bytes", log))
            ram = int(m.group(1)) if m else None
        return {
            "ok": bool(payload.get("success", proc.returncode == 0)) and not oom and not env_fail,
            "seconds": cost,
            "attempts": attempts,
            "retry_reasons": retry_reasons,
            "code_level_error": code_err,   # True 即“日志里有 文件:行:列 error”，此类失败一律不重试
            "env_oom_retry": oom,
            "flash_bytes": flash,
            "ram_bytes": ram,
            "first_error": "" if proc.returncode == 0 and not oom else
            next((ln.strip() for ln in log.splitlines()
                  if "error:" in ln or "out of memory" in ln), "exit %s" % proc.returncode)[:300],
            "log": log,
        }


def main():
    argv = [a for a in sys.argv[1:] if not a.startswith("--")]
    only = next((a.split("=", 1)[1] for a in sys.argv[1:] if a.startswith("--only=")), "")
    case = argv[0] if argv else "case2"
    fqbn = argv[1] if len(argv) > 1 else "esp8266:esp8266:generic"
    targets = [p.strip() for p in only.split(",") if p.strip()] or PROVIDERS
    path = os.path.join(ROOT, "docs", f"compile_{case}.json")
    out = {"case": case, "fqbn": fqbn, "note": "真实编译，无实物板上板回读", "providers": {}}
    if only and os.path.exists(path):          # 只补跑个别厂商时，合并进已有结果
        with open(path, encoding="utf-8") as fh:
            out = json.load(fh)
        out["fqbn"] = fqbn
    tmp = tempfile.mkdtemp(prefix=f"pinpilot_{case}_")
    try:
        for prov in targets:
            src = os.path.join(ROOT, f"generated_{case}_{prov}.ino")
            if not os.path.exists(src):
                continue
            with open(src, encoding="utf-8", errors="ignore") as fh:
                code = fh.read()
            d = sketch_dir(tmp, prov, code)
            r = compile_one(d, fqbn)
            log = r.pop("log")
            log_name = f"compile_{case}_{prov}.log"
            with open(os.path.join(ROOT, "docs", log_name), "w", encoding="utf-8") as fh:
                fh.write(log)
            r["log"] = log_name
            out["providers"][prov] = r
            print(f"{case} {prov:12} {'PASS' if r['ok'] else 'FAIL':4} "
                  f"{r['seconds']:6.2f}s flash={r['flash_bytes']} "
                  f"try={r['attempts']}{' OOM' if r['env_oom_retry'] else ''} "
                  f"{r['first_error'][:80]}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    ok = sum(1 for v in out["providers"].values() if v["ok"])
    out["summary"] = f"{ok}/{len(out['providers'])} 编译通过"
    path = os.path.join(ROOT, "docs", f"compile_{case}.json")
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(out, fh, ensure_ascii=False, indent=2)
    print(f"\n{out['summary']} → docs/compile_{case}.json")


if __name__ == "__main__":
    main()
