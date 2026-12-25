import asyncio, os
import edge_tts

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
OUT = os.path.join(ROOT, '.tmp_video')
os.makedirs(OUT, exist_ok=True)

VOICE = 'zh-CN-YunjianNeural'
RATE = '+8%'

LINES = [
    '把嘉立创 EDA 的工程网表，变成能烧进芯片的固件。',
    '这是立创开源平台上一块真实的 ESP32-S3 开发板，网表里三十二条引脚，AI 直接把物理脚号翻成 GPIO。',
    '它输出了完整的 Arduino 固件，用 Adafruit NeoPixel 驱动板载 RGB 灯。',
    '编译、烧录、串口回读，四项全部真机通过，不是纸上谈兵。',
    '灯真的亮了。这个脚位是逐脚实测找出来的，不是猜的。',
    '串口每一步都有回读，代码在跑，不是静止画面。',
    '结果落成一份可以复核的体检报告。',
    '关注嘉立创 EDA AI 生态热身赛。',
]

async def main():
    for i, text in enumerate(LINES, 1):
        path = os.path.join(OUT, f'voice_{i}.mp3')
        if os.path.exists(path) and os.path.getsize(path) > 1000:
            print(f'  {i}. 已存在，跳过')
            continue
        await edge_tts.Communicate(text, VOICE, rate=RATE).save(path)
        print(f'  {i}. 生成完成 {os.path.getsize(path)} 字节')
    print('全部就绪')

asyncio.run(main())
