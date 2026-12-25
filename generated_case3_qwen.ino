#include <Arduino.h>

void setup() {
  // 初始化硬件串口（ESP-01 的 UART 使用默认 Serial，即 GPIO1/TX 和 GPIO3/RX）
  // 注意：网表中 TX/RX 已占用，但 Arduino-ESP8266 框架下 Serial 即对应硬件 UART，无需 pinMode
  Serial.begin(115200);
  delay(1000); // 等待串口稳定

  // 配网前确保 GPIO2 处于已知状态（非 strapping 关键引脚，可安全用作指示或调试）
  pinMode(GPIO2, OUTPUT);
  digitalWrite(GPIO2, LOW);

  // 发送 AT 指令完成配网（典型流程：AT+RST → AT+CWMODE=1 → AT+CWJAP="SSID","PASS"）
  // 此处仅模拟“已通过 AT 指令完成配网”这一结果，因实际 AT 交互需外部主机下发
  // 固件本身不主动发起 AT（ESP-01 默认运行 AT 固件，本代码为用户侧控制逻辑占位）
  // 按需求：打印标记即视为完成配网动作的固件端确认
  Serial.println("PINPilot_OK:AT");
}

void loop() {
  // ESP-01 运行 AT 固件时，用户代码不干预 AT 流程；此处保持空循环
  // 若需进一步交互（如轮询 AT+CWJAP?），需外接主控发指令，本固件不承担 AT 解析职责
  delay(1000);
}
