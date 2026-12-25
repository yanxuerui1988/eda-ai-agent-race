# -*- coding: utf-8 -*-
"""生成 PinPilot 演示视频的片头/代码/片尾卡片（1920x1080）"""
import os
from PIL import Image, ImageDraw, ImageFont

W, H = 1920, 1080
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, '.tmp_video', 'cards')
os.makedirs(OUT, exist_ok=True)

BG = (11, 14, 20)
ACCENT = (61, 220, 151)
ACCENT2 = (86, 182, 255)
DIM = (138, 148, 163)
WHITE = (236, 240, 245)

F_BOLD = r'C:\Windows\Fonts\msyhbd.ttc'
F_REG = r'C:\Windows\Fonts\msyh.ttc'
F_MONO = r'C:\Windows\Fonts\consola.ttf'
F_MONO_B = r'C:\Windows\Fonts\consolab.ttf'


def base():
    img = Image.new('RGB', (W, H), BG)
    d = ImageDraw.Draw(img)
    # 细网格
    for x in range(0, W, 80):
        d.line([(x, 0), (x, H)], fill=(18, 22, 30), width=1)
    for y in range(0, H, 80):
        d.line([(0, y), (W, y)], fill=(18, 22, 30), width=1)
    # 顶部强调条
    d.rectangle([0, 0, W, 6], fill=ACCENT)
    return img, d


def text(d, xy, s, font, fill, anchor='la'):
    d.text(xy, s, font=font, fill=fill, anchor=anchor)


def has_cjk(s: str) -> bool:
    return any('\u4e00' <= ch <= '\u9fff' or ch in '（）：，' for ch in s)


# ---------------- 片头 ----------------
img, d = base()
f_title = ImageFont.truetype(F_BOLD, 132)
f_sub = ImageFont.truetype(F_REG, 52)
f_flow = ImageFont.truetype(F_MONO, 34)
f_tag = ImageFont.truetype(F_REG, 36)

text(d, (140, 330), 'PinPilot', f_title, ACCENT)
text(d, (146, 500), '把嘉立创 EDA 的工程网表，', f_sub, WHITE)
text(d, (146, 575), '变成能烧进芯片的固件', f_sub, WHITE)

flow = 'NETLIST  ->  BSP  ->  FIRMWARE  ->  REAL BOARD'
text(d, (146, 730), flow, f_flow, ACCENT2)

d.line([(140, 810), (980, 810)], fill=(40, 48, 60), width=2)
text(d, (140, 850), '真实开源工程 · 真实芯片 · 真实串口回读', f_tag, DIM)
text(d, (140, 960), '#嘉立创EDA AI生态热身赛', f_tag, (255, 196, 92))

# 右侧七色圆点：对应固件里的红绿蓝黄青品红白
RING = [(255, 78, 78), (86, 220, 120), (86, 140, 255), (255, 210, 86),
        (86, 226, 226), (214, 96, 255), (240, 244, 250)]
cx0, cy = 1215, 410
for i, c in enumerate(RING):
    cx = cx0 + i * 92
    # 外发光
    for r, a in ((46, 26), (36, 45), (28, 70)):
        glow = Image.new('RGBA', (r * 2, r * 2), (0, 0, 0, 0))
        ImageDraw.Draw(glow).ellipse([0, 0, r * 2 - 1, r * 2 - 1], fill=c + (a,))
        img.paste(glow, (cx - r, cy - r), glow)
    d.ellipse([cx - 20, cy - 20, cx + 20, cy + 20], fill=c)

text(d, (1215, 490), 'WS2812 · GPIO38', ImageFont.truetype(F_MONO, 28), DIM)
text(d, (1215, 545), '七色循环 · 呼吸渐变', ImageFont.truetype(F_REG, 28), DIM)
img.save(os.path.join(OUT, 'card_intro.png'))

# ---------------- 代码卡 ----------------
CODE = [
    ('#include <Adafruit_NeoPixel.h>', DIM),
    ('', WHITE),
    ('// 板载 WS2812 实际数据脚：GPIO38（逐脚实测确认）', (110, 200, 140)),
    ('#define PIN_WS2812 38', (255, 214, 102)),
    ('#define COLOR_HOLD_MS 4000UL', WHITE),
    ('', WHITE),
    ('Adafruit_NeoPixel strip(LED_NUM, PIN_WS2812, NEO_GRB + NEO_KHZ800);', WHITE),
    ('', WHITE),
    ('void loop() {', WHITE),
    ('    if (now - colorStartMs >= COLOR_HOLD_MS) {', WHITE),
    ('        colorIndex = (colorIndex + 1) % COLOR_COUNT;', WHITE),
    ('        Serial.print("COLOR:");', ACCENT2),
    ('    }', WHITE),
    ('    strip.setBrightness(breathe * 255.0f);', WHITE),
    ('    strip.show();', WHITE),
    ('}', WHITE),
]

img, d = base()
f_ct = ImageFont.truetype(F_BOLD, 46)
f_code = ImageFont.truetype(F_MONO, 32)
f_meta = ImageFont.truetype(F_REG, 30)

text(d, (120, 90), 'AI 生成的固件', f_ct, WHITE)
text(d, (120, 160), 'generated_yuzuki_esp32s3.ino   ·   Arduino / ESP32 core 2.0.17', f_meta, DIM)
d.line([(120, 210), (1800, 210)], fill=(40, 48, 60), width=2)

y = 240
for line, color in CODE:
    if line:
        f = ImageFont.truetype(F_REG, 29) if has_cjk(line) else ImageFont.truetype(F_MONO, 31)
        text(d, (130, y + (2 if has_cjk(line) else 0)), line, f, color)
    y += 38

# 右下补一段灯脚来历，填掉空白并强化真实度
f_note_t = ImageFont.truetype(F_BOLD, 30)
f_note = ImageFont.truetype(F_REG, 27)
d.line([(120, 890), (1800, 890)], fill=(40, 48, 60), width=2)
text(d, (120, 920), '灯脚怎么来的', f_note_t, ACCENT)
text(d, (120, 968), '25 脚全量扫描  →  4 脚定点纯白测试  →  逐脚串口确认（GPIO48 排除，GPIO38 命中）', f_note, DIM)

img.save(os.path.join(OUT, 'card_code.png'))

# ---------------- 片尾 ----------------
img, d = base()
f_end = ImageFont.truetype(F_BOLD, 96)
f_e2 = ImageFont.truetype(F_REG, 44)
f_e3 = ImageFont.truetype(F_MONO, 32)

text(d, (140, 360), 'PinPilot', f_end, ACCENT)
text(d, (146, 500), '生成的代码，必须过真机', f_e2, WHITE)
text(d, (146, 640), 'github.com/yanxuerui1988/eda-ai-agent-race', f_e3, ACCENT2)
d.line([(140, 720), (1100, 720)], fill=(40, 48, 60), width=2)
text(d, (140, 780), '#嘉立创EDA AI生态热身赛', f_e2, (255, 196, 92))
img.save(os.path.join(OUT, 'card_outro.png'))

for n in ('card_intro.png', 'card_code.png', 'card_outro.png'):
    p = os.path.join(OUT, n)
    print(f'  {n}  {os.path.getsize(p)//1024} KB')
print('卡片目录:', OUT)
