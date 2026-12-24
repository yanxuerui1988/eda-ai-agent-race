# -*- coding: utf-8 -*-
"""合成异常处理集：卡 + 配音 → 分段 → concat"""
import os
import re
import subprocess

ROOT = r'C:\Users\Administrator\WorkBuddy\esp32-pinpilot'
TMP = os.path.join(ROOT, '.tmp_video')
CARDS = os.path.join(TMP, 'cards')
FF = (r'C:\Users\Administrator\AppData\Local\Programs\Python\Python313'
      r'\Lib\site-packages\imageio_ffmpeg\binaries\ffmpeg-win-x86_64-v9.0.2.exe')

SEGS = [
    ('err_intro.png',   'errvoice_1.mp3'),
    ('err_static.png',  'errvoice_2.mp3'),
    ('err_compile.png', 'errvoice_3.mp3'),
    ('err_retry.png',   'errvoice_4.mp3'),
    ('err_port.png',    'errvoice_5.mp3'),
    ('err_port.png',    'errvoice_6.mp3'),
    ('card_outro.png',  'errvoice_7.mp3'),
]


def audio_dur(path):
    out = subprocess.run([FF, '-i', path, '-f', 'null', '-'],
                         capture_output=True, text=True, errors='ignore').stderr
    m = re.search(r'Duration: (\d+):(\d+):([\d.]+)', out)
    h, mm, ss = int(m.group(1)), int(m.group(2)), float(m.group(3))
    return h * 3600 + mm * 60 + ss


def main():
    parts = []
    for i, (png, mp3) in enumerate(SEGS):
        p = os.path.join(CARDS, png)
        a = os.path.join(TMP, mp3)
        seg = os.path.join(TMP, f'eseg_{i:02d}.mp4')
        secs = audio_dur(a) + 0.75
        cmd = [FF, '-y', '-loop', '1', '-framerate', '25', '-i', p, '-i', a,
               '-t', f'{secs:.2f}',
               '-vf', 'scale=1920:1080,format=yuv420p',
               '-c:v', 'libx264', '-preset', 'medium', '-crf', '20', '-r', '25',
               '-c:a', 'aac', '-b:a', '128k', '-ar', '44100',
               seg]
        r = subprocess.run(cmd, capture_output=True, text=True, errors='ignore')
        if r.returncode != 0:
            print('段失败', i, r.stderr[-400:])
            return
        parts.append(seg)
        print(f'  段 {i}  {png:18s} {secs:5.2f}s')

    lst = os.path.join(TMP, 'err_list.txt')
    with open(lst, 'w', encoding='utf-8') as fh:
        for s in parts:
            fh.write(f"file '{s.replace(chr(92), '/')}'\n")
    out = os.path.join(ROOT, 'demo_pinpilot_err.mp4')
    r = subprocess.run([FF, '-y', '-f', 'concat', '-safe', '0', '-i', lst,
                        '-c', 'copy', out],
                       capture_output=True, text=True, errors='ignore')
    if r.returncode != 0:
        print('concat 失败', r.stderr[-600:])
        return
    print('成片:', out, round(os.path.getsize(out) / 1024 / 1024, 2), 'MB')


main()
