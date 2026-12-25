#include <Arduino.h>
#include <ESP8266WiFi.h>

// 请替换为实际 WiFi 凭据
const char* WIFI_SSID = "your_SSID";
const char* WIFI_PASSWORD = "your_PASSWORD";

// 网表引脚：GPIO2(NET_LED)、GPIO0(NET_WIFI_STATUS)
const uint8_t PIN_LED = 2;
const uint8_t PIN_WIFI_STATUS = 0;

void setup() {
  Serial.begin(115200);
  delay(10);

  // 初始化网表已占用引脚
  pinMode(PIN_LED, OUTPUT);
  digitalWrite(PIN_LED, HIGH);              // GPIO2 启动后保持高，LED 极性按硬件调整
  pinMode(PIN_WIFI_STATUS, INPUT_PULLUP);   // GPIO0 运行期间保持高，避免进入下载模式

  WiFi.mode(WIFI_STA);
  WiFi.setAutoReconnect(true);
  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);

  // 等待连接，最多 15 秒
  unsigned long startMs = millis();
  while (WiFi.status() != WL_CONNECTED && millis() - startMs < 15000) {
    delay(500);
    Serial.print(".");
  }
  Serial.println();

  if (WiFi.status() == WL_CONNECTED) {
    digitalWrite(PIN_LED, LOW);   // 连接成功状态指示
    Serial.print("IP: ");
    Serial.println(WiFi.localIP());
    Serial.println("PINPilot_OK:WIFI");
  } else {
    digitalWrite(PIN_LED, HIGH);
    Serial.println("WIFI_CONNECT_FAIL");
  }
}

void loop() {
  // 根据 WiFi 连接状态刷新 LED
  if (WiFi.status() == WL_CONNECTED) {
    digitalWrite(PIN_LED, LOW);
  } else {
    digitalWrite(PIN_LED, HIGH);
  }
  delay(1000);
}
