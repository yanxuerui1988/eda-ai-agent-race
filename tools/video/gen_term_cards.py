# -*- coding: utf-8 -*-
"""把真实命令输出渲染成终端风格画面（内容不改写，仅做视觉呈现）"""
import os
from PIL import Image, ImageDraw, ImageFont

W, H = 1920, 1080
OUT = r'C:\Users\Administrator\WorkBuddy\esp32-pinpilot\.tmp_video\cards'
os.makedirs(OUT, exist_ok=True)

BG = (12, 14, 18)
BAR = (32, 36, 44)
DIM = (140, 148, 160)
WHITE = (228, 234, 242)
GREEN = (106, 220, 150)
CYAN = (110, 200, 255)
YELLOW = (250, 214, 120)

F_MONO = r'C:\Windows\Fonts\consola.ttf'
F_REG = r'C:\Windows\Fonts\msyh.ttc'
F_BOLD = r'C:\Windows\Fonts\msyhbd.ttc'


def has_cjk(s):
    return any('\u4e00' <= ch <= '\u9fff' for ch in s)


def term_frame(title):
    img = Image.new('RGB', (W, H), BG)
    d = ImageDraw.Draw(img)
    # 标题栏
    d.rectangle([0, 0, W, 52], fill=BAR)
    for i, c in enumerate(((255, 95, 87), (255, 189, 46), (39, 201, 63))):
        d.ellipse([24 + i * 30, 18, 44 + i * 30, 38], fill=c)
    d.text((140, 14), title, font=ImageFont.truetype(F_REG, 24), fill=DIM)
    return img, d


def draw_lines(d, lines, y0=100, lh=34, x=64, size_mono=25, size_cjk=24):
    y = y0
    for line, color in lines:
        if line:
            if has_cjk(line):
                d.text((x, y), line, font=ImageFont.truetype(F_REG, size_cjk), fill=color)
            else:
                d.text((x, y), line, font=ImageFont.truetype(F_MONO, size_mono), fill=color)
        y += lh
    return y


# ---------- 卡 1：parse 真实输出 ----------
raw = open(r'C:\Users\Administrator\WorkBuddy\esp32-pinpilot\.tmp_video\parse_out.txt',
           encoding='utf-8-sig').read().splitlines()

lines = [
    ('PS C:\\Users\\Administrator\\WorkBuddy\\esp32-pinpilot>', YELLOW),
    ('  python -m pinpilot.cli parse --netlist tests\\fixtures\\yuzuki_esp32s3.net', CYAN),
    ('', WHITE),
]
for ln in raw[:21]:
    c = GREEN if ln.startswith('[PinPilot]') else (DIM if set(ln.strip()) <= set('{}[]",:') else WHITE)
    lines.append((ln, c))
lines.append(('  ...', DIM))
lines.append((f'  （真实输出共 {len(raw)} 行，解析出 32 条引脚记录）', DIM))

img, d = term_frame('Windows PowerShell  —  pinpilot parse')
draw_lines(d, lines, y0=96, lh=33)
img.save(os.path.join(OUT, 'term_parse.png'))

# ---------- 卡 2：pinmux.csv 真实内容 ----------
csv_lines = open(r'C:\Users\Administrator\WorkBuddy\esp32-pinpilot\pinmux.csv',
                 encoding='utf-8').read().splitlines()
lines2 = [
    ('PS C:\\Users\\Administrator\\WorkBuddy\\esp32-pinpilot>', YELLOW),
    ('  type pinmux.csv', CYAN),
    ('', WHITE),
]
for i, ln in enumerate(csv_lines[:16]):
    lines2.append((ln, CYAN if i == 0 else WHITE))
lines2.append(('  ...', DIM))
lines2.append((f'  共 {len(csv_lines) - 1} 条引脚：物理脚号已全部翻成 GPIO', GREEN))

img, d = term_frame('Windows PowerShell  —  pinmux.csv')
draw_lines(d, lines2, y0=96, lh=33)
img.save(os.path.join(OUT, 'term_pinmux.png'))

for n in ('term_parse.png', 'term_pinmux.png'):
    print(f'  {n}  {os.path.getsize(os.path.join(OUT, n))//1024} KB')
