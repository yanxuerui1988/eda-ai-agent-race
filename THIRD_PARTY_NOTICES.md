# 第三方来源与许可声明（THIRD-PARTY NOTICES）

本文件说明 `eda-ai-agent-race`（PinPilot）仓库中**随仓分发**的第三方来源材料，以及仅在作者本机验证时使用、**不随仓分发**的工具链与依赖。本项目为嘉立创 EDA「AI 驱动硬件开发工具生态热身赛 · AI Agent 赛道」参赛作品，与下列权利人不存在隶属、赞助或背书关系。

## 1. 随仓分发的第三方/外部来源材料

### 1.1 YuzukiESP32 S3 网表测试夹具

- 文件：`tests/fixtures/yuzuki_esp32s3.net`
- 来源：立创开源硬件平台工程 **YuzukiESP32 S3 ESP32S3 WiFi 开发板**
  （`https://u.lceda.cn/100askteam/yuzukiesp32_copy`，工程成员 YuzukiTsuru，克隆自 YuzukiESP32 ESP32-SOLO WiFi 开发板）
- 许可：平台工程页「开源协议」字段标注为 **CERN Open Hardware License**（2027-01-01 检索该页面未标注 S/W/P 具体版本号；本仓不臆测版本，具体以平台工程页与工程内许可文件为准）。
- 使用方式：本仓仅保存从该工程**网页版编辑器导出的 Protel2 网表文本**，作为引脚解析与规则扫描的离线测试夹具；**未复制**其原理图、PCB、Gerber、固件源码或任何图片，未修改导出的网表文本。
- 版权归原作者及权利人所有；如权利人认为该网表文本不宜随本仓分发，可联系作者移除，移除后对应测试用例将一并调整。

### 1.2 小智（xiaozhi-esp32）板级引脚事实夹具

- 文件：`tests/fixtures/xiaozhi_compact_wifi_8pin.json`
- 来源：开源项目 **78/xiaozhi-esp32**（`https://github.com/78/xiaozhi-esp32`）的 `bread-compact-wifi` 板级配置（`config.h`）。
- 许可：**MIT License**（以该仓库 LICENSE 为准）。
- 使用方式：本仓仅以 JSON 夹具记录该板 8 个外设引脚的编号/外设映射**事实**，用于引脚冲突规则的回归测试；未复制其源码、注释或版权声明文件。引脚事实已与上游 `config.h` 人工核对（核对记录见 `目标验收表.md` 中 Case 4-4）。

### 1.3 嘉立创 EDA 官方示例网表

- 文件：`tests/fixtures/quickstart_netlist.protel2.net`
- 来源：嘉立创 EDA 官方「快速入门」示例工程，经 `lceda-pro` CLI 从官方示例导出的 Protel2 网表文本。
- 使用方式：仅作为网表解析器的格式兼容性测试夹具，不包含该示例的完整工程文件；版权归嘉立创及原示例作者所有。

### 1.4 其余夹具与样例工程

- `tests/fixtures/*.json`（除 1.2 外）、`samples/eprj3_case2_esp8266/`、根目录 `generated_*.ino`、`hil/` 下脚本与数据、`pinpilot/`、`tools/`、`.github/`、`docs/` 中由本项目作者编写的内容，均为本项目原创或由本项目工具自动生成，版权归本项目作者所有（赛事提交与公开仓发布遵循赛事规则与仓库 LICENSE）。
- `docs/` 内引用的第三方网页截图、平台页面信息仅用于赛事凭证与说明，版权归原平台/权利人所有。

## 2. 仅在作者本机验证使用、不随仓分发的工具链与依赖

下列软件由使用者自行安装，遵循各自许可；本仓库**不附带、不重新分发**其二进制或源码：

| 工具/核心/库 | 版本（作者验证环境） | 许可 | 用途 |
|---|---|---|---|
| arduino-cli | 1.6.1（Commit `36efbd95c`，2026-12-17） | GPL-3.0-or-later | 命令行编译与烧录 |
| Arduino-ESP32 核心（`esp32:esp32`） | 2.0.17 | LGPL-2.1-or-later | ESP32 / ESP32-S3 编译核心 |
| Arduino-ESP8266 核心（`esp8266:esp8266`） | 3.1.2 | LGPL-2.1-or-later | ESP8266 / ESP-12F / ESP-01 编译核心 |
| Adafruit NeoPixel 库 | 1.16.0 | BSD-3-Clause | 编译样本中的 RGB 灯驱动依赖（仅本地 Arduino 库目录） |
| 乐鑫 ESP-AT 固件 | 1.7.5.0（官方发布） | 乐鑫官方许可（见 Espressif ESP-AT 仓库） | 仅烧录到作者本机 ESP-01 模组做 AT 配网验证，未随仓分发 |
| Python | 3.13（CI 使用 3.12） | PSF License | 运行本项目工具与测试 |
| pyserial | 见 `requirements.txt` | BSD-3-Clause | 可选串口通信（硬件在环） |
| pytest | 见 `requirements.txt` | MIT License | 离线回归测试 |

CI（`.github/workflows/ci.yml`）只运行离线测试与静态门禁，**不安装 arduino-cli、不调用编译器、不连接开发板**；真实编译与硬件验证均在作者本机完成，证据 JSON 与日志随 `docs/` 公开，其中本机目录与用户名已脱敏。

## 3. 商标说明

ESP32、ESP32-S3、ESP8266、ESP-01 为乐鑫信息科技（上海）股份有限公司商标；Arduino 为 Arduino 商标；嘉立创、立创 EDA（LCEDA / EasyEDA）为其权利人商标；DeepSeek、通义千问（Qwen）、智谱（GLM）、月之暗面（Moonshot）、硅基流动（SiliconFlow）等为各自权利人商标。本项目仅在技术说明与兼容性测试语境中提及上述名称，不暗示任何官方背书或认证。

## 4. 视频与截图

仓库与赛事提交中的演示视频、封面、截图、录屏均由本项目作者自行录制/制作；其中出现的抖音、GitHub、DeepSeek、嘉立创 EDA 等界面元素版权归对应平台所有，仅作事实演示。

## 5. 联系方式

如任何权利人认为本仓中的夹具、引用或说明存在许可问题，请通过 GitHub 仓库 Issues 联系作者，我们将在核实后第一时间移除或补充许可声明。
