# PinPilot — 嵌入式开发 AI 助手（ESP32 专项）

[![ci](https://github.com/yanxuerui1988/eda-ai-agent-race/actions/workflows/ci.yml/badge.svg)](https://github.com/yanxuerui1988/eda-ai-agent-race/actions/workflows/ci.yml)

> 从嘉立创 EDA 工程网表出发，解析出引脚复用表，让大模型生成 ESP32 固件，再经 static → compile → upload → serial 四阶段验证；失败时把结构化错误回灌模型自动改版，全过程落盘可回放。

**参赛话题：#嘉立创EDA AI生态热身赛**

---

## 首屏速览（30 秒）

**一句话**：PinPilot 把嘉立创 EDA 网表变成引脚复用表，让大模型生成 ESP32 固件，再经 static → compile → upload → serial 四阶段验证；失败把结构化错误回灌改版，全过程落盘可回放。

**记忆点**：**网表给假设，编译给门槛，板子给判据；串口回读才算完。** 不承诺模型照网表写；承诺偏离可发现、失败可回灌、整链 PASS 必须含串口回读。

**叙事一句话（防「叙事偏移」质疑）**：Agent 核心始终是「网表 → 固件 → static/compile/upload/serial 四阶段验证 → 失败回灌」；96.32 s EDA 画板全程录屏是**同一个 Agent 用嘉立创 EDA 官方 `lceda-pro` CLI 把「工程从哪来」外化出来**的演示，不是把项目改成画板工具——演示里导出的网表正是主链路的输入（`tools/video/eda_replay/`、`docs/发布文案_EDA画板实测版.md`）。

**三条最强证据**（同档，均可当场核验）：

1. **8 脚全外设板端闭环**：真实小智 AI 板（ESP32-S3，rev v0.2 / 16 MB flash / 8 MB Octal PSRAM），8 个引脚 / 3 个外设（SSD1306 / INMP441 / MAX98357A），9 阶段 **529.8 s PASS**；编译 292 541 B（22% flash）、RAM 18 724 B（5%）、烧录 292 912 B（hash verified），串口回读 `I2C 0x3C` + 麦克风 RMS 8.965~21.284 + 1 kHz/2 kHz 音调 + `PINPILOT_8PIN_OK` → `docs/pinmap_xiaozhi_8pin.html`、`hil/xiaozhi_8pin_test/`。
2. **Case2 模型产物上板**：同一块 ESP-12F 原模组（ESP8266EX / 4MB / MAC `50:02:91:7b:8f:99`）上 **DeepSeek / qwen / moonshot 3 家全链 PASS**（回读 `PINPilot_OK:WIFI`，真连上 Wi-Fi 才打印）→ `docs/report_case2_hil_esp12f.json`、`docs/report_case2_hil_esp12f_{qwen,moonshot,siliconflow}.json`；同一张 `.eprj3` 网表的 DeepSeek 固件在 ESP-01 模组上也 PASS。
3. **Case3 真 AT 配网**：① 被控模组 ESP-01 刷乐鑫官方 AT 1.7.5.0 + 外部主控（本机 USB-UART）→ `AT+CWMODE=1` → `AT+CWJAP` 6.07s（`WIFI GOT IP` + `OK`）→ `STAIP 192.168.1.252` → `PINPilot_OK:AT` → `docs/report_case3_at_real.json` / `.html`；② **MCU 版外部主控（2026-12-26，ESP32-Classic D0WD-V3，UART2 经 GPIO matrix：RX=GPIO22 / TX=GPIO23）→ ESP-12F 官方 AT 1.7.5.0**：`AT+CWMODE=1` → `AT+CWJAP` 5.90s（`WIFI CONNECTED` + `WIFI GOT IP` + `OK`）→ `STAIP 192.168.1.4` → `PINPilot_OK:AT` → `docs/report_case3_at_real_mcu_esp32.json` / `.html`（`hil/at_host_esp32/`、`tools/at_case3_real_mcu.py --variant esp32`）。**跑的是官方 AT 固件，不冒充模型产物**；ESP32-S3 版主控固件已入库、**板端未复测**。模型产物侧 5 家已全部上 ESP-01 尝试：2 家四阶段全 PASS 但仅回读握手标记、不算真 AT 配网（见下方归因表与成绩单）。

**边界（必须与上面同段读）**：上述 PASS 覆盖的是**上电、通信与信号链通路的可观测回读**，不等于 OLED 显示内容正确、麦克风信噪比达标、功放失真度合格。

**不利数字：照实写，并给出归因**（全部数字与条件以 `docs/统一数字口径表.md` 为唯一口径）：

| 不利数字 | 归因（为什么公开、怎么读） |
|---|---|
| 现行静态规则复评 **11/15**；旧规则 15/15 仅作历史对照 | 2026-12-25 收紧规则后的真实复评，4 处失败逐条有据（qwen case1、zhipu case2、qwen case3、zhipu case3）；旧数字不再作任何标题数字 |
| 网表目标脚采用 **3/10**（case2 3/5、case1 **0/5**，case3 走 UART 无目标脚） | 网表注入是**生成基线**不是采用保证；没有网表基线连"偏离"都无法定义。偏离由静态规则、真实编译、板端回读三层裁决；case1 五家产物真实编译 **4/5 通过**（仅 qwen 失败：`'GPIO21' was not declared`，静态规则已先拦），**不采用网表脚 ≠ 编译不过** |
| 真实编译 case1 **4/5**、case2 **4/5**、case3 **4/5**（合计 12/15） | 编译失败的 3 组（qwen case1、zhipu case2、qwen case3）都已被静态规则提前判失败；**反向不成立**（zhipu case3 静态失败、编译通过），不称两组集合重合，只说"静态更严格、更早" |
| Case2 上板 **1 串口 FAIL / 1 未上板** | siliconflow 产物缺 `Serial.begin()`，静态规则 C09 在烧板前已 warn 预警、板端应验；只记「串口无输出」，不推断 Wi-Fi 连没连上；zhipu 静态 + 编译 FAIL 未上板 |
| Case3 模型产物 **2 家四阶段全 PASS / 3 家未到握手** | 5 家全部上 ESP-01（COM4）尝试：DeepSeek、siliconflow 全链 PASS 仅回读 `PINPilot_OK:AT`，该产物自己发 AT 等 OK、AT 交互语义不成立，**不算配网成功**；moonshot、zhipu 串口 15.0s 内未收到标记（FAIL），qwen 静态 + 编译 FAIL 未烧录；真 AT 配网跑的是官方固件，**不冒充模型产物** |
| 覆盖不均衡 + 历史 9 个 commit 残留失效 Key 字符串 | 旧的明文 Key 已于 2026-12-25 在 DeepSeek 后台删除并轮换（实测 401）；**2026-12-28 已用 `git filter-repo --replace-text` 重写全历史**（9 个含 Key 的提交改为占位符 `REDACTED_OLD_DEEPSEEK_KEY`，105 个 commit 全链无残留，`tools/check_secrets.py --history` PASS，已强推），并加 CI 守门防复发；**2026-12-28 第二十六轮把守门升级为 blob 级**：按 `rev-list --objects --all` 逐 blob 用 `cat-file --batch` 字节流扫（二进制不跳过）、浅克隆（`.git/shallow`）与 blob 覆盖不足（解析数 ≠ blob 数）直接 FAIL 而不给 PASS、占位符整段锚定、跨行拼接（`"sk-" + …`／反斜杠续行）单独识别、稳定前缀扩到 `AKIA`/`glpat-`/`hf_`；对象表改用 `cat-file --batch-all-objects` 独立枚举（避免 rev-list 自己漏项时覆盖率跟着一起漏的自证陷阱）、启用 `filter=lfs` 直接 FAIL `LFS_UNSCANNED`、白名单只认「路径后缀 + 掩码」精确匹配不做整文件放行；边界口径：工作树只扫 `git ls-files` 跟踪文件，开发者本机未入库 `.env` 不在扫描范围 |

**对冲（与上表同段读）**：真 AT 配网 **2 项 PASS**——PC USB-UART 版（台账 #21，`docs/report_case3_at_real.json`）＋ ESP32-Classic MCU 开发板版（台账 #26，`docs/report_case3_at_real_mcu_esp32.json`；`AT+CWJAP` 5.90s / `STAIP 192.168.1.4`）；均跑乐鑫官方 AT 固件，不冒充模型产物。

> 口径唯一来源：`docs/统一数字口径表.md`；官方 10 项材料对照：`docs/提交材料清单.md`；立项与表单字段彩排（**2026-12-26 已由项目主提交作品，赛事页状态「作品审核中」；50 元 PCB 彩色券「分享领券」凭证已提交，状态「凭证审核中」**）：`docs/表单字段彩排清单.md`。

---

## 评审 3 分钟路径

1. 本页「[评审速览](#评审速览按验收项直达核验依据)」——每条能力后面都直达证据文件；
2. `docs/report_esp32s3.html`——通过版体检报告（四阶段真实耗时）；
3. `docs/pinmap_xiaozhi_8pin.html`——8 脚 / 3 外设引脚图（风险 0）；
4. `docs/provider_matrix.html` ——5 家厂商 × 3 案例横评；
5. `docs/provider_equiv.html`——换模型对照 + 真实编译，一页看完（含对我们不利的数字）；JSON 原件 `docs/provider_equiv.json`；
6. `demo_pinpilot_eda.mp4`（96.32 s）——**主推演示片**：全程屏幕录屏 AI 调 `lceda-pro` 在嘉立创 EDA 专业版里真实画板：原理图 15 器件 / 54 导线 / 11 NC / DRC 0 → 导出网表 → PCB 导入 / 1800×1200 mil 板框 / 布局 / 自动布线（真实 81 s，画面标倍速）/ 底层 GND 铺铜 / DRC 0；抖音 `https://www.douyin.com/video/7723436441635720463`。
7. `demo_pinpilot_short.mp4`（116.27 s，已被传播活动驳回，仅存档）——钩子 → 解析 → 出码 → 四阶段 → 实拍灯效 → 失败回灌 → 8 脚回读 → 成绩单（含不利数据）。
8. `demo_pinpilot_err.mp4`（71.78 s）——编译失败 → 结构化回灌 → 一轮通过。
9. `python -m pinpilot.cli advise --netlist tests/fixtures/esp32s3_uart_conflict.json --chip esp32s3 --verify`——现场把「判负」升级成「可执行整改方案」：给出违规脚、原因、最多 3 个替代脚（含手册 evidence 与排除原因 why_not）及建议前/后网表级静态复验（`--apply` 生成修正副本、`--record` 落盘 `advice.json`；仅静态，未编译未上板，`verification_scope=static_only` 明示不得作为可交付结论）；Web 控制台 `/api/advise` 与体检报告静态阶段同步展示。
10. `python -m pinpilot.cli diff --old tests/fixtures/esp32s3_uart_conflict.json --new <修正后网表> --json`——网表/引脚表 Diff 与影响分析：换脚/增删脚、新增与消除的网表级静态违规（附关联规则编号）、是否需重新生成固件与复验（`--html` 出单文件影响报告）；静态违规在控制台与体检报告按根因归并展示（同一脚同一违规类型合成一组，规则数/判定口径不变）。

只想看一次真机：`runs/20261225-092229-esp32s3-web`（9 阶段 PASS 529.8 s，含 prompt 原文与生成代码；该目录不入库，公开证据见 `docs/pinmap_xiaozhi_8pin.html` + `hil/xiaozhi_8pin_test/`）。

### 成绩单（主口径，截至 2026-12-26 下午实测，含对我们不利的数字）

> 三个数字维度不同，不互相替代、不再混用；唯一口径表见 `docs/统一数字口径表.md`。

| 指标 | 结果 | 怎么核 |
|---|---|---|
| 5 家 × 3 案例静态校验（现行收紧规则） | **11/15** | `docs/provider_equiv.json` · 可视化 `docs/provider_equiv.html` |
| 同上（当时未收紧的口径） | 15/15，**仅作历史对照** | `docs/provider_bench.json` |
| 网表目标脚被模型采用 | **3/10 组**（case2 3/5、case1 **0/5**、case3 无目标脚） | 同上，字段 `goal_covered / goal_pins` |
| 真实编译（无实物板也能编） | case1 **4/5**（`esp32:esp32:esp32s3`，固件 260 129–270 669 B）、case2 **4/5**、case3 **4/5**（`esp8266:esp8266:generic`，236 436–241 176 B），合计 **12/15** | `docs/compile_case1.json`、`docs/compile_case2.json`、`docs/compile_case3.json` |
| 上板 · 模型产物（Case2，ESP-12F 原模组，MAC `50:02:91:7b:8f:99`，COM4） | **3 PASS / 1 串口 FAIL / 1 未上板**：**DeepSeek** 编译 42.61s / 烧录 31.59s / 回读 27.5s 内 `IP: 192.168.1.4` + `PINPilot_OK:WIFI`；**qwen** 58.90s / 26.21s / 159.29s 回读 `IP address: 192.168.1.4` + `PINPilot_OK:WIFI`；**moonshot** 41.47s / 26.21s / 55.26s 回读 `IP: 192.168.1.4` + `PINPilot_OK:WIFI`（Wi-Fi 真连上才打印）；**siliconflow** 编译 61.93s → 烧录 27.68s 成功，但产物没调 `Serial.begin()`，串口 300 s 0 字节记 **FAIL**（静态规则 C09 在烧板前已 warn 预警，属规则命中；74880 抓到 ROM 日志 `boot mode:(3,6)`＝正常 Flash 启动）；**zhipu** static FAIL（2 条）+ 编译 FAIL，未上板。同一张 `.eprj3` 网表的 DeepSeek 固件在 **ESP-01 模组**上也 PASS（编译 80.64s / 烧录 33.58s / 回读 4.64s，`IP: 192.168.1.252`） | `docs/report_case2_hil_esp12f.json`、`docs/report_case2_hil_esp12f_{qwen,moonshot,siliconflow}.json` / `.html`、`docs/report_case2_hil_esp12f_siliconflow_serial.txt`、`docs/report_case2_hil_esp01.json` |
| 上板 · 模型产物（Case3，ESP-01 模组，COM4） | **上板尝试覆盖 5 家：2 家四阶段全 PASS（仅握手标记）/ 2 家串口 FAIL / 1 家静态 + 编译 FAIL 未烧录**（外部主控为本机 USB-UART，非 ESP32-S3；模型产物不能当 AT 固件）：**DeepSeek**（12-25）static 0.01s / compile 13.59s / upload 26.93s / serial 0.53s；**siliconflow**（12-26 下午）static 0.01s / compile 24.27s / upload 27.04s / serial 0.27s，均回读 `PINPilot_OK:AT`；**moonshot** static 0.01 / compile 15.96 / upload 27.22 / serial FAIL 15.48s（15.0s 内未收到标记；只在 `doJoin()` 返回 true 后打印，自己发 AT 等 OK 等不到）；**zhipu** static FAIL 2 条（GPIO0 不在网表允许脚、对 UART0 脚 `pinMode(1)`）+ compile 68.87 / upload 27.68 / serial FAIL 15.43s（`pinMode(1, OUTPUT)` 后又 `SoftwareSerial(0,1)` 占用 UART0 TX，把 Serial 标记弄没）；**qwen** static FAIL（把 GPIO2 当脚号）+ compile FAIL 7.31s（`'GPIO2' was not declared in this scope`），未烧录。**边界**：全链 PASS 只证明上板握手标记，不算真 AT 配网成功；烧录前 COM4 实测 `AT+GMR` = 1.7.5.0 / SDK 3.0.5(b29dcd3) / Bin 1.7.5，`hil_case3` 会覆盖烧写，故为各产物自身上板测试 | `docs/report_case3_hil_esp01.json`、`docs/report_case3_hil_esp01_{siliconflow,moonshot,zhipu,qwen}.json` / `.html`、`tools/hil_case3.py`、`docs/真机实测记录.md` 第十五节 |
| 上板 · 真 AT 配网（官方 AT 1.7.5.0 + 外部主控；PC 版与 ESP32-Classic MCU 板版各 1 项 PASS） | **2 项 PASS**：① 外部主控＝本机 USB-UART（`tools/at_case3_real.py`，ESP-01 模组）：`AT+CWMODE=1` → `AT+CWJAP` 6.07s（`WIFI CONNECTED` + `WIFI GOT IP` + `OK`）→ `STAIP 192.168.1.252` → `PINPilot_OK:AT`；② 外部主控＝**ESP32-Classic（ESP32-D0WD-V3）MCU 开发板**（UART2 GPIO22←ESP-12F TX / GPIO23→ESP-12F RX，`hil/at_host_esp32/` + `tools/at_case3_real_mcu.py --variant esp32`，被控 ESP-12F / 4MB / MAC `50:02:91:7b:8f:99`）：`AT+CWMODE=1` → `AT+CWJAP` 5.90s（`WIFI CONNECTED` + `WIFI GOT IP` + `OK`）→ `STAIP 192.168.1.4` → `PINPilot_OK:AT`（2026-12-26）。**跑的是官方 AT 固件，不冒充模型产物**；ESP32-S3 当主控的固件与驱动已入库、**板端未复测** | `docs/report_case3_at_real.json` / `.html`、`docs/report_case3_at_real_mcu_esp32.json` / `.html`、`tools/at_case3_real.py`、`tools/at_case3_real_mcu.py`、`hil/at_host_esp32/`、`hil/at_host_esp32s3/` |
| 上板 · 8 脚全外设（ESP32-S3）+ 真实开源工程 | **PASS**：小智 8 脚 I2C `0x3C` + 麦 RMS + 喇叭音调 + `PINPILOT_8PIN_OK`（9 阶段 529.8 s）；真实开源工程四项 PASS（static 0.00 / compile 74.99 / upload 8.49 / serial 0.59 s） | `docs/pinmap_xiaozhi_8pin.html`、`hil/xiaozhi_8pin_test/`、`docs/report_yuzuki_esp32s3.html` |
| 离线回归 | **394 项全过**（`PINPILOT_MOCK=1 pytest tests -q`） | 本地一条命令 |
| 修复守门是否真拦 | **3/3 符合预期**（删无关宏→拦、换引脚实参→拦、只改报错符号→放行） | `docs/guard_evidence.txt`（`python tools/guard_demo.py`） |

> 一句话：**网表给假设，编译给门槛，板子给判据；串口回读才算完。** 不承诺模型照网表写；承诺偏离可发现、失败可回灌、整链 PASS 只能由串口回读产生。我们不把三层的数字混着报。

> **冻结口径护栏（只读，不得上调）**：规则 34 条（error 19 阻断 / warn 15 提示）、现行静态复评 11/15、目标脚 3/10、编译 case1/case2/case3 各 4/5（合计 12/15）、MCP 10 步 / 5 工具、guard 3/3；由 `tools/check_materials.py` 的 `locked_numbers` 只读断言（材料一致性自检 13/13 项）。Pin Advisor「建议复验」是网表级静态复验（未编译未上板），与上述 11/15 等主口径不是同一指标、不合并表述。

### 硬件工程师 5 分钟：三件事

```bash
# 1) 不看代码，先看它对你手上这块芯片知道多少（离线，无需 Key、无需网表）
python -m pinpilot.cli pins --chip esp32s3 --pin GPIO43     # 这颗脚能用吗？为什么不能？

# 2) 拿你自己的工程跑一遍解析，出引脚图（不需要模型、不会烧你的板）
python -m pinpilot.cli viz --project ./你的工程.eprj2 --out pinmap.html

# 3) 想让模型出代码并自己回读，就接板上电跑完整链路
python -m pinpilot.cli run --project ./你的工程.eprj2 --chip esp32s3 --model deepseek --port COM5
```

---

## 一句话简介

给 PinPilot 一个嘉立创 EDA 的工程（旧版 `.eprj2` 单文件工程与 `.eprj3` 文件夹工程都已用真实工程跑通 CLI 导出 → 解析；`.eprj3` 真实样例见 `samples/eprj3_case2_esp8266/`），它会读出真实网表 → 识别主控与外设连接 → 生成引脚复用表和 BSP/驱动代码 → 编译烧录到你手上的 ESP32 开发板 → 串口回读验证功能是否真的可用。**把网表引脚表作为生成基线与约束交给模型，再用实物回读裁决最终脚位** —— 实测模型并不必然照网表写（case1 五家全未用网表脚，见下方离线对照数据），所以最终判据是板子；**不声称每个 `#define` 都有网表出处**。

## 它解决什么问题

- 人工对照原理图网表 + datasheet 整理 ESP32 引脚复用表，费时且易错；
- 通用大模型写 ESP32 代码时"看不到"你的具体工程，引脚常常对不上；
- AI 生成的固件"看起来对、烧进去不亮"，缺少真实硬件的验证闭环。

PinPilot 把**工程网表作为 AI 上下文**，把**实物板作为验证终点**，形成可复现的闭环。

## 功能特性

- ✅ 实质接入嘉立创 EDA CLI / 工程文件，导出并解析原生 Protel2 网表（非预设假结果；已用真实工程跑通导出）
- ✅ 从网表识别主控芯片与外设连接，自动生成 `pinmux.csv` 引脚复用表
- ✅ 接入大模型（**DeepSeek / 通义千问 / 智谱 / 硅基流动 / Kimi 5 家 × 3 案例**）生成 BSP 初始化与外设驱动代码；横评见 `docs/provider_matrix.html`，**换模型后的离线对照（网表脚采用率 / 静态规则复评）见 `docs/provider_equiv.json`**（同一 fixture / 同一 prompt；2026-12-25 收紧校验规则后离线复评 11/15，四处失败全部有据可查）。**这是离线对照，不是编译或上板结果；功能级等价对照尚未做，材料里不声称**；MiniMax / Claude 已注册待 Key
- ✅ 「外设型号 + 引脚名」双判据推断功能：网络名不规范（如 N1 / Net-(U1-SDA)）时仍能识别 SSD1306 / INMP441 / MAX98357A / WS2812 的 I2C / I2S / RGB 引脚与方向
- ✅ 编译 + 烧录 + 串口回读，硬件在环验证（HIL）
- ✅ 失败时把错误回灌模型自动改版重验（Workflow 闭环）
- ✅ 同套 Workflow 覆盖 ESP32-S3 / ESP32 / ESP8266 / ESP-01 四种芯片
- ✅ 引脚映射可视化：`viz` 子命令输出离线单文件 HTML，芯片引脚 ↔ 外设节点连线可交互，重复占用 / strapping / 保留脚 / 仅输入脚当场标红
- ✅ 本地 Web 控制台：`serve` 子命令起一个只监听回环地址的控制台，浏览器里点四步走完「解析 → 生成 → 编译烧录 → 串口回读 → 结构化错误回灌自动修复」，进度与日志实时推送（SSE），零前端框架、零外网依赖；支持历史存档「一键复跑」与并发任务保护；静态校验有引脚冲突时直接显示「整改建议（Pin Advisor）」
- ✅ 内置芯片手册约束：4 款芯片的引脚能力（ADC 通道 / DAC / 触摸 / strapping / 保留脚 / 固定功能）落成本地 JSON，生成前作为硬约束注入 prompt，生成后逐脚审计；「把 LED 接到 U0TXD 上」这类会导致串口哑掉的工程，编译前就被拦下
- ✅ 结构化错误回灌：验证不通过时不把整段日志甩给模型，而是拆成「错误类别 + 文件:行:列 + 报错原文 + 出错那行源码」再回灌，只让它修这些错；修复后重验，直到通过或到轮数上限
- ✅ **MCP 工具服务（工具生态）**：`python -m pinpilot.mcp_server` 起一个 MCP（Model Context Protocol）stdio 服务，把 `parse / generate / verify / pins / advise` 五个能力暴露给任意支持 MCP 的 AI 客户端（Claude Desktop、Cursor、各类 Agent 宿主），**零第三方依赖**（自实现换行分隔 JSON-RPC 2.0）；**响应契约**：保留旧字段 `content` / `isError`，新增 `structuredContent`（`schema_version="1"`、`tool`、`ok`、`error_code`（`MISSING_INPUT` / `NETLIST_READ_FAILED` / `CODE_READ_FAILED` / `UNKNOWN_TOOL` / `INVALID_ARGUMENTS` / `INTERNAL_ERROR`）、成功带 `result`、失败带 `error`，失败响应另附 `diagnostic`（统一诊断码 `code/category/severity/hint/legacy_code`））；自检 `python tools/mcp_smoke.py` 10 步全通过，记录 `docs/mcp_smoke.txt`
- ✅ **建议采纳修复率实测（设计层建议 + 代码层最小补丁，含安全闸）**：`python tools/advice_sweep.py` 对 `docs/provider_equiv.json` 中静态未通过的 4 个样本逐个跑「静态校验 → Advisor 设计层建议 → `pinpilot/codefix.py` 高置信最小补丁（C03 裸标记加引号 / C04·C05 裸 GPIO 宏转数字 / C06 RX·TX 常量按芯片 UART0 映射改值 / C08 单个 UART0 脚 `pinMode` 调用块注释；补丁带规则号、行号与 before/after，注释与字符串内文本不改动，迭代复验至稳定）→ 静态复验」，产出 `docs/advice_sweep.json`。实测 **4 样本 / 设计层候选 1 / 7 条补丁 / 补丁后静态转 PASS 3 / 人工复核 1**（case1 qwen 1 条、case2 zhipu 3 条、case3 qwen 2 条转 PASS；case3 zhipu 打 1 条 C08 安全补丁后，因 `SoftwareSerial` 占用 RX/TX 保留 C06 并转 `manual_review`，不硬改）。安全闸来自 DeepSeek 对抗评审反例：`SoftwareSerial(...)` 引用的脚不自动改值（避免把软串口挪到硬件 UART0）、C08 只移除匹配的单个调用而保留同行其他语句、代码自定义 `#define GPIO<n>` 不替换。边界如实标注：仅静态规则复验（`static_only`），**静态层未编译、未上板**（补丁后真实编译见下一条）；静态 PASS ≠ 功能正确；该指标**单列**，不覆盖冻结口径「现行静态复评 11/15」。`--check` 进 CI 防漂移
- ✅ **补丁后代码真实编译复核（单列指标，不覆盖 12/15）**：`python tools/compile_advice_sweep.py --run-compile` 对 advice_sweep 的 4 个补丁后临时草图用本机 arduino-cli 1.6.1 真实编译（esp32:esp32 2.0.17 / esp8266:esp8266 3.1.2），落盘 `docs/compile_advice_sweep.json`（FQBN、补丁后代码 sha256、returncode、耗时、attempts/attempts_log、error_lines、失败分类）。2027-01-01 前台复跑 **4/4 compile_ok**：case1/qwen `esp32:esp32:esp32s3`、case2/zhipu `esp8266:esp8266:nodemcuv2`、case3/qwen 与 case3/zhipu `esp8266:esp8266:generic:eesz=1M`；其中 case2/zhipu 首次遇到 esp8266 elf2bin 后处理抖动（链接已完成、无编译器 error 诊断，报缺 `.text`/`.irom0.text`，objdump 复查段表完整），第 2 次 `--clean` 重试通过，全过程在 `attempts_log` 留痕；工具对持续抖动如实分类 `postprocess_flake`，绝不刷绿。边界：**编译通过 ≠ 上板/串口回读通过，也 ≠ 网表一致或语义正确**——case3/zhipu 静态复评仍 FAIL （C06 转人工）但编译通过，两个口径不可互替；本指标是「补丁后临时副本」口径，**不覆盖冻结的原始产物真实编译 12/15**。`--check` 只重算确定性字段并校验证据结构，**CI 不安装 arduino-cli**；`tests/test_compile_advice_sweep.py` 13 条用假 runner 覆盖成功/编译错误/超时/环境缺失/elf2bin 重试/持续抖动分类/版本解析/证据漂移。
- ✅ **修复守门（两层）**：回灌稿还要过确定性检查——抽出修复前后的 `#define`、外设初始化调用（`pinMode / Wire.begin / SPI.begin / Serial*.begin / ledc* / WiFi.begin`）**及其引脚实参**，两类都判违规：① 删掉与报错无关的符号；② 函数还在但引脚实参被换号（`Wire.begin(41,42)` → `Wire.begin(4,5)`，编译能过、硬件静默失效）。违规模一次、带硬约束重出一稿，仍违规则拒绝应用、保留上一版（宁可继续失败，也不交付少一截的固件）。不到语义级：逻辑/时序被改坏仍靠编译 + 串口回读兜底
- ✅ **静态规则库 34 条（编号可查、逐条单测）**：`pinpilot/rules.py` 把静态校验收成一张表——**代码约定 C01–C19**（符号化引脚宏、`pinMode(GPIO2…)`、混用 ESP-IDF API、对 UART0 脚做 GPIO、仅输入脚当输出/PWM、`analogRead` 无 ADC 脚、打印标记前 `Serial.begin`/`delay`/延时超串口窗口、两宏同脚、宏重定义…）、**网表/手册 N01–N14**（不存在的脚、Flash/PSRAM 保留脚、UART0 固定脚被占、仅输入当输出、需要采样却无 ADC、strapping、模组差异、网表同脚重复、I2C SDA=SCL、UART TX=RX、ADC2+Wi-Fi 互斥…）、**交叉 X01**（网表外设脚没在生成代码里出现——case1 五家都没用 GPIO15 就是它抓的）。`error` 19 条阻断、`warn` 15 条只提示，编号与依据全表见 `docs/规则库.md`（`python tools/make_rules_doc.py` 从代码生成，不手写）
- ✅ **引脚冲突自动整改建议（Pin Advisor）**：`pinpilot/advisor.py` 复用芯片手册 `caps/find` 与引脚复用表，对 strapping 脚被当输出、仅输入脚被驱动、保留/不存在脚、UART0 等固定功能被占等违规给出违规脚、原因一句话与最多 3 个推荐替代脚（普通可输出 GPIO 优先，避开已占用/仅输入/固定功能/保留/不存在/strapping/模组差异脚，每候选附理由与手册 `evidence`，每条 advice 附 `why_not` 排除分类计数与示例脚，无可行候选时明确说明）；`Verifier.static_check` 的静态违规项带 `suggestion` 字段，`apply_advice` 生成不覆盖原文件的修正副本；`verify_advice` 做「建议 → 修正 → 网表级静态复验」（`before/after/fixed_count/verification_scope/note`，`verification_scope=static_only`、note 写明**仅静态复验，未编译未上板，不得作为可交付结论**，不作为 11/15 主口径），控制台 `GET /api/advise` 与体检报告静态阶段同步显示「整改建议（Pin Advisor）」及建议前/后静态结果（无违规不占位，旧存档无该字段保持原样）；`--record` 把建议与复验落盘为 `runs/<id>/advice.json`
- ✅ **网表 / 引脚表 Diff 与影响分析**：`pinpilot/diff.py` + `cli diff` 比对新旧网表（原始网表或已解析 JSON 都吃），给出增删脚 / 换接网络 / 换脚网络、新增与消除的网表级静态违规（同 `verify_advice` 口径）及关联规则编号（`advisor._RULE_KIND` 反查，一对多全列）、`need_regenerate` / `need_reverify` 结论；`--json` 带 `schema_version="1"`，`--html` 写离线单文件影响报告
- ✅ **静态违规根因归并（仅展示层）**：`pinpilot/rootcause.py` 把同一引脚、同一违规类型的多条规则命中归并为一组（组头含根因、`rule_ids`、最高严重级与条数，组内逐条明细原样保留），`rules.evaluate` / `Verifier.static_check` 新增 `root_causes` 字段，控制台与体检报告按根因分组展示（旧存档回退逐条）；`errors/warnings/hits` 计数与 34 条规则判定完全不变
- ✅ **凭据 / 敏感信息只读审计**：`pinpilot/audit.py` + `cli audit --paths ... [--json]` 扫描 10 类凭据形态（sk- Key、GitHub Token、AWS/阿里云 AccessKey、私钥头、Bearer Token、通用 api_key/secret/password 赋值、Wi-Fi 密码、Wi-Fi SSID、URL 内嵌口令），**只读不修改文件**，命中只保留脱敏行（不返回原始值），占位符/环境变量名/代码行自动白名单；当前仓库 `docs README.md tests pinpilot tools hil samples 目标验收表.md` r35 本机工作树 226 文件扫描命中 0（含本机未跟踪内部稿；跟踪/历史以 `check_secrets.py --history` 为准）
- ✅ **运行存档完整性校验（防篡改）**：每次存档 `finish()` 自动写 `manifest.json`（`schema_version="1"`、`algo=sha256`、全部产物哈希），`cli runs --verify <id> [--json]` 与 `GET /api/run_verify?id=` 输出 `ok / mismatch / missing / unverified / not_found`——篡改 1 字节即 `mismatch`，旧存档无 manifest 标 `unverified` 不误报；`GET /api/run` 响应附 `integrity`
- ✅ **运行环境指纹与可复现命令**：新存档自动写 `env.json`（Python/OS/架构、PinPilot 版本、git commit、arduino-cli 版本、是否 mock、相关环境变量**名称**——绝不记 Key 值——以及 `repro_command`），`cli env [--json]` 打印当前环境指纹，`cli runs --repro <id> [--json]` 输出环境指纹 + 可复制复现命令（旧存档无 `env.json` 标 `unverified` 并从 meta 推导命令，不误报）；`GET /api/run` 响应附 `env` 与 `repro_command`，体检报告显示「环境指纹」行。**语义边界**：只记录不保证——跨机复现需同工具链版本与同实物板，未保证结果等价
- ✅ **输出安全与健壮性**：`pinpilot/safety.py` 统一 HTML 转义、`<script type="application/json">` 安全嵌入（`< > &` 转义，引脚图 `pindata` 与前端 `eh()` 双重转义，堵住网名/备注注入）、超长日志截断并显式写明原长与完整原文位置（体检报告阶段日志）、产物名严格校验拒绝 `../` 路径穿越（`GET /api/run/file` 400）；报告/引脚图/Diff 页与控制台均为离线自包含、无外链资源
- ✅ **统一诊断码字典**：`pinpilot/diagnostics.py` 收录 18 条诊断码（`code/category/severity/hint`，category ∈ input/io/verify/toolchain/runtime/security），`cli diagnostics [--code CODE] [--json]` 可查全表或单条；MCP 旧 `error_code`（`MISSING_INPUT` 等 6 类）继续保留并映射为统一诊断码写入 `structuredContent.diagnostic`，外部客户端旧字段完全兼容
- ✅ **主口径一键复现索引（评委 3 分钟核验）**：`pinpilot/reproduce.py` + `cli reproduce --summary [--json]` 从现有 JSON / 规则代码 / 证据文件**只读派生** 13 项冻结口径（34/19/15、11/15、3/10、4/5×3、12/15、10 步/5 工具、3/3、13/13），逐项给出 PASS/FAIL、actual/expected、证据路径与派生来源；缺证据直接 FAIL，不写文件、不新增结论
- ✅ **失败复现包（不利样本可离线重放）**：`pinpilot/casepack.py` + `cli reproduce --case <id|关键词|报告.json> [--static] [--out <dir>] [--json]` 把真实失败样本（siliconflow 串口 0 字节、zhipu 静态不过、运行存档编译失败）打包成最小复现件：**最小网表**（只留主控元件与其所在 net，重新生成带 `meta`/`components`/`nets`、可直接再喂给 `advise`/`verify`/`diff` 的网表）、**失败代码**（行数 + sha256 + 是否含 `PINPilot_OK`）、**复现命令**、**预期结论**（逐阶段 PASS/FAIL/skip）、**诊断码**（阶段 → `E_STATIC_VERIFY`/`E_COMPILE_FAILED`/`E_TOOLCHAIN_MISSING`/`W_STATIC_ONLY` + 失败阶段日志里的规则编号 `[C09]` 类）；`--out` 落 `case.json`/`netlist.json`/`code.ino`/`REPLAY.md` 四件；只读派生，不改任何口径，`--static` 明确标注「离线只重放静态与编译，不得当成板端结论」
- ✅ **规则包版本化与变更影响**：`pinpilot/rulepack.py` + 快照 `pinpilot/rulepack.json`（`sha256(canonical catalog)`，34 条 error 19 / warn 15）；`cli rulepack --version [--json]` 打印 hash 与快照同步状态，`cli rulepack diff --from A --to B [--json]` 输出新增/删除/改动规则与「需重评 15 份产物」提示，`cli rulepack --archive <id>` 检查存档绑定（旧存档无 `rulepack_hash` 标 `unverified` 不误报）；评估结果与存档均绑定 `rulepack_hash`
- ✅ **失败样本显式索引与重放实算（PASS 只能由实算产生）**：`pinpilot/casepack_manifest.json`（`cli reproduce --manifest [--write]`）把 13 份真实失败证据编成 `id → 证据文件 + 源 sha256 + 代码/网表 sha256 + 预期失败阶段 + 规则编号`，`--case <id>` 优先走 manifest 不再依赖关键词；`cli reproduce --case <id> --check <actual.json>` 用 `verify_replay` 实算对比，输出五种结论 **PASS / STATIC_ONLY_MATCH（纯静态范围一致，compile/板端未重放，判定名里刻意不含 PASS）/ mismatch（代码或网表 sha 不符）/ rulepack_mismatch（规则包版本不同，不可比）/ unverified（缺绑定、阶段不全或失败点在 compile/板端）**，只有阶段 ok/skip 与规则编号集合全匹配才 PASS，且 FAIL→STATIC_ONLY_MATCH 时必须同时是预期失败阶段本身
- ✅ **失败样本判定矩阵（13 个不利样本压成一屏，入 CI 防陈旧）**：`pinpilot/casepack_matrix.py` + `cli reproduce --matrix [--matrix-out docs/casepack_matrix.md]` 逐样本现场 `build_bundle` + 静态实跑派生表：`可复现范围`（`static_only` / `needs_board` / `unverified`）、`重放判定`、`未复算原因`（`no_code_binding` / `failed_stage_non_static` / `env_missing`）三列；表头明示「`STATIC_ONLY_MATCH` = 静态范围一致（非全链通过）」且整张表不出现 PASS 字样；`tools/check_casepack_matrix.py` 在 CI 里重跑并逐字节比对快照，陈旧即失败
- ✅ **长任务超时/取消与全局锁释放**：`pinpilot/jobs.py` 提供 `JobControl`（截止时间 + 取消事件）；`run`/`fix`/`report` 支持 `--timeout`，Web 控制台 `GET /api/verify?timeout=秒`、`POST /api/cancel`、`GET /api/state` 新增 `cancel_requested` / `last_job`；超时或取消以统一诊断码 `E_JOB_TIMEOUT` / `E_JOB_CANCELLED` 记录，存档标 `timeout/cancelled`，`finally` 释放全局锁可立刻重新发起任务

## 整体架构

```
EDA 工程 (.eprj2 / .eprj3)
   → [eda_bridge] 导出 Protel2 网表
   → [netlist_parser] 识别主控 + 外设连接 → pinmux.csv
   → [llm + codegen] 注入芯片手册约束 → 生成 BSP/驱动代码
   → [verifier] 编译 → 烧录 → 串口回读验证
   → 通过即交付；失败则错误回灌 → 自动改版重验
```

---

## 安装

```bash
# 1. 安装 Python 依赖
pip install -r requirements.txt

# 2. 安装嘉立创 EDA 专业版（CLI 内置其中，V4.1.70+）
#    下载：https://lceda.cn/page/download
#    本机 CLI 路径示例：D:\Program Files\lceda-pro\lceda-pro.exe（家里机 F:\promile\lceda-pro）
#    若不在 PATH，可设环境变量 LCEDA_PRO_CLI 指向该 exe；浏览器在线版不支持 CLI。

# 3.（可选，硬件在环验证需要）arduino-cli + ESP32 板包
#    安装 arduino-cli 1.6.1；在板包索引添加 Espressif 源，安装 esp32:esp32 板包
#    编译/烧录 CLI 路径可用 ARDUINO_CLI 环境变量覆盖；ESP8266 / ESP-01 另装 esp8266 板包
#    本机实测：ESP32-S3（CH340K 串口）编译 20% flash、烧录 hash 校验通过、串口回读 PINPilot_OK

# 4. 配置大模型 API Key（支持多家，至少一家）
export DEEPSEEK_API_KEY=sk-xxxx        # 推荐
export MINIMAX_API_KEY=xxxx            # 可选，兼容性加分
export ANTHROPIC_API_KEY=sk-xxxx       # 可选
export DASHSCOPE_API_KEY=sk-xxxx       # 通义千问（业务空间 sk-ws- 密钥）
# 通义业务空间专属域名/模型名（可选覆盖）：
# export DASHSCOPE_BASE_URL=https://<ws-id>.cn-beijing.maas.aliyuncs.com/compatible-mode/v1
# export DASHSCOPE_MODEL=qwen-plus
```

## 运行

完整链路（需接实物板，替换为你自己的工程文件）：

```bash
# 输入一个嘉立创 EDA 工程，端到端跑通并做硬件验证
python -m pinpilot.cli run \
  --project ./your-project.eprj3 \
  --chip esp32s3 \
  --model deepseek \
  --port COM3
```

纯软件模式（无实物板，用内置网表 fixtures 跑 L1–L3）：

```bash
python -m pinpilot.cli run \
  --netlist ./tests/fixtures/esp32s3_schematic.json \
  --chip esp32s3 \
  --model deepseek
```

单步调试：

```bash
# 只导出并解析网表
python -m pinpilot.cli parse --project path/to/proj.eprj2

# 只生成代码（不烧录）
python -m pinpilot.cli generate --netlist path/to/netlist.json --chip esp32s3

# 生成引脚映射可视化图（离线单文件 HTML，双击即开，无需联网）
python -m pinpilot.cli viz --project ./your-project.eprj3 --out pinmap.html

# 生成硬件在环体检报告（静态→编译→烧录→串口四阶段，带真实耗时与原始日志）
python -m pinpilot.cli report --netlist ./netlist.json --code ./generated.ino --port COM5 --out report.html

# 起本地 Web 控制台（浏览器里点四下走完全流程，默认只监听 127.0.0.1:8770）
python -m pinpilot.cli serve
# 打开 http://127.0.0.1:8770/ ：1 解析网表出引脚图 → 2 调模型生成固件 → 3 编译/烧录/串口验证

# 查内置芯片手册（离线，不需要网表和 Key）
python -m pinpilot.cli pins                          # 列出已收录芯片
python -m pinpilot.cli pins --chip esp32s3            # 看整片引脚约束
python -m pinpilot.cli pins --chip esp32s3 --pin GPIO43   # 查单颗脚能不能用
python -m pinpilot.cli pins --chip esp32s3 --need adc1    # 按能力找脚

# 引脚冲突自动整改建议：给出替代脚 + 手册 evidence + 排除原因 why_not
python -m pinpilot.cli advise --netlist tests/fixtures/esp32s3_uart_conflict.json --chip esp32s3
# --verify 追加建议前/后网表级静态复验（仅静态，未编译未上板）；--record 落盘 advice.json
python -m pinpilot.cli advise --netlist tests/fixtures/esp32s3_uart_conflict.json --chip esp32s3 --verify --record
python -m pinpilot.cli advise --netlist ./netlist.json --chip esp32s3 --apply --out netlist_advised.json

# 网表 / 引脚表 Diff 与影响分析：增删脚、换脚、违规增减、是否需重新生成/复验
python -m pinpilot.cli diff --old ./old.json --new ./new.json
python -m pinpilot.cli diff --old ./old.json --new ./new.json --json --html diff_report.html

# 凭据 / 敏感信息只读审计（不改文件，命中只保留脱敏行）
python -m pinpilot.cli audit --paths docs README.md tests pinpilot tools hil samples
python -m pinpilot.cli audit --paths docs --json

# 运行存档完整性校验（sha256 manifest）：ok / mismatch / missing / unverified
python -m pinpilot.cli runs --verify 20261228-120032-esp32s3-advise
python -m pinpilot.cli runs --verify 20261228-120032-esp32s3-advise --json

# 运行环境指纹与可复现命令（不输出任何 Key 值；旧存档标 unverified）
python -m pinpilot.cli env --json
python -m pinpilot.cli runs --repro 20261228-120032-esp32s3-advise
python -m pinpilot.cli runs --repro 20261228-120032-esp32s3-advise --json

# 统一诊断码字典（18 条；CLI/API/MCP/报告一致）
python -m pinpilot.cli diagnostics --json
python -m pinpilot.cli diagnostics --code E_INPUT_MISSING --json

# 主口径一键复现索引（只读派生 13 项，缺证据即 FAIL）
python -m pinpilot.cli reproduce --summary
python -m pinpilot.cli reproduce --summary --json

# 失败复现包：把不利样本（串口 FAIL / 未上板 / 静态不过）打包成可离线重放的包裹
python -m pinpilot.cli reproduce --case case2_siliconflow
python -m pinpilot.cli reproduce --case case2_siliconflow --json
python -m pinpilot.cli reproduce --case case2_siliconflow --static --out ./pack

# 显式索引（id → 证据 + sha256 + 预期失败阶段）与重放实算对比
python -m pinpilot.cli reproduce --manifest
python -m pinpilot.cli reproduce --manifest --write
python -m pinpilot.cli reproduce --case case2_hil_esp12f_siliconflow --check ./actual.json

# 一键跑（评委视角）：先查 python/arduino-cli/板包，缺即 SKIPPED_ENV_MISSING（exit 3），不伪造结论
python -m pinpilot.cli reproduce --case case3_hil_esp01_zhipu --run --out ./run_out

# 规则包版本化：hash/快照同步、变更影响 diff、存档绑定
python -m pinpilot.cli rulepack --version --json
python -m pinpilot.cli rulepack diff --from <旧hash或快照.json> --to current --json
python -m pinpilot.cli rulepack --archive 20261228-120032-esp32s3-advise --json

# 长任务总超时（超时/取消写 E_JOB_TIMEOUT / E_JOB_CANCELLED 并释放锁）
python -m pinpilot.cli run --netlist ./netlist.json --chip esp32s3 --timeout 300

# 带结构化错误回灌的自我修复（固件会被原地改写为修复结果）
python -m pinpilot.cli fix --netlist ./netlist.json --code ./broken.ino --port COM5 --rounds 2

# 重建多厂商 × 三案例实测矩阵可视化页（离线单文件 HTML）
python tools/make_provider_matrix.py

# 用 8 脚全外设实测接线（SSD1306 + INMP441 + MAX98357A）生成引脚图
python -m pinpilot.cli viz --netlist tests/fixtures/xiaozhi_compact_wifi_8pin.json --out pinmap_8pin.html
```

### 退出码约定与机器可读契约

| 退出码 | 含义 | 说明 |
|---|---|---|
| `0` | 成功 | 命令完成（含 advise/diff 正常输出；静态违规本身不算命令失败；`audit` 无命中；`runs --verify` 为 ok/unverified；`runs --repro` 为 ok/unverified；`env`/`diagnostics`/`reproduce`/`rulepack` 正常输出） |
| `1` | 业务失败 | 校验/修复/保存等流程判负；`audit` 有命中；`runs --verify` 为 mismatch/missing；`reproduce` 任一项 FAIL/缺证据；`rulepack --version` 快照与规则库不同步 |
| `2` | 参数或输入错误 | argparse 参数错误、diff 读取网表文件失败、`audit` 路径不存在、`runs --verify` 未找到存档、`runs --repro` 未找到存档、`diagnostics --code` 未收录；`rulepack diff` 无法解析版本；`rulepack --archive` 未找到存档 |

- 机器可读 JSON 顶层统一带 `"schema_version": "1"`：`advise --json`（默认 JSON 输出）、`diff --json`、`audit --json`、`runs --verify --json`、`runs --repro --json`、`env --json`、`diagnostics --json`、`reproduce --json`、`rulepack --json`、`GET /api/advise` 响应。
- `verify_advice` 结果必带 `"verification_scope": "static_only"`，`note` 为「仅静态复验，未编译未上板，不得作为可交付结论」——不得被读成「修正后可交付」。
- MCP 工具响应统一带 `structuredContent`（`schema_version="1"` / `ok` / `error_code` / `result`|`error`，失败另带 `diagnostic` 统一诊断码），旧 `content` / `isError` 与 JSON-RPC 错误码保持不变。
- 契约回归：`tests/test_cli_contract.py`（6 条）、`tests/test_mcp_contract.py`（9 条）、`tests/test_runs_integrity.py`（7 条）、`tests/test_credential_audit.py`（10 条）、`tests/test_env_fingerprint.py`（6 条）、`tests/test_diagnostics.py`（6 条）、`tests/test_output_safety.py`（10 条）、`tests/test_reproduce.py`（5 条）、`tests/test_rulepack.py`（6 条）、`tests/test_task_cancel.py`（8 条）。

---

## 已知限制（如实记录）

- **自动修复可能删减未报错的功能逻辑，已加两道确定性硬闸。** `fix` 回灌后模型倾向交出“最简可编译版本”，实测出现过修好 `LED_PIN` 未声明后，把未报错的按键读取与 I2C 初始化一并删掉的情况。现在 `repair.guard_repair` 会在应用修复前做两道检查：**符号级**（修复前有、修复后消失的 `#define` / 外设初始化调用 → 违规）、**实参级**（函数还在但引脚实参被换号，如 `Wire.begin(41,42)`→`Wire.begin(4,5)` → 违规）；违规先带硬约束重出一稿，仍违规则**拒绝应用、保留上一版**。仍不到语义级：控制流与时序被改坏，靠编译 + 串口回读兜底，修复产物仍需人工核对功能完整性。
- **串口验证只认 PINPilot_OK 标记。** 标记是整条闭环的锚点，模型一旦改写后缀（实测出现过 `:SETUP`、`:BOOT`）会直接判失败，这是有意为之，不是误报。
- **手册数据覆盖 4 款芯片。** ESP32-S3 / ESP32 / ESP8266 / ESP-01 之外的型号会跳过手册审计，只做网表级静态校验。
- **凭据合规声明。** 旧 DeepSeek Key 已作废并轮换，新 Key 只存本机环境变量、不入库；`python -m pinpilot.cli audit --paths docs README.md tests pinpilot tools hil samples 目标验收表.md` 对 226 个文件命中 0 条明文凭据（r35 本机工作树复跑，含本机未跟踪内部稿；只读扫描、命中只留脱敏行；公开仓跟踪文件与全历史以 `check_secrets.py --history` 为准）；`runs/` 存档契约用例只以占位/哈希形式出现，不落明文凭据；审计是正则形态级扫描（白名单 + 脱敏输出），不能替代人工复核。
- **环境指纹只记录不保证。** 新存档会写 `env.json`（Python/OS/arduino-cli 版本/commit/是否 mock/环境变量名，绝不含 Key 值）并给出可复制复现命令，但只说明「当时环境是什么」；跨机复现需要同工具链版本与同实物板，未保证结果等价。旧存档无 `env.json` 标 `unverified`。
- **规则包绑定只提示不强制重评。** 规则包 hash 变化时 `rulepack --archive` 标 `drift`、diff 提示需重评 15 份产物，但不会自动改写历史存档或冻结口径；旧存档无 `rulepack_hash` 标 `unverified`，不误报漂移。
- **超时/取消只保护运行时。** `--timeout` / `POST /api/cancel` 终止任务并释放全局锁，不会回滚已写出的存档文件；取消/超时状态写入 `last_job` 与存档 meta（`status`/`error_code`），不影响规则判定口径。
- **`.eprj3` 文件夹工程**：已归档真实样例 `samples/eprj3_case2_esp8266/`（在专业版 V4.1.140 里用编辑器扩展 API 画的 ESP-12F + 1kΩ + LED + 电源/地标识，Case2 定义：IO2→LED、IO0→状态脚），经 `lceda-pro` CLI 导出 Protel2 网表 `tests/fixtures/case2_esp8266_eprj3.protel2.net`、解析结果 `case2_esp8266_eprj3.json`，单测 `tests/test_eprj3_real_sample.py`。跑这个真实样例时还修了三处：headless 首次打开页列表未就绪要重试、Git Bash 下必须传绝对工程路径、Protel2 引脚第三列的 IO 名要归一成 GPIO（`IO2`→`GPIO2`）。**2026-12-25**：该网表对应的 Case2 DeepSeek 固件已烧进 **ESP-01 模组**（ESP8266EX/1MB，COM4）并串口回读 `IP: 192.168.1.252` + `PINPilot_OK:WIFI`（`tools/hil_case2.py --chip esp01 ...`，存档 `docs/report_case2_hil_esp01.json`）；**同夜又在其原模组 ESP-12F（ESP8266EX/4MB，MAC `50:02:91:7b:8f:99`，独立 3.3V 供电）上跑完整条链**：static PASS（0 error）→ compile 42.61s → upload 31.59s（272 976 B，Hash verified）→ 烧完 GPIO0 改接 3V3 复位 → 串口回读 `IP: 192.168.1.4` + `PINPilot_OK:WIFI`（`docs/report_case2_hil_esp12f.json` / `.html` / `_serial.txt`）。同夜在同一块 ESP-01 上还做了 Case3 的**真 AT 配网**：刷乐鑫官方 AT 1.7.5.0（原厂 2016 备份在本模组 rf_cal 写不进去、复位循环），外部主控（本机 USB-UART）发 `AT+CWMODE=1` / `AT+CWJAP` / `AT+CIFSR`，拿到 `WIFI GOT IP` 与 `STAIP 192.168.1.252`，打印 `PINPilot_OK:AT`（`tools/at_case3_real.py`，存档 `docs/report_case3_at_real.json`；模型 5 家产物本身仍只是 Arduino 程序，不能当 AT 固件跑）。Yuzuki 开源工程网表来自网页版导出，仍按原口径标注。
- **第三方材料与工具链许可见 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)**：随仓的 YuzukiESP32-S3 网表夹具（立创开源平台 CERN Open Hardware Licence，仅网页导出网表文本）、小智 `bread-compact-wifi` 板级引脚事实（MIT，`78/xiaozhi-esp32`，仅 JSON 事实夹具）与嘉立创官方快速入门示例网表（仅解析夹具）均只作测试用途；arduino-cli（GPL-3.0）、ESP32/ESP8266 核心（LGPL-2.1）、Adafruit NeoPixel（BSD-3-Clause）、乐鑫 ESP-AT 固件仅在作者本机验证使用、不随仓分发。
- **历史 blob 路径字符串边界（r35）**：HEAD 跟踪文本与 GitHub 自动源码包（基于 tag/HEAD 树）已做本机路径脱敏，`python tools/check_local_paths.py` 以归一化 + 多层解码方式守门（小写盘符、正反斜杠混用、UNC、`\\?\` 长路径前缀、环境变量、8.3 短名、JSON/URL 多层转义）；`--history` 对全历史 blob 做只读扫描并把脱敏计数接入 CI（只报告不 FAIL）。早期误入库的 `build_esp*/` 编译依赖文件与脱敏前文档/日志的历史 blob 可能仍含旧本机目录字符串（非凭据、不含 Key），未二次 `filter-repo` 重写历史，以避免再次变更全部 SHA 与已发布链接；详见 `docs/release_notes_v1.0.0_draft.md` 披露段。

## 测试案例（3 个可运行案例）

| 案例 | 芯片 | 目标 | 验证判据 |
|---|---|---|---|
| Case 1 | ESP32-S3 | 从网表生成 LED/按键 GPIO 的引脚复用表与 BSP 初始化代码 | 烧录后 LED 闪烁，串口打印 `PINPilot_OK:GPIO` |
| Case 2 | ESP8266 | 生成 Wi-Fi STA 模式初始化驱动代码 | 烧录后连接 AP，串口打印 `PINPilot_OK:WIFI` 及 IP |
| Case 3 | ESP-01 | 生成 AT 指令配网交互代码 | 串口发送 AT 指令，返回 `OK` / `WIFI CONNECTED` |

每个案例均包含：输入网表 fixture、预期引脚复用表、预期代码片段、验证脚本。详见：

- `tests/test_case1_esp32s3_gpio.py`
- `tests/test_case2_esp8266_wifi.py`
- `tests/test_case3_esp01_at.py`
- `tests/test_protel2_parser.py`（Protel2 解析单测，基于真实工程导出的网表）
- `tests/fixtures/`（网表样例；其中 `sample_from_real_project.json` 与 `quickstart_netlist.protel2.net` 由真实 `.eprj2` 工程经 `lceda-pro` 导出、`case2_esp8266_eprj3.*` 由仓内真实 `.eprj3` 工程导出，非手工构造）

运行全部案例（**离线可复现，无需 API Key / 实物板**）：

```bash
export PINPILOT_MOCK=1     # Windows: set PINPILOT_MOCK=1
pytest tests/ -v
# 或逐个运行，无需 pytest：
python tests/test_case1_esp32s3_gpio.py
```

> 说明：设置 `PINPILOT_MOCK=1` 时，模型返回内置示例代码，三个案例纯离线跑通，方便评委复现；不设置时走真实模型 API。`--dry-run` / 无 `--port` 时跳过烧录与串口，只验证解析与生成；带 `--port` 且接实物板时，运行真实硬件在环验证。

## 模型兼容性

同一作品版本、同一组测试样例（Case1 ESP32-S3 / Case2 ESP8266 / Case3 ESP-01），横向实测多家厂商。实测通过的厂商越多，兼容性加分越多。

| 厂商 | 模型（版本） | 状态（当时校验器） | 收紧规则后静态复评 | 真实编译（无板不烧录） | 运行命令 |
|---|---|---|---|---|---|
| DeepSeek | `deepseek-v4-pro` | ✅ 三案例静态校验全 PASS | 3/3 | case1 ✅ / case2 ✅ / case3 ✅ | `--model deepseek` |
| 阿里百炼 | `qwen-plus`（`qwen-flash` 亦通） | ✅ 三案例全 PASS；Case1 已板端闭环 | 1/3（case1 `#define LED_PIN GPIO21`；case3 `pinMode(GPIO2,…)`） | case1 ❌ / case2 ✅ / case3 ❌ | `--model qwen` |
| 智谱 | `glm-4-flash` | ✅ 三案例全 PASS | 1/3（case2 标记少引号 + `GPIO2`；case3 把 ESP-01 的 RX 写成 GPIO0） | case1 ✅ / case2 ❌ / case3 ✅ | `--model zhipu` |
| 硅基流动 | `Qwen/Qwen2.5-7B-Instruct` | ✅ 三案例全 PASS | 3/3 | case1 ✅ / case2 ✅ / case3 ✅ | `--model siliconflow` |
| 月之暗面 | `kimi-k3` | ✅ 三案例全 PASS（该模型只接受 `temperature=1`，已在适配层单独覆盖） | 3/3 | case1 ✅ / case2 ✅ / case3 ✅ | `--model moonshot` |
| MiniMax | `MiniMax-Text-01` | 待测（已注册，无 Key） | — | — | `--model minimax` |
| Anthropic | Claude | 待测（已注册，无 Key） | — | — | `--model claude` |

**一条命令复现五家 × 三案例矩阵**：

```bash
python tools/bench_providers.py deepseek qwen zhipu siliconflow moonshot
```

结果落 `docs/provider_bench.json`（逐组耗时 / token / 静态校验结论 / 产物文件名），`python tools/make_provider_matrix.py` 生成离线可视化对比页 `docs/provider_matrix.html`（控制台「📊 多厂商实测矩阵」也可直接打开），明细见 `docs/模型实测记录.md`「多厂商横向矩阵」。2026-12-25 实测：**15 组在当时的校验器下全部通过，零幻觉引脚**；`qwen-plus` 8.4–9.4s 最快，`deepseek-v4-pro` 因 reasoning tokens 占 55%–96% 耗时 32–87s，`kimi-k3` 9.0–37.3s。脚本对 429 / 5xx 自带指数退避，评测机限流时不会直接失败。

> **换模型后的网表脚采用率（`docs/provider_equiv.json`，`python tools/provider_equiv_diff.py` 可重算）**：同一 fixture、同一 prompt 下，把 15 份产物做离线对照——**有目标脚的 10 组里只有 3 组采用**（case2 3/5、case1 **0/5**；case3 走硬件 Serial、无目标脚可比。此处曾写作「8/15」，是把 case3 的 5 组空目标按全覆盖计入，已改正，脚本字段 `goal_covered/goal_pins` 逐组可查）；case1（WS2812，网表 GPIO15）**5 家没有一家使用 15**；按 2026-12-25 收紧后的校验规则（符号化引脚判失败、`const int X_PIN = n` 纳入网表比对、标记必须写在字符串字面量里、裸 `GPIO2` 当脚号判失败）复评为 **11/15**。这组数据对我们不利，但保留在仓库里：它说明**网表是假设，板子是判据**。
>
> **真实编译（`docs/compile_case1.json` / `docs/compile_case2.json` / `docs/compile_case3.json`，`python tools/compile_artifacts.py case1 esp32:esp32:esp32s3` 可重跑）**：把 5 家产物分别放进真实板包编译——case1 用 `esp32:esp32:esp32s3`（esp32 板包 2.0.7 + Adafruit_NeoPixel 1.10.5 库）：**4/5 通过**（通义失败：`'GPIO21' was not declared`，第 3 行 `#define LED_PIN GPIO21`），固件 260 129–270 669 B；case2、case3 用 `esp8266:esp8266:generic`：各 **4/5 通过**（case2 智谱失败：`GPIO2` 未声明 + 标记少引号；case3 通义失败：`GPIO2` 未声明），合并体积 236 436–241 176 B。**与静态复评的关系**：编译失败的 3 组（qwen case1、zhipu case2、qwen case3）都已被静态规则提前判失败；**反向不成立**——zhipu case3 静态判失败但真实编译通过。准确说法是"静态规则更严格、更早，能提前拦下会被编译器抓住的真错"，**不声称两组集合完全重合**。无实物板就是无上板回读，结论只写到"编译通过"。

> 接入新厂商无需改生成/校验逻辑：`pinpilot/llm.py` 的 `OpenAICompatibleProvider` 声明 `name` / `base_url` / `model`（及可选 `base_env` / `model_env`）五个类属性即可，Key 默认读 `<NAME>_API_KEY`。
> 模型名与端点可经环境变量覆盖：`DEEPSEEK_MODEL` / `DASHSCOPE_MODEL` / `DASHSCOPE_BASE_URL` / `ZHIPU_MODEL` / `SILICONFLOW_MODEL` / `MOONSHOT_MODEL`。

## 演示视频

- 主片 `demo_pinpilot.mp4`：61 秒 / 1920×1080 / 25fps，8 段配音，已发布抖音 / 小红书 / 快手（链接见 `docs/提交材料清单.md`），简介含 `#嘉立创EDA AI生态热身赛`。
- EDA 画板实测版 `demo_pinpilot_eda.mp4`：96.32 秒 / 1920×1080 / 25fps / 5.20 MB，全程录屏 AI 在嘉立创 EDA 专业版画原理图→PCB→自动布线→铺铜（DRC 0），配男声解说 + 三张信息卡 + 倍速徽标；封面 `docs/封面_EDA画板_{竖屏,横屏}.png`、文案 `docs/发布文案_EDA画板实测版.md`；抖音 `https://www.douyin.com/video/7723436441635720463`（2026-12-26，活动页重新提交：审核中）。
- 旧传播版 `demo_pinpilot_short.mp4`：116.27 秒 / 1920×1080 / 25fps，12 段配音 + 手机实拍灯效（2026-12-26 被驳回：话题写错 + 未呈现 AI 画板过程，仅存档）；封面 `docs/封面_传播版_{竖屏,横屏}.png`、四平台文案 `docs/传播版发布文案.md`、分镜表 `演示视频脚本.md`。
- 异常处理专片 `demo_pinpilot_err.mp4`：71.78 秒 / 1920×1080 / 25fps，7 段配音，逐段展示「静态拦幻觉引脚 → 真实编译报错 → 结构化错误回灌改版一轮通过 → USB 口条件变化自动处理」，随公开仓库提供，可直接点击播放。
- 分镜、时长、话术与重制脚本见 `演示视频脚本.md`、`tools/video/`。

## 目标验收表

见 `目标验收表.md` —— 逐条对照立项目标的完成情况与核验依据。

## 真机实测记录

见 `docs/真机实测记录.md` —— 三颗真实芯片的逐项实测数据：ESP8266（ESP-01，1MB）、ESP32-D0WD-V3（4MB）、ESP-12F（ESP8266EX，4MB，裸模组飞线）。含接线表、`boot mode` 判据、esptool 报错三阶段判读，以及 4 个只有真机才能暴露的工具链坑。

## 本地控制台：可视化 · 可交互 · 可回溯

```bash
python -m pinpilot.cli serve            # 默认 http://127.0.0.1:8770/
```

只监听回环地址，工程文件不出本机；前后端都是标准库，没有前端框架、没有构建步骤。

**可视化**——右栏三段并排：引脚映射 SVG（按外设元件分组、显示 SSD1306/INMP441 等器件型号、冲突引脚标红、点击看网表原始行）、固件代码全文、带时间戳的运行日志；静态校验发现引脚冲突时，日志上方按需显示「整改建议（Pin Advisor）」区（违规脚、原因与推荐替代脚，无违规不占位）；验证后自动生成单文件体检报告（`/api/artifact?kind=report`，静态阶段同样带「整改建议（Pin Advisor）」面板）。另有多厂商实测矩阵页 `/api/matrix`（或 `docs/provider_matrix.html`）。

**控制台 API**（全部 `GET`，只监听 127.0.0.1，完整列表见 `pinpilot/server.py` 顶部）：

| 路径 | 用途 |
|---|---|
| `/api/parse?netlist=\|project=&chip=` | 读工程/网表 → 解析 → 生成引脚图与存档 |
| `/api/advise?chip=` | 引脚冲突整改建议 + 建议前/后静态复验 `verification`（含 `verification_scope: "static_only"`，顶层带 `schema_version: "1"`；Pin Advisor；默认取最近一次 parse 的网表与芯片，无需模型/板子，未解析返回 400；仅静态，未编译未上板，不得作为可交付结论） |
| `/api/verify?port=` | 静态 → 编译 → 烧录 → 串口回读（SSE，静态阶段附 `violations`、`root_causes`） |
| `/api/artifact?kind=pinmap\|report` | 返回已生成的引脚图 / 体检报告 HTML |
| `/api/run?id=` | 单次存档详情（meta / code / prompt / `integrity` / `env` / `repro_command`） |
| `/api/run_verify?id=` | 存档完整性校验：`ok / mismatch / missing / unverified / not_found`（未找到 404） |
| `/api/run/file?id=&name=` | 取存档原始产物（单层文件名白名单，`../` 路径穿越返回 400） |
| `POST /api/cancel` | 请求取消当前长任务：200 `cancelled/status/error_code`；空闲时 `status:"idle"` |

**可交互**——左侧点四步走完整个闭环，每步都是真实执行、进度用 SSE 实时推：

| 步骤 | 做什么 | 产物 |
|---|---|---|
| 1 · 解析网表 | 读 `.eprj*/.elib/.net/.json`，出引脚复用表（型号+引脚双判据） | 引脚图 + 风险统计 |
| 2 · 调模型生成 | 按网表约束生成 `.ino`（7 家厂商可选） | 代码全文 |
| 3 · 编译/烧录/串口 | arduino-cli 编译 → 烧录 → 回读 `PINPilot_OK` | 四项体检结论 |
| 4 · 失败自动修复 | 抽取结构化错误 → 回灌模型最小改动 → 重验，逐轮显示 | 改版固件 + 修复报告 |

**可回溯**——每次点「1」都开一次运行存档，落到 `runs/<时间戳>-<芯片>-<厂商>/`：

```
runs/20261225-084113-esp32s3-web/
├── meta.json      结论 + 分阶段时间线（起止时间、耗时、错误）+ git commit
├── parsed.json    网表解析结果
├── pinmap.html    当时的引脚图（可离线打开）
├── prompt.txt     真正发给模型的 prompt
├── code.ino       模型生成的固件原文
└── report.html    当时的体检报告
```

界面右上「🗂 历史运行」抽屉按时间倒序列出全部存档，点任一条即回放：阶段时间线（哪一步耗时多少、错在哪）、修复回灌轮次、产物一键直取、代码原文（不重新生成）；每条卡片带「↻ 一键复跑」按钮，复用该次 `parsed.json` 开一条新运行，免去重开 EDA 工程。命令行同样可查：

```bash
python -m pinpilot.cli runs                              # 列表 + 总览（PASS/FAIL、厂商、平均耗时）
python -m pinpilot.cli runs --open <run-id>               # 展开产物清单与阶段时间线
```

存档目录可用 `PINPILOT_RUNS_DIR` 挪到仓库外（默认 `runs/`，已在 `.gitignore`，因为含本机绝对路径与串口日志）。

> 为什么把存档做成一等公民：AI 生成的固件出问题时，「当时给模型的 prompt 是什么、引脚表长什么样、编译到底报了什么」往往比代码本身更关键。存档让每一次失败都能被复盘，也让「同一网表换一家模型」的横向对比有据可查。

## 目录结构

```
esp32-pinpilot/
├── README.md                 本文件
├── 立项书.md                 报名立项材料
├── 目标验收表.md             验收对照表
├── 演示视频脚本.md           视频分镜脚本
├── demo_pinpilot.mp4         61s 主片（已发布抖音/小红书/快手）
├── demo_pinpilot_err.mp4     71.78s 异常处理专片（失败→回灌→通过）
├── demo_pinpilot_eda.mp4     96s EDA 画板实测版（全程录屏 AI 画原理图→PCB→铺铜，主推）
├── demo_pinpilot_short.mp4   116s 传播版（实拍+回灌+成绩单，2026-12-26 被驳回仅存档）
├── requirements.txt
├── pinpilot/                 核心包
│   ├── cli.py                CLI 入口（parse/generate/viz/pins/advise/fix/report/serve/run/runs）
│   ├── eda_bridge.py         嘉立创 EDA CLI / 工程文件接入与 Protel2 解析
│   ├── netlist_stdnet.py     标准版位置式网表解析
│   ├── netlist_parser.py     网表解析 + 引脚复用表生成（型号+引脚双判据）
│   ├── llm.py                7 家多模型适配层
│   ├── codegen.py            BSP/驱动代码生成（注入外设型号与手册约束）
│   ├── verifier.py           静态/编译/烧录/串口四阶段验证
│   ├── rules.py              静态规则库 34 条（C01–C19 代码约定 / N01–N14 网表手册 / X01 交叉，逐条可单测）
│   ├── viz.py                引脚映射可视化（离线单文件 HTML，网表级风险联查）
│   ├── report.py             硬件在环体检报告（离线单文件 HTML）
│   ├── matrix.py             多厂商横向实测矩阵可视化（离线单文件 HTML）
│   ├── server.py             本地 Web 控制台（标准库 ThreadingHTTPServer + SSE）
│   ├── mcp_server.py         零依赖 MCP stdio 服务（parse/generate/verify/pins 四工具）
│   ├── runs.py               运行存档（可回溯化）：run 落盘、列表、载入、产物直取
│   ├── datasheet.py          芯片引脚能力检索 / 审计 / 生成前约束注入
│   ├── advisor.py            引脚冲突自动整改建议（替代脚推荐 + 修正副本 + 建议→修正→静态复验）
│   ├── diff.py               网表/引脚表 Diff 与影响分析（增删脚/换脚/违规增减/是否需重生成与复验）
│   ├── rootcause.py          静态违规根因归并（仅展示层，不改规则与判定）
│   ├── audit.py              凭据/敏感信息只读扫描与脱敏审计（10 类形态，不修改文件）
│   ├── envfp.py              运行环境指纹 + 可复现命令清单（只记录不保证跨机等价）
│   ├── safety.py             输出安全工具（HTML 转义 / 安全 JSON 嵌入 / 日志截断 / 产物名校验）
│   ├── diagnostics.py        统一诊断码字典（18 条，跨 CLI/API/MCP/报告一致）
│   ├── reproduce.py          主口径一键复现索引（13 项只读派生，缺证据即 FAIL）
│   ├── rulepack.py           规则包版本化：hash / 快照 / 变更影响 diff / 存档绑定
│   ├── rulepack.json         规则包快照（由 rules.py 确定性生成，CI 校验同步）
│   ├── jobs.py               长任务超时/取消控制（JobControl → E_JOB_TIMEOUT / E_JOB_CANCELLED）
│   ├── repair.py             结构化错误解析 + 回灌修复闭环
│   └── datasheets/           4 款芯片的引脚手册结构化数据（esp32s3 / esp32 / esp8266 / esp01）
├── tools/
│   ├── bench_providers.py    多厂商 × 三案例横向实测矩阵（429 自动退避、断点续跑）
│   ├── make_provider_matrix.py  从 provider_bench.json 生成矩阵可视化页
│   ├── make_equiv_page.py    从 provider_equiv.json 生成「换模型对照 + 真实编译」页
│   ├── compile_artifacts.py  无板芯片的真实编译取证（含重试原因与是否代码级报错）
│   ├── guard_demo.py         修复守门确定性自检（产出 docs/guard_evidence.txt）
│   ├── provider_equiv_diff.py  网表脚采用率 / 换模型对照重算
│   ├── mcp_smoke.py          MCP 服务 10 步自检（产出 docs/mcp_smoke.txt）
│   ├── make_rules_doc.py     从 pinpilot/rules.py 生成 docs/规则库.md（不手写，防漂移；--check 只核对）
│   ├── check_materials.py    参赛材料一致性自检（文档数字↔证据 JSON、引用文件存在性、无密钥形态串）
│   ├── check_casepack_manifest.py  失败复现包索引与 docs/report_case*.json 的一致性校验（防索引陈旧）
│   ├── replay.py             重放执行器：按复现包的代码+最小网表实跑规则库，派生 actual（只覆盖 static）
│   ├── read_boot_log.py      复位并抓取串口启动日志
│   └── video/                演示视频卡片/配音/合成脚本（路径相对仓库根）
├── hil/                      硬件在环自检固件（8 脚全外设 I2C/I2S 实测）
├── tests/                    3 个可运行测试案例 + 离线回归（条数以 `pytest tests -q` 现跑为准）
│   ├── test_case{1,2,3}_*.py
│   ├── test_protel2_parser.py
│   ├── test_runs_archive.py
│   ├── test_pinmux_inference.py
│   ├── test_viz_detect_issues.py
│   ├── test_provider_matrix.py
│   ├── test_server_api.py
│   ├── test_rules_library.py  规则库 34 条逐条正例（error 必拦 / warn 不阻断）
│   ├── test_advisor.py        引脚冲突自动整改建议（strapping/仅输入/已占用/无候选/apply 复验/四芯片）
│   ├── test_advisor_constraints.py  51 参数化约束样例（零冲突候选 + why_not + 手册 evidence）
│   ├── test_advisor_verify.py 建议→修正→静态复验闭环（CLI/API/报告/旧存档）
│   ├── test_advice_archive.py --record 落盘 advice.json 与存档列表
│   ├── test_report_advisor.py 体检报告整改建议面板（含旧存档兼容）
│   ├── test_pinmap_diff.py   网表/引脚表 Diff 与影响分析（增删脚/换脚/违规增减/CLI JSON 与 HTML）
│   ├── test_root_cause_merge.py  违规根因归并（同脚同类型合并、hits 不丢、复评仍 11/15、报告/UI 分组）
│   ├── test_cli_contract.py  机器可读契约（schema_version / verification_scope / 退出码 / README 约定）
│   ├── test_credential_audit.py  凭据只读扫描与脱敏审计（10 类样例零泄露、白名单、只读、CLI）
│   ├── test_runs_integrity.py 存档完整性校验（manifest sha256、篡改/缺失/旧存档/CLI/API）
│   ├── test_mcp_contract.py  MCP structuredContent 契约（5 工具成功/失败、旧字段与协议层兼容）
│   ├── test_env_fingerprint.py  运行环境指纹与可复现命令（env.json/manifest/CLI/API/旧存档）
│   ├── test_output_safety.py  输出安全与健壮性（转义/日志截断/路径穿越/无外链/前端 eh 转义）
│   ├── test_diagnostics.py  统一诊断码字典（目录合法性/旧码映射/CLI/MCP diagnostic）
│   ├── test_reproduce.py    主口径一键复现索引（13 项全 PASS/数值/缺证据 FAIL/CLI）
│   ├── test_rulepack.py     规则包版本化（快照同步/绑定/diff/旧存档 unverified/CLI）
│   ├── test_task_cancel.py  长任务超时/取消与全局锁释放（JobControl/Verifier/server）
│   ├── test_eprj3_real_sample.py  真实 .eprj3 样例 → 导出网表 → 引脚复用
│   └── fixtures/             网表样例（含真实 `.eprj2` / `.eprj3` / 开源工程 / 8 脚全外设导出）
├── samples/                  真实 .eprj3 文件夹工程样例（Case2 ESP-12F，编辑器画出）
├── runs/                     运行存档（本机数据，不入库；PINPILOT_RUNS_DIR 可改）
├── generated_case{1,2,3}_*.ino  15 个真实模型产物留档
└── docs/                     立项/验收/实测/提交材料/矩阵、引脚图、对照页与编译取证
```

## 评审速览（按验收项直达核验依据）

| 想核验什么 | 直接看 / 直接跑 |
|---|---|
| 离线回归（无需 Key / 板子） | `PINPILOT_MOCK=1 python -m pytest tests -q`（条数以现跑为准；含材料一致性自检 8 条、引脚冲突自动整改建议 9 条、控制台与报告整改建议展示 4 条、约束/evidence 参数化 51 条、静态复验闭环 8 条、落盘审计 3 条、冻结口径护栏 1 条、网表 Diff 10 条、根因归并 10 条、机器可读契约 6 条、凭据只读审计 10 条、存档完整性 7 条、MCP 契约 13 条、环境指纹 6 条、统一诊断码 6 条、输出安全 10 条、复现索引 6 条、规则包 7 条、超时取消 14 条、失败复现包 21 条、明文令牌扫描 26 条、建议修复率扫描 7 条、代码补丁 12 条、补丁后编译复核 13 条、本机路径脱敏守门 3 条（含守门文件自检）、本机路径归一化扫描器 13 条（小写盘符/混用斜杠/UNC/长路径前缀/环境变量/8.3 短名/多层转义/URL 编码，含全历史只读临时 git 仓用例），共 394 passed；`python tools/check_materials.py` 13/13 项通过）；CI：`.github/workflows/ci.yml`（GitHub Actions 每次 push 跑同一条回归 + `python tools/make_rules_doc.py --check` + `python tools/check_materials.py` + `python tools/check_casepack_manifest.py` + `python tools/compile_advice_sweep.py --check`（仅校验证据 JSON，不调编译器） + `python tools/check_secrets.py --history`（工作树跟踪文件 + blob 级全历史；浅克隆或覆盖不足即非零退出） + `python tools/check_local_paths.py`（跟踪文件归一化守门，命中即非零） + `python tools/check_local_paths.py --history`（全历史 blob 只读建议，不 FAIL）） |
| 凭据/敏感信息有没有泄露 | `python -m pinpilot.cli audit --paths docs README.md tests pinpilot tools hil samples 目标验收表.md`（r35 本机工作树 226 文件命中 0，含未跟踪内部稿；跟踪/历史以 secret 扫描为准）；`tests/test_credential_audit.py`；README「凭据合规声明」 |
| 运行存档有没有被改动 | `python -m pinpilot.cli runs --verify <run_id> --json`、`GET /api/run_verify?id=`、`pinpilot/runs.py::verify_run`、`tests/test_runs_integrity.py` |
| 结果在什么环境跑的、怎么复现 | `python -m pinpilot.cli env --json`、`python -m pinpilot.cli runs --repro <run_id> --json`、`runs/<id>/env.json`、`GET /api/run?id=`（`env`/`repro_command`）、`tests/test_env_fingerprint.py` |
| 输出安全 / 错误码一致性 | `pinpilot/safety.py`、`pinpilot/diagnostics.py`、`python -m pinpilot.cli diagnostics --json`、`tests/test_output_safety.py`、`tests/test_diagnostics.py` |
| 主口径数字一键核验 | `python -m pinpilot.cli reproduce --summary --json`（13 项只读派生，缺证据即 FAIL）、`pinpilot/reproduce.py`、`tests/test_reproduce.py` |
| 失败样本离线重放 | `python -m pinpilot.cli reproduce --case case2_siliconflow --out <dir>`（`--static` 只看静态与编译、`--json` 出契约）；`--manifest [--write]` 显式索引；`--check <actual.json>` 实算对比四态；`pinpilot/casepack.py`、`pinpilot/casepack_manifest.json`、`tests/test_failure_bundle.py`（13 条） |
| 规则包版本与变更影响 | `python -m pinpilot.cli rulepack --version --json`、`rulepack diff --from A --to B --json`、`rulepack --archive <id>`、`pinpilot/rulepack.json`、`tests/test_rulepack.py` |
| 长任务超时/取消与锁释放 | `--timeout`、`POST /api/cancel`、`GET /api/state`（`last_job`）、`pinpilot/jobs.py`、`tests/test_task_cancel.py` |
| 静态规则库（34 条：error 19 / warn 15） | `docs/规则库.md`、`pinpilot/rules.py`、`tests/test_rules_library.py`（每条规则至少一个正例） |
| 真实 EDA 网表接入 | `samples/eprj3_case2_esp8266/`（真实 `.eprj3` 工程）→ `tests/fixtures/case2_esp8266_eprj3.protel2.net`（CLI 导出）、`tests/fixtures/quickstart_netlist.protel2.net`（`.eprj2` CLI 导出）、`tests/fixtures/yuzuki_esp32s3.net`（真实开源工程） |
| 5 家 × 3 案例横评 | `docs/provider_matrix.html`、`docs/provider_bench.json`、`python tools/bench_providers.py deepseek qwen zhipu siliconflow moonshot` |
| 换模型后离线对照（网表脚采用率 3/10、静态复评 11/15；非功能级等价对照） | `docs/provider_equiv.json`、`docs/provider_equiv.html`、`python tools/provider_equiv_diff.py` |
| 修复不许删功能（守门） | `pinpilot/repair.py::guard_repair`、`tests/test_repair_guard.py`（符号级 + 实参级两层） |
| 别的 AI 客户端怎么用上它（MCP） | `python -m pinpilot.mcp_server`、`python tools/mcp_smoke.py`（10 步自检）、`docs/mcp_smoke.txt`、`tests/test_mcp_server.py` |
| 8 脚 I2C/I2S 全外设板端闭环 | `docs/pinmap_xiaozhi_8pin.html`、`hil/xiaozhi_8pin_test/xiaozhi_8pin_test.ino`、`docs/提交材料清单.md` 第 5 节 |
| 灯脚实物定位 GPIO38 | `docs/report_yuzuki_esp32s3.html`、`docs/真机实测记录.md` 第六节 |
| 失败 → 结构化回灌 → 通过 | `demo_pinpilot_err.mp4`（71.78s 专片）、`docs/report_fail.html`、`docs/report_esp32s3.html`、控制台「4 · 失败自动修复」 |
| 可视化 / 可交互 / 可回溯 | `python -m pinpilot.cli serve` → 浏览器 `http://127.0.0.1:8770/`；历史抽屉可回放与一键复跑 |

## 参赛信息

- 赛事：嘉立创EDA AI驱动硬件开发工具生态热身赛
- 赛道：AI Agent 赛道
- 参赛话题：`#嘉立创EDA AI生态热身赛`
