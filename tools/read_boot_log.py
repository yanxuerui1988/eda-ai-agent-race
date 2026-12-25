"""复位并抓取串口启动日志，用于识别板型与引脚配置。"""
import sys
import time

import serial

port = sys.argv[1] if len(sys.argv) > 1 else "COM5"
dur = float(sys.argv[2]) if len(sys.argv) > 2 else 8.0

s = serial.Serial(port, 115200, timeout=0.3)
s.setDTR(False)
s.setRTS(True)
time.sleep(0.15)
s.setRTS(False)

t0 = time.time()
buf = b""
while time.time() - t0 < dur:
    buf += s.read(max(1, s.in_waiting or 1))
s.close()

sys.stdout.write(buf.decode("utf-8", "replace"))
