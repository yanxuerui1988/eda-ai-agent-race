#include <Adafruit_NeoPixel.h>

#define LED_PIN GPIO21  // 从网表中选取未占用且可用的 GPIO21（IO21）
#define NUM_LEDS 1

Adafruit_NeoPixel strip(NUM_LEDS, LED_PIN, NEO_GRB + NEO_KHZ800);

// 七色 RGB 值：红、橙、黄、绿、青、蓝、紫
uint32_t colors[] = {
  strip.Color(255, 0, 0),   // 红
  strip.Color(255, 127, 0), // 橙
  strip.Color(255, 255, 0), // 黄
  strip.Color(0, 255, 0),   // 绿
  strip.Color(0, 255, 255), // 青
  strip.Color(0, 0, 255),   // 蓝
  strip.Color(127, 0, 255)  // 紫
};
const int NUM_COLORS = sizeof(colors) / sizeof(colors[0]);

unsigned long lastChangeTime = 0;
int currentColorIndex = 0;

void setup() {
  Serial.begin(115200);
  while (!Serial) { delay(10); }

  strip.begin();
  strip.show(); // 初始化熄灭

  Serial.println("PINPilot_OK:GPIO");
}

void loop() {
  unsigned long now = millis();
  if (now - lastChangeTime >= 4000) {
    lastChangeTime = now;
    strip.setPixelColor(0, colors[currentColorIndex]);
    strip.show();
    currentColorIndex = (currentColorIndex + 1) % NUM_COLORS;
  }
}
