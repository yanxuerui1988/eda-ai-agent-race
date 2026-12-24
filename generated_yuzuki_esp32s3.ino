#include <Adafruit_NeoPixel.h>
#include <math.h>

#define PIN_WS2812 15
#define PIN_BOOT 0
#define LED_NUM 1
#define BREATH_PERIOD_MS 3000UL

Adafruit_NeoPixel strip(LED_NUM, PIN_WS2812, NEO_GRB + NEO_KHZ800);

// 可选颜色表：红、绿、蓝、黄、青、品红、白
const uint8_t COLORS[][3] = {
    {255, 0, 0},
    {0, 255, 0},
    {0, 0, 255},
    {255, 255, 0},
    {0, 255, 255},
    {255, 0, 255},
    {255, 255, 255}
};
const int COLOR_COUNT = sizeof(COLORS) / sizeof(COLORS[0]);

int colorIndex = 0;
unsigned long breathStartMs = 0;
bool lastButtonState = HIGH;

void setup() {
    Serial.begin(115200);
    delay(30);
    Serial.println("PINPilot_OK:GPIO");

    pinMode(PIN_BOOT, INPUT_PULLUP);

    strip.begin();
    strip.setBrightness(0);
    strip.setPixelColor(0, strip.Color(COLORS[colorIndex][0], COLORS[colorIndex][1], COLORS[colorIndex][2]));
    strip.show();

    breathStartMs = millis();
}

void loop() {
    // 按键检测与去抖：低电平表示按下
    bool buttonState = digitalRead(PIN_BOOT);
    if (lastButtonState == HIGH && buttonState == LOW) {
        unsigned long pressedAt = millis();
        // 等待 30ms 去抖或按钮释放
        while (digitalRead(PIN_BOOT) == LOW && (millis() - pressedAt) < 30UL) {
            delay(1);
        }
        if (digitalRead(PIN_BOOT) == LOW) {
            colorIndex = (colorIndex + 1) % COLOR_COUNT;
            breathStartMs = millis();  // 切换颜色后重置呼吸相位
        }
    }
    lastButtonState = buttonState;

    // 呼吸渐变：用正弦波改变亮度
    unsigned long now = millis();
    float phase = (float)((now - breathStartMs) % BREATH_PERIOD_MS) / (float)BREATH_PERIOD_MS;
    float breathe = (sinf(phase * 2.0f * 3.14159265f) + 1.0f) / 2.0f;
    uint8_t brightness = (uint8_t)(breathe * 255.0f);

    strip.setBrightness(brightness);
    strip.setPixelColor(0, strip.Color(COLORS[colorIndex][0], COLORS[colorIndex][1], COLORS[colorIndex][2]));
    strip.show();

    delay(10);
}
