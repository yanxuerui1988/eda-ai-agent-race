#include <Adafruit_NeoPixel.h>

#define WS2812_PIN 48
#define NUMPIXELS 1

Adafruit_NeoPixel strip(NUMPIXELS, WS2812_PIN, NEO_GRB + NEO_KHZ800);

// 七色循环：红、橙、黄、绿、青、蓝、紫
uint32_t colorList[7];
uint8_t colorIndex = 0;
unsigned long lastChange = 0;

void setup() {
  Serial.begin(115200);

  strip.begin();
  strip.setBrightness(64);  // 限制亮度
  strip.clear();

  // 初始化七种颜色
  colorList[0] = strip.Color(255, 0, 0);
  colorList[1] = strip.Color(255, 128, 0);
  colorList[2] = strip.Color(255, 255, 0);
  colorList[3] = strip.Color(0, 255, 0);
  colorList[4] = strip.Color(0, 255, 255);
  colorList[5] = strip.Color(0, 0, 255);
  colorList[6] = strip.Color(128, 0, 128);

  strip.show();
  Serial.println("PINPilot_OK:GPIO");
}

void loop() {
  unsigned long now = millis();

  if (now - lastChange >= 4000UL) {
    lastChange = now;

    strip.setPixelColor(0, colorList[colorIndex]);
    strip.show();

    // 每次换色打印一次硬件在环验证标记
    Serial.println("PINPilot_OK:GPIO");

    colorIndex = (colorIndex + 1) % 7;
  }
}
