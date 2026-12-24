#include <Arduino.h>

// 网表引脚：LED -> GPIO2，按键 -> GPIO3
#define LED_GPIO       2
#define KEY_GPIO       3

static uint32_t lastBlinkMs = 0;
static uint32_t lastBeatMs = 0;
static bool ledOn = false;

void setup() {
  Serial.begin(115200);

  pinMode(LED_GPIO, OUTPUT);
  digitalWrite(LED_GPIO, LOW);

  // 按键接 GPIO3，使用内部上拉
  pinMode(KEY_GPIO, INPUT_PULLUP);

  Serial.println("PINPilot_OK:GPIO");
}

void loop() {
  uint32_t now = millis();

  // LED 每 500ms 翻转一次
  if (now - lastBlinkMs >= 500) {
    lastBlinkMs = now;
    ledOn = !ledOn;
    digitalWrite(LED_GPIO, ledOn ? HIGH : LOW);
  }

  // 每 2 秒打印心跳，并读取按键状态
  if (now - lastBeatMs >= 2000) {
    lastBeatMs = now;
    int keyState = digitalRead(KEY_GPIO);
    Serial.print("PINPilot_OK:HEARTBEAT KEY=");
    Serial.println(keyState ? 1 : 0);
  }
}
