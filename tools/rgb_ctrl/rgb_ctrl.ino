// PinPilot - 串口可控单脚点亮测试
// 串口发数字（如 48）-> 该脚纯白常亮
// 串口发 off -> 全灭
// 灯会一直保持，直到收到下一条命令

#include <Adafruit_NeoPixel.h>

Adafruit_NeoPixel* strip = nullptr;
int curPin = -1;

void lightPin(int p) {
  if (strip != nullptr) {
    strip->setPixelColor(0, 0);
    strip->show();
    delete strip;
    strip = nullptr;
  }
  curPin = p;
  strip = new Adafruit_NeoPixel(1, p, NEO_GRB + NEO_KHZ800);
  strip->begin();
  strip->setBrightness(200);
  strip->setPixelColor(0, strip->Color(255, 255, 255));
  strip->show();
  Serial.print("ON:GPIO");
  Serial.println(p);
}

void allOff() {
  if (strip != nullptr) {
    strip->setPixelColor(0, 0);
    strip->show();
    delete strip;
    strip = nullptr;
  }
  curPin = -1;
  Serial.println("OFF");
}

void setup() {
  Serial.begin(115200);
  delay(2000);
  Serial.println("READY");
}

void loop() {
  if (Serial.available()) {
    String s = Serial.readStringUntil('\n');
    s.trim();
    s.toLowerCase();
    if (s.length() == 0) return;
    if (s == "off") {
      allOff();
    } else {
      int p = s.toInt();
      if (p > 0 && p <= 48) lightPin(p);
    }
  }
}
