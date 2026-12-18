"""Independent capture of the visible Servo child HWND, never of the desktop."""
import ctypes as c
from ctypes import wintypes as w
from pathlib import Path
import struct
import sys
import zlib

user = c.WinDLL("user32", use_last_error=True)
gdi = c.WinDLL("gdi32", use_last_error=True)
HANDLE = w.HANDLE
ENUM = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
for dll, name, args, result in [
    (user, "IsWindowVisible", (w.HWND,), w.BOOL),
    (user, "GetWindowRect", (w.HWND, c.POINTER(w.RECT)), w.BOOL),
    (user, "GetWindowThreadProcessId", (w.HWND,c.POINTER(w.DWORD)), w.DWORD),
    (user, "EnumChildWindows", (w.HWND,ENUM,w.LPARAM), w.BOOL),
    (user, "GetDC", (w.HWND,), HANDLE),
    (user, "ReleaseDC", (w.HWND,HANDLE), c.c_int),
    (user, "PrintWindow", (w.HWND,HANDLE,w.UINT), w.BOOL),
    (gdi, "CreateCompatibleDC", (HANDLE,), HANDLE),
    (gdi, "DeleteDC", (HANDLE,), w.BOOL),
    (gdi, "CreateCompatibleBitmap", (HANDLE,c.c_int,c.c_int), HANDLE),
    (gdi, "SelectObject", (HANDLE,HANDLE), HANDLE),
    (gdi, "DeleteObject", (HANDLE,), w.BOOL),
    (gdi, "GetDIBits", (HANDLE,HANDLE,w.UINT,w.UINT,c.c_void_p,c.c_void_p,w.UINT), c.c_int),
]:
    f = getattr(dll, name)
    f.argtypes, f.restype = args, result


def pidof(hwnd):
    pid = w.DWORD()
    user.GetWindowThreadProcessId(hwnd, c.byref(pid))
    return pid.value


def size(hwnd):
    rect = w.RECT()
    if not user.GetWindowRect(hwnd, c.byref(rect)):
        return 0, 0
    return rect.right - rect.left, rect.bottom - rect.top


def viewport(host, pid):
    assert pidof(host) == pid and user.IsWindowVisible(host), "owned visible host required"
    views = []

    @ENUM
    def examine(hwnd, _):
        width, height = size(hwnd)
        if pidof(hwnd) == pid and user.IsWindowVisible(hwnd) and 480 <= width <= 1920 and 350 <= height <= 1080:
            views.append((width * height, hwnd))
        return True

    user.EnumChildWindows(host, examine, 0)
    if not views:
        raise RuntimeError("Could not locate the owned Servo viewport HWND")
    return max(views)[1]


def chunk(name, data):
    payload = name + data
    return struct.pack(">I", len(data)) + payload + struct.pack(">I", zlib.crc32(payload))


def capture(host, pid, path):
    hwnd = viewport(host, pid)
    width, height = size(hwnd)
    screen = user.GetDC(hwnd)
    if not screen:
        raise RuntimeError("Failed to acquire a local HWND device context")
    dc, bitmap, old = None, None, None
    try:
        dc = gdi.CreateCompatibleDC(screen)
        bitmap = gdi.CreateCompatibleBitmap(screen, width, height)
        if not dc or not bitmap:
            raise RuntimeError("Could not allocate HWND capture")
        old = gdi.SelectObject(dc, bitmap)
        if not old or not user.PrintWindow(hwnd, dc, 2):
            raise RuntimeError("PrintWindow did not supply a viewport")
        gdi.SelectObject(dc, old)
        old = None
        count = width * height * 4
        info = c.create_string_buffer(struct.pack("<IiiHHIIiiII", 40, width, -height, 1, 32, 0, count, 0, 0, 0, 0))
        pixels = c.create_string_buffer(count)
        if gdi.GetDIBits(dc, bitmap, 0, height, pixels, info, 0) != height:
            raise RuntimeError("The viewport bitmap was incomplete")
        bgra = pixels.raw
    finally:
        if old:
            gdi.SelectObject(dc, old)
        if bitmap:
            gdi.DeleteObject(bitmap)
        if dc:
            gdi.DeleteDC(dc)
        user.ReleaseDC(hwnd, screen)

    rgb = bytearray(width * height * 3)
    rgb[0::3], rgb[1::3], rgb[2::3] = bgra[2::4], bgra[1::4], bgra[0::4]
    palette = {bytes(rgb[i:i+3]) for i in range(0, len(rgb), 87)}
    row_size = width * 3
    rows = b"".join(b"\x00" + rgb[i:i + row_size] for i in range(0, len(rgb), row_size))
    header = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    Path(path).write_bytes(b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header)
                           + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b""))
    return width, height, len(palette)


if __name__ == "__main__":
    w_px, h_px, colors = capture(int(sys.argv[1]), int(sys.argv[2]), sys.argv[3])
    print(f"width={w_px} height={h_px} colors={colors}")
