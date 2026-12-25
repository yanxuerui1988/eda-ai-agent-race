#include <ESP8266WiFi.h>

const int LED_PIN = 2;
const int WIFI_STATUS_PIN = 0;

// WiFi 配置（请按实际修改）
const char* ssid = "YOUR_SSID";
const char* password = "YOUR_PASSWORD";

void setup() {
  Serial.begin(115200);
  delay(100);

  // 初始化 LED 引脚（GPIO2）
  pinMode(LED_PIN, OUTPUT);
  digitalWrite(LED_PIN, HIGH); // 熄灭（共阳或限流方式依硬件而定，先设高）

  // 初始化 WiFi 状态指示引脚（GPIO0），启动后需保持高电平
  pinMode(WIFI_STATUS_PIN, OUTPUT);
  digitalWrite(WIFI_STATUS_PIN, HIGH);

  // 连接 Wi-Fi
  WiFi.mode(WIFI_STA);
  WiFi.begin(ssid, password);

  Serial.println("Connecting to WiFi...");
  int timeout = 0;
  while (WiFi.status() != WL_CONNECTED && timeout < 30) {
    delay(1000);
    Serial.print(".");
    timeout++;
  }

  if (WiFi.status() == WL_CONNECTED) {
    Serial.println("");
    Serial.print("IP address: ");
    Serial.println(WiFi.localIP());
    digitalWrite(LED_PIN, LOW); // 点亮 LED 表示连接成功（假设低电平点亮）
    digitalWrite(WIFI_STATUS_PIN, LOW); // 指示 WiFi 已就绪
    Serial.println("PINPilot_OK:WIFI");
  } else {
    Serial.println("WiFi connection failed.");
    digitalWrite(LED_PIN, HIGH);
    digitalWrite(WIFI_STATUS_PIN, HIGH);
  }
}

void loop() {
  // 保持连接状态，可选：定期重连或心跳
  if (WiFi.status() != WL_CONNECTED) {
    WiFi.reconnect();
  }
  delay(2000);
}
