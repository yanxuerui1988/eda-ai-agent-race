// PinPilot · 小智完整功能体 8 脚自检
// 被测 8 脚：SSD1306 屏 SDA/SCL + INMP441 麦 3 脚 + MAX98357A 喇叭 3 脚
// 灯脚 GPIO48 仅作状态指示，不计入 8 脚。
#include <Arduino.h>
#include <Wire.h>
#include <math.h>
#include <driver/i2s.h>

static const int PIN_SDA = 41;
static const int PIN_SCL = 42;
static const int PIN_MIC_WS = 4;
static const int PIN_MIC_SCK = 5;
static const int PIN_MIC_DIN = 6;
static const int PIN_SPK_DOUT = 7;
static const int PIN_SPK_BCLK = 15;
static const int PIN_SPK_LRCK = 16;
static const int PIN_LED = 48;

static const int SR = 16000;

static void mic_init() {
  i2s_config_t cfg = {};
  cfg.mode = (i2s_mode_t)(I2S_MODE_MASTER | I2S_MODE_RX);
  cfg.sample_rate = SR;
  cfg.bits_per_sample = I2S_BITS_PER_SAMPLE_32BIT;
  cfg.channel_format = I2S_CHANNEL_FMT_ONLY_LEFT;
  cfg.communication_format = I2S_COMM_FORMAT_STAND_I2S;
  cfg.intr_alloc_flags = ESP_INTR_FLAG_LEVEL1;
  cfg.dma_buf_count = 4;
  cfg.dma_buf_len = 256;
  cfg.use_apll = false;
  i2s_driver_install(I2S_NUM_0, &cfg, 0, NULL);

  i2s_pin_config_t pins = {};
  pins.mck_io_num = I2S_PIN_NO_CHANGE;
  pins.bck_io_num = PIN_MIC_SCK;
  pins.ws_io_num = PIN_MIC_WS;
  pins.data_out_num = I2S_PIN_NO_CHANGE;
  pins.data_in_num = PIN_MIC_DIN;
  i2s_set_pin(I2S_NUM_0, &pins);
}

static void spk_init() {
  i2s_config_t cfg = {};
  cfg.mode = (i2s_mode_t)(I2S_MODE_MASTER | I2S_MODE_TX);
  cfg.sample_rate = SR;
  cfg.bits_per_sample = I2S_BITS_PER_SAMPLE_16BIT;
  cfg.channel_format = I2S_CHANNEL_FMT_ONLY_LEFT;
  cfg.communication_format = I2S_COMM_FORMAT_STAND_I2S;
  cfg.intr_alloc_flags = ESP_INTR_FLAG_LEVEL1;
  cfg.dma_buf_count = 4;
  cfg.dma_buf_len = 256;
  cfg.use_apll = false;
  i2s_driver_install(I2S_NUM_1, &cfg, 0, NULL);

  i2s_pin_config_t pins = {};
  pins.mck_io_num = I2S_PIN_NO_CHANGE;
  pins.bck_io_num = PIN_SPK_BCLK;
  pins.ws_io_num = PIN_SPK_LRCK;
  pins.data_out_num = PIN_SPK_DOUT;
  pins.data_in_num = I2S_PIN_NO_CHANGE;
  i2s_set_pin(I2S_NUM_1, &pins);
}

static void play_tone(int freq, int ms) {
  int total = (long)SR * ms / 1000;
  int16_t buf[256];
  size_t written = 0;
  int i = 0;
  while (i < total) {
    int cnt = 0;
    while (cnt < 256 && i < total) {
      float t = (float)i / (float)SR;
      buf[cnt++] = (int16_t)(sinf(2.0f * PI * freq * t) * 7000.0f);
      i++;
    }
    i2s_write(I2S_NUM_1, buf, cnt * 2, &written, portMAX_DELAY);
  }
}

static void scan_i2c() {
  Wire.begin(PIN_SDA, PIN_SCL, 100000);
  int found = 0;
  for (uint8_t a = 1; a < 127; a++) {
    Wire.beginTransmission(a);
    if (Wire.endTransmission() == 0) {
      Serial.printf("[1/4] I2C SDA=41 SCL=42 -> 发现设备 0x%02X\n", a);
      found++;
    }
  }
  if (found == 0) Serial.println("[1/4] I2C SDA=41 SCL=42 -> 总线上没有设备（屏未接或脚位不符）");
  else Serial.printf("[1/4] I2C 设备共 %d 个\n", found);
}

static void mic_probe() {
  int32_t raw[256];
  size_t br = 0;
  int64_t sum = 0;
  int32_t peak = 0;
  long cnt = 0;
  unsigned long t0 = millis();
  while (millis() - t0 < 1200) {
    if (i2s_read(I2S_NUM_0, raw, sizeof(raw), &br, 100) == ESP_OK && br > 0) {
      int n = br / 4;
      for (int i = 0; i < n; i++) {
        int32_t v = raw[i] >> 14;
        sum += (int64_t)v * v;
        if (labs(v) > peak) peak = labs(v);
        cnt++;
      }
    }
  }
  long rms = cnt > 0 ? (long)sqrt((double)sum / (double)cnt) : -1;
  Serial.printf("[2/4] 麦克风 WS=4 SCK=5 DIN=6 -> 采样 %ld 点，RMS=%ld，峰值=%ld\n", cnt, rms, (long)peak);
}

void setup() {
  Serial.begin(115200);
  delay(600);
  pinMode(PIN_LED, OUTPUT);
  digitalWrite(PIN_LED, LOW);

  Serial.println();
  Serial.println("==============================================");
  Serial.println(" PinPilot · 小智完整功能体 8 脚自检");
  Serial.println(" 芯片 ESP32-S3 / 屏 SSD1306 / 麦 INMP441 / 喇叭 MAX98357A");
  Serial.println("==============================================");

  scan_i2c();
  mic_init();
  spk_init();
  Serial.println("[ok] I2S 麦克风与喇叭已初始化（simplex 6 脚）");
  Serial.println("----------------------------------------------");
}

void loop() {
  digitalWrite(PIN_LED, HIGH);
  mic_probe();
  Serial.println("[3/4] 喇叭 DOUT=7 BCLK=15 LRCK=16 -> 播放 1kHz 400ms");
  play_tone(1000, 400);
  delay(120);
  play_tone(2000, 300);
  Serial.println("[4/4] 以上两声应为 1kHz 与 2kHz（由高到低各一声）");
  digitalWrite(PIN_LED, LOW);
  Serial.println("---- 本轮结束，2 秒后重测：请对着麦克风说话看 RMS 是否变大 ----");
  delay(2000);
}
