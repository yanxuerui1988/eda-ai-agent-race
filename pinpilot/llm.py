"""llm.py — 大模型适配层（多模型，兼容性加分）

职责：
    1. 统一 LLMProvider 接口，屏蔽 DeepSeek / MiniMax / Claude / 通义 差异；
    2. 注入芯片手册约束到 system prompt，抑制"引脚幻觉"；
    3. 支持同一组测试样例横向实测多家厂商。
"""

from __future__ import annotations

import os
import urllib.request
import json
from typing import Any, Dict, List, Optional

# 芯片手册约束摘要（注入 system prompt，抑制幻觉）
CHIP_CONSTRAINTS = {
    "esp32s3": (
        "ESP32-S3: Arduino-ESP32 core 2.0.17。GPIO 0-48，"
        "注意 GPIO26-32 连接 flash/psram 不可用；strapping 引脚 0/3/45/46 上电需谨慎。"
        "引脚操作统一用 Arduino API（pinMode/digitalWrite/digitalRead/analogWrite）。"
    ),
    "esp32": (
        "ESP32: 使用 ESP-IDF 或 Arduino-ESP32。GPIO 0-39，"
        "GPIO34-39 仅输入；strapping 引脚 0/2/15 上电需谨慎。"
    ),
    "esp8266": (
        "ESP8266: 使用 Arduino-ESP8266 或 RTOS SDK。GPIO 0-16，"
        "启动时 GPIO0 拉低进烧录模式；GPIO15 启动需为低；WiFi 用 ESP8266WiFi.h。"
    ),
    "esp01": (
        "ESP-01/ESP-01S: ESP8266 核心，仅引出 GPIO0/GPIO2 与 UART。"
        "通常烧 AT 固件，通过 UART 发送 AT 指令（AT+CWJAP 配网）；"
        "波特率常见 115200 或 9600。"
    ),
}

SYSTEM_PROMPT = """你是嵌入式固件代码生成助手。严格按以下规则：
1. 只能使用输入引脚复用表中给出的引脚编号，不得编造未出现的引脚。
2. 遵守芯片手册约束：{constraints}
3. 输出 Arduino 框架的 .ino 代码（setup()/loop()），引脚操作统一用 Arduino API
   （pinMode/digitalWrite/digitalRead/analogWrite/delay），不要用 ESP-IDF 的
   app_main、gpio_set_direction、gpio_set_level、vTaskDelay。
4. 本机工具链固定在 Arduino-ESP32 core 2.0.17，不认识 core 3.x 新增的
   rgbLedWrite()/neopixelWrite()。WS2812/WS2812B/WS2812C 一律用 Adafruit_NeoPixel：
   #include <Adafruit_NeoPixel.h> + Adafruit_NeoPixel strip(N, PIN, NEO_GRB + NEO_KHZ800)。
5. 只允许 include Arduino 自带库与已装第三方库（当前：Adafruit_NeoPixel）。
   需要别的库时不要直接 include 不存在的头文件。
6. 只输出代码与简短中文注释，不要解释性文字包裹代码块。
7. 为关键功能打印形如 PINPilot_OK:<TAG> 的串口标记，便于硬件在环验证。
"""


class LLMProvider:
    """大模型统一接口基类。"""

    name = "base"
    model = "base"

    def __init__(self) -> None:
        self.last_usage: Optional[Dict[str, Any]] = None

    def generate(self, prompt: str, chip: str) -> str:
        raise NotImplementedError


def _use_mock() -> bool:
    """离线 mock 模式：设置 PINPILOT_MOCK=1 强制走 mock，便于无 Key 环境复现。"""
    return os.getenv("PINPILOT_MOCK", "0") == "1"


class OpenAICompatibleProvider(LLMProvider):
    """通用 OpenAI 兼容适配器：新增一家厂商只需声明 base_url / key_env / model。

    兼容性加分的关键：同一组测试样例横向跑多家时，生成侧约束
    （CHIP_CONSTRAINTS + SYSTEM_PROMPT + temperature）完全一致，
    只有厂商与模型名不同，结果才具备可比性。
    """

    base_url = ""
    base_env = ""
    key_env = ""
    model = ""
    model_env = ""
    # 采样温度：默认 0.2 保证可比性；个别模型（如 Kimi k3）只接受 1，由子类覆盖。
    temperature = 0.2

    def generate(self, prompt: str, chip: str) -> str:
        api_key = os.getenv(self.key_env) if self.key_env else None
        if _use_mock() or not api_key:
            return _mock_generate(prompt, chip, self.name)
        base = os.getenv(self.base_env, self.base_url) if self.base_env else self.base_url
        model = os.getenv(self.model_env, self.model) if self.model_env else self.model
        url = base.rstrip("/") + "/chat/completions"
        return _call_openai_compatible(
            url, api_key, model, prompt, chip, self, temperature=self.temperature
        )


class DeepSeekProvider(LLMProvider):
    name = "deepseek"
    # 当前可用模型：deepseek-v4-pro（推理）/ deepseek-flash；可用 DEEPSEEK_MODEL 覆盖。
    model = os.getenv("DEEPSEEK_MODEL", "deepseek-v4-pro")

    def generate(self, prompt: str, chip: str) -> str:
        api_key = os.getenv("DEEPSEEK_API_KEY")
        if _use_mock() or not api_key:
            return _mock_generate(prompt, chip, self.name)
        return _call_openai_compatible(
            "https://api.deepseek.com/chat/completions", api_key, self.model, prompt, chip, self
        )


class MiniMaxProvider(LLMProvider):
    name = "minimax"
    model = "MiniMax-Text-01"

    def generate(self, prompt: str, chip: str) -> str:
        api_key = os.getenv("MINIMAX_API_KEY")
        if _use_mock() or not api_key:
            return _mock_generate(prompt, chip, self.name)
        return _call_openai_compatible(
            "https://api.minimax.chat/v1/chat/completions", api_key, self.model, prompt, chip, self
        )


class ClaudeProvider(LLMProvider):
    name = "claude"
    model = "claude-3-5-sonnet"

    def generate(self, prompt: str, chip: str) -> str:
        # 占位：接入 Anthropic SDK；无 key 或 mock 模式时走 mock
        api_key = os.getenv("ANTHROPIC_API_KEY")
        if _use_mock() or not api_key:
            return _mock_generate(prompt, chip, self.name)
        return _mock_generate(prompt, chip, self.name)  # TODO: Anthropic 实现


class QwenProvider(LLMProvider):
    name = "qwen"
    # 模型可用 DASHSCOPE_MODEL 覆盖；业务空间专属域名可用 DASHSCOPE_BASE_URL 覆盖。
    model = os.getenv("DASHSCOPE_MODEL", "qwen-plus")

    def generate(self, prompt: str, chip: str) -> str:
        api_key = os.getenv("DASHSCOPE_API_KEY")
        if _use_mock() or not api_key:
            return _mock_generate(prompt, chip, self.name)
        base = os.getenv(
            "DASHSCOPE_BASE_URL",
            "https://dashscope.aliyuncs.com/compatible-mode/v1",
        )
        url = base.rstrip("/") + "/chat/completions"
        return _call_openai_compatible(
            url, api_key, self.model, prompt, chip, self,
        )


class MoonshotProvider(OpenAICompatibleProvider):
    """月之暗面 Kimi（OpenAI 兼容）。Key 环境变量：MOONSHOT_API_KEY。"""

    name = "moonshot"
    base_url = "https://api.moonshot.cn/v1"
    base_env = "MOONSHOT_BASE_URL"
    key_env = "MOONSHOT_API_KEY"
    # 2026-12 实测：moonshot-v1-8k 已下线，控制台仅余 kimi-k3 / kimi-k3.1-pro
    model = "kimi-k3"
    model_env = "MOONSHOT_MODEL"
    # kimi-k3 拒绝 temperature != 1（实测报 invalid temperature: only 1 is allowed）
    temperature = 1.0


class ZhipuProvider(OpenAICompatibleProvider):
    """智谱 GLM（OpenAI 兼容）。glm-4-flash 有免费额度。Key：ZHIPU_API_KEY。"""

    name = "zhipu"
    base_url = "https://open.bigmodel.cn/api/paas/v4"
    base_env = "ZHIPU_BASE_URL"
    key_env = "ZHIPU_API_KEY"
    model = "glm-4-flash"
    model_env = "ZHIPU_MODEL"


class SiliconFlowProvider(OpenAICompatibleProvider):
    """硅基流动（OpenAI 兼容，聚合开源模型）。Key：SILICONFLOW_API_KEY。"""

    name = "siliconflow"
    base_url = "https://api.siliconflow.cn/v1"
    base_env = "SILICONFLOW_BASE_URL"
    key_env = "SILICONFLOW_API_KEY"
    model = "Qwen/Qwen2.5-7B-Instruct"
    model_env = "SILICONFLOW_MODEL"


PROVIDERS = {
    "deepseek": DeepSeekProvider,
    "minimax": MiniMaxProvider,
    "claude": ClaudeProvider,
    "qwen": QwenProvider,
    "moonshot": MoonshotProvider,
    "zhipu": ZhipuProvider,
    "siliconflow": SiliconFlowProvider,
}


def get_provider(name: str) -> LLMProvider:
    name = name.lower()
    if name not in PROVIDERS:
        raise ValueError(f"未知模型: {name}，可选: {list(PROVIDERS)}")
    return PROVIDERS[name]()


def build_messages(prompt: str, chip: str) -> List[Dict[str, str]]:
    """构造 messages，注入芯片手册约束。"""
    system = SYSTEM_PROMPT.format(constraints=CHIP_CONSTRAINTS.get(chip, ""))
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": prompt},
    ]


def _call_openai_compatible(
    url: str, api_key: str, model: str, prompt: str, chip: str,
    provider: Optional[LLMProvider] = None,
    temperature: float = 0.2,
) -> str:
    """调用 OpenAI 兼容接口；把 token 用量挂到 provider.last_usage 便于实测留痕。"""
    payload = {
        "model": model,
        "messages": build_messages(prompt, chip),
        "temperature": temperature,
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
    )
    with urllib.request.urlopen(req, timeout=90) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    if provider is not None:
        provider.last_usage = data.get("usage")
    return data["choices"][0]["message"]["content"]


def _mock_generate(prompt: str, chip: str, provider: str) -> str:
    """无 API Key 时的可运行 mock：按芯片返回带验证标记的示例代码。"""
    if chip == "esp8266":
        return (
            '// generated by PinPilot (' + provider + ')\n'
            '#include <ESP8266WiFi.h>\n'
            'void setup(){Serial.begin(115200);'
            'WiFi.mode(WIFI_STA);WiFi.begin("SSID","PASS");'
            'while(WiFi.status()!=WL_CONNECTED)delay(500);'
            'Serial.println("PINPilot_OK:WIFI");'
            'Serial.println(WiFi.localIP());}\n'
            'void loop(){}\n'
        )
    if chip == "esp01":
        return (
            '// generated by PinPilot (' + provider + ')\n'
            'void setup(){Serial.begin(115200);'
            'Serial.println("AT+CWJAP=\\"SSID\\",\\"PASS\\"");'
            'delay(3000);}\n'
            'void loop(){if(Serial.available()){'
            'String r=Serial.readString();'
            'if(r.indexOf("OK")>=0)Serial.println("PINPilot_OK:AT");}}\n'
        )
    # esp32s3 / esp32 默认 GPIO 输出示例
    return (
        '// generated by PinPilot (' + provider + ')\n'
        '#define LED_PIN 2\n'
        'void setup(){pinMode(LED_PIN,OUTPUT);'
        'Serial.begin(115200);}\n'
        'void loop(){digitalWrite(LED_PIN,HIGH);delay(500);'
        'digitalWrite(LED_PIN,LOW);delay(500);'
        'Serial.println("PINPilot_OK:GPIO");}\n'
    )
