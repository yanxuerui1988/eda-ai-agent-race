# -*- coding: utf-8 -*-
"""EDA 画板版（约 100 秒）三张卡片：开场钩子 / 画板成绩 / 片尾。

沿用 61 秒主片与传播版的视觉（同底色、同强调色）。
数字全部来自 2026-12-26 在嘉立创 EDA 专业版 V4.1.140 里的真实执行记录。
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
    return any('\u4e00' <= ch <= '\u9fff' or ch in '（）：，。／×' for ch in s)


def mono_or_cjk(s, size, bold=False):
    if has_cjk(s):
        return ImageFont.truetype(F_BOLD if bold else F_REG, size)
    return ImageFont.truetype(F_MONO_B if bold else F_MONO, size)


def t(d, xy, s, font, fill, anchor='la'):
    d.text(xy, s, font=font, fill=fill, anchor=anchor)


def footer(d, s):
    t(d, (120, 1010), s, ImageFont.truetype(F_REG, 24), (70, 80, 95))


# ---------- 1. 开场钩子：上一条为什么被驳回 ----------
img, d = base()
t(d, (120, 150), '上一条视频被驳回了，', ImageFont.truetype(F_BOLD, 72), WHITE)
t(d, (120, 250), '理由只有一条：', ImageFont.truetype(F_BOLD, 72), WHITE)
t(d, (120, 360), '没看到 AI 真的在嘉立创 EDA 里画电路', ImageFont.truetype(F_BOLD, 58), GOLD)
d.line([(120, 480), (1800, 480)], fill=(40, 48, 60), width=2)
t(d, (120, 515), '这一条：全程屏幕录屏，从一张空原理图开始', ImageFont.truetype(F_REG, 38), DIM)

rows = [
    ('1', '原理图：放器件 → 连线 → DRC → 导出网表'),
    ('2', 'PCB：导入器件 → 板框 → 布局 → 自动布线 → 铺铜 → DRC'),
    ('3', 'AI 调的是嘉立创 EDA 官方命令行 lceda-pro，每一步都发生在软件里'),
]
y = 610
for n, s in rows:
    t(d, (125, y), n, ImageFont.truetype(F_MONO_B, 40), ACCENT)
    t(d, (180, y + 4), s, ImageFont.truetype(F_REG, 36), WHITE)
    y += 104
footer(d, 'PinPilot · 嘉立创 EDA 专业版 V4.1.140 · 2026-12-26 实测录屏')
img.save(os.path.join(OUT, 'card_eda_hook.png'))

# ---------- 2. 画板成绩单 ----------
img, d = base()
t(d, (120, 80), '从一张空图纸到能打样的板子', ImageFont.truetype(F_BOLD, 62), WHITE)
t(d, (120, 165), 'PinPilot 控制板：ESP32-C3 + Type-C 供电 + LDO + 按键 + LED + 排针',
  ImageFont.truetype(F_REG, 30), DIM)
d.line([(120, 215), (1800, 215)], fill=(40, 48, 60), width=2)

head = ['环节', '真实结果', '怎么做的']
colx = [130, 700, 1180]
for c, x in zip(head, colx):
    t(d, (x, 240), c, ImageFont.truetype(F_BOLD, 28), DIM)

data = [
    ('原理图', '15 器件 · 54 导线', '逐个调 sch_SourcePrimitiveComponent.add', ACCENT),
    ('悬空引脚', '11 处 NC 标记', 'sch_SourcePin.setNoConnect', ACCENT),
    ('原理图 DRC', '0 违规', 'sch_Drc.check 实测', ACCENT),
    ('PCB 板框', '1800×1200 mil', '45.7×30.5 mm，约 4 张邮票大', ACCENT),
    ('自动布线', '双面板，全部连通', 'pcb_Document.startAutoRouting', ACCENT),
    ('底层铺铜', '整板 GND', 'pcb_PrimitivePour + rebuildAllCopperRegions', ACCENT),
    ('PCB DRC', '0 违规', 'pcb_Drc.check 实测', ACCENT),
]
y = 296
for name, val, ev, c in data:
    d.line([(120, y + 62), (1800, y + 62)], fill=(24, 30, 40), width=1)
    t(d, (colx[0], y + 10), name, ImageFont.truetype(F_REG, 34), WHITE)
    t(d, (colx[1], y + 2), val, mono_or_cjk(val, 38, bold=True), c)
    t(d, (colx[2], y + 10), ev, ImageFont.truetype(F_REG, 28), DIM)
    y += 74

t(d, (120, 850), 'AI 不是画一张示意图：器件、走线、铜皮、DRC，都在嘉立创 EDA 专业版里真实生成。',
  ImageFont.truetype(F_REG, 32), WHITE)
t(d, (120, 915), '仓库：esp32-pinpilot（PinPilot）', ImageFont.truetype(F_REG, 28), ACCENT2)
footer(d, '工程文件：PinPilot 控制板.eprj3 · 可打开复核')
img.save(os.path.join(OUT, 'card_eda_result.png'))

# ---------- 3. 片尾 ----------
img, d = base()
t(d, (120, 320), 'PinPilot', ImageFont.truetype(F_MONO_B, 120), ACCENT)
t(d, (120, 480), '让 AI 在嘉立创 EDA 里把板子真的画出来', ImageFont.truetype(F_BOLD, 62), WHITE)
d.line([(120, 600), (1800, 600)], fill=(40, 48, 60), width=2)
t(d, (120, 640), '嘉立创 EDA AI 生态热身赛 · AI Agent 赛道', ImageFont.truetype(F_REG, 40), GOLD)
t(d, (120, 720), '#嘉立创EDA AI生态热身赛   @嘉立创EDA', ImageFont.truetype(F_REG, 36), ACCENT2)
footer(d, 'PinPilot · esp32-pinpilot · 录屏为真实操作，无后期合成画面')
img.save(os.path.join(OUT, 'card_eda_outro.png'))

for n in ('card_eda_hook.png', 'card_eda_result.png', 'card_eda_outro.png'):
    p = os.path.join(OUT, n)
    print(f'  {n}  {os.path.getsize(p)//1024} KB')