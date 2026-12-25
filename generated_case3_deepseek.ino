#include <Arduino.h>

const char* WIFI_SSID = "your_ssid";    // TODO: 替换为实际 WiFi 名称
const char* WIFI_PASS = "your_password"; // TODO: 替换为实际 WiFi 密码

bool at_configured = false;

void clearSerialBuffer() {
  while (Serial.available() > 0) {
    Serial.read();
  }
}

bool waitForOK(unsigned long timeout) {
  String resp = "";
  unsigned long start = millis();

  while (millis() - start < timeout) {
    while (Serial.available() > 0) {
      char c = (char)Serial.read();
      resp += c;

      if (resp.endsWith(String("OK"))) {
        return true;
      }
      if (resp.endsWith(String("ERROR")) || resp.endsWith(String("FAIL"))) {
        return false;
      }
    }
    delay(10);
  }
  return false;
}

void setup() {
  Serial.begin(115200);   // ESP-01 AT 固件常用波特率
  delay(100);

  // 固定硬件在环标记
  Serial.println("PINPilot_OK:AT");
  delay(100);

  // 清空 AT 模块可能对调试标记返回的内容
  clearSerialBuffer();
}

void loop() {
  if (at_configured) {
    delay(1000);
    return;
  }

  clearSerialBuffer();

  // AT 握手
  Serial.println("AT");
  if (!waitForOK(2000)) {
    delay(1000);
    return;
  }

  // 设置为 Station 模式
  Serial.println("AT+CWMODE=1");
  if (!waitForOK(2000)) {
    delay(1000);
    return;
  }

  // 连接 WiFi
  Serial.print("AT+CWJAP=\"");
  Serial.print(WIFI_SSID);
  Serial.print("\",\"");
  Serial.print(WIFI_PASS);
  Serial.println("\"");

  if (waitForOK(10000)) {
    at_configured = true;
  }

  delay(2000);
}
