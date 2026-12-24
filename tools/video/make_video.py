# -*- coding: utf-8 -*-
"""PinPilot 演示视频合成（数据可视化版，61s）

段表：卡片/片段 + 时长 + 该段内叠加的配音（文件, 段内起点）
若 .tmp_video/real_light.mp4 存在，则用它替换灯效动画段（实拍优先）。
"""
import os, subprocess, sys
import imageio_ffmpeg

ROOT = r'C:\Users\Administrator\WorkBuddy\esp32-pinpilot'
VD = os.path.join(ROOT, '.tmp_video')
CD = os.path.join(VD, 'cards')
FF = imageio_ffmpeg.get_ffmpeg_exe()

REAL = os.path.join(VD, 'real_light.mp4')
USE_REAL = os.path.exists(REAL) and os.path.getsize(REAL) > 50000
LIGHT_SRC = REAL if USE_REAL else os.path.join(VD, 'light_seq.mp4')
LIGHT_DUR = 15.0

SEGS = [
    ('card_intro.png', 6.0, [('voice_1.mp3', 0.5)]),
    ('term_parse.png', 5.0, [('voice_2.mp3', 0.5)]),
    ('term_pinmux.png', 5.0, []),
    ('card_code.png', 7.0, [('voice_3.mp3', 0.5)]),
    ('card_report.png', 10.5, [('voice_4.mp3', 0.5), ('voice_7.mp3', 6.5)]),
    ('__LIGHT__', LIGHT_DUR, [('voice_5.mp3', 0.5)]),
    ('term_serial.png', 6.0, [('voice_6.mp3', 0.3)]),
    ('card_outro.png', 6.5, [('voice_8.mp3', 0.8)]),
]


def run(cmd):
    p = subprocess.run(cmd, capture_output=True, text=True, encoding='utf-8', errors='ignore')
    if p.returncode != 0:
        print('FFMPEG FAIL:', ' '.join(cmd[:8]))
        print((p.stderr or '')[-1500:])
        sys.exit(1)


def make_still(img, dur, out):
    run([FF, '-y', '-loop', '1', '-framerate', '25', '-i', os.path.join(CD, img),
         '-t', f'{dur:.2f}', '-vf', 'scale=1920:1080,format=yuv420p',
         '-c:v', 'libx264', '-preset', 'medium', '-crf', '20', out])


def make_light(dur, out):
    # 手机竖屏素材：放大模糊做背景，原片等比居中，避免大片黑边
    vf = ("split[a][b];"
          "[a]scale=1920:1080:force_original_aspect_ratio=increase,"
          "crop=1920:1080,gblur=sigma=30,eq=brightness=-0.12[bg];"
          "[b]scale=-2:1080[fg];"
          "[bg][fg]overlay=(W-w)/2:(H-h)/2,fps=25,format=yuv420p")
    run([FF, '-y', '-i', LIGHT_SRC, '-t', f'{dur:.2f}',
         '-filter_complex', vf, '-an',
         '-c:v', 'libx264', '-preset', 'medium', '-crf', '20', out])


def main():
    listfile = os.path.join(VD, 'segs.txt')
    starts = []
    t = 0.0
    with open(listfile, 'w', encoding='utf-8') as fh:
        for i, (img, dur, voices) in enumerate(SEGS):
            out = os.path.join(VD, f'seg_{i:02d}.mp4')
            if img == '__LIGHT__':
                make_light(dur, out)
                tag = '实物实拍' if USE_REAL else '灯效时序动画'
            else:
                make_still(img, dur, out)
                tag = img
            fh.write(f"file '{out.replace(chr(92), '/')}'\n")
            for v, off in voices:
                starts.append((os.path.join(VD, v), t + off))
            print(f'  {i:02d}  {tag:<22} {dur:5.1f}s')
            t += dur

    video = os.path.join(VD, 'video.mp4')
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
    wav = os.path.join(VD, 'voice.wav')
    cmd += ['-filter_complex', ';'.join(fc), '-map', '[aout]', '-ar', '24000', '-ac', '1', wav]
    run(cmd)

    final = os.path.join(ROOT, 'demo_pinpilot.mp4')
    run([FF, '-y', '-i', video, '-i', wav, '-c:v', 'copy', '-c:a', 'aac',
         '-b:a', '128k', '-shortest', '-movflags', '+faststart', final])

    print(f'\n成片: {final}')
    print(f'时长: {t:.2f}s   大小: {os.path.getsize(final)/1024/1024:.2f}MB')
    print(f'灯效段来源: {"实拍 " + REAL if USE_REAL else "串口数据还原动画"}')


main()
