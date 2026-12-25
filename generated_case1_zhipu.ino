#include <Adafruit_NeoPixel.h>

#define NEOPIXEL_PIN 46  // 使用 GPIO46 作为 WS2812 灯的引脚
#define LED_COUNT 1      // 假设只有一个 LED

Adafruit_NeoPixel strip(LED_COUNT, NEOPIXEL_PIN, NEO_GRB + NEO_KHZ800);

void setup() {
  pinMode(NEOPIXEL_PIN, OUTPUT);
  strip.begin();
  strip.show(); // 初始化LED状态
  Serial.println("PINPilot_OK:GPIO");
}

void loop() {
  for (int i = 0; i < 7; i++) {
    strip.setPixelColor(0, strip.Color(255, 0, 0)); // Red
    strip.show();
    delay(4000);
    strip.setPixelColor(0, strip.Color(0, 255, 0)); // Green
    strip.show();
    delay(4000);
    strip.setPixelColor(0, strip.Color(0, 0, 255)); // Blue
    strip.show();
    delay(4000);
    strip.setPixelColor(0, strip.Color(255, 255, 0)); // Yellow
    strip.show();
    delay(4000);
    strip.setPixelColor(0, strip.Color(255, 0, 255)); // Magenta
    strip.show();
    delay(4000);
    strip.setPixelColor(0, strip.Color(0, 255, 255)); // Cyan
    strip.show();
    delay(4000);
    strip.setPixelColor(0, strip.Color(255, 255, 255)); // White
    strip.show();
    delay(4000);
  }
}
