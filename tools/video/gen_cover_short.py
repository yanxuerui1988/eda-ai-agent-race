# -*- coding: utf-8 -*-
"""传播版封面（1080x1440，抖音/小红书竖屏封面；B站用 16:9 版）。

封面只放钩子与结论，不放数字堆：数字在片子里。
"""
import os
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, 'docs')
os.makedirs(OUT, exist_ok=True)

BG = (11, 14, 20)
ACCENT = (61, 220, 151)
WARN = (255, 120, 110)
GOLD = (255, 196, 92)
DIM = (150, 160, 175)
WHITE = (236, 240, 245)

F_BOLD = r'C:\Windows\Fonts\msyhbd.ttc'
F_REG = r'C:\Windows\Fonts\msyh.ttc'
F_MONO = r'C:\Windows\Fonts\consola.ttf'


def grid(d, w, h):
    for x in range(0, w, 72):
        d.line([(x, 0), (x, h)], fill=(18, 22, 30), width=1)
    for y in range(0, h, 72):
        d.line([(0, y), (w, y)], fill=(18, 22, 30), width=1)
    d.rectangle([0, 0, w, 8], fill=ACCENT)


def vertical():
    w, h = 1080, 1440
    img = Image.new('RGB', (w, h), BG)
    d = ImageDraw.Draw(img)
    grid(d, w, h)

    d.text((80, 150), 'AI 给的引脚号，', font=ImageFont.truetype(F_BOLD, 88), fill=WHITE)
    d.text((80, 260), '你敢直接烧吗？', font=ImageFont.truetype(F_BOLD, 88), fill=WARN)

    d.line([(80, 420), (1000, 420)], fill=(40, 48, 60), width=3)
    d.text((80, 460), '三种真实翻车，全踩过：', font=ImageFont.truetype(F_REG, 42), fill=DIM)
    rows = ['物理脚号当 GPIO', '编出不存在的脚', '修好报错删掉功能']
    y = 540
    for i, s in enumerate(rows, 1):
        d.ellipse([80, y + 4, 112, y + 36], outline=WARN, width=3)
        d.text((96, y + 20), str(i), font=ImageFont.truetype(F_BOLD, 26), fill=WARN, anchor='mm')
        d.text((140, y), s, font=ImageFont.truetype(F_BOLD, 52), fill=WHITE)
        y += 100

    d.line([(80, 900), (1000, 900)], fill=(40, 48, 60), width=3)
    d.text((80, 940), '所以：网表是假设', font=ImageFont.truetype(F_REG, 46), fill=DIM)
    d.text((80, 1005), '板子是判据', font=ImageFont.truetype(F_BOLD, 96), fill=ACCENT)

    d.text((80, 1180), 'ESP32-S3 真板实测 · 8 脚全外设回读', font=ImageFont.truetype(F_REG, 34), fill=DIM)
    d.text((80, 1240), 'PinPilot  ·  嘉立创 EDA AI 生态热身赛', font=ImageFont.truetype(F_REG, 34), fill=WHITE)
    d.text((80, 1330), '#嘉立创EDA AI生态热身赛', font=ImageFont.truetype(F_BOLD, 38), fill=GOLD)
    p = os.path.join(OUT, '封面_传播版_竖屏.png')
    img.save(p)
    print(p, os.path.getsize(p) // 1024, 'KB')


def horizontal():
    w, h = 1920, 1080
    img = Image.new('RGB', (w, h), BG)
    d = ImageDraw.Draw(img)
    grid(d, w, h)
    d.text((120, 250), 'AI 给的引脚号，你敢直接烧吗？', font=ImageFont.truetype(F_BOLD, 92), fill=WHITE)
    d.text((120, 370), '三种真实翻车 → 让代码过真机', font=ImageFont.truetype(F_REG, 52), fill=WARN)
    d.line([(120, 500), (1800, 500)], fill=(40, 48, 60), width=3)
    d.text((120, 540), '网表是假设，板子是判据。', font=ImageFont.truetype(F_BOLD, 76), fill=ACCENT)
    d.text((120, 670), 'ESP32-S3 真板实测 · 8 根脚 / 3 个外设串口回读 PASS', font=ImageFont.truetype(F_REG, 40), fill=DIM)
    d.text((120, 750), 'github.com/yanxuerui1988/eda-ai-agent-race', font=ImageFont.truetype(F_MONO, 34), fill=(86, 182, 255))
    d.text((120, 880), '#嘉立创EDA AI生态热身赛', font=ImageFont.truetype(F_BOLD, 44), fill=GOLD)
    p = os.path.join(OUT, '封面_传播版_横屏.png')
    img.save(p)
    print(p, os.path.getsize(p) // 1024, 'KB')


vertical()
horizontal()
