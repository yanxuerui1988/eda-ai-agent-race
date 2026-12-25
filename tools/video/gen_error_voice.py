# -*- coding: utf-8 -*-
"""异常处理集：引言卡 + 7 段配音"""
import asyncio
import os
from PIL import Image, ImageDraw, ImageFont
import edge_tts

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
TMP = os.path.join(ROOT, '.tmp_video')
CARDS = os.path.join(TMP, 'cards')
W, H = 1920, 1080

F_BOLD = r'C:\Windows\Fonts\msyhbd.ttc'
F_REG = r'C:\Windows\Fonts\msyh.ttc'
WHITE = (228, 234, 242)
DIM = (150, 158, 170)
GREEN = (106, 220, 150)
RED = (255, 120, 110)

# ---------- 引言卡 ----------
img = Image.new('RGB', (W, H), (10, 12, 16))
d = ImageDraw.Draw(img)
d.rectangle([0, 0, W, 8], fill=GREEN)

# 背景网格
for gx in range(0, W, 48):
    d.line([(gx, 0), (gx, H)], fill=(18, 21, 26))
for gy in range(0, H, 48):
    d.line([(0, gy), (W, gy)], fill=(18, 21, 26))

d.text((110, 250), 'AI 生成的固件', font=ImageFont.truetype(F_BOLD, 92), fill=WHITE)
d.text((110, 372), '出错了怎么办？', font=ImageFont.truetype(F_BOLD, 92), fill=RED)

d.rectangle([110, 540, 110 + 620, 544], fill=(60, 66, 78))
d.text((110, 590), '三次真实失败 · 错误原文回灌 · 下一轮自己改对',
       font=ImageFont.truetype(F_REG, 40), fill=DIM)

d.text((110, 720), 'PinPilot  ·  第 2 集', font=ImageFont.truetype(F_BOLD, 44), fill=GREEN)
d.text((110, 950), '#嘉立创EDA AI生态热身赛', font=ImageFont.truetype(F_REG, 34), fill=(200, 200, 120))
img.save(os.path.join(CARDS, 'err_intro.png'))
print('引言卡已生成')

# ---------- 配音 ----------
VOICE = 'zh-CN-YunjianNeural'
RATE = '+8%'
LINES = [
    '上一条视频，一切顺利。这一条讲它不顺的时候——三次真实失败，看它是怎么自己爬起来的。',
    '第一次，模型编了一个网表里根本不存在的引脚。程序在编译之前就把它拦下来，错误原文直接回灌给模型。',
    '第二次，编译真的挂了。模型调了 I2C 的接口，却忘了写 include。编译器报的错，原样收进结构化回灌。',
    '回灌不是重跑一遍碰运气，是把手上的报错原文带回模型，让它照着改。下一轮，一轮就过。',
    '第三次，甚至不是模型的问题。换到板子的 OTG 口，端口从 COM5 变成 COM3，编译烧录全过，串口一条都读不到。',
    '原因是原生 USB 口没启用 CDC，Serial 输出根本不出来。现在程序按端口 VID 自己判断，加不加这个参数不用人记。',
    '异常处理不是包一层 try catch。是每一步都有判据，错了能说清错在哪，下一轮能改对。',
]


async def main():
    for i, text in enumerate(LINES, 1):
        path = os.path.join(TMP, f'errvoice_{i}.mp3')
        if os.path.exists(path) and os.path.getsize(path) > 1000:
            print(f'  {i}. 已存在，跳过')
            continue
        await edge_tts.Communicate(text, VOICE, rate=RATE).save(path)
        print(f'  {i}. 生成 {os.path.getsize(path)} 字节')
    print('配音就绪')

asyncio.run(main())
