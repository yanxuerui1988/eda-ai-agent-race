```cpp
#include <Arduino.h>

#define LED_PIN   2
#define BUTTON_PIN 3

void setup() {
  Serial.begin(115200);
  
  // 配置LED引脚为输出
  gpio_set_direction(GPIO_MODE_OUTPUT, LED_PIN);
  
  // 配置按键引脚为输入，启用内部上拉
  gpio_set_direction(GPIO_MODE_INPUT, BUTTON_PIN);
  gpio_pullup_en(BUTTON_PIN);

  // 打印验证标记
  Serial.println("PINPilot_OK:LED_BUTTON_INIT");
}

void loop() {
  // 读取按键状态（低电平有效）
  bool buttonState = !gpio_get_level(BUTTON_PIN);
  
  // 根据按键状态控制LED
  gpio_set_level(LED_PIN, buttonState);
  
  delay(10); // 简单去抖
}
```