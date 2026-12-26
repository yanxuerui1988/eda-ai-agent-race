/*
 * at_host_esp32 — PinPilot Case3「外部主控 = MCU 开发板」的 ESP32（Classic，非 S3）主控固件
 *
 * 与 hil/at_host_esp32s3/at_host_esp32s3.ino 功能/协议完全相同，只是主控板换成经典 ESP32
 * （本机实测芯片 ESP32-D0WD-V3，CH340 USB 串口，MAC fc:b4:67:77:a3:08）。
 *   · 经典 ESP32 的 UART1 接 Flash（GPIO9/10），不能拿来做外设串口，所以用 UART2。
 *   · UART2（经 GPIO matrix 映射到 D22/D23，避开 UART0 TX/RX 与板上占用脚）：
 *       TX = GPIO23 → 被控模组 RX；RX = GPIO22 ← 被控模组 TX（115200 8N1）。
 *   · 本机 PC 经板载 CH340（UART0，115200）发 `PING` / `RUN<TAB>ssid<TAB>password`。
 *
 * 接线（ESP32 ↔ 被控 AT 模组 ESP-12F / ESP-01，跑乐鑫官方 AT 1.7.5.0）：
 *   模组 VCC  → 3V3                   模组 GND     → GND（必须共地）
 *   模组 EN   → 3V3                   模组 GPIO15  → GND
 *   模组 GPIO0→ 3V3（运行模式，别接 GND） 模组 RST → 3V3
 *   模组 TX   → ESP32 GPIO22（D22）   模组 RX      → ESP32 GPIO23（D23）
 *
 * 串口协议（PC → ESP32，115200 8N1）：
 *   "PING"                      → "PONG at_host_esp32 v1.0"
 *   "RUN<TAB><ssid><TAB><pwd>"  → 跑完整 AT 对话，逐段输出：
 *       ###STAGE <name>
 *       <ESP-01 原始应答>
 *       ###END <name> ok=<0|1> ms=<n>
 *       ###RESULT ok=<0|1>
 *       PINPilot_OK:AT   （全部通过时） / PINPilot_FAIL:AT
 *
 * 编译：arduino-cli compile --fqbn esp32:esp32:esp32 hil/at_host_esp32
 * 烧录：arduino-cli upload  --fqbn esp32:esp32:esp32 -p COM3 hil/at_host_esp32
 */

#include <Arduino.h>

#define AT_TX_PIN 23      // ESP32 UART2 TX → 被控模组 RX（D23）
#define AT_RX_PIN 22      // ESP32 UART2 RX ← 被控模组 TX（D22）
#define AT_BAUD   115200
#define USB_BAUD  115200

static const char FW_ID[] = "at_host_esp32 v1.0";

HardwareSerial Esp(2);

struct CmdResult {
  String raw;
  bool sawOk = false;
  bool sawError = false;
  bool sawFail = false;
  uint32_t ms = 0;
};

/* 发一条 AT 指令，按行扫到 OK / ERROR / FAIL 或超时为止。 */
static void atCommand(const String &cmd, uint32_t timeoutMs, CmdResult &out) {
  while (Esp.available()) Esp.read();          // 丢掉上次残留
  Esp.print(cmd);
  Esp.print("\r\n");
  out = CmdResult();
  uint32_t t0 = millis();
  int scanned = 0;
  while (millis() - t0 < timeoutMs) {
    while (Esp.available()) {
      char c = (char)Esp.read();
      out.raw += c;
    }
    int nl;
    while ((nl = out.raw.indexOf('\n', scanned)) >= 0) {
      String line = out.raw.substring(scanned, nl);
      line.trim();
      scanned = nl + 1;
      if (line == "OK") out.sawOk = true;
      else if (line == "ERROR") out.sawError = true;
      else if (line == "FAIL" || line.startsWith("FAIL:")) out.sawFail = true;
      if (out.sawOk || out.sawError || out.sawFail) break;
    }
    if (out.sawOk || out.sawError || out.sawFail) break;
    delay(2);
  }
  out.ms = (uint32_t)(millis() - t0);
}

static void reportStage(const char *name, const String &raw, bool ok, uint32_t ms) {
  Serial.print("###STAGE ");
  Serial.println(name);
  if (raw.length()) {
    Serial.print(raw);
    if (!raw.endsWith("\n")) Serial.println();
  }
  Serial.print("###END ");
  Serial.print(name);
  Serial.print(" ok=");
  Serial.print(ok ? 1 : 0);
  Serial.print(" ms=");
  Serial.println(ms);
}

/* 逐段跑 Case3 的 AT 对话（与 tools/at_case3_real.py 同一套判据）。 */
static void runDialogue(const String &ssid, const String &pass) {
  Serial.println("###BEGIN at_dialogue");

  delay(1200);                                  // 让 ESP-01 启动噪声先过去
  while (Esp.available()) Esp.read();

  CmdResult r;
  String raw;
  uint32_t ms;

  // 0) AT：最多重试 6 次（ESP-01 刚上电时前几条可能没回应）
  bool atOk = false;
  raw = "";
  ms = 0;
  for (int i = 0; i < 6 && !atOk; i++) {
    atCommand("AT", 1000, r);
    raw += r.raw;
    ms += r.ms;
    atOk = r.sawOk;
    if (!atOk) delay(100);
  }
  reportStage("AT", raw, atOk, ms);
  if (!atOk) {
    Serial.println("###RESULT ok=0");
    Serial.println("PINPilot_FAIL:AT");
    return;
  }

  // 1) AT+GMR：必须带 AT version（版本记录）
  atCommand("AT+GMR", 1500, r);
  bool gmrOk = r.sawOk && r.raw.indexOf("AT version") >= 0;
  reportStage("AT+GMR", r.raw, gmrOk, r.ms);

  // 2) AT+CWMODE=1 → Station
  atCommand("AT+CWMODE=1", 1500, r);
  bool modeOk = r.sawOk && !r.sawError;
  reportStage("AT+CWMODE=1", r.raw, modeOk, r.ms);

  // 3) AT+CWJAP="ssid","pwd" → 连 Wi-Fi（最长等 25 s）
  String joinCmd = "AT+CWJAP=\"" + ssid + "\",\"" + pass + "\"";
  atCommand(joinCmd, 25000, r);
  bool gotIp = r.raw.indexOf("WIFI GOT IP") >= 0 ||
               (r.raw.indexOf("WIFI CONNECTED") >= 0 && r.sawOk);
  bool joinOk = r.sawOk && !r.sawError && !r.sawFail && gotIp;
  reportStage("AT+CWJAP", r.raw, joinOk, r.ms);

  // 4) AT+CIFSR → 拿 STAIP
  atCommand("AT+CIFSR", 1500, r);
  String ip = "";
  int p = r.raw.indexOf("+CIFSR:STAIP,\"");
  if (p >= 0) {
    int s = p + 14;
    int e = r.raw.indexOf('"', s);
    if (e > s) ip = r.raw.substring(s, e);
  }
  bool ipOk = ip.length() > 0 && ip != "0.0.0.0" && !r.sawError;
  reportStage("AT+CIFSR", r.raw, ipOk, r.ms);

  // 5) AT+CWJAP? → 复核当前 AP（只有在拿到 IP 后才问，和 at_case3_real.py 一致）
  bool askOk = false;
  if (ip.length() > 0) {
    atCommand("AT+CWJAP?", 1500, r);
    askOk = r.sawOk;
    reportStage("AT+CWJAP?", r.raw, askOk, r.ms);
  }

  bool ok = atOk && gmrOk && modeOk && joinOk && ipOk && askOk;
  Serial.print("###RESULT ok=");
  Serial.println(ok ? 1 : 0);
  Serial.println(ok ? "PINPilot_OK:AT" : "PINPilot_FAIL:AT");
}

static void handleLine(String line) {
  line.trim();
  if (line.length() == 0) return;
  if (line == "PING") {
    Serial.print("PONG ");
    Serial.println(FW_ID);
    return;
  }
  if (line.startsWith("RUN\t")) {
    int t1 = line.indexOf('\t', 4);
    if (t1 < 0) {
      Serial.println("###ERR RUN 需要 RUN<tab>ssid<tab>password");
      return;
    }
    String ssid = line.substring(4, t1);
    String pass = line.substring(t1 + 1);
    Serial.print("###ACK run ssid_len=");
    Serial.println(ssid.length());
    runDialogue(ssid, pass);
    return;
  }
  Serial.print("###ERR unknown command: ");
  Serial.println(line);
}

void setup() {
  Serial.begin(USB_BAUD);
  delay(200);
  Esp.setTimeout(50);
  Esp.begin(AT_BAUD, SERIAL_8N1, AT_RX_PIN, AT_TX_PIN);
  Serial.print("PinPilot AT Host ready (");
  Serial.print(FW_ID);
  Serial.print(") UART2 TX=GPIO");
  Serial.print(AT_TX_PIN);
  Serial.print(" RX=GPIO");
  Serial.println(AT_RX_PIN);
}

void loop() {
  static String buf;
  while (Serial.available()) {
    char c = (char)Serial.read();
    if (c == '\r') continue;
    if (c == '\n') {
      handleLine(buf);
      buf = "";
    } else {
      buf += c;
      if (buf.length() > 256) buf = "";      // 防跑飞
    }
  }
  delay(2);
}