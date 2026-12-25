#include <ESP8266WiFi.h>
#include <Adafruit_NeoPixel.h>

#define LED_PIN 2
#define WIFI_STATUS_PIN 0

Adafruit_NeoPixel strip = Adafruit_NeoPixel(1, LED_PIN, NEO_GRB + NEO_KHZ800);

void setup() {
  // 初始化 LED 引脚
  pinMode(LED_PIN, OUTPUT);
  strip.begin();
  strip.show(); // 先显示一个颜色，初始化 NeoPixel

  // 初始化 WiFi 状态引脚
  pinMode(WIFI_STATUS_PIN, INPUT_PULLUP);

  // 连接 Wi-Fi
  WiFi.begin("yourSSID", "yourPassword");
  while (WiFi.status() != WL_CONNECTED) {
    delay(1000);
    Serial.println("Connecting to WiFi...");
  }

  // 打印 IP 地址
  Serial.print("Connected, IP address: ");
  Serial.println(WiFi.localIP());

  // 打印标记
  Serial.println("PINPilot_OK:WIFI");
}

void loop() {
  // 保持连接
  delay(10000); // 每 10 秒检查一次连接状态
  if (WiFi.status() != WL_CONNECTED) {
    Serial.println("WiFi connection lost, reconnecting...");
    WiFi.begin("yourSSID", "yourPassword");
  }
}
