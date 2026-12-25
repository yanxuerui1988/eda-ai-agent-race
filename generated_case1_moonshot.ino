#include <Adafruit_NeoPixel.h>

// 板载 WS2812 数据脚（网表 IO48）
#define WS2812_PIN 48
#define NUM_PIXELS 1

Adafruit_NeoPixel strip(NUM_PIXELS, WS2812_PIN, NEO_GRB + NEO_KHZ800);

// 七色表：红、橙、黄、绿、青、蓝、紫
const uint32_t colors[7] = {
  strip.Color(255, 0, 0),     // 红
  strip.Color(255, 128, 0),   // 橙
  strip.Color(255, 255, 0),   // 黄
  strip.Color(0, 255, 0),     // 绿
  strip.Color(0, 255, 255),   // 青
  strip.Color(0, 0, 255),     // 蓝
  strip.Color(128, 0, 255)    // 紫
};

uint8_t colorIndex = 0;

void setup() {
  Serial.begin(115200);            // USB CDC 串口日志
  strip.begin();                   // 初始化 WS2812
  strip.setBrightness(64);         // 限亮度防刺眼/限流
  strip.clear();
  strip.show();
  Serial.println("PINPilot_OK:GPIO"); // 硬件在环验证标记
}

void loop() {
  strip.setPixelColor(0, colors[colorIndex]); // 设置当前颜色
  strip.show();
  colorIndex = (colorIndex + 1) % 7;          // 循环到下一色
  delay(4000);                                 // 每 4 秒换色
}
