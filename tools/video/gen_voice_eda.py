# -*- coding: utf-8 -*-
"""EDA 画板版（约 100 秒）配音：9 句，覆盖 原理图 → 连线 → DRC → PCB → 布线 → 铺铜 → 成绩。"""
import asyncio
import os

import edge_tts

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, '.tmp_video')
os.makedirs(OUT, exist_ok=True)

VOICE = 'zh-CN-YunjianNeural'
RATE = '+12%'

LINES = [
    '上一条视频被驳回了，理由只有一条：没看到 AI 在嘉立创 EDA 里真的画电路。这条视频全程屏幕录屏，从一张空原理图开始。',
    '一块 ESP32-C3 控制板，十五个器件。AI 调用嘉立创 EDA 官方命令行，一个一个放进原理图里。',
    '五十四根导线、十一处悬空脚标记，按网表逐根连好。',
    '原理图 DRC 零违规，导出网表。',
    '切到 PCB，一键导入十五个器件，画出 1800 乘 1200 密耳的板框，再按信号走向逐个摆位。',
    '启动自动布线。真实耗时八十一秒，这里加速播放。',
    '底层整板铺 GND 铜皮，重建铜区。PCB 的 DRC 同样是零违规。',
    '器件、走线、铜皮、检查，全部由 AI 在嘉立创 EDA 专业版里真实生成，工程文件可以打开复核。',
    '嘉立创 EDA AI 生态热身赛，AI Agent 赛道，关注就有后续。',
]


async def main():
    for i, text in enumerate(LINES, 1):
        path = os.path.join(OUT, f'evoice_{i}.mp3')
        if os.path.exists(path) and os.path.getsize(path) > 1000:
            print(f'  {i}. 已存在，跳过')
            continue
        await edge_tts.Communicate(text, VOICE, rate=RATE).save(path)
        print(f'  {i}. 生成完成 {os.path.getsize(path)} 字节')
    print('全部就绪')


asyncio.run(main())