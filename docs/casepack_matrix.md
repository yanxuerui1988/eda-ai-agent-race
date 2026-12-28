# PinPilot 失败样本判定矩阵

样本数 **13**；判定分布：STATIC_ONLY_MATCH 5、unverified 8

判定只覆盖静态重放：`STATIC_ONLY_MATCH` = 静态阶段与样本一致，compile/板端未重放，**不当作全链 PASS**；`unverified` = 该样本缺代码证据、缺重放绑定，或失败点不在静态阶段；`mismatch` / `rulepack_mismatch` = 代码或网表与包不一致 / 规则包版本不同，结论不可比。

| 样本 id | 证据 | 芯片 | 厂商 | 预期失败阶段 | 预期规则 | 重放判定 | 判定说明 |
| --- | --- | --- | --- | --- | --- | --- | --- |
| case2_hil | hil_report | esp8266 | - | - | N07、X01 | unverified | 复现包缺重放绑定，无法判定一致性 |
| case2_hil_esp01 | hil_report | esp01 | - | static | N07、N08、X01 | unverified | 复现包缺重放绑定，无法判定一致性 |
| case2_hil_esp12f | hil_report | esp8266 | - | - | N07、X01 | unverified | 复现包缺重放绑定，无法判定一致性 |
| case2_hil_esp12f_moonshot | hil_report | esp8266 | moonshot | - | N07、X01 | STATIC_ONLY_MATCH | 静态阶段一致（compile/板端未重放，不作为全链 PASS） |
| case2_hil_esp12f_qwen | hil_report | esp8266 | qwen | - | N07、X01 | STATIC_ONLY_MATCH | 静态阶段一致（compile/板端未重放，不作为全链 PASS） |
| case2_hil_esp12f_siliconflow | hil_report | esp8266 | siliconflow | serial | C09、N07、X01 | unverified | 样本失败点在 serial 阶段，纯静态重放无法复核该结论（不得以静态一致冒充全链一致） |
| case3_at_real | hil_report | esp01 | - | - | - | unverified | 复现包缺重放绑定，无法判定一致性 |
| case3_at_real_mcu_esp32 | hil_report | esp01 | - | - | - | unverified | 复现包缺重放绑定，无法判定一致性 |
| case3_hil_esp01 | hil_report | esp01 | - | - | N07、N08 | unverified | 复现包缺重放绑定，无法判定一致性 |
| case3_hil_esp01_moonshot | hil_report | esp01 | moonshot | serial | N07、N08 | unverified | 样本失败点在 serial 阶段，纯静态重放无法复核该结论（不得以静态一致冒充全链一致） |
| case3_hil_esp01_qwen | hil_report | esp01 | qwen | static | N07、N08 | STATIC_ONLY_MATCH | 静态阶段复现了预期失败（compile/板端未重放，不作为全链失败结论） |
| case3_hil_esp01_siliconflow | hil_report | esp01 | siliconflow | - | C10、N07、N08 | STATIC_ONLY_MATCH | 静态阶段一致（compile/板端未重放，不作为全链 PASS） |
| case3_hil_esp01_zhipu | hil_report | esp01 | zhipu | static | C10、N07、N08 | STATIC_ONLY_MATCH | 静态阶段复现了预期失败（compile/板端未重放，不作为全链失败结论） |
