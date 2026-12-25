# -*- coding: utf-8 -*-
"""PinPilot 传播版合成（目标 100–115 秒，用于赛事「发作品」活动）。

与 61 秒主片的差别：
  1. 开场改成痛点钩子（三种真实翻车），不再上来就报项目名；
  2. 多一段「失败回灌」，把异常处理剪进主片；
  3. 多一段「8 脚全外设真板回读」，证明不是只点亮一个 LED；
  4. 多一段「坏消息也一起放上来」的成绩单，数字化差异；
  5. 结尾给「五秒上手」三条命令，让看完的人能立刻自己跑。

段时长自动适配配音长度：先量每句 mp3 的实际时长，再取 max(最短展示时长, 配音+0.9s)，
避免语速变化导致句子被切断。
"""
import json
import os
import subprocess
import sys

import imageio_ffmpeg

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
VD = os.path.join(ROOT, '.tmp_video')
CD = os.path.join(VD, 'cards')
FF = imageio_ffmpeg.get_ffmpeg_exe()

REAL = os.path.join(VD, 'real_light.mp4')
USE_REAL = os.path.exists(REAL) and os.path.getsize(REAL) > 50000
LIGHT_SRC = REAL if USE_REAL else os.path.join(VD, 'light_seq.mp4')
OUT_NAME = 'demo_pinpilot_short.mp4'

# (素材, 最短时长, 配音文件, 段内起点, 说明)
SEGS = [
    ('card_hook.png',   8.0,  'svoice_1.mp3',  0.4, '钩子：三种翻车'),
    ('term_parse.png',  6.5,  'svoice_2.mp3',  0.4, '真实工程解析'),
    ('term_pinmux.png', 5.5,  'svoice_3.mp3',  0.3, '引脚复用表'),
    ('card_code.png',   6.0,  'svoice_4.mp3',  0.4, '生成固件'),
    ('card_report.png', 8.0,  'svoice_5.mp3',  0.4, '四阶段真机 PASS'),
    ('__LIGHT__',       13.0, 'svoice_6.mp3',  0.6, '实拍灯效'),
    ('term_serial.png', 5.0,  'svoice_7.mp3',  0.3, '串口回读'),
    ('err_static.png',  5.0,  'svoice_8.mp3',  0.3, '失败：静态拦下'),
    ('err_retry.png',   5.0,  None,            0.0, '失败：回灌改版'),
    ('card_8pin.png',   9.0,  'svoice_9.mp3',  0.4, '8 脚全外设实测'),
    ('card_score.png',  12.0, 'svoice_10.mp3', 0.4, '坏消息也放上来'),
    ('card_start.png',  8.0,  'svoice_11.mp3', 0.5, '五秒上手'),
    ('card_outro.png',  6.5,  'svoice_12.mp3', 0.7, '片尾'),
]


def run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='ignore')
    if p.returncode != 0:
        print('FFMPEG FAIL:', ' '.join(cmd[:10]))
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
    # 本机空闲物理内存常年只剩 1GB 上下（提交占用远超物理内存），
    # 多线程解码/编码会直接 Cannot allocate memory，故全链路单线程。
    run([FF, '-y', '-threads', '1', '-filter_threads', '1',
         '-loop', '1', '-framerate', '25', '-i', os.path.join(CD, img),
         '-t', f'{dur:.2f}', '-vf', 'scale=1920:1080,format=yuv420p',
         '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '21', '-threads', '1', out])


def make_light(dur, out):
    vf = 'transpose=1,scale=1920:1080:flags=lanczos,fps=25,format=yuv420p'
    run([FF, '-y', '-threads', '1', '-filter_threads', '1',
         '-stream_loop', '-1', '-i', LIGHT_SRC, '-t', f'{dur:.2f}',
         '-vf', vf, '-an', '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '21',
         '-threads', '1', out])


def main():
    listfile = os.path.join(VD, 'segs_short.txt')
    starts = []
    plan = []
    t = 0.0
    with open(listfile, 'w', encoding='utf-8') as fh:
        for i, (img, min_dur, voice, off, tag) in enumerate(SEGS):
            vpath = os.path.join(VD, voice) if voice else ''
            vlen = duration(vpath) if vpath else 0.0
            dur = max(min_dur, vlen + off + 0.9) if vpath else min_dur
            out = os.path.join(VD, f'sseg_{i:02d}.mp4')
            if img == '__LIGHT__':
                make_light(dur, out)
            else:
                make_still(img, dur, out)
            fh.write(f"file '{out.replace(chr(92), '/')}'\n")
            if vpath:
                starts.append((vpath, t + off))
            plan.append((tag, img, round(dur, 2), round(vlen, 2), round(t, 2)))
            print(f'  {i:02d}  {tag:<12} {img:<18} {dur:5.2f}s (配音 {vlen:5.2f}s)  @{t:6.2f}s')
            t += dur

    video = os.path.join(VD, 'video_short.mp4')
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
    wav = os.path.join(VD, 'voice_short.wav')
    cmd += ['-filter_complex', ';'.join(fc), '-map', '[aout]', '-ar', '24000', '-ac', '1', wav]
    run(cmd)

    final = os.path.join(ROOT, OUT_NAME)
    run([FF, '-y', '-i', video, '-i', wav, '-c:v', 'copy', '-c:a', 'aac',
         '-b:a', '128k', '-shortest', '-movflags', '+faststart', final])

    with open(os.path.join(VD, 'segs_short_plan.json'), 'w', encoding='utf-8') as fh:
        json.dump({'total': round(t, 2), 'segments': plan}, fh, ensure_ascii=False, indent=2)

    print(f'\n成片: {final}')
    print(f'时长: {t:.2f}s   大小: {os.path.getsize(final)/1024/1024:.2f}MB')
    print(f'灯效段来源: {"手机实拍 " + REAL if USE_REAL else "串口数据还原动画"}')


main()
