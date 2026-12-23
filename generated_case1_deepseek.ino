#include <Arduino.h>
#include <driver/gpio.h>

// 引脚定义：严格按网表使用 GPIO2 输出 LED、GPIO3 输入按键
#define LED_GPIO GPIO_NUM_2
#define KEY_GPIO GPIO_NUM_3

// 按键消抖时间（ms）
#define DEBOUNCE_MS 20

// LED 当前状态
static bool led_on = false;
// 按键上次电平，上拉时默认高电平
static int last_key_level = 1;

void setup(void) {
  Serial.begin(115200);
  delay(100);

  // LED 输出，默认熄灭
  gpio_set_direction(LED_GPIO, GPIO_MODE_OUTPUT);
  gpio_set_level(LED_GPIO, 0);

  // 按键输入并开启内部上拉
  // 注意：GPIO3 是 strapping 引脚，上电时外部电平需谨慎设计
  gpio_set_direction(KEY_GPIO, GPIO_MODE_INPUT);
  gpio_set_pull_mode(KEY_GPIO, GPIO_PULLUP_ONLY);

  // 读取初始按键电平，避免误触发
  last_key_level = gpio_get_level(KEY_GPIO);

  Serial.println("PINPilot_OK:GPIO_INIT");
}

void loop(void) {
  int key_level = gpio_get_level(KEY_GPIO);

  // 检测按键按下下降沿（按键一端接 GND，按下为低）
  if (last_key_level == 1 && key_level == 0) {
    delay(DEBOUNCE_MS);
    key_level = gpio_get_level(KEY_GPIO);
    if (key_level == 0) {
      led_on = !led_on;
      gpio_set_level(LED_GPIO, led_on ? 1 : 0);
      Serial.print("PINPilot_OK:KEY_PRESSED LED=");
      Serial.println(led_on ? 1 : 0);
    }
  }

  last_key_level = key_level;
  delay(10);
}
