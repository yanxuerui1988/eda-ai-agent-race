// scan_rgb.ino — 逐脚探测板载 WS2812 灯珠接在哪个 GPIO
//
// 用途：手上只有一块成品 ESP32-S3 开发板、没有原理图时，用实物反查可编程灯脚。
// 做法：按候选脚列表依次建 Adafruit_NeoPixel 实例，各亮红/绿/蓝 1 秒；
//      串口同步打印 SCAN:GPIOxx，灯亮的瞬间与串口行一一对应。
//
// 烧录：arduino-cli compile/upload，FQBN = esp32:esp32:esp32s3
// 判读：全程未亮 → 板上没有 WS2812 类灯珠（可能只有普通 LED）。

#include <Adafruit_NeoPixel.h>

// 常见板载 RGB 灯脚：48 是 ESP32-S3-DevKitC-1 官方脚位，其余为各家国产板常用脚
const int CANDIDATES[] = {
    48, 38, 47, 21, 14, 2, 15, 3, 8, 9, 10, 11, 12, 13,
    4, 5, 6, 7, 16, 17, 18, 39, 40, 41, 42
};
const int N = sizeof(CANDIDATES) / sizeof(CANDIDATES[0]);

void setup() {
    Serial.begin(115200);
    delay(1500);
    Serial.println("PINPilot_OK:SCAN");
    Serial.println("== 逐脚探测板载 WS2812：看到灯亮就记下当前脚号 ==");
}

void loop() {
    for (int i = 0; i < N; i++) {
        int pin = CANDIDATES[i];
        Serial.printf("SCAN:GPIO%d\n", pin);

        Adafruit_NeoPixel strip(1, pin, NEO_GRB + NEO_KHZ800);
        strip.begin();
        strip.setBrightness(80);
        strip.setPixelColor(0, strip.Color(255, 0, 0));
        strip.show();
        delay(1000);
        strip.setPixelColor(0, strip.Color(0, 255, 0));
        strip.show();
        delay(1000);
        strip.setPixelColor(0, strip.Color(0, 0, 255));
        strip.show();
        delay(1000);
        strip.setPixelColor(0, 0);
        strip.show();
        delay(200);
    }

    Serial.println("SCAN:DONE 全程未亮则说明板上没有可编程灯珠");
    delay(5000);
}
