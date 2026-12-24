// PinPilot - 板载 WS2812 定点测试（只测 4 个最可能脚位）
// 每个脚：纯白最亮 10 秒 -> 熄灭 1 秒
// 串口打 TEST:GPIOxx，方便和时间对齐

#include <Adafruit_NeoPixel.h>

const int PINS[] = {48, 38, 47, 21};
const int N = 4;
Adafruit_NeoPixel* strips[N];

void setup() {
  Serial.begin(115200);
  delay(1500);

  for (int i = 0; i < N; i++) {
    strips[i] = new Adafruit_NeoPixel(1, PINS[i], NEO_GRB + NEO_KHZ800);
    strips[i]->begin();
    strips[i]->setBrightness(200);
    strips[i]->setPixelColor(0, 0);
    strips[i]->show();
  }
  Serial.println("PINPilot_TEST4_START");
}

void loop() {
  for (int i = 0; i < N; i++) {
    // 纯白最亮
    strips[i]->setPixelColor(0, strips[i]->Color(255, 255, 255));
    strips[i]->show();
    Serial.print("TEST:GPIO");
    Serial.println(PINS[i]);
    delay(10000);
    // 熄灭做分隔
    strips[i]->setPixelColor(0, 0);
    strips[i]->show();
    delay(1000);
  }
  Serial.println("TEST:ROUND_END");
}
