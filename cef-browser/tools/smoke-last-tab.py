"""Compare closing a tab and closing the window in the installed CEF shell."""
import ctypes as C
from ctypes import wintypes as W
import json
import os
import re
from pathlib import Path
import subprocess as sp
import sys
import time

root = Path(sys.argv[1]).resolve(strict=True)
support = Path(sys.argv[2]).resolve(strict=True)
sys.path.insert(0, str(support))
from compare import Input, Windows, bind

exe = (root / "Programs/Hwigoat Rust/cef-engines/1.3.0/HwigoatRustCef.exe").resolve(strict=True)
profile = root / "HwigoatRust-Cef/browser.json"
legacy = root / "HwigoatRust/session.json"
original = json.loads(profile.read_text(encoding="utf-8"))
legacy_bytes = legacy.read_bytes()
assert original["bookmarks"], "installed migration must have provided the test bookmarks"

wid = Windows()
u = C.WinDLL("user32", use_last_error=True)
window_title = bind(u, "GetWindowTextW", C.c_int, W.HWND, W.LPWSTR, C.c_int)
window_from_point = bind(u, "WindowFromPoint", W.HWND, W.POINT)
set_cursor = bind(u, "SetCursorPos", W.BOOL, C.c_int, C.c_int)
client_to_screen = bind(u, "ClientToScreen", W.BOOL, W.HWND, C.POINTER(W.POINT))
get_dpi = bind(u, "GetDpiForWindow", W.UINT, W.HWND)

def saved():
    return json.loads(profile.read_text(encoding="utf-8"))

def seed(count):
    snapshot = dict(original)
    snapshot["cef_restore_tabs"] = True
    # Reserved, non-resolving domain (non-loopback so it qualifies for saved tabs).
    snapshot["windows"] = [{"tabs": [
        {"title": f"Fixture {i}", "url": f"https://tab-close-fixture.invalid/{i}"}
        for i in range(1, count + 1)
    ], "active": 0}]
    profile.write_text(json.dumps(snapshot), encoding="utf-8")
    return snapshot["windows"][0]["tabs"]

def wait_for(app, predicate, message):
    deadline = time.monotonic() + 20
    while app.poll() is None and time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.1)
    raise RuntimeError(f"{message}; process exit={app.poll()}")

def ready(hwnd):
    title = C.create_unicode_buffer(512)
    window_title(hwnd, title, len(title))
    return title.value.endswith("CEF UI ready")

def click_first_close(hwnd, app, log):
    def trace_text():
        return log.read_text(encoding="utf-8") if log.exists() else ""

    def points():
        return [tuple(map(int, result)) for result in
                re.findall(r"tab-close-window-dip: x=(-?\d+) y=(-?\d+)", trace_text())]

    wait_for(app, points, "Trusted chrome did not report the tab close control")
    rect = W.RECT()
    assert wid.rect(hwnd, C.byref(rect))
    assert wid.pos(hwnd, None, rect.left + 28, rect.top + 30, 0, 0, 0x15)  # NOSIZE | NOZORDER | NOACTIVATE
    settled = W.RECT()
    assert wid.rect(hwnd, C.byref(settled))
    assert (settled.left - rect.left, settled.top - rect.top) == (28, 30)
    dx, dy = points()[-1]
    dpi = get_dpi(hwnd)
    assert dpi > 0
    x, y = round(dx * dpi / 96), round(dy * dpi / 96)
    client = W.POINT(x, y)
    assert client_to_screen(hwnd, C.byref(client))
    # A Views window may anchor its geometry to the HWND client area or
    # to the window frame. Require actual hover to identify the button;
    # only a location confirmed by the renderer may receive a click.
    candidates = dict.fromkeys([(client.x, client.y), (settled.left + x, settled.top + y)])
    for px, py in candidates:
        target = window_from_point(W.POINT(px, py))
        pid = W.DWORD()
        wid.pid(target, C.byref(pid))
        if not target or pid.value != app.pid or wid.foreground() != hwnd:
            continue
        assert set_cursor(px, py + 36)
        time.sleep(0.15)
        prior = trace_text().count("tab-close-point: hovered")
        assert set_cursor(px, py)
        deadline = time.monotonic() + 2
        while app.poll() is None and time.monotonic() < deadline:
            if trace_text().count("tab-close-point: hovered") > prior:
                print(f"Native tab close click at ({px}, {py})", flush=True)
                for flags in (0x0002, 0x0004):
                    time.sleep(0.1)
                    event = Input()
                    event.kind = 0
                    event.payload.mouse.flags = flags
                    assert wid.input(1, C.byref(event), C.sizeof(Input)) == 1
                return
            time.sleep(0.075)
    raise RuntimeError(f"Native pointer did not reach the rendered tab close button at {list(candidates)}")

def tab_urls(tabs):
    return [item["url"] for item in tabs]

def check_mode(mode, tab_count):
    expected = seed(tab_count)
    log = root / f"last-tab-{mode}.log"
    log.unlink(missing_ok=True)
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("HWIGOAT_")}
    env["LOCALAPPDATA"] = str(root)
    env["HWIGOAT_CHROME_DIAGNOSTICS"] = str(log)
    if mode == "click":
        env["HWIGOAT_TEST_TAB_CLOSE_POINT"] = "1"
    app = sp.Popen([str(exe)], cwd=exe.parent, env=env)
    hwnd = None
    try:
        hwnd = wid.get_window(app)
        wid.focus(hwnd, app)
        wait_for(app, lambda: ready(hwnd), "Installed chrome did not acknowledge render")
        if mode == "caption":
            assert wid.message(hwnd, 0x0010, 0, 0)
        elif mode == "click":
            click_first_close(hwnd, app, log)
        else:
            wid.ctrl(hwnd, 0x57)
            wait_for(app, lambda: tab_urls(saved()["windows"][0]["tabs"]) == tab_urls(expected[1:]),
                     "Closing one of two tabs did not keep the other tab open")
            wid.ctrl(hwnd, 0x57)
        assert app.wait(timeout=18) == 0
        state = saved()
        if mode == "click":
            assert "command: close tab" in log.read_text(encoding="utf-8"), "Pointer did not use the tab close command"
        if mode == "caption":
            assert tab_urls(state["windows"][0]["tabs"]) == tab_urls(expected), "Window close lost the open tab"
        else:
            assert state["windows"] == [], "An explicitly closed tab may still be restored"
        assert state["bookmarks"] == original["bookmarks"], "Closing tabs changed migrated bookmarks"
        assert legacy.read_bytes() == legacy_bytes, "Closing tabs changed the original 1.2.4 profile"
        print(f"PASS: {mode}, {tab_count} initial tab(s); clean exit and correct durable session", flush=True)
    except Exception:
        if log.exists():
            print(log.read_text(encoding="utf-8", errors="replace")[-12000:], flush=True)
        raise
    finally:
        if app.poll() is None:
            if hwnd:
                wid.message(hwnd, 0x0010, 0, 0)
            try:
                app.wait(timeout=5)
            except sp.TimeoutExpired:
                sp.run(["taskkill.exe", "/T", "/F", "/PID", str(app.pid)], timeout=10, check=False)
                app.wait(timeout=5)

check_mode("caption", 1)
check_mode("keyboard", 2)
check_mode("click", 1)


def check_write_retry(mode):
    expected = seed(1)
    log = root / f"last-tab-write-retry-{mode}.log"
    log.unlink(missing_ok=True)
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("HWIGOAT_")}
    env["LOCALAPPDATA"] = str(root)
    env["HWIGOAT_CHROME_DIAGNOSTICS"] = str(log)
    kernel = C.WinDLL("kernel32", use_last_error=True)
    open_file = bind(kernel, "CreateFileW", W.HANDLE, W.LPCWSTR, W.DWORD, W.DWORD,
                     C.c_void_p, W.DWORD, W.DWORD, W.HANDLE)
    close_handle = bind(kernel, "CloseHandle", W.BOOL, W.HANDLE)
    is_window = bind(u, "IsWindow", W.BOOL, W.HWND)
    app = sp.Popen([str(exe)], cwd=exe.parent, env=env)
    lock = None
    try:
        hwnd = wid.get_window(app)
        wid.focus(hwnd, app)
        wait_for(app, lambda: ready(hwnd), "Installed chrome did not acknowledge render")
        # Allow readers and writers, but deny replacing the destination until
        # the handle is closed. This exercises Windows' actual final rename.
        lock = open_file(str(profile), 0x80000000, 3, None, 3, 0x80, None)
        if lock in (None, C.c_void_p(-1).value):
            lock = None
            raise C.WinError(C.get_last_error())
        old_bytes = profile.read_bytes()
        def request_close():
            if mode == "caption":
                assert wid.message(hwnd, 0x0010, 0, 0)
            else:
                wid.ctrl(hwnd, 0x57)
        request_close()
        wait_for(app, lambda: log.exists() and "close blocked: profile save failed" in
                 log.read_text(encoding="utf-8", errors="replace"), "Failed save did not block close")
        assert is_window(hwnd) and app.poll() is None, "Window closed despite failed save"
        assert profile.read_bytes() == old_bytes, "Failed commit changed the saved snapshot"
        assert close_handle(lock)
        lock = None
        request_close()
        assert app.wait(timeout=18) == 0, "Retry did not close successfully"
        pages = saved()["windows"]
        if mode == "caption":
            assert tab_urls(pages[0]["tabs"]) == tab_urls(expected), "Retry lost the original tab"
        else:
            assert pages == [], "Retry resurrected the explicitly closed tab"
        assert legacy.read_bytes() == legacy_bytes
        print(f"PASS: {mode} blocks failed final save, preserves bytes, and closes after retry", flush=True)
    finally:
        if lock is not None:
            close_handle(lock)
        if app.poll() is None:
            sp.run(["taskkill.exe", "/T", "/F", "/PID", str(app.pid)], timeout=10, check=False)
            app.wait(timeout=5)

check_write_retry("caption")
check_write_retry("keyboard")
