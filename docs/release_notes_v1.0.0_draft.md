# PinPilot v1.0.0 Release Notes 草稿（未发布）

> 状态：r41 发布候选定稿（2027-01-01）。r40（`8697fda`）已按 DeepSeek 第三十六轮终审清除全部 tag 前阻塞项（历史 blob 总数改为 tag 实测口径、Case3 补 USB-UART 外部主控限定、Yuzuki 许可按平台原页面中性精确表述、旧 SHA 与禁词 grep 复核、全仓「全部上板」语义冲突措辞清零），云主机全新 clone 394 passed、CI run#50 SUCCESS；r41 仅补清单轮次记录与本草稿定稿。本文件是**草稿**，不代表已创建 tag 或 GitHub Release，也不代表赛事表单已更新。
> 所有对外数字以 `docs/统一数字口径表.md` 为唯一来源；发布前必须完成文末「发布前复核与操作清单」。
> 本文件引用的证据文件均在仓库内；`docs/` 下 JSON/LOG/HTML 证据已做本机目录脱敏。

---

## 一、可直接粘贴到 GitHub Release 的正文（发布前回填 tag 短 SHA；历史 blob 总数只回填 Release 页面、不回写仓库）

# PinPilot v1.0.0 — 嘉立创 EDA「AI 驱动硬件开发工具生态热身赛 · AI Agent 赛道」参赛候选版

**仓库**：https://github.com/yanxuerui1988/eda-ai-agent-race
**主推演示视频（抖音，96.32 秒 EDA 画板实测版）**：https://www.douyin.com/video/7723436441635720463
**版本基线**：annotated tag `v1.0.0`，指向 main 顶部提交 `【发布前回填：短 SHA】`；r41 提交 `b11fd65` 为已验证基线（云主机全新 clone 394 passed in 15.82s、CI run#51 SUCCESS），r42 为发布前最后措辞定稿；tag 以发布时 main HEAD 为准，发布时以 Actions 最新 run 为准。

PinPilot 是一个面向嘉立创 EDA 工程的 AI Agent 工具链：读取 `lceda-pro` CLI 导出的 Protel2 网表 → 按芯片手册与 34 条静态规则审计引脚冲突 → 调用大模型生成 Arduino 固件 → 按 compile / upload / serial 四阶段在真实硬件上验证 → 失败回灌修复，并提供 CLI、本地控制台与 MCP 五种工具（parse / generate / verify / pins / advise）。本 Release 同时公开全部离线回归、真实编译与上板证据，**不利数字与失败样本全部保留**。

### 1. 实测证据（分口径陈述，互不替代）

**静态规则复评：11/15 PASS（4 处失败）。** 2026-12-25 收紧规则后仅做静态检查、无编译无板；4 处失败为 qwen case1、zhipu case2、qwen case3、zhipu case3。早期未收紧校验器下的 15/15 仅作历史对照，不作为标题数字。详见 `docs/provider_equiv.json` 与 `docs/规则库.md`。

**换模型后网表目标脚采用：3/10 组。** 有目标脚的只有 case1（1 个）与 case2（1 个），共 10 组：case2 为 3/5、case1 为 0/5；case3 走硬件 UART、无目标脚可比。该指标是离线对照，不是功能等价性结论。

**原始模型产物真实编译：合计 12/15（case1 / case2 / case3 各 4/5）。** case1 唯一失败为 qwen（`'GPIO21' was not declared in this scope`）；case2、case3 沿用 2026-12-26 工具链口径。编译通过的产物停在「编译」这一档，未上板。证据：`docs/compile_case1.json`、`docs/compile_case2.json`、`docs/compile_case3.json` 与同目录 `.log`。

**补丁后真实编译复核（单列指标，不覆盖 12/15）：4 样本 / compile_ok 4/4 / 编译器 error_lines=0 / 最终 postprocess_flake 失败分类 0（其中 1 例经历 1 次 elf2bin 后处理非确定性抖动、经 `--clean` 第 2 次通过；不得省略重试过程，把最终失败分类 0 误读为「无抖动」）。** 对 advice_sweep 的 4 个 codefix 补丁后**临时草图**用本机 arduino-cli 1.6.1（esp32:esp32 2.0.17、esp8266:esp8266 3.1.2）真实编译：case1/qwen、case3/qwen、case3/zhipu 一次通过；**case2/zhipu 首次编译在链接完成后遇到 esp8266 core 的 elf2bin 后处理非确定性抖动（无编译器 error 诊断行，objdump 段表完整），加 `--clean` 后第 2 次通过**，重试与每次尝试均在 `attempts_log` 留痕，`retried=1`，最终 `postprocess_flake=0`。请注意：编译通过 ≠ 引脚语义正确，也 ≠ 上板通过；该复核对象是补丁后临时副本，`verification_scope=static_only`，未烧录、未串口回读。**CI 不安装 arduino-cli，本证据为本地实测 + 离线假 runner 单测，不代表 CI 跑过编译。** 证据：`docs/compile_advice_sweep.json`。

**Pin Advisor 建议采纳修复率（单列，仅静态复验）：4 样本 / 设计层候选 1 / 补丁 7 条 / 补丁后静态转 PASS 3 / 人工复核 1。** case3-zhipu 因 SoftwareSerial 与硬件 UART0 复用风险转 `manual_review`，静态 FAIL 如实保留；静态 PASS 不等于功能正确。证据：`docs/advice_sweep.json`。

**上板 · Case2（ESP-12F 原模组，同一块板、同一张 `.eprj3` 导出网表）：3 PASS / 1 串口 FAIL / 1 未上板。** DeepSeek、qwen、moonshot 三家烧录后串口回读 `PINPilot_OK:WIFI`（真连上 Wi-Fi 才打印）；siliconflow 编译烧录成功但产物未调用 `Serial.begin()`，串口 300 秒 0 字节，记 FAIL（C09 烧板前预警命中）；zhipu 静态与编译均 FAIL，未上板。另有 ESP-01 模组上 DeepSeek 1 项 PASS（`PINPilot_OK:WIFI`），不与 ESP-12F 的 3 PASS 相加。证据：`docs/report_case2_hil_esp12f.json` 及 `_qwen` / `_moonshot` / `_siliconflow` 同名 JSON、`docs/report_case2_hil_esp12f_siliconflow_serial.txt`、`docs/report_case2_hil_esp01.json`。

**上板 · Case3（ESP-01 模组）模型产物：上板尝试覆盖 5 家，2 家四阶段全 PASS（仅握手标记）/ 2 家串口 FAIL / 1 家未烧录。** DeepSeek 与 siliconflow 两家四阶段全 PASS，串口仅回读 `PINPilot_OK:AT`；该标记只证明上板握手，产物自己发 AT 等 OK、AT 交互语义不成立，**不算真 AT 配网成功**。moonshot、zhipu 串口 FAIL（zhipu 编译烧录 PASS，但 `pinMode(1, OUTPUT)` 后又用 SoftwareSerial 占用 UART0 TX，标记无法打印）；qwen 静态与编译 FAIL，未烧录。证据：`docs/report_case3_hil_esp01.json` 及各厂商同名 JSON。**链路限定：上述上板串口链路的外部主控为本机 USB-UART（CH340），不是 ESP32-S3；模型产物不能当 AT 固件，串口回读的 `PINPilot_OK:AT` 仅为握手标记，不等同 AT 配网。**

**上板 · 真 AT 配网（跑乐鑫官方 ESP-AT 1.7.5.0 固件，不是模型产物）：2 项 PASS。** ① 外部主控为本机 USB-UART，被控 ESP-01 拿到 `STAIP 192.168.1.252` 并回读 `PINPilot_OK:AT`；② 外部主控为 ESP32-Classic MCU 开发板（UART2 经 GPIO matrix：GPIO22/GPIO23），被控 ESP-12F 拿到 `STAIP 192.168.1.4` 并回读 `PINPilot_OK:AT`。**ESP32-S3 版外部主控固件与驱动已入库，但板端未复测，不在本 Release 的 PASS 声明内。** 证据：`docs/report_case3_at_real.json`、`docs/report_case3_at_real_mcu_esp32.json`。

**上板 · ESP32-S3 八脚全外设与真实开源工程：PASS（限定范围）。** 小智 `bread-compact-wifi` 8 脚 / 3 外设用例 9 阶段 529.8 秒，回读 `I2C 0x3C`、麦克风 RMS、1 kHz/2 kHz 音调与 `PINPILOT_8PIN_OK`；YuzukiESP32-S3 开源工程网表四项 PASS。该 PASS 仅覆盖上电、通信与信号链通路的可观测回读，不等于显示内容正确、信噪比达标或失真度合格。证据：`docs/pinmap_xiaozhi_8pin.html`、`docs/report_yuzuki_esp32s3.html`。

### 2. 工程质量门禁

- 静态规则库 **34 条**（error 19 阻断 / warn 15 提示），`docs/规则库.md` 与 `pinpilot/rules.py` 自动一致性校验。
- MCP 自检 **10 步 / 5 个工具**（parse / generate / verify / pins / advise）；修复守门 **3/3**（确定性构造样例，非模型真实修复过程）。
- 离线回归 **394 passed**（`PINPILOT_MOCK=1 python -m pytest tests -q`，无需 API Key、无需开发板）；材料一致性自检 **13/13**。r38/r39 在云主机 Linux Python 3.12 全新 clone 复跑 **394 passed in 15.74s / 15.85s**，r40（`8697fda`）复跑 **394 passed in 15.47s**，r41（`b11fd65`）复跑 **394 passed in 15.82s**，与 Windows 办公机 394 passed in 106.70s 结果一致，CI run#48/#49/#50/#51 SUCCESS。
- Casepack 判定矩阵 **13 个样本**：`STATIC_ONLY_MATCH 5 / unverified 8`；范围分布 `static_only 5 / needs_board 2 / unverified 6`；原因分布 `no_code_binding 6 / failed_stage_non_static 2 / env_missing 0`。**其中 `STATIC_ONLY_MATCH 5` 指 5 个样本静态范围一致（非全链通过，不得解读为 13 个样本中 5 个通过）；`unverified 8` = `needs_board 2` + `unverified 6`：前者对应原因 `failed_stage_non_static 2`（预期失败在 compile/serial 阶段、静态不可复算，其中含需板阶段，并非「给块板就能过」），后者为 6 个未绑定代码路径（原因 `no_code_binding 6`）。**
- GitHub Actions CI 每次 push 运行离线回归与全部静态门禁；**CI 不安装 arduino-cli、不连接开发板，CI 绿灯仅表示离线门禁通过，不代表 CI 跑过编译或硬件测试**。工作流见 `.github/workflows/ci.yml`。

### 3. 凭据与本机路径脱敏

- 旧 DeepSeek Key 涉及 9 个历史 commit：2026-12-25 已在 DeepSeek 后台删除并轮换（实测旧 Key 返回 401）；2026-12-28 用 `git filter-repo --replace-text` 重写全历史（105 个 commit，占位符 `REDACTED_OLD_DEEPSEEK_KEY`），`tools/check_secrets.py --history` 全历史扫描 PASS（白名单仅 2 行 2026-12-28 前的假 Key 测试桩，均带理由）。GitHub 侧对旧 SHA 缓存对象的 GC 不受本地控制，不声称「所有缓存均已删除」。
- r35 新增 `tools/check_local_paths.py`：扫描前做 URL 解码（最多 4 轮）与反斜杠/斜杠转义归一（最多 4 轮），覆盖小写盘符、正反斜杠混用、UNC、`\\?\` 长路径前缀、`%USERPROFILE%` 自定义目录段、8.3 短名与 JSON 多层转义；工作树模式命中即失败，`--history` 对可达历史 blob 做只读扫描并把脱敏计数接入 CI（只报告、不 FAIL）。当前 HEAD 工作树扫描 0 命中。
- r36 修复脱敏函数对连续分隔符形态的替换缺口：`users` 后分隔符由单个放宽为一个以上（UNC 各段同步），JSON 双反斜杠形态在原始文本替换阶段即可脱敏；该问题由云主机 Linux 全新检出与 CI 非 Administrator 用户 runner 先后暴露（Windows 本机 expanduser 字面替换曾掩盖），回归测试已用 monkeypatch 屏蔽本机 home，强制各平台走同一正则路径。
- **历史 blob 边界（主动披露）**：在云主机对公开仓**全新 clone** 实测：历史 blob 总数随每次提交线性增加（仓内不写死该自引用数字），其中 **269 个历史 blob 命中**、**640 条**去重后的文本形态（同一逻辑路径在编译器诊断行、JSON 转义与原文中的重复形态已合并计数；枚举范围为 `git rev-list --objects --all` 可达对象再 `cat-file --batch` 解析，**不用 `--batch-all-objects`**，因后者含本机悬空对象、新鲜 clone 不可复现）。**截至 r40（`8697fda`）云主机全新 clone 实测：命中 blob 269、去重形态 640；该两数自 r35 起连续稳定（新增提交的 blob 经工作树守门为干净，不增加命中），但发布时仍以 v1.0.0 tag 全新 clone 复跑 `--json` 的 `blobs_total` / `hit_blobs` / `hit_count` 实测为准，只回填到 GitHub Release 页面正文、不回写仓库（Release 页面正文不在仓内，避免回写导致 tag 后 main 变动、tag≠HEAD）；若 tag 实测命中数与 269/640 不一致，以 tag 实测值为准并在 Release 页面注明。**只读复跑：`python tools/check_local_paths.py --history`，预期退出码 0、输出脱敏摘要（blob 总数 / 命中 blob / 命中条数，`--json` 可机读）。早期误入库的 `build_esp*/` 编译依赖文件，以及脱敏前的文档/日志，其历史 blob 中可能仍含旧本机目录字符串；这些字符串**不是凭据、不含任何 Key**。我们未对历史做第二次 filter-repo 重写，以避免再次变更全部 SHA 与已发布链接。**GitHub 自动生成的 Source code (zip/tar.gz) 基于 tag/HEAD 树，不包含历史 blob。** **v1.0.0 tag 必须指向发布前 main HEAD，tag 与 main 为同一 SHA，tag 后不再推 main，直到赛事表单提交完成**；若发布后还要改文档，发 v1.0.1，不移动已发布 tag。
- r35 另将 9 个证据文件（编译日志与 HTML 报告）中的 22 处本机工具链/采集目录路径泛化为占位符；代码中的标准系统目录候选路径与双机操作手册中的工具链安装位置（均不含用户名）保留。
- 凭据只读审计在 r35 本机工作树扫描 226 个文件命中 0 条（含本机未跟踪内部稿；公开仓跟踪文件与全历史以 `check_secrets.py --history` 为准）。

### 4. 第三方材料与许可

随仓第三方/外部来源材料、仅本机验证不随仓分发的工具链（arduino-cli GPL-3.0、ESP32/ESP8266 核心 LGPL-2.1、Adafruit NeoPixel BSD-3-Clause、乐鑫 ESP-AT 固件等）、商标与界面归属，统一见 `THIRD_PARTY_NOTICES.md`。其中 YuzukiESP32-S3 网表夹具来自立创开源硬件平台工程页标注为 CERN Open Hardware License（页面未标注 S/W/P 版本号，以原页面与工程内许可文件为准）的工程网页导出网表文本，小智板级引脚事实来自 MIT 许可的 `78/xiaozhi-esp32`，均仅作测试夹具。

### 5. 我们不做的声明（发布口径红线）

- 不声称「功能正确 / 可交付 / 跨机完全可复现」；跨机复现需要同版本工具链与同实物板。
- 不声称模型产物实现了真 AT 配网：Case3 模型产物仅回读握手标记；真 AT 配网 2 项 PASS 跑的是乐鑫官方 AT 固件。
- 不声称 ESP32-S3 AT 外部主控已实跑（固件已入库、板端未复测）。
- 不写「稳定通过 / 一次通过 / 无任何失败」：case2/zhipu 编译有一次 elf2bin 后处理抖动后 clean 通过；上板存在 1 个串口 FAIL 与 1 个未上板；Case3 存在 2 个串口 FAIL 与 1 个未烧录。
- 不声称「已获奖 / 审核通过」：作品与 50 元 PCB 券分享凭证在提交时均为「审核中」，最终状态以赛事平台为准。
- CI 绿灯仅代表离线门禁通过，不代表 CI 运行过 arduino-cli 编译或硬件测试。

### 6. 复现方式

离线回归（无需 Key、无需板子）：

```
set PINPILOT_MOCK=1
python -m pytest tests -q
python tools/check_materials.py
python tools/check_local_paths.py
python tools/check_secrets.py --history
```

真实编译与上板复现需要自备 arduino-cli 1.6.1、esp32:esp32 2.0.17 / esp8266:esp8266 3.1.2 核心、对应开发板与串口驱动，步骤见 `docs/环境就绪清单.md` 与 `docs/真机实测记录.md`。

### 7. Release 资产说明

- GitHub 自动生成的 Source code (zip) / Source code (tar.gz)：基于 v1.0.0 tag 对应的 HEAD 树，不含历史 blob。
- 可选「脱敏证据包」：仅打包 `docs/` 下脱敏后的 JSON/MD/TXT 证据、`THIRD_PARTY_NOTICES.md`、`README.md`、`requirements.txt` 与两个扫描器/测试文件；**不含** `runs/` 全量存档、演示视频、旧日志、`.git` 与未跟踪内部稿。是否上传由项目主在发布时决定。

---

## 二、发布前复核与操作清单（不粘贴到 Release）

### 发布前复核（主控执行）

1. r40（`8697fda`）CI run#50 为 SUCCESS（run#45 曾因 `test_sanitizer_redacts_home` 在非 Administrator 用户 runner 失败，r36 修复；在云主机 vm 抓 Actions HTML 内嵌 JSON 复核，匿名 API 可能限流）。发布前再确认 main 最新 run 为 SUCCESS。
2. tag 创建后在云主机**全新 clone** 公开仓并 `git checkout v1.0.0`，按 DS 第三十六轮终审 7 项互证复跑（WB 在线时独立跑同一组，两边一致才发布）：
   - `PINPILOT_MOCK=1 python -m pytest tests -q`（应为 394 passed，以实际为准）；
   - `python tools/check_materials.py`（13/13）；
   - `python tools/check_casepack_matrix.py`（matrix freshness，索引与 13 报告一致、无陈旧）；
   - `python tools/check_secrets.py --history`（PASS，旧 Key 0 命中）；
   - `python tools/check_local_paths.py`（工作树 0 命中）与 `python tools/check_local_paths.py --history`（只读摘要；记录 tag 实测 blob 总数/269/640，回填 GitHub Release 页面正文，不回写仓库）；
   - `python -m pinpilot.cli reproduce --summary --json`（13 项主口径 PASS，进程退出码 0）；
   - `git cat-file -t v1.0.0` 输出 `tag`（annotated，非 lightweight），且 `git rev-parse v1.0.0^{commit}` 与 `git rev-parse HEAD` 完全一致；
   - 对 Release 正文与仓库草稿跑旧 SHA/禁词 grep：不得出现 filter-repo 重写前旧短 SHA（`b29dcd3`、`36efbd95c` 等是 AT 固件/arduino-cli 版本号，不是本仓 SHA，属白名单）；禁词（已修复、功能正确、可交付、全历史 0、跨机完全可复现、AT 模型产物配网成功、ESP32-S3 AT 主控已实跑、5/13 通过、旧规则 15/15 当标题）仅允许出现在否定/引用语境，发布前人工逐条确认；若上传证据 zip，解压后对 zip 内文件再跑路径/密钥扫描，且确认不含 `runs/` 全量、旧日志、视频与 `.git`。
3. 核对 `docs/统一数字口径表.md` 与 Release 正文每个数字一致；确认 Case3 表述为「上板尝试覆盖 5 家：2 家仅握手全 PASS / 2 家串口 FAIL / 1 家未烧录；外部主控为本机 USB-UART、非 ESP32-S3；模型产物不能当 AT 固件；官方 AT 真配网 2 项 PASS 单列」，不得使用 DS 早期草稿中与冻结口径不一致的「模型产物仅 DeepSeek 到上板握手」写法。
4. 确认 GitHub 仓库为 Public；确认 Release 正文不含本机用户名、完整本机路径、任何 Key。

### 发布顺序（DeepSeek 第三十四轮终审建议，主控把关）

1. 先在 main 顶部提交上创建 **annotated tag**：`git tag -a v1.0.0 <main-sha> -m "PinPilot v1.0.0"`，`git push origin v1.0.0`（不要用 lightweight tag；tag 指向与 main 一致的提交）。推送后硬断言 `git rev-parse v1.0.0^{commit}` 与 `git rev-parse HEAD` 完全一致；**tag 之后不再推 main**，直到赛事表单提交完成；若发布后还要改文档，发 v1.0.1，不移动已发布 tag。
2. GitHub Releases → Draft a new release → 选择 `v1.0.0` → 粘贴第一部分正文并回填两个占位符 → **先 Save draft 人工通读，再 Publish release**（是否直接发布由项目主决定）。资产使用自动 Source code；可选上传脱敏证据 zip（打包清单见下）。
3. 赛事作品三栏更新（**审核中状态下更新通常会重新进入审核或重置「审核中」，策略由项目主拍板**）：
   - 策略 A（DS 建议，更稳）：先发 tag 与 GitHub Release 让仓库证据定稿；赛事三栏先在表单中保存最终版草稿但**不提交**，等当前审核出结果、或向赛事平台/客服确认「更新不重置审核」后，再一次性提交最终版；
   - 策略 B：若审核周期不可控且线上旧简述已与 v1.0.0 明显不一致，则 Release 发布后同日 1 小时内一次性提交最终版并接受重新审核，避免多次触发；
   - 仓库链接：`https://github.com/yanxuerui1988/eda-ai-agent-race`（不变，可在简述中引用 `v1.0.0` 与 tag 短 SHA）；
   - 视频：抖音主推链接 `https://www.douyin.com/video/7723436441635720463`（不用被驳回的 116 秒传播版）；
   - 简述：与 `docs/表单字段彩排清单.md` 一致，统一话题 `#嘉立创EDA AI生态热身赛`，数字只引用 `docs/统一数字口径表.md`；
   - 提交后立即截图归档（提交成功页、审核中状态、Release 页、tag 页）。
4. 50 元 PCB 券分享凭证（抖音图文 `https://www.douyin.com/note/7723479567565999411`）与活动页审核状态由项目主人工复核；快手/B站无需补发。
5. 发布完成后把 Release URL、tag SHA、赛事重新提交时间回灌 WorkBuddy 与 DeepSeek，并在 `docs/提交材料清单.md` 追加发布轮记录。

### 可选脱敏证据包打包清单（仅这些，不含 runs/ 全量、视频、旧日志、.git）

- `README.md`、`THIRD_PARTY_NOTICES.md`、`requirements.txt`
- `docs/统一数字口径表.md`、`docs/提交材料清单.md`、`docs/表单字段彩排清单.md`、`docs/模型实测记录.md`、`docs/真机实测记录.md`、`docs/环境就绪清单.md`、`docs/规则库.md`
- `docs/advice_sweep.json`、`docs/compile_advice_sweep.json`、`docs/provider_equiv.json`、`docs/provider_bench.json`、`docs/compile_case1.json`、`docs/compile_case2.json`、`docs/compile_case3.json`
- `docs/report_case2_hil_esp12f.json`、`docs/report_case2_hil_esp12f_qwen.json`、`docs/report_case2_hil_esp12f_moonshot.json`、`docs/report_case2_hil_esp12f_siliconflow.json`、`docs/report_case2_hil_esp01.json`
- `docs/report_case3_hil_esp01.json`（DeepSeek）、`docs/report_case3_hil_esp01_siliconflow.json`、`docs/report_case3_hil_esp01_moonshot.json`、`docs/report_case3_hil_esp01_zhipu.json`、`docs/report_case3_hil_esp01_qwen.json`
- `docs/report_case3_at_real.json`、`docs/report_case3_at_real_mcu_esp32.json`
- `docs/mcp_smoke.txt`、`docs/guard_evidence.txt`
- `tools/check_local_paths.py`、`tools/check_secrets.py`、`tools/check_materials.py`
- `tests/test_local_paths.py`、`tests/test_no_local_paths.py`

> 打包前对整个 zip 再跑一次 `python tools/check_local_paths.py --root <解压目录>` 与 `python tools/check_secrets.py --history`（解压目录无 .git 时 secret 历史扫描会跳过，需在仓库内先扫）。

---

## 三、DeepSeek 终审意见落实对照（第三十四至三十六轮）

| DS 建议 | 落实情况 |
|---|---|
| 路径扫描归一化（小写盘符/正反斜杠/UNC/长路径前缀/`~`/`%USERPROFILE%`/8.3 短名） | `tools/check_local_paths.py` 已实现：原文 + 归一化双扫，覆盖 drive/unc/env 三类；`~` 裸波浪号为可移植写法不单独告警，其展开后的真实用户目录由 drive 规则覆盖；`%USERPROFILE%` 仅在带非标准自定义目录段时告警，`AppData` 等标准目录放行 |
| JSON 多层转义与 URL 编码（最多 4 轮） | `normalize()` 最多 4 轮 URL 解码 + 反斜杠/斜杠转义归一；测试含 4 层转义与双层 URL 编码用例 |
| 二进制/压缩包不递归解压，Release notes 写明扫描范围 | 工作树模式按文本读取（UTF-8 解码失败跳过），不递归解压压缩包；本草稿第 3 节与 `THIRD_PARTY_NOTICES.md` 已写明范围 |
| 历史 blob 只读扫描、只报计数不 FAIL、主动披露 | `--history` 枚举可达对象 blob（新鲜 clone 可复现），退出码恒 0；CI 增加只读 advisory 步骤；第 3 节披露历史 blob 边界与「不二次重写」理由 |
| Release notes 措辞红线（4/4 带重试与未上板声明；advice 带 manual_review；11/15 与旧 15/15 区分；3/10 主动写；禁用词清单） | 第一部分第 1、2、5 节逐条落实；Case3 已按冻结口径修正 DS 草稿中的表述偏差 |
| 发布顺序：annotated tag → Release → 同日更新赛事三栏 | 第二部分操作清单按此顺序，tag 与 Release 发布动作待项目主确认后执行 |
| 新增 `THIRD_PARTY_NOTICES.md`（Yuzuki CERN OHL、小智 MIT、工具链不随仓、商标、夹具修改声明） | 已创建；Yuzuki 协议经立创开源平台页面复核为 CERN Open Hardware Licence（具体版本以平台工程页为准） |
| r36 跨平台复跑：脱敏函数对双反斜杠/UNC 连续分隔符漏替换（Windows 本机 home 字面替换掩盖） | 正则分隔符放宽为一个以上；测试 monkeypatch 屏蔽 expanduser 并新增 UNC 用例；Linux 3.12 全新 clone 394 passed、CI run#46 SUCCESS |
| r38 第三十五轮终审：3 处措辞风险（编译抖动标题、Case3 上板覆盖措辞、矩阵 5/8 误读）、sanitize 单一真源、历史披露补复跑命令、tag/main 同 SHA、表单审核中策略 | 三处措辞已按 DS 建议改写；sanitize_text 抽出 `_redact_raw` 与扫描器共用同一组正则并补 env 自定义段整段替换与归一化兜底，新增小写盘符/8.3/长前缀/URL 编码用例（并入既有测试函数，总数仍 394）；披露段补复跑命令与预期摘要；发布顺序加同 SHA 硬断言；表单策略改为「先 tag/Release，三栏先存草稿，等审核结果或平台确认后一次提交」，最终由项目主拍板。r38 验证：Windows 394 passed in 106.70s、Linux 全新 clone 394 passed in 15.74s、材料 13/13、历史 1063/269/640、CI run#48 SUCCESS |
| r40 第三十六轮终审：4 项 tag 前阻塞（草稿历史数字自引用、Case3 缺 USB-UART 限定、Yuzuki 许可版本、旧 SHA/禁词 grep）+ WB 互证扩为 7 项 | 历史总数改为「r39 基线 1065 + tag 实测回填 Release 页面、仓内不回写」，269/640 稳定口径保留；Case3 模型产物段补「外部主控为本机 USB-UART（CH340），非 ESP32-S3；模型产物不能当 AT 固件」；Yuzuki 许可按平台原页面改为「CERN Open Hardware License（页面未标 S/W/P 版本号）」不臆测；清理 `提交材料清单.md` 元描述中 4 个重写前旧短 SHA；README/口径表/验收表同步「上板尝试覆盖 5 家」措辞；复核清单扩为 7 项（含 matrix freshness、reproduce --summary --json 13 项、tag 类型、zip 内扫描）。`b29dcd3`/`36efbd95c` 经核为 AT SDK 与 arduino-cli 版本号，非本仓 SHA |
