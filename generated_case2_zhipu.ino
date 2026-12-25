#include <ESP8266WiFi.h>

const char* ssid = "yourSSID";     // 替换为你的WiFi名称
const char* password = "yourPASS"; // 替换为你的WiFi密码

void setup() {
  pinMode(GPIO2, OUTPUT); // 设置 GPIO2 为输出模式
  digitalWrite(GPIO2, HIGH); // 确保GPIO2为高电平，避免启动时进入下载模式

  Serial.begin(115200); // 初始化串口通信
  while (!Serial) {
    ; // 等待串口连接
  }

  WiFi.begin(ssid, password); // 连接WiFi

  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print(".");
  }

  Serial.println("");
  Serial.println("WiFi connected");
  Serial.println("IP address: ");
  Serial.println(WiFi.localIP());
  Serial.println(PINPilot_OK:WIFI); // 打印标记
}

void loop() {
  // 无需在loop中实现逻辑，因为WiFi连接只在setup中处理
}
