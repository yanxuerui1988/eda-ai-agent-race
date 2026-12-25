#include <SoftwareSerial.h>
#include <Adafruit_NeoPixel.h>

// 定义引脚
const int PIN_RX = 0; // UART_RX
const int PIN_TX = 1; // UART_TX
const int PIN_GPIO2 = 2; // GPIO2

// 初始化软件串口
SoftwareSerial mySerial(PIN_RX, PIN_TX);

// 初始化 NeoPixel
const int NEOPIXEL_PIN = PIN_GPIO2;
Adafruit_NeoPixel strip(1, NEOPIXEL_PIN, NEO_GRB + NEO_KHZ800);

void setup() {
  pinMode(PIN_RX, INPUT_PULLUP); // 设置 RX 引脚为输入模式并启用内部上拉电阻
  pinMode(PIN_TX, OUTPUT); // 设置 TX 引脚为输出模式
  pinMode(PIN_GPIO2, OUTPUT); // 设置 GPIO2 引脚为输出模式

  // 初始化串口
  Serial.begin(115200);
  mySerial.begin(115200);

  // 打印 PINPilot_OK:AT 标记
  Serial.println("PINPilot_OK:AT");
}

void loop() {
  // 读取串口数据并发送 AT 指令
  if (mySerial.available()) {
    char c = mySerial.read();
    Serial.print(c);
  }

  // 模拟 NeoPixel 灯光闪烁
  strip.begin();
  strip.setPixelColor(0, strip.Color(255, 0, 0)); // 设置颜色为红色
  strip.show();
  delay(1000);
  strip.setPixelColor(0, strip.Color(0, 0, 0)); // 关闭灯光
  strip.show();
  delay(1000);
}
