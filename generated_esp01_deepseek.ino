#include <Arduino.h>

// ESP-01/ESP-01S：仅 GPIO2 作状态指示，UART0 默认使用 TX/RX
const uint8_t STATUS_PIN = 2;          // 工程网表中的 GPIO2
const unsigned long HEARTBEAT_MS = 1000UL;

uint8_t ledState = HIGH;               // 上电保持高，避免影响启动模式
unsigned long lastBeatMs = 0;

void setup() {
  Serial.begin(115200);
  delay(10);                           // 等待串口稳定

  pinMode(STATUS_PIN, OUTPUT);
  digitalWrite(STATUS_PIN, ledState); // GPIO2 初始为高

  Serial.println("PINPilot_OK:GPIO");

  // 启动指示：GPIO2 拉低 100ms 后恢复
  digitalWrite(STATUS_PIN, LOW);
  delay(100);
  digitalWrite(STATUS_PIN, HIGH);

  lastBeatMs = millis();
}

void loop() {
  unsigned long now = millis();

  if (now - lastBeatMs >= HEARTBEAT_MS) {
    lastBeatMs = now;

    // 翻转 GPIO2，表示单引脚心跳
    ledState = !ledState;
    digitalWrite(STATUS_PIN, ledState);

    Serial.println("PINPilot_OK:HEARTBEAT");
  }
}
