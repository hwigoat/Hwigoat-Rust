"""Verify physical tab recovery in an isolated Windows installed-mode browser."""
import ctypes as C
from ctypes import wintypes as W
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import shutil
import subprocess as sp
import sys
import tempfile
import threading
import time

bundle, support = (Path(p).resolve(strict=True) for p in sys.argv[1:])
sys.path.insert(0, str(support))
from compare import Windows, bind


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        if self.path == "/private":
            self.server.private_loaded.set()
        if self.path == "/focused":
            self.server.focused.set()
        body = b"""<!doctype html><title>Recovery fixture</title>
<input id="editor" autofocus aria-label="Test editor">
<script>editor.addEventListener('input',()=>fetch('/focused'));</script>"""
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


def wait(app, condition, message, seconds=20):
    until = time.monotonic() + seconds
    while app.poll() is None and time.monotonic() < until:
        if condition():
            return
        time.sleep(0.09)
    raise RuntimeError(message + "; browser exit=" + str(app.poll()))


wid = Windows()
title_text = bind(C.WinDLL("user32"), "GetWindowTextW", C.c_int, W.HWND, W.LPWSTR, C.c_int)

def chrome_ready(hwnd):
    value = C.create_unicode_buffer(512)
    title_text(hwnd, value, len(value))
    return value.value.endswith("CEF UI ready")

with tempfile.TemporaryDirectory(prefix="hwigoat-recovery-") as tmp, ThreadingHTTPServer(("127.0.0.2", 0), Fixture) as server:
    server.focused = threading.Event()
    server.private_loaded = threading.Event()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    root = Path(tmp)
    install = root / "Programs/Hwigoat Rust/cef-engines/1.3.0"
    shutil.copytree(bundle, install)
    exe = install / "HwigoatRustCef.exe"
    profile = root / "HwigoatRust-Cef/browser.json"
    profile.parent.mkdir()
    profile.write_text('{"auto_update":false,"cef_restore_tabs":true}', encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("HWIGOAT_")}
    trace = root / "chrome.log"
    env.update(LOCALAPPDATA=tmp, HWIGOAT_CHROME_DIAGNOSTICS=str(trace))
    app = sp.Popen([str(exe)], cwd=install, env=env)

    def urls():
        try:
            return [t["url"] for w in json.loads(profile.read_text(encoding="utf-8")).get("windows", []) for t in w["tabs"]]
        except (OSError, json.JSONDecodeError):
            return []

    def settle_tab_transition():
        # The native omnibox and the trusted chrome update asynchronously
        # after a tab switch. Do not type into an address field still being
        # restored by that transition.
        time.sleep(1.0)

    def chord(key):
        assert wid.foreground() == hwnd
        wid.keys((0x11, 0, 0), (0x10, 0, 0), (key, 0, 0), (key, 0, 2), (0x10, 0, 2), (0x11, 0, 2))

    a, b, private = (f"http://127.0.0.2:{server.server_port}/{path}" for path in ("one", "two", "private"))
    try:
        hwnd = wid.get_window(app)
        wid.focus(hwnd, app)
        wait(app, lambda: chrome_ready(hwnd), "Chrome did not render")
        wid.navigate(hwnd, a)
        wait(app, lambda: urls() == [a], "Normal first tab was not saved")
        wid.ctrl(hwnd, 0x54)
        settle_tab_transition()
        wid.navigate(hwnd, b)
        wait(app, lambda: urls() == [a, b], "Ctrl+T did not add exactly one normal tab")
        wid.ctrl(hwnd, 0x57)
        wait(app, lambda: urls() == [a], "Ctrl+W did not close the active tab")
        settle_tab_transition()
        wid.keys((0x58, 0, 0), (0x58, 0, 2))  # Prove the ordinary webpage actually owns focus.
        wait(app, server.focused.is_set, "Physical key did not reach the webpage editor")
        chord(0x54)
        wait(app, lambda: urls() == [a, b], "Physical Ctrl+Shift+T from the page did not reopen exactly one tab")

        wid.ctrl(hwnd, 0x57)
        wait(app, lambda: urls() == [a], "Could not close recovered tab")
        chord(0x4E)  # Ctrl+Shift+N opens a private tab; Ctrl+Shift+P is PiP.
        settle_tab_transition()
        wid.navigate(hwnd, private)
        wait(app, server.private_loaded.is_set, "Private tab did not load the fixture")
        assert urls() == [a], "Private fixture appeared in normal profile"
        chord(0x54)
        time.sleep(0.4)
        assert urls() == [a], "Recovery in private mode wrote to the normal profile"
        wid.ctrl(hwnd, 0x57)
        settle_tab_transition()
        wid.ctrl(hwnd, 0x4c)
        time.sleep(0.2)
        chord(0x54)
        wait(app, lambda: urls() == [a, b], "Omnibox recovery lost the normal entry or exposed a private one")

        wid.ctrl(hwnd, 0x57)
        wait(app, lambda: urls() == [a], "Expected one tab remaining")
        wid.ctrl(hwnd, 0x57)
        assert app.wait(timeout=15) == 0, "Closing the last tab no longer exits cleanly"
        print("PASS: normal page focus, omnibox, private exclusion, and last-tab exit", flush=True)
    except Exception:
        print("Saved fixture URLs:", urls(), flush=True)
        if trace.exists():
            print(trace.read_text(encoding="utf-8", errors="replace")[-7000:], flush=True)
        raise
    finally:
        if app.poll() is None:
            sp.run(["taskkill.exe", "/F", "/T", "/PID", str(app.pid)], check=False, timeout=10)
            app.wait(timeout=5)
