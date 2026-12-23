#include <ESP8266WiFi.h>

// 引脚定义
#define NET_LED_PIN   2
#define NET_WIFI_STATUS_PIN 0

void setup() {
  // 初始化串口用于调试输出
  Serial.begin(115200);
  
  // 配置引脚模式
  pinMode(NET_LED_PIN, OUTPUT);
  pinMode(NET_WIFI_STATUS_PIN, INPUT_PULLUP);

  // 连接 Wi-Fi
  WiFi.mode(WIFI_STA);
  WiFi.begin("your_ssid", "your_password"); // 请替换为实际的SSID和密码

  // 等待连接
  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    digitalWrite(NET_LED_PIN, !digitalRead(NET_LED_PIN)); // 闪烁指示
  }

  // 打印连接成功标记
  Serial.println("PINPilot_OK:WIFI");
}

void loop() {
  // 打印当前 IP 地址
  Serial.print("IP Address: ");
  Serial.println(WiFi.localIP());

  delay(5000); // 每5秒打印一次
}
