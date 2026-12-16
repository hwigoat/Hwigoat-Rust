"""Test the packaged CEF bootstrap on an isolated, interactive Windows runner."""
import ctypes as c
from ctypes import wintypes as w
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from threading import Event, Thread
import time

exe = Path(sys.argv[1]).resolve(strict=True)
user32 = c.WinDLL("user32", use_last_error=True)
enum_cb = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
user32.EnumWindows.argtypes = [enum_cb, w.LPARAM]
user32.GetWindowThreadProcessId.argtypes = [w.HWND, c.POINTER(w.DWORD)]
user32.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, c.c_int]
user32.IsWindowVisible.argtypes = [w.HWND]
user32.IsIconic.argtypes = [w.HWND]
user32.ShowWindowAsync.argtypes = [w.HWND, c.c_int]
user32.SendMessageTimeoutW.argtypes = [
    w.HWND, w.UINT, w.WPARAM, w.LPARAM, w.UINT, w.UINT, c.POINTER(c.c_size_t)
]
user32.SendMessageTimeoutW.restype = c.c_ssize_t

def windows(pid):
    result = []

    @enum_cb
    def visit(hwnd, _):
        owner = w.DWORD()
        user32.GetWindowThreadProcessId(hwnd, c.byref(owner))
        title = c.create_unicode_buffer(512)
        user32.GetWindowTextW(hwnd, title, len(title))
        if owner.value == pid and user32.IsWindowVisible(hwnd) and title.value:
            result.append((hwnd, title.value))
        return True

    user32.EnumWindows(visit, 0)
    return result

def wait_for(predicate, what, timeout=35):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        result = predicate()
        if result:
            return result
        time.sleep(0.08)
    raise RuntimeError(f"Timed out waiting for {what}")

def has_window_icon(hwnd):
    # A generic class icon does not qualify; these are HWND-specific icons.
    for kind in (0, 1, 2):
        handle = c.c_size_t()
        if user32.SendMessageTimeoutW(hwnd, 0x007F, kind, 0, 2, 500, c.byref(handle)) and handle.value:
            return True
    return False

warm_loaded = Event()

class Fixture(BaseHTTPRequestHandler):
    def do_GET(self):
        name = {"/": "main", "/detached": "detached", "/warm": "warm"}.get(self.path, "other")
        body = f"<!doctype html><title>CEF {name} fixture</title><p>Local fixture</p>".encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)
        if name == "warm":
            warm_loaded.set()

    def log_message(self, *_):
        pass

# 127.0.0.2 is loopback and passes the existing restoration policy, which
# deliberately does not persist localhost or 127.0.0.1 fixture URLs.
with ThreadingHTTPServer(("127.0.0.2", 0), Fixture) as server, tempfile.TemporaryDirectory() as temp:
    server.daemon_threads = True
    Thread(target=server.serve_forever, daemon=True).start()
    base = f"http://127.0.0.2:{server.server_port}"
    root = Path(temp)
    trace = root / "cef-relaunch.log"
    profile = root / "HwigoatRust-Cef-Beta3"
    profile.mkdir()
    (profile / "browser.json").write_text(json.dumps({
        "cef_restore_tabs": True,
        "windows": [
            {"tabs": [{"url": f"{base}/", "title": "main"}], "active": 0},
            {"tabs": [{"url": f"{base}/detached", "title": "detached"}], "active": 0},
        ],
    }), encoding="utf-8")
    env = dict(os.environ, LOCALAPPDATA=str(root), HWIGOAT_CHROME_DIAGNOSTICS=str(trace))
    procs = []

    def start(*args):
        proc = subprocess.Popen([str(exe), *args], cwd=exe.parent, env=env)
        procs.append(proc)
        return proc

    def read_trace():
        return trace.read_text(encoding="utf-8", errors="replace") if trace.exists() else ""

    try:
        cold = [start() for _ in range(4)]

        def winner():
            return next((p for p in cold if p.poll() is None and len(windows(p.pid)) == 2), None)

        primary = wait_for(winner, "one browser process owning both restored windows")
        for p in cold:
            if p is not primary:
                assert p.wait(timeout=15) == 0, "CEF singleton relaunch did not exit normally"
        marker = "cef: normal relaunch handled by existing window"
        wait_for(lambda: read_trace().count(marker) == 3, "all three cold relaunch notifications")
        owned = windows(primary.pid)
        assert len(owned) == 2, f"Unexpected additional windows: {owned}"
        assert all(has_window_icon(hwnd) for hwnd, _ in owned), "Missing application icons"
        main = next(hwnd for hwnd, title in owned if "Hwigoat The Next" in title)
        user32.ShowWindowAsync(main, 6)  # SW_MINIMIZE
        wait_for(lambda: user32.IsIconic(main), "minimized main window")
        warm = start(f"--url={base}/warm")
        assert warm.wait(timeout=15) == 0, "Warm relaunch did not exit normally"
        wait_for(lambda: not user32.IsIconic(main), "main window restoration")
        wait_for(warm_loaded.is_set, "real HTTP request for the relaunched explicit URL")
        assert len(windows(primary.pid)) == 2, "Explicit URL produced a competing browser window"
        assert primary.poll() is None, "Primary exited during relaunch"
        print("CEF: 4 cold launches, 1 owning process, 2 restored HWNDs with icons; warm URL loaded and window restored.")
    finally:
        # Only processes and profile started by this isolated test.
        for p in procs:
            if p.poll() is None:
                subprocess.run(["taskkill", "/F", "/T", "/PID", str(p.pid)],
                               check=False, capture_output=True, timeout=10)
        server.shutdown()
