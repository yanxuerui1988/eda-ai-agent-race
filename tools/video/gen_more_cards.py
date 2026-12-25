# -*- coding: utf-8 -*-
"""串口证据卡 + 四项验证卡"""
import os
from PIL import Image, ImageDraw, ImageFont

W, H = 1920, 1080
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, '.tmp_video', 'cards')
BG = (12, 14, 18)
BAR = (32, 36, 44)
DIM = (140, 148, 160)
WHITE = (228, 234, 242)
GREEN = (106, 220, 150)
CYAN = (110, 200, 255)
YELLOW = (250, 214, 120)
ACCENT = (61, 220, 151)

F_MONO = r'C:\Windows\Fonts\consola.ttf'
F_REG = r'C:\Windows\Fonts\msyh.ttc'
F_BOLD = r'C:\Windows\Fonts\msyhbd.ttc'


def has_cjk(s):
    return any('\u4e00' <= ch <= '\u9fff' for ch in s)


# ---------- 串口卡 ----------
raw = open(os.path.join(ROOT, '.tmp_video', 'serial_out.txt'),
           encoding='utf-8').read().splitlines()

img = Image.new('RGB', (W, H), BG)
d = ImageDraw.Draw(img)
d.rectangle([0, 0, W, 52], fill=BAR)
for i, c in enumerate(((255, 95, 87), (255, 189, 46), (39, 201, 63))):
    d.ellipse([24 + i * 30, 18, 44 + i * 30, 38], fill=c)
d.text((140, 14), '串口回读  —  COM3 @115200', font=ImageFont.truetype(F_REG, 24), fill=DIM)

f_m = ImageFont.truetype(F_MONO, 30)
f_r = ImageFont.truetype(F_REG, 28)
f_b = ImageFont.truetype(F_BOLD, 34)

y = 130
d.text((64, y), 'PS> python read_serial.py COM3', font=f_m, fill=YELLOW)
y += 60
for ln in raw:
    d.text((64, y), ln, font=f_m, fill=WHITE)
    y += 46

y += 30
d.line([(64, y), (1200, y)], fill=(50, 58, 70), width=2)
y += 28
d.text((64, y), '每 4.00 秒一次换色，与板上灯色同步 —— 代码在跑，不是静止画面', font=f_r, fill=ACCENT)
img.save(os.path.join(OUT, 'term_serial.png'))

# ---------- 四项验证卡 ----------
img = Image.new('RGB', (W, H), BG)
d = ImageDraw.Draw(img)
d.rectangle([0, 0, W, 6], fill=ACCENT)

f_h = ImageFont.truetype(F_BOLD, 56)
f_sub = ImageFont.truetype(F_REG, 30)
f_card_t = ImageFont.truetype(F_REG, 30)
f_card_v = ImageFont.truetype(F_BOLD, 44)
f_card_d = ImageFont.truetype(F_REG, 26)
f_foot = ImageFont.truetype(F_BOLD, 36)

d.text((120, 100), '硬件在环体检 · 四项全通', font=f_h, fill=WHITE)
d.text((122, 180), '静态校验 → 编译 → 烧录 → 串口回读，全部在真实芯片上执行', font=f_sub, fill=DIM)

STAGES = [
    ('静态校验', 'PASS', '0.00s', '引脚是否越出网表'),
    ('编译', 'PASS', '74.99s', 'arduino-cli 真实编译'),
    ('烧录', 'PASS', '8.49s', 'Hash verified 校验'),
    ('串口回读', 'PASS', '0.59s', 'COLOR 标记命中'),
]
cw, ch, gap = 400, 300, 30
x0, y0 = 120, 280
for i, (name, flag, secs, desc) in enumerate(STAGES):
    x = x0 + i * (cw + gap)
    d.rounded_rectangle([x, y0, x + cw, y0 + ch], radius=16, fill=(20, 25, 33), outline=(46, 56, 70), width=2)
    d.text((x + 32, y0 + 30), name, font=f_card_t, fill=DIM)
    d.ellipse([x + 30, y0 + 92, x + 54, y0 + 116], fill=GREEN)
    d.text((x + 66, y0 + 84), flag, font=f_card_v, fill=GREEN)
    d.text((x + 32, y0 + 168), secs, font=f_card_v, fill=WHITE)
    d.text((x + 32, y0 + 232), desc, font=f_card_d, fill=DIM)

d.text((120, 660), '结论：通过      阶段：4      阻断：0', font=f_foot, fill=ACCENT)

f_note = ImageFont.truetype(F_REG, 28)
d.text((120, 760), '芯片 esp32s3　·　网表 tests/fixtures/yuzuki_esp32s3.net　·　代码 generated_yuzuki_esp32s3.ino', font=f_note, fill=DIM)
d.text((120, 812), '同一份构建产物用于编译与烧录，串口回读前用 RTS 硬复位，读到的是刚烧进去的固件', font=f_note, fill=DIM)
img.save(os.path.join(OUT, 'card_report.png'))

for n in ('term_serial.png', 'card_report.png'):
    print(f'  {n}  {os.path.getsize(os.path.join(OUT, n))//1024} KB')
