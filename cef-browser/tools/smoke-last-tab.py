"""Compare closing a tab and closing the window in the installed CEF shell."""
import ctypes as C
from ctypes import wintypes as W
import json
import os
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
client_to_screen = bind(u, "ClientToScreen", W.BOOL, W.HWND, C.POINTER(W.POINT))
window_from_point = bind(u, "WindowFromPoint", W.HWND, W.POINT)
set_cursor = bind(u, "SetCursorPos", W.BOOL, C.c_int, C.c_int)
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

def click_first_close(hwnd, app):
    # Within the first tab's 22 CSS px close button at the runner's
    # normal-window width; ClientToScreen accounts for the native frame.
    dpi = get_dpi(hwnd)
    assert dpi > 0
    point = W.POINT(round(150 * dpi / 96), round(22 * dpi / 96))
    assert client_to_screen(hwnd, C.byref(point))
    target = window_from_point(point)
    pid = W.DWORD()
    wid.pid(target, C.byref(pid))
    assert target and pid.value == app.pid and wid.foreground() == hwnd
    assert set_cursor(point.x, point.y)
    time.sleep(0.1)
    events = (Input * 2)()
    for event, flags in zip(events, (0x0002, 0x0004)):
        event.kind = 0
        event.payload.mouse.flags = flags
    assert wid.input(2, events, C.sizeof(Input)) == 2

def tab_urls(tabs):
    return [item["url"] for item in tabs]

def check_mode(mode, tab_count):
    expected = seed(tab_count)
    log = root / f"last-tab-{mode}.log"
    log.unlink(missing_ok=True)
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("HWIGOAT_")}
    env["LOCALAPPDATA"] = str(root)
    env["HWIGOAT_CHROME_DIAGNOSTICS"] = str(log)
    app = sp.Popen([str(exe)], cwd=exe.parent, env=env)
    hwnd = None
    try:
        hwnd = wid.get_window(app)
        wid.focus(hwnd, app)
        wait_for(app, lambda: ready(hwnd), "Installed chrome did not acknowledge render")
        if mode == "caption":
            assert wid.message(hwnd, 0x0010, 0, 0)
        elif mode == "click":
            click_first_close(hwnd, app)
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
