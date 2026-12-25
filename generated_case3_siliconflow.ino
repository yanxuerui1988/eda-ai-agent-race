#include <Arduino.h>
#include <Adafruit_NeoPixel.h>

#define PIN 2

void setup() {
  // 设置 GPIO2 为输出模式
  pinMode(PIN, OUTPUT);
  digitalWrite(PIN, HIGH); // 确保启动模式为高电平

  // 初始化 Serial 通信
  Serial.begin(115200);

  // 打印标记
  Serial.println("PINPilot_OK:AT");
}

void loop() {
  // 通过 UART 发送 AT 指令
  Serial.print("AT+CWJAP=\"your_ssid\",\"your_password\"\r\n");

  // 等待配网结果
  delay(1000);

  // 检查是否配网成功
  if (Serial.find("OK")) {
    Serial.println("PINPilot_OK:AT+CWJAP");
  } else {
    Serial.println("PINPilot_OK:AT+CWJAP FAIL");
  }
}
