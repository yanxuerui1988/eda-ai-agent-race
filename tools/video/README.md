# 演示视频生成

本目录是 `demo_pinpilot.mp4`（61 秒）的完整生成脚本，画面数据全部来自真机实测输出，可复现。

## 依赖

```powershell
python -m pip install pillow edge-tts imageio-ffmpeg
```

`imageio-ffmpeg` 自带 ffmpeg 二进制，无需另装（本机没有系统 ffmpeg）。

## 重建顺序

素材统一落在 `.tmp_video/`（已 gitignore），需先建目录：`New-Item -ItemType Directory -Force .tmp_video\cards`

| 步骤 | 脚本 | 产出 | 前置 |
|---|---|---|---|
| 1 | `gen_voice.py` | 8 段配音 `voice_1..8.mp3` | 需联网（edge-tts） |
| 2 | `gen_cards.py` | 片头 / 代码 / 片尾卡 | — |
| 3 | `gen_term_cards.py` | 终端卡 ×2 | 先跑 `python -m pinpilot.cli parse --netlist tests\fixtures\yuzuki_esp32s3.net --dry-run > .tmp_video\parse_out.txt` |
| 4 | `gen_more_cards.py` | 串口卡 / 四项卡 | 先读一次串口存 `.tmp_video\serial_out.txt`（格式 `  3.35s  COLOR:5`） |
| 5 | `gen_light_seq.py` | `light_seq.mp4` 灯效时序动画 | — |
| 6 | `make_video.py` | `demo_pinpilot.mp4` | 上述素材齐备 |

## 画面数据来源（全部真实）

| 画面 | 依据 |
|---|---|
| 片头七色圆点 | 固件 `COLORS[7][3]` 色表 |
| 终端卡 1 | `parse` 真实输出 231 行（32 条引脚） |
| 终端卡 2 | `pinmux.csv` 真实 33 行（表头 + 32 条） |
| 代码卡 | `generated_yuzuki_esp32s3.ino` 原文，`PIN_WS2812 38` |
| 四项卡 | report 实测：0.00 / 74.99 / 8.49 / 0.59 秒，全 PASS |
| 灯效时序 | COM3 回读 `COLOR:5→6→0→1→2`，间隔精确 4.00 秒 |
| 串口卡 | 同上，带真实时间戳 |

## 灯效段的两种来源

`make_video.py` 自动判断：

- 存在 `.tmp_video/real_light.mp4`（手机实拍）→ **优先用实拍**，画面即真实板子
- 否则 → 用 `light_seq.mp4`，画面左上角标注「依 COM3 串口回读还原（数据可视化，非实拍）」

**实拍时务必保留标注边界**：数据还原动画不能剪辑成看起来像实拍的样子，赛事明确不接受纯宣传素材拼接。

## 输出

`demo_pinpilot.mp4`（项目根，1920×1080 / 25fps / 61s / 约 1.6MB），配音为 `zh-CN-YunjianNeural` 男声、语速 +8%。
