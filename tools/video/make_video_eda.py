# -*- coding: utf-8 -*-
"""EDA 画板实测版（约 95–105 秒）合成脚本。

素材来源：
  1. 屏幕录制帧序列（ctypes PrintWindow 抓的嘉立创 EDA 专业版 V4.1.140 实时窗口，
     由 pinpilot_board_demo\\replay.py 驱动 lceda-pro invoke 重放整块板的绘制过程）；
  2. 三张卡片（gen_cards_eda.py）与九段配音（gen_voice_eda.py）。

录制时间轴（秒，录屏起点 10:20:07）由 replay_log.txt 换算，见下方 T_* 常量。
录屏帧目录默认 <本机用户目录>/WorkBuddy/pinpilot_board_demo/rec_replay，
可用环境变量 EDA_REC 覆盖。
"""
import json
import os
import shutil
import subprocess
import sys
from bisect import bisect_right

import imageio_ffmpeg
from PIL import Image, ImageDraw, ImageFont

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
VD = os.path.join(ROOT, '.tmp_video')
CD = os.path.join(VD, 'cards')
ED = os.path.join(VD, 'eda')
REC = os.environ.get('EDA_REC', os.path.join(os.path.expanduser('~'), 'WorkBuddy', 'pinpilot_board_demo', 'rec_replay'))
FF = imageio_ffmpeg.get_ffmpeg_exe()
OUT_NAME = 'demo_pinpilot_eda.mp4'

F_BOLD = r'C:\Windows\Fonts\msyhbd.ttc'

# ---------- 录制时间轴（录屏内秒数） ----------
T_SCH0 = 12.5        # 第一个器件开始出现
T_PLACE_END = 129.5  # 15 个器件放完 + 缩放
T_WIRE_END = 158.5   # 54 导线 + 11 NC 完成
T_SCH_END = 180.0    # DRC 0 + 网表完成
T_IMP0 = 198.5       # PCB 导入开始前
T_LAYOUT_END = 228.5  # 板框 + 布局 + 缩放完成
T_ROUTE_START = 229.5  # 自动布线开始
T_ROUTE_END = 313.5   # 自动布线完成（job completed 100%，实测耗时 81.4s，含启动/落盘/缩放）
T_REC_END = 342.5     # 铺铜 + 最终 DRC 定格结束

SEGS = [
    dict(kind='card', name='card_eda_hook.png', min_dur=12.2, voice=1, voff=0.5),
    dict(kind='rec', t0=T_SCH0, t1=T_PLACE_END, min_dur=17.5, voice=2, voff=0.5,
         chapter='① 原理图 · 逐个放入 15 个器件',
         caption='lceda-pro 官方命令行：sch_SourcePrimitiveComponent.add 逐个放件'),
    dict(kind='rec', t0=129.5, t1=T_WIRE_END, min_dur=8.5, voice=3, voff=0.4,
         chapter='② 原理图 · 按网表连线',
         caption='sch_SourcePrimitiveWire.add 连 54 根导线 · 11 处悬空脚标 NC'),
    dict(kind='rec', t0=158.5, t1=T_SCH_END, min_dur=5.5, voice=4, voff=0.3,
         chapter='③ 原理图 · DRC 与网表',
         caption='设计规则检查：0 违规 · 导出 Protel2 网表'),
    dict(kind='rec', t0=T_IMP0, t1=T_LAYOUT_END, min_dur=14.0, voice=5, voff=0.4,
         chapter='④ PCB · 导入器件 → 画板框 → 布局',
         caption='importChanges 导入 15 个器件 · 板框 1800×1200 mil · 逐个摆位'),
    dict(kind='rec', t0=T_ROUTE_START, t1=T_ROUTE_END, min_dur=9.5, voice=6, voff=0.3,
         chapter='⑤ PCB · 自动布线',
         caption='pcb_Document.startAutoRouting 双面板自动布线（底部状态栏为真实进度）'),
    dict(kind='rec', t0=T_ROUTE_END, t1=T_REC_END, min_dur=9.0, voice=7, voff=0.3,
         chapter='⑥ PCB · 铺铜 + DRC',
         caption='底层整板 GND 铺铜 → rebuildAllCopperRegions → DRC 0 违规'),
    dict(kind='card', name='card_eda_result.png', min_dur=12.5, voice=8, voff=0.6),
    dict(kind='card', name='card_eda_outro.png', min_dur=7.5, voice=9, voff=0.5),
]


def run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='ignore')
    if p.returncode != 0:
        print('FFMPEG FAIL:', ' '.join(cmd[:12]))
        print((p.stderr or '')[-2000:])
        sys.exit(1)


def duration(path):
    p = subprocess.run([FF, '-i', path, '-f', 'null', '-'],
                       capture_output=True, text=True, encoding='utf-8', errors='ignore')
    for line in (p.stderr or '').splitlines():
        if 'Duration:' in line:
            hms = line.split('Duration:')[1].split(',')[0].strip()
            h, m, s = hms.split(':')
            return int(h) * 3600 + int(m) * 60 + float(s)
    return 0.0


def make_still(img, dur, out):
    run([FF, '-y', '-threads', '1', '-filter_threads', '1',
         '-loop', '1', '-framerate', '25', '-i', os.path.join(CD, img),
         '-t', f'{dur:.2f}', '-vf', 'scale=1920:1080,format=yuv420p',
         '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20', '-threads', '1', out])


def make_overlay(chapter, caption, badge):
    ov = Image.new('RGBA', (1920, 1080), (0, 0, 0, 0))
    d = ImageDraw.Draw(ov)
    fb = ImageFont.truetype(F_BOLD, 30)
    fc = ImageFont.truetype(F_BOLD, 40)
    fbd = ImageFont.truetype(F_BOLD, 30)
    tw = d.textlength(chapter, font=fb)
    # 章标题/加速徽标放在 y=78..138，避开顶部标题栏（嘉立创EDA 品牌与版本号要看得见）
    d.rounded_rectangle([24, 78, 24 + tw + 44, 138], radius=12, fill=(10, 14, 20, 235), outline=(61, 220, 151, 255), width=2)
    d.text((46, 108), chapter, font=fb, fill=(236, 240, 245, 255), anchor='lm')
    if badge:
        bw = d.textlength(badge, font=fbd)
        d.rounded_rectangle([1896 - bw - 40, 78, 1896, 138], radius=12, fill=(255, 196, 92, 240))
        d.text((1896 - 20, 108), badge, font=fbd, fill=(18, 18, 18, 255), anchor='rm')
    d.rectangle([0, 986, 1920, 1080], fill=(8, 10, 14, 222))
    d.rectangle([0, 986, 1920, 991], fill=(61, 220, 151, 255))
    d.text((40, 1036), caption, font=fc, fill=(240, 244, 250, 255), anchor='lm')
    return ov


def main():
    # 读帧时间表
    fj = json.load(open(os.path.join(REC, 'frames.json'), encoding='utf-8'))
    files = sorted(f for f in os.listdir(REC) if f.lower().endswith('.jpg'))
    times = []
    for f in files:
        times.append(float(f.rsplit('_', 1)[1][:-4]))
    order = sorted(range(len(files)), key=lambda i: times[i])
    files = [files[i] for i in order]
    times = [times[i] for i in order]
    print(f'录屏帧: {len(files)}，总时长 {times[-1]:.1f}s')

    os.makedirs(ED, exist_ok=True)
    listfile = os.path.join(ED, 'segs_eda.txt')
    starts = []
    plan = []
    t = 0.0
    with open(listfile, 'w', encoding='utf-8') as fh:
        for i, sg in enumerate(SEGS):
            vpath = os.path.join(VD, f"evoice_{sg['voice']}.mp3") if sg.get('voice') else ''
            vlen = duration(vpath) if vpath else 0.0
            off = sg.get('voff', 0.4)
            dur = max(sg['min_dur'], vlen + off + 0.9) if vpath else sg['min_dur']
            out = os.path.join(ED, f'eseg_{i:02d}.mp4')
            if sg['kind'] == 'card':
                make_still(sg['name'], dur, out)
                tag = sg['name']
            else:
                t0, t1 = sg['t0'], sg['t1']
                ratio = (t1 - t0) / dur
                badge = f'加速播放 ×{ratio:.1f}' if ratio > 1.15 else None
                ov = make_overlay(sg['chapter'], sg['caption'], badge)
                segdir = os.path.join(ED, f'ef_{i:02d}')
                if os.path.isdir(segdir):
                    shutil.rmtree(segdir)
                os.makedirs(segdir)
                n = int(round(dur * 25))
                for k in range(n):
                    src_t = t0 + (k + 0.5) / n * (t1 - t0)
                    j = min(len(files) - 1, max(0, bisect_right(times, src_t) - 1))
                    im = Image.open(os.path.join(REC, files[j])).convert('RGBA')
                    im.alpha_composite(ov)
                    im.convert('RGB').save(os.path.join(segdir, f'f{k:04d}.jpg'), quality=86)
                run([FF, '-y', '-threads', '1', '-filter_threads', '1',
                     '-framerate', '25', '-i', os.path.join(segdir, 'f%04d.jpg'),
                     '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '20',
                     '-pix_fmt', 'yuv420p', '-threads', '1', out])
                shutil.rmtree(segdir)
                tag = f"{sg['chapter']}  [{t0:.1f}→{t1:.1f}s / {dur:.1f}s = ×{ratio:.1f}]"
            fh.write(f"file '{out.replace(chr(92), '/')}'\n")
            if vpath:
                starts.append((vpath, t + off))
            plan.append((tag, round(dur, 2), round(vlen, 2), round(t, 2)))
            print(f'  {i:02d}  {tag}  {dur:5.2f}s (配音 {vlen:5.2f}s) @{t:6.2f}s')
            t += dur

    video = os.path.join(ED, 'video_eda.mp4')
    run([FF, '-y', '-f', 'concat', '-safe', '0', '-i', listfile, '-c', 'copy', video])

    cmd = [FF, '-y', '-f', 'lavfi', '-t', f'{t:.2f}', '-i', 'anullsrc=r=24000:cl=mono']
    for p, _ in starts:
        cmd += ['-i', p]
    fc, mix = [], '[0:a]'
    for i, (_, st) in enumerate(starts, 1):
        ms = int(st * 1000)
        fc.append(f'[{i}:a]adelay={ms}|{ms}[a{i}]')
        mix += f'[a{i}]'
    fc.append(f'{mix}amix=inputs={len(starts)+1}:normalize=0[aout]')
    wav = os.path.join(ED, 'voice_eda.wav')
    cmd += ['-filter_complex', ';'.join(fc), '-map', '[aout]', '-ar', '24000', '-ac', '1', wav]
    run(cmd)

    final = os.path.join(ROOT, OUT_NAME)
    run([FF, '-y', '-i', video, '-i', wav, '-c:v', 'copy', '-c:a', 'aac',
         '-b:a', '128k', '-shortest', '-movflags', '+faststart', final])

    with open(os.path.join(ED, 'segs_eda_plan.json'), 'w', encoding='utf-8') as fh:
        json.dump({'total': round(t, 2), 'segments': plan}, fh, ensure_ascii=False, indent=2)

    print(f'\n成片: {final}')
    print(f'时长: {t:.2f}s   大小: {os.path.getsize(final)/1024/1024:.2f}MB')


main()