#include <Arduino.h>

// 引脚定义（严格使用网表中给出的引脚编号）
#define NET_UART_TX_PIN  TX
#define NET_UART_RX_PIN  RX
#define NET_GPIO2_PIN    GPIO2

void setup() {
  // 初始化串口，用于与 ESP-01 的 AT 指令通信
  Serial.begin(115200);

  // 等待串口初始化完成
  delay(1000);

  // 打印验证标记，用于硬件在环测试
  Serial.println("PINPilot_OK:AT");

  // 配置 GPIO2 为输入并启用上拉（若需作为状态检测可选）
  pinMode(NET_GPIO2_PIN, INPUT_PULLUP);
}

void loop() {
  // 发送 AT+CWJAP 命令配网，使用默认参数（SSID 和 PASS 可替换）
  Serial.print("AT+CWJAP=\"your_ssid\",\"your_password\"\r\n");

  // 延时等待响应（实际应用中应加入超时判断和响应解析）
  delay(3000);

  // 重复发送以确保命令被接收（可选）
  // 也可根据实际需求调整频率或添加重试逻辑
}
