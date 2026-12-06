"""Exercise the actual CEF fullscreen window with native desktop input on Windows."""
import ctypes as C
from ctypes import wintypes as W
import importlib
import os
from pathlib import Path
import re
import subprocess as sp
import sys
import tempfile
import time

exe = Path(sys.argv[1]).resolve(strict=True)
sys.path.insert(0, str(Path(sys.argv[2]).resolve(strict=True)))
support = importlib.import_module("compare")
wid = support.Windows()
user = C.WinDLL("user32")
bind = support.bind
window_title = bind(user, "GetWindowTextW", C.c_int, W.HWND, W.LPWSTR, C.c_int)
monitor_from_window = bind(user, "MonitorFromWindow", W.HANDLE, W.HWND, W.DWORD)
is_zoomed = bind(user, "IsZoomed", W.BOOL, W.HWND)
set_cursor = bind(user, "SetCursorPos", W.BOOL, C.c_int, C.c_int)
mouse_event = bind(user, "mouse_event", None, W.DWORD, W.DWORD, W.DWORD, W.DWORD, C.c_size_t)

class Monitor(C.Structure):
    _fields_ = [("size", W.DWORD), ("bounds", W.RECT), ("work", W.RECT), ("flags", W.DWORD)]

get_monitor = bind(user, "GetMonitorInfoW", W.BOOL, W.HANDLE, C.POINTER(Monitor))


def rect_values(rect):
    return rect.left, rect.top, rect.right, rect.bottom


def bounds(hwnd):
    rect = W.RECT()
    if not wid.rect(hwnd, C.byref(rect)):
        raise RuntimeError("Cannot get native window bounds")
    return rect_values(rect)


def monitor_bounds(hwnd):
    info = Monitor()
    info.size = C.sizeof(info)
    if not get_monitor(monitor_from_window(hwnd, 2), C.byref(info)):
        raise RuntimeError("Cannot get nearest monitor bounds")
    return rect_values(info.bounds)


def covers(hwnd):
    return all(abs(a - b) <= 2 for a, b in zip(bounds(hwnd), monitor_bounds(hwnd)))


def title(hwnd):
    buf = C.create_unicode_buffer(512)
    window_title(hwnd, buf, len(buf))
    return buf.value


def press(hwnd, vk):
    if wid.foreground() != hwnd:
        raise RuntimeError("Browser lost foreground before native keystroke")
    wid.keys((vk, 0, 0), (vk, 0, 2))


def click_video_button(hwnd):
    if wid.foreground() != hwnd:
        raise RuntimeError("Browser lost foreground before native click")
    left, top, right, bottom = bounds(hwnd)
    width, height = right - left, bottom - top
    dc = wid.dc(None)
    if not dc:
        raise RuntimeError("Could not sample native desktop")
    button_bgr = 0xd313e9  # HTML fixture color #e913d3.
    target = None
    try:
        middle = [left + width * ratio // 100 for ratio in (50, 51, 54, 56, 59)]
        fallback = list(range(left + width * 2 // 5, left + width * 4 // 5, 12))
        for x in [*middle, *fallback]:
            for y in range(top + height // 3, top + height * 2 // 3, 9):
                if all(wid.pixel(dc, x + dx, y + dy) == button_bgr
                       for dx, dy in ((0, 0), (-5, 0), (5, 0), (0, 5), (0, -5))):
                    target = x, y
                    break
            if target:
                break
    finally:
        wid.release_dc(None, dc)
    if not target or not set_cursor(*target):
        raise RuntimeError("Visible fixture fullscreen button was not found in the content body")
    mouse_event(2, 0, 0, 0, 0)
    mouse_event(4, 0, 0, 0, 0)
    print(f"Clicked the visible video fullscreen control at {target}.", flush=True)


def expect(app, hwnd, label, predicate):
    end = time.monotonic() + 10
    while time.monotonic() < end and app.poll() is None:
        if predicate():
            print(f"PASS: {label}", flush=True)
            return
        if title(hwnd).find("HWIGOAT_FIXTURE_FS_ERROR") >= 0:
            raise RuntimeError("Page video.requestFullscreen() did not succeed")
        time.sleep(0.075)
    raise RuntimeError(f"{label}: title={title(hwnd)!r}, window={bounds(hwnd)}, "
                       f"monitor={monitor_bounds(hwnd)}, maximized={bool(is_zoomed(hwnd))}")


def close_process(proc, gracefully=None):
    if proc is None or proc.poll() is not None:
        return
    if gracefully:
        gracefully()
        try:
            proc.wait(timeout=10)
            return
        except sp.TimeoutExpired:
            pass
    if proc.poll() is None:
        sp.run(["taskkill.exe", "/T", "/F", "/PID", str(proc.pid)], timeout=10, check=False)
    proc.wait(timeout=5)


with tempfile.TemporaryDirectory(prefix="hwigoat-native-fullscreen-") as scratch:
    marker = Path(scratch) / "smoke.txt"
    server = sp.Popen([sys.executable, str(Path(__file__).with_name("fixture.py")),
                       "0", "--render-smoke", "--fullscreen-smoke"], stdout=sp.PIPE, text=True)
    app = hwnd = None
    try:
        url = server.stdout.readline().strip()
        if not re.fullmatch(r"http://127\.0\.0\.1:[0-9]{1,5}/fixture", url):
            raise RuntimeError("Missing loopback URL")
        env = {key: value for key, value in os.environ.items() if not key.upper().startswith("HWIGOAT_")}
        env["LOCALAPPDATA"] = scratch
        app = sp.Popen([str(exe), "--lab-fixtures", f"--lab-url={url}", f"--cef-smoke-marker={marker}"],
                       cwd=exe.parent, env=env)
        hwnd = wid.get_window(app)
        wid.focus(hwnd, app)
        expect(app, hwnd, "two visible local VP9 tabs rendered", lambda: marker.exists() and
               marker.read_text(encoding="ascii") == "integrated-cef-two-tabs\n")
        normal = bounds(hwnd)

        def video():
            click_video_button(hwnd)
            expect(app, hwnd, "video DOM fullscreen, monitor bounds, hidden chrome and trusted exit",
                   lambda: covers(hwnd) and title(hwnd).endswith("HWIGOAT_FIXTURE_FS_VIDEO:chrome=0:exit=1"))

        video()
        press(hwnd, 0x1B)  # Esc.
        expect(app, hwnd, "Esc restored DOM, browser chrome and normal placement",
               lambda: bounds(hwnd) == normal and title(hwnd).endswith("HWIGOAT_FIXTURE_FS_OFF:chrome=3:exit=0"))
        press(hwnd, 0x7A)  # F11.
        expect(app, hwnd, "F11 filled the monitor on its own", lambda: covers(hwnd))
        video()
        left, top, right, bottom = monitor_bounds(hwnd)
        if not set_cursor((left + right) // 2, (top + bottom) // 2):
            raise RuntimeError("Cannot click the local fullscreen player")
        mouse_event(2, 0, 0, 0, 0)
        mouse_event(4, 0, 0, 0, 0)
        expect(app, hwnd, "player left DOM fullscreen while manual F11 remained active",
               lambda: covers(hwnd) and title(hwnd).endswith("HWIGOAT_FIXTURE_FS_OFF:chrome=0:exit=0"))
        press(hwnd, 0x7A)
        expect(app, hwnd, "F11 restored normal placement", lambda: bounds(hwnd) == normal)
        wid.show(hwnd, 3)  # SW_MAXIMIZE.
        expect(app, hwnd, "maximized control window", lambda: bool(is_zoomed(hwnd)))
        maximized = bounds(hwnd)
        press(hwnd, 0x7A)
        expect(app, hwnd, "F11 from maximized", lambda: covers(hwnd))
        press(hwnd, 0x7A)
        expect(app, hwnd, "F11 restored maximized state and placement",
               lambda: is_zoomed(hwnd) and bounds(hwnd) == maximized)
        video()
        wid.ctrl(hwnd, 9)
        expect(app, hwnd, "switching tabs exited video fullscreen and restored placement",
               lambda: is_zoomed(hwnd) and bounds(hwnd) == maximized)
        video()
        wid.ctrl(hwnd, 0x57)
        expect(app, hwnd, "closing the video tab restored placement",
               lambda: is_zoomed(hwnd) and bounds(hwnd) == maximized)
        if not wid.message(hwnd, 0x0010, 0, 0) or app.wait(timeout=12):
            raise RuntimeError("The CEF browser did not close cleanly")
    finally:
        if app:
            close_process(app, (lambda: wid.message(hwnd, 0x0010, 0, 0)) if hwnd else None)
        server.terminate()
        close_process(server)
