# -*- coding: utf-8 -*-
"""传播版（约 100 秒）新增的四张卡片：钩子 / 8 脚实测 / 诚实成绩单 / 五秒上手。

沿用 61 秒主片的视觉（同底色、同强调色），保证两版放在一起是一套片子。
只画事实，不画预期：数字与 61 秒主片、README「成绩单」完全一致。
"""
import os
from PIL import Image, ImageDraw, ImageFont

W, H = 1920, 1080
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, '.tmp_video', 'cards')
os.makedirs(OUT, exist_ok=True)

BG = (11, 14, 20)
ACCENT = (61, 220, 151)
ACCENT2 = (86, 182, 255)
WARN = (255, 120, 110)
GOLD = (255, 196, 92)
DIM = (138, 148, 163)
WHITE = (236, 240, 245)

F_BOLD = r'C:\Windows\Fonts\msyhbd.ttc'
F_REG = r'C:\Windows\Fonts\msyh.ttc'
F_MONO = r'C:\Windows\Fonts\consola.ttf'
F_MONO_B = r'C:\Windows\Fonts\consolab.ttf'


def base():
    img = Image.new('RGB', (W, H), BG)
    d = ImageDraw.Draw(img)
    for x in range(0, W, 80):
        d.line([(x, 0), (x, H)], fill=(18, 22, 30), width=1)
    for y in range(0, H, 80):
        d.line([(0, y), (W, y)], fill=(18, 22, 30), width=1)
    d.rectangle([0, 0, W, 6], fill=ACCENT)
    return img, d


def has_cjk(s):
    return any('\u4e00' <= ch <= '\u9fff' or ch in '（）：，。／' for ch in s)


def t(d, xy, s, font, fill, anchor='la'):
    # 等宽字体没有中文字形：含中文时整体换成雅黑，避免出现方块
    if not has_cjk(s) or font is None:
        pass
    d.text(xy, s, font=font, fill=fill, anchor=anchor)


def mono_or_cjk(s, size, bold=False):
    if has_cjk(s):
        return ImageFont.truetype(F_BOLD if bold else F_REG, size)
    return ImageFont.truetype(F_MONO_B if bold else F_MONO, size)


def footer(d, s):
    t(d, (120, 1010), s, ImageFont.truetype(F_REG, 24), (70, 80, 95))


# ---------- 1. 钩子卡 ----------
img, d = base()
t(d, (120, 200), 'AI 给的引脚号，', ImageFont.truetype(F_BOLD, 96), WHITE)
t(d, (120, 320), '你敢直接烧吗？', ImageFont.truetype(F_BOLD, 96), WARN)
d.line([(120, 470), (1800, 470)], fill=(40, 48, 60), width=2)
t(d, (120, 500), '三种真实翻车，都是我们踩过的', ImageFont.truetype(F_REG, 36), DIM)

rows = [
    ('把物理脚号当成 GPIO', '“10 号脚”不是 GPIO10，是 RXD；GPIO15 在 10 号脚上'),
    ('编出不存在的脚', '模型写出 GPIO500，静态校验当场拦下'),
    ('修好一个报错，删掉三处功能', '回灌后交出“最简可编译版”，未报错的 I2C 初始化被删'),
]
y = 590
for i, (bad, worse) in enumerate(rows, 1):
    d.ellipse([120, y + 6, 146, y + 32], outline=WARN, width=3)
    t(d, (133, y + 19), str(i), ImageFont.truetype(F_MONO_B, 22), WARN, anchor='mm')
    t(d, (170, y), bad, ImageFont.truetype(F_BOLD, 40), WHITE)
    t(d, (170, y + 52), worse, ImageFont.truetype(F_REG, 28), DIM)
    y += 128
footer(d, 'PinPilot · 让代码过真机，而不是过嘴')
img.save(os.path.join(OUT, 'card_hook.png'))

# ---------- 2. 8 脚实测卡 ----------
img, d = base()
t(d, (120, 90), '最难的一次：小智 AI 成品机，8 根脚', ImageFont.truetype(F_BOLD, 50), WHITE)
t(d, (120, 160), '板子已封盒、线已焊死，不能改线，只能让固件去适配', ImageFont.truetype(F_REG, 30), DIM)
d.line([(120, 215), (1800, 215)], fill=(40, 48, 60), width=2)

items = [
    ('SSD1306 OLED', 'I2C', '地址 0x3C 实测应答'),
    ('INMP441 麦克风', 'I2S', '1600 采样，RMS 8.965–21.284'),
    ('MAX98357A 喇叭', 'I2S', '1 kHz / 2 kHz 音调播放完成'),
]
y = 265
for name, bus, ev in items:
    t(d, (130, y), name, ImageFont.truetype(F_BOLD, 40), WHITE)
    t(d, (700, y + 6), bus, ImageFont.truetype(F_MONO_B, 32), ACCENT2)
    t(d, (810, y + 8), ev, ImageFont.truetype(F_REG, 30), DIM)
    y += 96

d.line([(120, 620), (1800, 620)], fill=(40, 48, 60), width=2)
t(d, (120, 650), '9 个阶段一次跑完：529.8 s，串口回读 PINPILOT_8PIN_OK', ImageFont.truetype(F_BOLD, 40), ACCENT)
t(d, (120, 715), '292 541 B 固件（22% flash） · RAM 18 724 B（5%） · 烧录 844.9 kbit/s', mono_or_cjk('292 541 B 固件', 28), DIM)
t(d, (120, 800), '这不是点亮一个 LED：显示、录音、放音三个外设同时在真板上活着。', ImageFont.truetype(F_REG, 32), WHITE)
footer(d, 'runs/20261225-092229-esp32s3-web · docs/pinmap_xiaozhi_8pin.html')
img.save(os.path.join(OUT, 'card_8pin.png'))

# ---------- 3. 诚实成绩单 ----------
img, d = base()
t(d, (120, 80), '坏消息也一起放上来', ImageFont.truetype(F_BOLD, 62), GOLD)
t(d, (120, 165), '评审能一条条核，我们就不写“全部通过”', ImageFont.truetype(F_REG, 30), DIM)
d.line([(120, 215), (1800, 215)], fill=(40, 48, 60), width=2)

head = ['指标', '结果', '怎么核']
colx = [130, 760, 1180]
for c, x in zip(head, colx):
    t(d, (x, 240), c, ImageFont.truetype(F_BOLD, 28), DIM)

data = [
    ('静态校验（现行规则）', '11 / 15', '收紧规则后复评', WHITE),
    ('网表脚被模型采用', '3 / 10 组', 'case1 五家 0/5', WARN),
    ('真实编译（无板也编）', '8 / 10', 'case2 4/5 · case3 4/5', ACCENT),
    ('上板 + 串口回读', '1 个案例', '8 脚全外设 PASS', ACCENT),
    ('离线回归', '48 项全过', 'pytest tests -q', ACCENT),
]
y = 296
for name, val, ev, c in data:
    d.line([(120, y + 62), (1800, y + 62)], fill=(24, 30, 40), width=1)
    t(d, (colx[0], y + 8), name, ImageFont.truetype(F_REG, 34), WHITE)
    t(d, (colx[1], y + 2), val, mono_or_cjk(val, 38, bold=True), c)
    t(d, (colx[2], y + 10), ev, ImageFont.truetype(F_REG, 28), DIM)
    y += 74

t(d, (120, 700), '所以我们的结论不是“模型很准”，而是：', ImageFont.truetype(F_REG, 34), DIM)
t(d, (120, 765), '网表是假设，板子是判据。', ImageFont.truetype(F_BOLD, 64), ACCENT)
t(d, (120, 870), '案例里最难看的一条：五家模型做 WS2812 灯控，没有一家用网表给的 GPIO15。', ImageFont.truetype(F_REG, 28), DIM)
footer(d, 'docs/provider_equiv.html · docs/provider_equiv.json · docs/guard_evidence.txt')
img.save(os.path.join(OUT, 'card_score.png'))

# ---------- 4. 上手卡 ----------
img, d = base()
t(d, (120, 80), '五秒上手：查脚 · 出图 · 上板', ImageFont.truetype(F_BOLD, 56), WHITE)
t(d, (120, 165), '前两步不需要 Key、不需要板子、不会动你的工程', ImageFont.truetype(F_REG, 30), DIM)
d.line([(120, 215), (1800, 215)], fill=(40, 48, 60), width=2)

cmds = [
    ('1', 'python -m pinpilot.cli pins --chip esp32s3 --pin GPIO43', '这颗脚能不能用，为什么不能（离线手册）'),
    ('2', 'python -m pinpilot.cli viz --project 你的工程.eprj2 --out pinmap.html', '出引脚图与网表级风险，不调模型'),
    ('3', 'python -m pinpilot.cli run --project 你的工程.eprj2 --chip esp32s3 --model deepseek --port COM5', '生成 → 编译 → 烧录 → 串口回读，一条命令'),
]
y = 260
for n, cmd, note in cmds:
    t(d, (120, y), n, ImageFont.truetype(F_MONO_B, 34), ACCENT)
    t(d, (165, y), cmd, mono_or_cjk(cmd, 27), WHITE)
    t(d, (165, y + 46), note, ImageFont.truetype(F_REG, 26), DIM)
    y += 150

d.line([(120, 730), (1800, 730)], fill=(40, 48, 60), width=2)
t(d, (120, 760), '接大模型也能换：DeepSeek / 通义 / 智谱 / 硅基流动 / Kimi / MiniMax / Claude', ImageFont.truetype(F_REG, 28), DIM)
t(d, (120, 815), '或者直接把能力挂进 MCP：pinpilot_parse / generate / verify / pins', ImageFont.truetype(F_REG, 27), ACCENT2)
t(d, (120, 880), 'MIT 开源，仓库里有 15 份模型产物、11 份编译日志、可复跑的测试。', ImageFont.truetype(F_REG, 28), WHITE)
footer(d, 'README「硬件工程师 5 分钟：三件事」')
img.save(os.path.join(OUT, 'card_start.png'))

for n in ('card_hook.png', 'card_8pin.png', 'card_score.png', 'card_start.png'):
    p = os.path.join(OUT, n)
    print(f'  {n}  {os.path.getsize(p)//1024} KB')
