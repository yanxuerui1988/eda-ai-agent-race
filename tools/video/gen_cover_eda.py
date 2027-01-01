# -*- coding: utf-8 -*-
"""EDA 画板实测版封面（竖屏 1080x1440 / 横屏 1920x1080）。

主视觉 = 录屏最后一帧（铺铜 + 走线 + DRC 0 的成品板）里裁出来的 PCB 区域，不是渲染图。
"""
import os
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, 'docs')
REC = os.environ.get('EDA_REC', os.path.join(os.path.expanduser('~'), 'WorkBuddy', 'pinpilot_board_demo', 'rec_replay'))
SRC = os.path.join(REC, 'f01332_342.972.jpg')

BG = (11, 14, 20)
ACCENT = (61, 220, 151)
ACCENT2 = (86, 182, 255)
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


def board_crop():
    im = Image.open(SRC).convert('RGB')
    # 录屏帧 1920x1080 里 PCB 画布区（紫色板框 + 铺铜 + 走线）
    return im.crop((432, 108, 1470, 792))


def vertical(board):
    w, h = 1080, 1440
    img = Image.new('RGB', (w, h), BG)
    d = ImageDraw.Draw(img)
    grid(d, w, h)
    d.text((64, 60), 'AI 在嘉立创 EDA 里', font=ImageFont.truetype(F_BOLD, 68), fill=WHITE)
    d.text((64, 150), '从空图纸画出一块 PCB', font=ImageFont.truetype(F_BOLD, 68), fill=ACCENT)
    d.text((64, 252), '全程真实录屏 · 未加速画面已标注', font=ImageFont.truetype(F_REG, 32), fill=DIM)

    bw = 952
    bh = int(board.height * bw / board.width)
    b = board.resize((bw, bh), Image.LANCZOS)
    x0, y0 = 64, 318
    d.rectangle([x0 - 4, y0 - 4, x0 + bw + 4, y0 + bh + 4], outline=(61, 220, 151), width=4)
    img.paste(b, (x0, y0))

    y = y0 + bh + 36
    rows = ['原理图 15 器件 / 54 导线 → DRC 0 违规',
            'PCB 双面自动布线 → 底层 GND 铺铜 → DRC 0 违规',
            '调的是嘉立创 EDA 官方命令行 lceda-pro']
    for s in rows:
        d.text((64, y), '▸', font=ImageFont.truetype(F_BOLD, 30), fill=ACCENT)
        d.text((104, y), s, font=ImageFont.truetype(F_BOLD, 30), fill=WHITE)
        y += 54

    d.text((64, 1310), 'PinPilot · #嘉立创EDA AI生态热身赛', font=ImageFont.truetype(F_BOLD, 34), fill=GOLD)
    p = os.path.join(OUT, '封面_EDA画板_竖屏.png')
    img.save(p)
    print(p, os.path.getsize(p) // 1024, 'KB')


def horizontal(board):
    w, h = 1920, 1080
    img = Image.new('RGB', (w, h), BG)
    d = ImageDraw.Draw(img)
    grid(d, w, h)
    d.text((100, 140), 'AI 在嘉立创 EDA 专业版里', font=ImageFont.truetype(F_BOLD, 66), fill=WHITE)
    d.text((100, 232), '从空图纸画出一块 PCB', font=ImageFont.truetype(F_BOLD, 76), fill=ACCENT)
    d.line([(100, 380), (900, 380)], fill=(40, 48, 60), width=3)
    rows = ['原理图：15 器件 · 54 导线 · DRC 0',
            'PCB：自动布线 · 底层铺铜 · DRC 0',
            '全程屏幕录屏，调 lceda-pro 官方命令行']
    y = 420
    for s in rows:
        d.text((100, y), s, font=ImageFont.truetype(F_REG, 42), fill=WHITE)
        y += 76
    d.text((100, 700), '#嘉立创EDA AI生态热身赛', font=ImageFont.truetype(F_BOLD, 46), fill=GOLD)
    d.text((100, 780), 'PinPilot · esp32-pinpilot', font=ImageFont.truetype(F_REG, 36), fill=ACCENT2)

    bw = 800
    bh = int(board.height * bw / board.width)
    b = board.resize((bw, bh), Image.LANCZOS)
    x0, y0 = 1030, (h - bh) // 2
    d.rectangle([x0 - 4, y0 - 4, x0 + bw + 4, y0 + bh + 4], outline=(61, 220, 151), width=4)
    img.paste(b, (x0, y0))
    p = os.path.join(OUT, '封面_EDA画板_横屏.png')
    img.save(p)
    print(p, os.path.getsize(p) // 1024, 'KB')


b = board_crop()
vertical(b)
horizontal(b)
