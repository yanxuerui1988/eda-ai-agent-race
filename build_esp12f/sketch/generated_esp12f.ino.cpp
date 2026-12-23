#line 1 "C:\\Users\\Administrator\\WorkBuddy\\2026-12-22-18-45-12\\esp32-pinpilot\\generated_esp12f\\generated_esp12f.ino"
#include <Arduino.h>
#include <ESP8266WiFi.h>

// 引脚复用表
#define LED_PIN          2   // NET_LED：GPIO2
#define WIFI_STATUS_PIN  0   // NET_WIFI_STATUS：GPIO0

static uint32_t last_blink_ms = 0;
static uint32_t last_heartbeat_ms = 0;
static bool led_on = false;

#line 12 "C:\\Users\\Administrator\\WorkBuddy\\2026-12-22-18-45-12\\esp32-pinpilot\\generated_esp12f\\generated_esp12f.ino"
void setup();
#line 27 "C:\\Users\\Administrator\\WorkBuddy\\2026-12-22-18-45-12\\esp32-pinpilot\\generated_esp12f\\generated_esp12f.ino"
void loop();
#line 12 "C:\\Users\\Administrator\\WorkBuddy\\2026-12-22-18-45-12\\esp32-pinpilot\\generated_esp12f\\generated_esp12f.ino"
void setup() {
  Serial.begin(115200);
  delay(20);  // 等待串口稳定

  // GPIO0 为网络状态双向引脚，设为内部上拉输入；
  // 上电时 GPIO0 需为高，避免进入烧录模式
  pinMode(WIFI_STATUS_PIN, INPUT_PULLUP);

  // LED 引脚初始化，GPIO2 启动后先输出高电平熄灭
  pinMode(LED_PIN, OUTPUT);
  digitalWrite(LED_PIN, HIGH);

  Serial.println("PINPilot_OK:GPIO");
}

void loop() {
  uint32_t now = millis();

  // LED 500ms 周期闪烁：低电平点亮，按实际 LED 极性可调整
  if (now - last_blink_ms >= 500UL) {
    last_blink_ms = now;
    led_on = !led_on;
    digitalWrite(LED_PIN, led_on ? LOW : HIGH);
  }

  // 每 2 秒输出一次心跳，便于看门狗/上位机检测卡死
  if (now - last_heartbeat_ms >= 2000UL) {
    last_heartbeat_ms = now;
    Serial.println("PINPilot_OK:HEARTBEAT");
  }

  // 让出 CPU，允许 ESP8266 底层与 WiFi 栈处理
  yield();
}

