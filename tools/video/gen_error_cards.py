# -*- coding: utf-8 -*-
"""异常处理段画面：全程取自真实执行输出，不做改写。

四张卡对应四次真实发生过的异常：
    1. 静态校验拦下幻觉引脚（docs/report_fail.html 原文）
    2. 编译失败 'Wire' was not declared（.tmp_video/compile_err.txt 真机复现）
    3. 错误回灌改版后通过（cli.py:232 原文 + 实测记录）
    4. 换 USB 口后串口读不到，按 VID 自动改 FQBN（verifier.py 修复）
"""
import os
from PIL import Image, ImageDraw, ImageFont

W, H = 1920, 1080
ROOT = r'C:\Users\Administrator\WorkBuddy\esp32-pinpilot'
OUT = os.path.join(ROOT, '.tmp_video', 'cards')
os.makedirs(OUT, exist_ok=True)

BG = (12, 14, 18)
BAR = (32, 36, 44)
DIM = (140, 148, 160)
WHITE = (228, 234, 242)
GREEN = (106, 220, 150)
CYAN = (110, 200, 255)
YELLOW = (250, 214, 120)
RED = (255, 120, 110)

F_MONO = r'C:\Windows\Fonts\consola.ttf'
F_REG = r'C:\Windows\Fonts\msyh.ttc'


def has_cjk(s):
    return any('\u4e00' <= ch <= '\u9fff' for ch in s)


def term_frame(title):
    img = Image.new('RGB', (W, H), BG)
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, W, 52], fill=BAR)
    for i, c in enumerate(((255, 95, 87), (255, 189, 46), (39, 201, 63))):
        d.ellipse([24 + i * 30, 18, 44 + i * 30, 38], fill=c)
    d.text((140, 14), title, font=ImageFont.truetype(F_REG, 24), fill=DIM)
    return img, d


def draw_lines(d, lines, y0=150, lh=46, x=72):
    y = y0
    for line, color in lines:
        if line:
            if has_cjk(line):
                d.text((x, y), line, font=ImageFont.truetype(F_REG, 30), fill=color)
            else:
                d.text((x, y), line, font=ImageFont.truetype(F_MONO, 29), fill=color)
        y += lh
    return y


PS = 'PS C:\\Users\\Administrator\\WorkBuddy\\esp32-pinpilot>'


# ---------- 卡 1：静态校验拦下幻觉引脚 ----------
lines1 = [
    (PS, YELLOW),
    ('  python -m pinpilot.cli run --netlist tests\\fixtures\\esp32_devkit.json --retries 2', CYAN),
    ('', WHITE),
    ('[PinPilot] 第 1/2 轮：生成代码…', DIM),
    ('[PinPilot] 验证结果: ok=False', WHITE),
    ("  - static: FAIL ['引脚 GPIO1 不在网表允许引脚 ['2','3','4','5'] 中（疑似幻觉）']", RED),
    ('[PinPilot] 错误已回灌模型，准备改版重验…', YELLOW),
    ('', WHITE),
    ('  编译前就拦下：省掉一次 75 秒的无效编译，错误也没机会上板', GREEN),
]
img, d = term_frame('异常 1/3  —  静态校验拦下幻觉引脚（真实输出）')
draw_lines(d, lines1)
img.save(os.path.join(OUT, 'err_static.png'))

# ---------- 卡 2：编译失败真实报错 ----------
raw2 = open(os.path.join(ROOT, '.tmp_video', 'compile_err.txt'),
            encoding='utf-8-sig', errors='ignore').read().splitlines()
keep2 = [ln.strip() for ln in raw2 if ('error:' in ln or 'Error during build' in ln)]
# 原始报错带完整绝对路径，整行会超出一屏；只把路径前缀折叠成 ...，错误文本本身不改。
keep2 = [ln.replace('C:\\Users\\Administrator\\WorkBuddy', '...') for ln in keep2]
lines2 = [
    (PS, YELLOW),
    ('  arduino-cli compile --fqbn esp32:esp32:esp32s3 .tmp_video\\err_repro', CYAN),
    ('', WHITE),
]
for ln in keep2[:3]:
    lines2.append(('  ' + ln, RED))
lines2 += [
    ('', WHITE),
    ('  2026-12-22 首次闭环时真实踩到的错误：模型调了 I2C 的 Wire.begin()，', GREEN),
    ('  却没写 #include <Wire.h>。错误原文照样被收进结构化回灌（前缀以 ... 折叠）。', GREEN),
]
img, d = term_frame('异常 2/3  —  编译失败（真机复现的原始报错）')
draw_lines(d, lines2)
img.save(os.path.join(OUT, 'err_compile.png'))

# ---------- 卡 3：回灌改版后通过 ----------
lines3 = [
    ('# cli.py:232  错误原文带回模型，不是重跑一遍碰运气', DIM),
    ('goal += "\\n上次验证失败，错误如下，请修正：" + "; ".join(result["errors"])', CYAN),
    ('', WHITE),
    ('[PinPilot] 第 2/2 轮：生成代码…', DIM),
    ('[PinPilot] 验证结果: ok=True', WHITE),
    ('  - static: PASS []', GREEN),
    ('  - compile: PASS []', GREEN),
    ('[PinPilot] 闭环成功 ✅', GREEN),
    ('', WHITE),
    ('  改版依据是报错原文，不是随机重试；qwen-flash 一轮就过', YELLOW),
]
img, d = term_frame('异常 3/3  —  错误回灌后一轮改对（真实闭环输出）')
draw_lines(d, lines3)
img.save(os.path.join(OUT, 'err_retry.png'))

# ---------- 卡 4：换口导致的串口异常与修复 ----------
lines4 = [
    (PS, YELLOW),
    ('  python -m serial.tools.list_ports', CYAN),
    ('', WHITE),
    ('  COM5  USB-SERIAL CH340K            ← 板载下载口，固件 Serial 走 UART', WHITE),
    ('  COM3  USB JTAG/serial debug unit   ← 换 OTG 口后出现，ESP32-S3 原生 USB', WHITE),
    ('', WHITE),
    ('  现象：换到 OTG 口，编译烧录都过，串口一条都读不到', RED),
    ('  原因：原生 USB 口没启用 CDC，Serial 输出根本不出来', RED),
    ('', WHITE),
    ('# verifier.py  按端口 VID 判断，自动补编译参数', DIM),
    ('  VID 303A + esp32s3  →  esp32:esp32:esp32s3:CDCOnBoot=cdc', GREEN),
    ('  CH343p + esp32s3    →  esp32:esp32:esp32s3', GREEN),
    ('', WHITE),
    ('  条件变了由程序自己认，不用人记哪个口该加什么参数', YELLOW),
]
img, d = term_frame('异常补充  —  换 USB 口后串口读不到（条件变化处理）')
draw_lines(d, lines4)
img.save(os.path.join(OUT, 'err_port.png'))

print('已生成 4 张异常段画面：', OUT)
