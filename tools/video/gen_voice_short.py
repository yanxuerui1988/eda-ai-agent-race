# -*- coding: utf-8 -*-
"""传播版（约 100 秒）配音：12 句，节奏比 61 秒主片快一点，信息密度更高。"""
import asyncio
import os

import edge_tts

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, '.tmp_video')
os.makedirs(OUT, exist_ok=True)

VOICE = 'zh-CN-YunjianNeural'
RATE = '+10%'

LINES = [
    'AI 给你的引脚号，你敢直接烧吗？我见过三种翻车：把物理脚号当成 GPIO、编出不存在的脚、还有修好一个报错顺手删掉三处功能。',
    '这是立创开源平台上一块真实的 ESP32-S3 工程，网表三十二条引脚，AI 直接把物理脚号翻成 GPIO。',
    '引脚复用表、外设型号、方向，一条条列出来，不是模型猜的。',
    '它输出了完整固件，板载 WS2812 数据脚 GPIO38。',
    '编译、烧录、串口回读，四阶段全 PASS，耗时都是真的。',
    '灯真的亮了，七色循环、呼吸渐变，这是手机实拍。',
    '串口每一步都有回读，代码在跑，不是静止画面。',
    '报错也不是终点：结构化错误回灌，自动改版再验一轮。',
    '更狠的一次在小智 AI 成品机上：八根脚、三个外设，OLED 地址、麦克风采样、喇叭音调，全部板端回读通过。',
    '但我们不藏坏消息：现行规则静态只有十一比十五，网表脚采用三比十，case1 五家模型一个都没照网表写。所以结论只有一句：网表是假设，板子是判据。',
    '五秒上手：查脚、出图、上板。',
    '关注嘉立创 EDA AI 生态热身赛。',
]


async def main():
    for i, text in enumerate(LINES, 1):
        path = os.path.join(OUT, f'svoice_{i}.mp3')
        if os.path.exists(path) and os.path.getsize(path) > 1000:
            print(f'  {i}. 已存在，跳过')
            continue
        await edge_tts.Communicate(text, VOICE, rate=RATE).save(path)
        print(f'  {i}. 生成完成 {os.path.getsize(path)} 字节')
    print('全部就绪')


asyncio.run(main())
