# -*- coding: utf-8 -*-
"""依据串口真实 COLOR 时序，生成灯效时序动画（数据可视化，非实拍）

真实依据：COM3 @115200 回读 COLOR:5→6→0→1→2，间隔精确 4.00 秒。
画面：2x 加速，每色 2s，七色一轮 14s + 1s 收尾。
"""
import os, subprocess
from PIL import Image, ImageDraw, ImageFont
import imageio_ffmpeg

W, H, FPS = 1920, 1080, 25
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, '.tmp_video', 'light_seq.mp4')
FF = imageio_ffmpeg.get_ffmpeg_exe()

COLORS = [
    ((255, 0, 0), '红'), ((0, 255, 0), '绿'), ((0, 0, 255), '蓝'),
    ((255, 255, 0), '黄'), ((0, 255, 255), '青'), ((255, 0, 255), '品红'),
    ((255, 255, 255), '白'),
]
HOLD = 2.0           # 每色 2 秒（真实 4 秒，2x 加速）
BREATH = 2.5         # 呼吸周期，与固件一致
TOTAL = HOLD * len(COLORS) + 1.0

F_REG = r'C:\Windows\Fonts\msyh.ttc'
F_BOLD = r'C:\Windows\Fonts\msyhbd.ttc'
F_MONO = r'C:\Windows\Fonts\consola.ttf'

f_name = ImageFont.truetype(F_BOLD, 84)
f_sub = ImageFont.truetype(F_MONO, 34)
f_tag = ImageFont.truetype(F_REG, 28)

N = int(TOTAL * FPS)
idx = 0

p = subprocess.Popen([
    FF, '-y', '-f', 'rawvideo', '-pix_fmt', 'rgb24', '-s', f'{W}x{H}',
    '-r', str(FPS), '-i', '-', '-c:v', 'libx264', '-preset', 'medium',
    '-crf', '18', '-pix_fmt', 'yuv420p', OUT,
], stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

for i in range(N):
    t = i / FPS
    ci = min(int(t / HOLD), len(COLORS) - 1)
    color, cname = COLORS[ci]
    breathe = 0.55 + 0.45 * ((__import__('math').sin(2 * 3.14159265 * t / BREATH - 1.5708) + 1) / 2)

    img = Image.new('RGB', (W, H), (10, 12, 17))
    d = ImageDraw.Draw(img)
    # 网格
    for x in range(0, W, 80):
        d.line([(x, 0), (x, H)], fill=(17, 21, 28), width=1)
    for y in range(0, H, 80):
        d.line([(0, y), (W, y)], fill=(17, 21, 28), width=1)

    cx, cy = 960, 430
    R = 170
    # 外发光（随呼吸变化）
    for k, (rr, a) in enumerate(((R + 130, 12), (R + 90, 22), (R + 50, 38))):
        glow = Image.new('RGBA', (rr * 2, rr * 2), (0, 0, 0, 0))
        ImageDraw.Draw(glow).ellipse([0, 0, rr * 2 - 1, rr * 2 - 1],
                                     fill=(color[0], color[1], color[2], int(a * breathe)))
        img.paste(glow, (cx - rr, cy - rr), glow)
    # 灯珠本体
    core = tuple(int(c * breathe) for c in color)
    d.ellipse([cx - R, cy - R, cx + R, cy + R], fill=core)
    # 高光
    hl = tuple(min(255, int(c * breathe) + 70) for c in color)
    d.ellipse([cx - 70, cy - 100, cx - 10, cy - 40], fill=hl)

    # 颜色名 + 序号
    d.text((cx, cy + R + 60), f'COLOR:{ci}', font=f_sub, fill=(170, 180, 195), anchor='ma')
    d.text((cx, cy + R + 110), cname, font=f_name, fill=color, anchor='ma')

    # 七色进度点
    pw, gap = 44, 22
    tx = cx - (len(COLORS) * pw + (len(COLORS) - 1) * gap) / 2
    for j, (c, _) in enumerate(COLORS):
        on = (j == ci)
        r = 12 if on else 7
        py = 900
        d.ellipse([tx + j * (pw + gap), py - r, tx + j * (pw + gap) + r * 2, py + r], fill=c if on else (46, 52, 64))

    # 标注：这是数据还原，不是实拍
    d.text((60, 60), '依 COM3 串口回读还原（数据可视化，非实拍）', font=f_tag, fill=(120, 128, 142))
    d.text((60, 102), '真实节拍 4.00 秒/色，本段 2× 加速', font=f_tag, fill=(120, 128, 142))
    d.text((W - 60, H - 56), 'PINPILOT · GPIO38', font=f_tag, fill=(70, 78, 92), anchor='ra')

    p.stdin.write(img.tobytes())
    idx += 1

p.stdin.close()
p.wait()

print(f'  帧数 {idx}   时长 {TOTAL:.2f}s')
print(f'  {OUT}  {os.path.getsize(OUT)/1024/1024:.2f}MB')
