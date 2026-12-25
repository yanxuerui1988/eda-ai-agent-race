# -*- coding: utf-8 -*-
"""多厂商横向实测：同一组三个案例，逐家跑生成 + 静态校验。

用法：
    python tools/bench_providers.py zhipu siliconflow
    python tools/bench_providers.py deepseek qwen zhipu siliconflow

结果写 docs/provider_bench.json，产物写 generated_<case>_<provider>.ino。
同一组 prompt / temperature / 芯片约束，唯一变量是厂商与模型。
"""
import json
import os
import sys
import time
import traceback
import urllib.error

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)

from pinpilot.codegen import CodeGenerator
from pinpilot.eda_bridge import EDABridge
from pinpilot.netlist_parser import NetlistParser
from pinpilot.verifier import Verifier

CASES = [
    ("case1", "tests/fixtures/yuzuki_esp32s3.net",
     "用板载 WS2812 灯做七色循环，每 4 秒换一次颜色，并打印 PINPilot_OK:GPIO"),
    ("case2", "tests/fixtures/esp8266_schematic.json",
     "连接 Wi-Fi 并打印 IP，并打印 PINPilot_OK:WIFI"),
    ("case3", "tests/fixtures/esp01_schematic.json",
     "用 AT 指令完成配网并打印 PINPilot_OK:AT"),
]

OUT_JSON = os.path.join(ROOT, "docs", "provider_bench.json")


def load(rel):
    nl = EDABridge.load_netlist(os.path.join(ROOT, rel))
    return NetlistParser().parse(nl)


def call_with_retry(fn, tries=4, delay=25):
    """对 429 / 5xx 做指数退避重试：新账号 RPM 限额低时靠等待而不是失败。"""
    for i in range(tries):
        try:
            return fn()
        except urllib.error.HTTPError as exc:
            if exc.code in (429, 500, 502, 503) and i < tries - 1:
                wait = delay * (i + 1)
                print(f"      HTTP {exc.code} 限流，{wait}s 后重试（{i + 1}/{tries - 1}）")
                time.sleep(wait)
                continue
            raise


def main():
    providers = sys.argv[1:] or ["zhipu", "siliconflow"]
    rec = {}
    if os.path.exists(OUT_JSON):
        with open(OUT_JSON, encoding="utf-8") as fh:
            rec = json.load(fh)

    parsed_cache = {}
    for provider in providers:
        rec.setdefault(provider, {})
        for case, fixture, goal in CASES:
            key = f"{case}"
            if rec[provider].get(key, {}).get("ok") is not None:
                print(f"  {provider}/{case} 已有结果，跳过")
                continue
            parsed = parsed_cache.get(case) or load(fixture)
            parsed_cache[case] = parsed
            t0 = time.time()
            try:
                gen = CodeGenerator(provider)
                code = call_with_retry(lambda: gen.generate(parsed, goal))
                ver = Verifier().static_check(code, parsed)
                out_name = os.path.join(ROOT, f"generated_{case}_{provider}.ino")
                with open(out_name, "w", encoding="utf-8") as fh:
                    fh.write(code)
                rec[provider][key] = {
                    "model": getattr(gen.provider, "model", "?"),
                    "chip": parsed["chip"],
                    "ok": bool(ver.ok),
                    "errors": list(ver.errors)[:3],
                    "usage": gen.provider.last_usage,
                    "seconds": round(time.time() - t0, 1),
                    "chars": len(code),
                    "artifact": os.path.basename(out_name),
                }
                print(f"  {provider:12s} {case}  ok={ver.ok}  "
                      f"{round(time.time()-t0,1)}s  {gen.provider.last_usage}")
            except Exception as exc:
                rec[provider][key] = {
                    "ok": None,
                    "error": f"{type(exc).__name__}: {str(exc)[:160]}",
                    "seconds": round(time.time() - t0, 1),
                }
                print(f"  {provider:12s} {case}  FAIL {type(exc).__name__}: {str(exc)[:90]}")
                traceback.print_exc(limit=1)

    os.makedirs(os.path.dirname(OUT_JSON), exist_ok=True)
    with open(OUT_JSON, "w", encoding="utf-8") as fh:
        json.dump(rec, fh, ensure_ascii=False, indent=2)
    print("结果已写入", OUT_JSON)


main()
