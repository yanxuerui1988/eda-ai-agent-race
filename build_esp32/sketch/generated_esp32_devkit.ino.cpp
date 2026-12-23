#line 1 "C:\\Users\\Administrator\\WorkBuddy\\2026-12-22-18-45-12\\esp32-pinpilot\\generated_esp32_devkit\\generated_esp32_devkit.ino"
#include <Arduino.h>
#include <Wire.h>

#define LED_PIN      2   // 板载LED，GPIO2
#define KEY_PIN      4   // 按键，GPIO4
#define I2C_SDA_PIN  21  // I2C数据
#define I2C_SCL_PIN  22  // I2C时钟

static bool led_on = false;
static uint32_t last_led_ms = 0;
static uint32_t last_key_ms = 0;
static int last_key_state = -1;

#line 14 "C:\\Users\\Administrator\\WorkBuddy\\2026-12-22-18-45-12\\esp32-pinpilot\\generated_esp32_devkit\\generated_esp32_devkit.ino"
void setup(void);
#line 34 "C:\\Users\\Administrator\\WorkBuddy\\2026-12-22-18-45-12\\esp32-pinpilot\\generated_esp32_devkit\\generated_esp32_devkit.ino"
void loop(void);
#line 14 "C:\\Users\\Administrator\\WorkBuddy\\2026-12-22-18-45-12\\esp32-pinpilot\\generated_esp32_devkit\\generated_esp32_devkit.ino"
void setup(void) {
    Serial.begin(115200);

    // 初始化LED
    pinMode(LED_PIN, OUTPUT);
    digitalWrite(LED_PIN, LOW);

    // 初始化按键，使能内部上拉（按下为低电平）
    pinMode(KEY_PIN, INPUT_PULLUP);

    // 初始化I2C
    Wire.begin(I2C_SDA_PIN, I2C_SCL_PIN);

    // 启动完成标记
    Serial.println("PINPilot_OK:GPIO");

    last_led_ms = millis();
    last_key_ms = millis();
}

void loop(void) {
    uint32_t now = millis();

    // LED 500ms 闪烁
    if (now - last_led_ms >= 500) {
        last_led_ms = now;
        led_on = !led_on;
        digitalWrite(LED_PIN, led_on ? HIGH : LOW);
    }

    // 每50ms读取一次按键，状态变化时打印
    if (now - last_key_ms >= 50) {
        last_key_ms = now;
        int key_state = digitalRead(KEY_PIN);
        if (key_state != last_key_state) {
            Serial.print("PINPilot_KEY:");
            Serial.println(key_state);
            last_key_state = key_state;
        }
    }
}

