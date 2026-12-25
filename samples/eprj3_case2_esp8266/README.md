# Case2 真实 `.eprj3` 工程样例（ESP-12F + LED + 状态脚）

本目录是一份**真实 `.eprj3` 文件夹工程**，用嘉立创 EDA 专业版 V4.1.140 的编辑器扩展 API
（`lceda-pro invoke`）在客户端里实际画出来、由客户端自动落盘，**不是手写 JSON**。

## 电路（最小 Case2 定义）

| 位号 | 器件（立创编号） | 连接 |
|---|---|---|
| U1 | ESP-12F（C19949064，系统库） | VCC/EN/RST → `+3V3`；GND、IO15 → `GND`；**IO2 → `NET_LED`**；**IO0 → `WIFI_STATUS`** |
| R1 | 0603WAF1001T5E 1kΩ（C21190） | 串在 IO2 与 LED 阳极之间（`NET_LED` / `LED_A`） |
| D1 | LED（C9900015665） | 阳极 `LED_A`，阴极 `GND` |

导出网表的 5 个网络：`+3V3`、`GND`、`NET_LED`（U1-17/R1-1）、`WIFI_STATUS`（U1-18）、`LED_A`（R1-2/D1-1）。

## 网表从哪来

```bash
# 需要本机装 lceda-pro 桌面客户端（CLI 内置）
python -m pinpilot.cli parse --project "samples/eprj3_case2_esp8266/PinPilot Case2 ESP8266.eprj3" --chip esp8266
```

导出的 Protel2 原文归档为 `tests/fixtures/case2_esp8266_eprj3.protel2.net`，
解析结果归档为 `tests/fixtures/case2_esp8266_eprj3.json`；单测见 `tests/test_eprj3_real_sample.py`。

## 文件结构（`.eprj3` 文件夹格式）

```
PinPilot Case2 ESP8266.eprj3      工程索引（project 元数据）
sch/Schematic2/P1.esch2           原理图页源文件（日志文档：图元 + 导线 + 网络标签）
sch/Schematic2/Schematic2.ecfg    原理图配置
pcb/PCB1.epcb2                    空白 PCB 文档（工程默认创建，未布局）
panel/Panel1.epan2                空白面板文档（工程默认创建）
```

## 这份样例顺带暴露的两个真实 bug（已修）

1. **headless 会话刚 `open` 时 `getAllSchematicPagesInfo()` 返回空**，探针误报「工程内未找到原理图图页」。
   `eda_bridge._NETLIST_PROBE_JS` 已改为先 `waitForReady()` 再有限重试（最多 15 s）。
2. **经 Git Bash 调 CLI 时相对工程路径「打开成功」但渲染进程找不到目录**（35 s 超时后才暴露）。
   `eda_bridge._open_project` 已改为传绝对路径。

3. Protel2 文本网表的引脚条目只有脚号（`U1-17`），GPIO 名在第三列（`ESP-12F-IO2`）。
   `parse_protel2` 以前丢掉这一列，`NetlistParser` 从而报「网表中未发现主控芯片 GPIO 连接」。
   现在 `parse_protel2` 会记录 `pinFunc`，`NetlistParser._chip_pin_name()` 把 `IO2` 归一成 `GPIO2`。