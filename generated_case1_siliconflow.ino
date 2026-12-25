#include <Adafruit_NeoPixel.h>

#define PIN 16
Adafruit_NeoPixel strip = Adafruit_NeoPixel(1, PIN, NEO_GRB + NEO_KHZ800);

const int delayTime = 4000;

void setup() {
  strip.begin();
  strip.show(); // Initialize all pixels to 'off'
  pinMode(PIN, OUTPUT);
  strip.setBrightness(255);
  Serial.begin(115200);
  Serial.println("PINPilot_OK:GPIO16");
}

void loop() {
  int colors[] = { strip.Color(255, 0, 0),  // 红色
                   strip.Color(255, 127, 0), // 橙色
                   strip.Color(255, 255, 0), // 黄色
                   strip.Color(0, 255, 0),   // 绿色
                   strip.Color(0, 0, 255),   // 蓝色
                   strip.Color(75, 0, 130),  // 靛蓝
                   strip.Color(148, 0, 211)  // 紫色
                 };

  for (int i = 0; i < 7; i++) {
    strip.show();
    for (int j = 0; j < 1; j++) {
      strip.setPixelColor(j, colors[i]);
      strip.show();
      delay(delayTime);
    }
  }
}
