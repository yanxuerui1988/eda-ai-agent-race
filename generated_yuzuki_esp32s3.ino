#include <Adafruit_NeoPixel.h>
#include <math.h>

// 板载 WS2812 实际数据脚：GPIO38（JXINW ESP32-S3 核心板 N8R2/N16R8，已逐脚实测确认）
#define PIN_WS2812 38
#define LED_NUM 1
#define BREATH_PERIOD_MS 2500UL   // 一次完整呼吸（暗->亮->暗）
#define COLOR_HOLD_MS 4000UL      // 每隔多久自动换一个颜色

Adafruit_NeoPixel strip(LED_NUM, PIN_WS2812, NEO_GRB + NEO_KHZ800);

// 颜色表：红、绿、蓝、黄、青、品红、白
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
unsigned long colorStartMs = 0;

void setup() {
    Serial.begin(115200);
    delay(500);

    // 开机握手标记：串口回读到这一行即证明固件活着、灯脚指向正确
    Serial.print("PINPilot_OK:GPIO");
    Serial.println(PIN_WS2812);

    strip.begin();
    strip.setBrightness(0);
    strip.show();

    colorStartMs = millis();
    Serial.println("MODE:auto_color_cycle");
}

void loop() {
    unsigned long now = millis();

    // 自动换色：不依赖任何按键，板子封壳也能看到效果
    if (now - colorStartMs >= COLOR_HOLD_MS) {
        colorStartMs = now;
        colorIndex = (colorIndex + 1) % COLOR_COUNT;
        Serial.print("COLOR:");
        Serial.println(colorIndex);
    }

    // 呼吸渐变：用正弦波改变亮度，相位连续不重置
    float phase = (float)(now % BREATH_PERIOD_MS) / (float)BREATH_PERIOD_MS;
    float breathe = (sinf(phase * 2.0f * 3.14159265f) + 1.0f) / 2.0f;
    uint8_t brightness = (uint8_t)(breathe * 255.0f);

    strip.setBrightness(brightness);
    strip.setPixelColor(0, strip.Color(COLORS[colorIndex][0], COLORS[colorIndex][1], COLORS[colorIndex][2]));
    strip.show();

    delay(10);
}
