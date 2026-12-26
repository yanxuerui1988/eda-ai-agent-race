import ctypes, ctypes.wintypes as wt, time, os, sys, json
from PIL import Image

user32 = ctypes.WinDLL('user32', use_last_error=True)
gdi32 = ctypes.WinDLL('gdi32', use_last_error=True)

W, H = 1920, 1080

class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [('biSize', wt.DWORD), ('biWidth', wt.LONG), ('biHeight', wt.LONG), ('biPlanes', wt.WORD),
                ('biBitCount', wt.WORD), ('biCompression', wt.DWORD), ('biSizeImage', wt.DWORD),
                ('biXPelsPerMeter', wt.LONG), ('biYPelsPerMeter', wt.LONG), ('biClrUsed', wt.DWORD), ('biClrImportant', wt.DWORD)]

user32.IsWindowVisible.argtypes = [wt.HWND]; user32.IsWindowVisible.restype = wt.BOOL
user32.GetWindowTextLengthW.argtypes = [wt.HWND]; user32.GetWindowTextLengthW.restype = ctypes.c_int
user32.GetWindowTextW.argtypes = [wt.HWND, wt.LPWSTR, ctypes.c_int]; user32.GetWindowTextW.restype = ctypes.c_int
user32.GetDC.argtypes = [wt.HWND]; user32.GetDC.restype = wt.HDC
user32.PrintWindow.argtypes = [wt.HWND, wt.HDC, wt.UINT]; user32.PrintWindow.restype = wt.BOOL
gdi32.CreateCompatibleDC.argtypes = [wt.HDC]; gdi32.CreateCompatibleDC.restype = wt.HDC
gdi32.CreateCompatibleBitmap.argtypes = [wt.HDC, ctypes.c_int, ctypes.c_int]; gdi32.CreateCompatibleBitmap.restype = wt.HBITMAP
gdi32.SelectObject.argtypes = [wt.HDC, wt.HGDIOBJ]; gdi32.SelectObject.restype = wt.HGDIOBJ
gdi32.GetDIBits.argtypes = [wt.HDC, wt.HBITMAP, wt.UINT, wt.UINT, ctypes.c_void_p, ctypes.c_void_p, wt.UINT]
gdi32.GetDIBits.restype = ctypes.c_int

EWPROC = ctypes.WINFUNCTYPE(ctypes.c_bool, wt.HWND, wt.LPARAM)

def find_hwnd():
    res = []
    def cb(h, l):
        try:
            if not user32.IsWindowVisible(h):
                return True
            n = user32.GetWindowTextLengthW(h)
            if n <= 0:
                return True
            buf = ctypes.create_unicode_buffer(n + 1)
            user32.GetWindowTextW(h, buf, n + 1)
            t = buf.value
            if '嘉立创EDA' in t and 'PinPilot' in t:
                res.append(h)
        except Exception:
            pass
        return True
    user32.EnumWindows(EWPROC(cb), 0)
    return res[0] if res else None

def main(outdir, stopfile, interval=0.35):
    os.makedirs(outdir, exist_ok=True)
    hwnd = find_hwnd()
    if not hwnd:
        print('NO WINDOW'); sys.exit(1)
    hdc = user32.GetDC(0)
    mdc = gdi32.CreateCompatibleDC(hdc)
    bmp = gdi32.CreateCompatibleBitmap(hdc, W, H)
    gdi32.SelectObject(mdc, bmp)
    bi = BITMAPINFOHEADER()
    bi.biSize = ctypes.sizeof(BITMAPINFOHEADER); bi.biWidth = W; bi.biHeight = -H
    bi.biPlanes = 1; bi.biBitCount = 32; bi.biCompression = 0
    buf = ctypes.create_string_buffer(W * H * 4)
    t0 = time.time(); idx = 0; log = []
    while not os.path.exists(stopfile):
        t = time.time()
        ok = user32.PrintWindow(hwnd, mdc, 2)
        if ok:
            gdi32.GetDIBits(mdc, bmp, 0, H, ctypes.cast(buf, ctypes.c_void_p), ctypes.byref(bi), 0)
            im = Image.frombuffer('RGB', (W, H), buf, 'raw', 'BGRX', 0, 1)
            idx += 1
            fn = os.path.join(outdir, f'f{idx:05d}_{t - t0:.3f}.jpg')
            im.save(fn, quality=72)
            log.append((idx, round(t - t0, 3)))
        dt = time.time() - t
        if dt < interval:
            time.sleep(interval - dt)
    json.dump({'frames': log, 'dur': round(time.time() - t0, 2)}, open(os.path.join(outdir, 'frames.json'), 'w'))
    print('frames', idx, 'dur', round(time.time() - t0, 2))

if __name__ == '__main__':
    main(sys.argv[1], sys.argv[2], float(sys.argv[3]) if len(sys.argv) > 3 else 0.35)