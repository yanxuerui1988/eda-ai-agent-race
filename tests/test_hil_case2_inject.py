"""tools/hil_case2.py 的 Wi-Fi 占位符替换：五家 Case2 产物用过的写法都要认得出，且只动占位符本身。

各家模型写的占位符并不统一（这是 `--code` 换一家产物时最容易踩的坑）：
  deepseek / qwen / moonshot : "your_SSID" / "YOUR_SSID" + "your_PASSWORD" / "YOUR_PASSWORD"
  siliconflow                : "yourSSID" / "yourPassword"
  zhipu                      : "yourSSID" / "yourPASS"（该产物本身静态+编译不过，不上板，替换照测）
"""

import importlib.util
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _load():
    spec = importlib.util.spec_from_file_location("hil_case2", ROOT / "tools" / "hil_case2.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


hil = _load()

VENDORS = ["deepseek", "qwen", "moonshot", "siliconflow", "zhipu"]
# 固件里应原样保留、不能被替换误伤的字符串
KEEP = ["PINPilot_OK:WIFI", "WIFI_STATUS", "NET_LED", "ESP8266WiFi.h", "Connecting to WiFi"]


def test_every_vendor_placeholder_replaced_and_none_left():
    for v in VENDORS:
        code = (ROOT / f"generated_case2_{v}.ino").read_text(encoding="utf-8")
        assert hil.count_placeholders(code) >= 2, f"{v} 应至少有两处占位符（ssid + password）"
        out = hil.inject_wifi(code, "SSID_X", "PASS_Y")
        assert hil.count_placeholders(out) == 0, f"{v} 替换后仍有占位符残留"
        assert '"SSID_X"' in out and '"PASS_Y"' in out, f"{v} 替换后的值不是带引号的字符串字面量"


def test_other_literals_untouched():
    for v in VENDORS:
        code = (ROOT / f"generated_case2_{v}.ino").read_text(encoding="utf-8")
        out = hil.inject_wifi(code, "SSID_X", "PASS_Y")
        for token in KEEP:
            assert out.count(token) == code.count(token), f"{v} 的非占位符字面量 {token} 被改动"
        # 除占位符之外的字节完全一致：把替换差异抹掉后应当逐字符相等
        import re
        stripped = re.sub(r'"(?:SSID_X|PASS_Y)"', '""', out)
        base = re.sub(r'"(?:your[_\s]?ssid|your[_\s]?pass(?:word)?)"', '""', code, flags=re.IGNORECASE)
        assert stripped == base


def test_siliconflow_two_occurrences_both_replaced():
    code = (ROOT / "generated_case2_siliconflow.ino").read_text(encoding="utf-8")
    out = hil.inject_wifi(code, "SSID_X", "PASS_Y")
    # WiFi.begin(...) 和 loop 里的重连各出现一次 SSID / 密码
    assert out.count('"SSID_X"') == 2 and out.count('"PASS_Y"') == 2