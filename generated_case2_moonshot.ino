#include <ESP8266WiFi.h>

// 网表引脚定义（仅使用 GPIO2 / GPIO0）
#define PIN_LED         2   // NET_LED，输出（ESP8266 板载 LED 通常为低电平点亮）
#define PIN_WIFI_STATUS 0   // NET_WIFI_STATUS，双向，运行期作输入读取

// TODO: 填写实际 Wi-Fi 凭据
const char* WIFI_SSID = "YOUR_SSID";
const char* WIFI_PASS = "YOUR_PASSWORD";

void setup() {
  Serial.begin(115200);          // 日志走硬件 UART，TX/RX 不做 pinMode
  delay(100);

  pinMode(PIN_LED, OUTPUT);
  digitalWrite(PIN_LED, HIGH);   // 上电先熄灭 LED（同时保证 GPIO2 启动时为高）

  pinMode(PIN_WIFI_STATUS, INPUT_PULLUP);  // GPIO0 运行期须为高，用内部上拉读取

  WiFi.mode(WIFI_STA);
  WiFi.begin(WIFI_SSID, WIFI_PASS);
  Serial.print("Connecting to WiFi");

  // 连接期间 LED 闪烁
  while (WiFi.status() != WL_CONNECTED) {
    digitalWrite(PIN_LED, !digitalRead(PIN_LED));
    Serial.print(".");
    delay(250);
  }
  Serial.println();

  Serial.print("IP: ");
  Serial.println(WiFi.localIP());   // 打印获取到的 IP

  Serial.println("PINPilot_OK:WIFI");  // 硬件在环验证固定标记

  digitalWrite(PIN_LED, LOW);       // 连接成功后 LED 常亮
}

void loop() {
  // 监测 Wi-Fi 状态，掉线自动重连，LED 反映连接状态
  if (WiFi.status() == WL_CONNECTED) {
    digitalWrite(PIN_LED, LOW);     // 已连接：常亮
  } else {
    digitalWrite(PIN_LED, HIGH);    // 掉线：熄灭
    WiFi.disconnect();
    WiFi.begin(WIFI_SSID, WIFI_PASS);  // 触发重连
  }

  // 读取 WiFi 状态输入脚（GPIO0，按下为低）
  int wifiStatusInput = digitalRead(PIN_WIFI_STATUS);
  (void)wifiStatusInput;            // 状态读取，预留扩展

  delay(500);
}
