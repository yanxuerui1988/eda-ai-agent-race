/*
 * at_host_esp32s3 — PinPilot Case3「外部主控 = MCU 开发板」的 AT 主控固件
 *
 * 为什么有这份固件：
 *   Case3 的判据是「外部主控发 AT+CWJAP → ESP-01（乐鑫官方 AT 固件）回 WIFI GOT IP / OK →
 *   主控判定后打印 PINPilot_OK:AT」。`tools/at_case3_real.py` 里外部主控其实是本机 PC 经
 *   CH340 USB-UART 直接发指令（诚实写法是「USB-UART 主控」）。这份固件把外部主控换成一块
 *   ESP32-S3 开发板：S3 自己开 UART1 跟 ESP-01 对话、自己判读应答，PC 只通过 USB 串口
 *   （CH340K，115200）发一条 `RUN<TAB>ssid<TAB>password` 命令并收结果。
 *
 * 接线（ESP32-S3 ↔ ESP-01，2026-12-25 实测通过的那套接法）：
 *   ESP-01 VCC  → S3 3V3            ESP-01 GND   → S3 GND（必须共地）
 *   ESP-01 CH_PD→ 3V3（10k 上拉）    ESP-01 GPIO0 → 悬空/上拉（运行模式，别接 GND）
 *   ESP-01 GPIO2→ 上拉               ESP-01 TX    → S3 GPIO18（UART1 RX）
 *                                    ESP-01 RX    → S3 GPIO17（UART1 TX）
 *   若手上 S3 板的 17/18 被占用，改下面两个 #define 即可（ESP32-S3 任意外设脚可映射 UART1）。
 *
 * 串口协议（PC → S3，115200 8N1）：
 *   "PING"                      → "PONG at_host_esp32s3 v1.0"
 *   "RUN<TAB><ssid><TAB><pwd>"  → 跑完整 AT 对话，逐段输出：
 *       ###STAGE <name>
 *       <ESP-01 原始应答>
 *       ###END <name> ok=<0|1> ms=<n>
 *       ###RESULT ok=<0|1>
 *       PINPilot_OK:AT   （全部通过时） / PINPilot_FAIL:AT
 *   段名与 PC 端 `tools/at_case3_real.py` 一致：AT / AT+GMR / AT+CWMODE=1 / AT+CWJAP /
 *   AT+CIFSR / AT+CWJAP?，门控条件也一致（AT+GMR 必须带 AT version、AT+CWJAP 必须
 *   OK 且无 ERROR/FAIL 且见 WIFI GOT IP（或 WIFI CONNECTED+OK）、AT+CIFSR 必须拿到非 0.0.0.0 的 STAIP）。
 *
 * 编译：arduino-cli compile --fqbn esp32:esp32:esp32s3 hil/at_host_esp32s3
 * 烧录：arduino-cli upload  --fqbn esp32:esp32:esp32s3 -p COM9 hil/at_host_esp32s3
 * 说明：Serial（USB-UART）走板载 CH340K/CH343p（UART0，GPIO43/44），不要用芯片原生 USB 口；
 *       若走原生 USB 口需加 FQBN 选项 CDCOnBoot=cdc。
 */

#include <Arduino.h>

#define AT_TX_PIN 17      // S3 UART1 TX → ESP-01 RX
#define AT_RX_PIN 18      // S3 UART1 RX ← ESP-01 TX
#define AT_BAUD   115200
#define USB_BAUD  115200

static const char FW_ID[] = "at_host_esp32s3 v1.0";

HardwareSerial Esp(1);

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
  Serial.print(") UART1 TX=GPIO");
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