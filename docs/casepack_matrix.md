# PinPilot 失败样本判定矩阵

样本数 **13**；判定分布：STATIC_ONLY_MATCH 5、unverified 8

可复现范围分布：unverified 6、static_only 5、needs_board 2（范围列只看离线能核到哪一步，与判定列分开读）。

未复算原因分布：no_code_binding 6、failed_stage_non_static 2（`no_code_binding` = 失败报告未绑定生成代码；`failed_stage_non_static` = 预期失败点在 compile/板端/serial，静态重放原理上核不到；`env_missing` = 缺可重放环境）。

> 表头释义：`STATIC_ONLY_MATCH` = **静态范围一致（非全链通过）**；`unverified` = 未能复算；本表不提供任何“通过”结论。

**本表不是通过清单**：`重放判定` 列只在静态范围内成立，任何一行都不代表该样本全链通过；请以 `可复现范围` 列判断离线能核到哪一步。判定只覆盖静态重放：`STATIC_ONLY_MATCH` = 静态阶段与样本一致，compile/板端未重放，**不当作全链通过**；`unverified` = 该样本缺代码证据、缺重放绑定，或失败点不在静态阶段；`mismatch` / `rulepack_mismatch` = 代码或网表与包不一致 / 规则包版本不同，结论不可比。

| 样本 id | 证据 | 芯片 | 厂商 | 预期失败阶段 | 预期规则 | 可复现范围 | 重放判定 | 未复算原因 | 判定说明 |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| case2_hil | hil_report | esp8266 | - | - | N07、X01 | unverified（缺证据，无法复算） | unverified | no_code_binding（失败报告未绑定生成代码） | 复现包缺重放绑定，无法判定一致性 |
| case2_hil_esp01 | hil_report | esp01 | - | static | N07、N08、X01 | unverified（缺证据，无法复算） | unverified | no_code_binding（失败报告未绑定生成代码） | 复现包缺重放绑定，无法判定一致性 |
| case2_hil_esp12f | hil_report | esp8266 | - | - | N07、X01 | unverified（缺证据，无法复算） | unverified | no_code_binding（失败报告未绑定生成代码） | 复现包缺重放绑定，无法判定一致性 |
| case2_hil_esp12f_moonshot | hil_report | esp8266 | moonshot | - | N07、X01 | static_only（仅静态可复算） | STATIC_ONLY_MATCH | - | 静态阶段一致（compile/板端未重放，不作为全链通过） |
| case2_hil_esp12f_qwen | hil_report | esp8266 | qwen | - | N07、X01 | static_only（仅静态可复算） | STATIC_ONLY_MATCH | - | 静态阶段一致（compile/板端未重放，不作为全链通过） |
| case2_hil_esp12f_siliconflow | hil_report | esp8266 | siliconflow | serial | C09、N07、X01 | needs_board（需板端/编译，本表不复算） | unverified | failed_stage_non_static（预期失败点不在静态阶段） | 样本失败点在 serial 阶段，纯静态重放无法复核该结论（不得以静态一致冒充全链一致） |
| case3_at_real | hil_report | esp01 | - | - | - | unverified（缺证据，无法复算） | unverified | no_code_binding（失败报告未绑定生成代码） | 复现包缺重放绑定，无法判定一致性 |
| case3_at_real_mcu_esp32 | hil_report | esp01 | - | - | - | unverified（缺证据，无法复算） | unverified | no_code_binding（失败报告未绑定生成代码） | 复现包缺重放绑定，无法判定一致性 |
| case3_hil_esp01 | hil_report | esp01 | - | - | N07、N08 | unverified（缺证据，无法复算） | unverified | no_code_binding（失败报告未绑定生成代码） | 复现包缺重放绑定，无法判定一致性 |
| case3_hil_esp01_moonshot | hil_report | esp01 | moonshot | serial | N07、N08 | needs_board（需板端/编译，本表不复算） | unverified | failed_stage_non_static（预期失败点不在静态阶段） | 样本失败点在 serial 阶段，纯静态重放无法复核该结论（不得以静态一致冒充全链一致） |
| case3_hil_esp01_qwen | hil_report | esp01 | qwen | static | N07、N08 | static_only（仅静态可复算） | STATIC_ONLY_MATCH | - | 静态阶段复现了预期失败（compile/板端未重放，不作为全链失败结论） |
| case3_hil_esp01_siliconflow | hil_report | esp01 | siliconflow | - | C10、N07、N08 | static_only（仅静态可复算） | STATIC_ONLY_MATCH | - | 静态阶段一致（compile/板端未重放，不作为全链通过） |
| case3_hil_esp01_zhipu | hil_report | esp01 | zhipu | static | C10、N07、N08 | static_only（仅静态可复算） | STATIC_ONLY_MATCH | - | 静态阶段复现了预期失败（compile/板端未重放，不作为全链失败结论） |

（本文件由 `python -m pinpilot.cli reproduce --matrix --matrix-out docs/casepack_matrix.md` 生成，请勿手改；`tools/check_casepack_matrix.py` 在 CI 里重跑并逐字节比对，陈旧即失败。）
