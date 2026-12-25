#include <Arduino.h>

#define PIN_LED 2            // GPIO2：strapping 脚，上电须为高，兼作状态指示

const char* WIFI_SSID = "YourSSID";      // TODO: 替换为实际 WiFi 名称
const char* WIFI_PASS = "YourPassword";  // TODO: 替换为实际 WiFi 密码

bool configured = false;

// 发送一条 AT 指令并在超时时间内收集回包
String atSend(const String& cmd, uint32_t timeoutMs) {
  while (Serial.available()) { Serial.read(); }   // 清空接收缓冲
  Serial.println(cmd);
  String resp;
  uint32_t start = millis();
  while (millis() - start < timeoutMs) {
    while (Serial.available()) {
      resp += (char)Serial.read();
    }
  }
  return resp;
}

// 发送 AT 指令并等待期望子串
bool atExpect(const String& cmd, const String& expect, uint32_t timeoutMs) {
  String resp = atSend(cmd, timeoutMs);
  return resp.indexOf(expect) >= 0;
}

// AT 配网流程：AT 自检 -> 设 Station 模式 -> 加入 AP
bool doJoin() {
  if (!atExpect("AT", "OK", 2000)) return false;                    // AT 自检
  if (!atExpect("ATE0", "OK", 1000)) { /* 关回显失败不阻断 */ }     // ATE0 关回显
  if (!atExpect("AT+CWMODE=1", "OK", 2000)) return false;           // Station 模式
  String join = String("AT+CWJAP=\"") + WIFI_SSID + "\",\"" + WIFI_PASS + "\"";
  if (!atExpect(join, "WIFI GOT IP", 20000)) {                      // 配网（最长 20s）
    if (atSend(join, 5000).indexOf("OK") < 0) return false;
  }
  return true;
}

void setup() {
  pinMode(PIN_LED, OUTPUT);
  digitalWrite(PIN_LED, HIGH);   // GPIO2 保持高，保证模组正常启动
  Serial.begin(115200);          // ESP-01 AT 固件常见波特率 115200
  delay(200);

  configured = doJoin();
  if (configured) {
    digitalWrite(PIN_LED, LOW);  // 配网成功，点亮状态指示（低有效）
    Serial.println("PINPilot_OK:AT");   // 固定串口标记
  }
}

void loop() {
  if (!configured) {
    // 配网未完成则周期重试
    configured = doJoin();
    if (configured) {
      digitalWrite(PIN_LED, LOW);
      Serial.println("PINPilot_OK:AT"); // 固定串口标记
    } else {
      delay(3000);
    }
    return;
  }
  // 已配网：心跳翻转 GPIO2 表示运行中
  digitalWrite(PIN_LED, !digitalRead(PIN_LED));
  delay(1000);
}
