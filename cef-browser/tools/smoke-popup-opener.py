"""Synthetic popup-opener compatibility test: no accounts or credentials."""
import argparse
import ctypes as C
from ctypes import wintypes as W
import os
from pathlib import Path
import subprocess as SP
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

STYLE = "<!doctype html><meta charset=utf-8><style>body{margin:0;display:grid;place-items:center;height:100vh;background:#14243c}button{width:520px;height:240px;font:24px sans-serif}</style>"
HTML = {
    "/start": STYLE + """<button onclick="location.href='/returned'">Same-tab control</button>
<script>requestAnimationFrame(()=>fetch('/start-ready',{method:'POST'}))</script>""",
    "/returned": STYLE + """<button onclick="window.open('/dialog','hwigoat-test','width=540,height=420')">Open test dialog</button>
<script>
window.addEventListener('message', event => {
    if (event.origin===location.origin && event.data==='fixture-complete')
        fetch('/popup-complete',{method:'POST'});
});
requestAnimationFrame(()=>fetch('/return-ready',{method:'POST'}));
</script>""",
    "/dialog": STYLE + """<p>Synthetic dialog</p><script>
if (window.opener) {
    window.opener.postMessage('fixture-complete', location.origin);
    window.close();
} else {
    fetch('/popup-no-opener',{method:'POST'});
}
</script>""",
}
SIGNALS = {"/start-ready", "/return-ready", "/popup-complete", "/popup-no-opener"}

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path not in HTML:
            self.send_error(404)
            return
        body = HTML[self.path].encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)
        if self.path == "/dialog":
            self.server.events["dialog"].set()

    def do_POST(self):
        if self.path not in SIGNALS:
            self.send_error(404)
            return
        self.send_response(204)
        self.end_headers()
        self.server.events[self.path].set()

def wait_shell(win, hwnd, app):
    user = C.WinDLL("user32")
    user.GetWindowTextW.argtypes = [W.HWND, W.LPWSTR, C.c_int]
    deadline = time.monotonic() + 25
    while app.poll() is None and time.monotonic() < deadline:
        title = C.create_unicode_buffer(512)
        user.GetWindowTextW(hwnd, title, len(title))
        if title.value.endswith("CEF UI ready"):
            return
        time.sleep(.075)
    raise RuntimeError("Ordinary integrated shell did not become ready")

def click_center(win, hwnd, input_type):
    if win.foreground() != hwnd:
        raise RuntimeError("Browser lost foreground before actual mouse input")
    rect = W.RECT()
    if not win.rect(hwnd, C.byref(rect)):
        raise RuntimeError("Cannot read browser window bounds")
    cursor = C.WinDLL("user32").SetCursorPos
    cursor.argtypes = [C.c_int, C.c_int]
    if not cursor((rect.left + rect.right)//2, (rect.top + rect.bottom)//2):
        raise RuntimeError("Cannot set browser mouse position")
    time.sleep(.12)
    if win.foreground() != hwnd:
        raise RuntimeError("Browser lost foreground before button press")
    events = (input_type * 2)()
    events[0].payload.mouse.flags, events[1].payload.mouse.flags = 2, 4
    if win.input(len(events), events, C.sizeof(input_type)) != len(events):
        raise RuntimeError("SendInput rejected synthetic click")

def main():
    p = argparse.ArgumentParser()
    p.add_argument("browser", type=Path)
    p.add_argument("tools", type=Path)
    p.add_argument("--expect", choices=("preserved", "lost"), default="preserved")
    args = p.parse_args()
    exe = args.browser.resolve(strict=True)
    sys.path.insert(0, str(args.tools.resolve(strict=True)))
    from compare import Input, Windows
    win = Windows()
    with tempfile.TemporaryDirectory(prefix="hwigoat-popup-test-") as tmp, ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.events = {p:threading.Event() for p in SIGNALS|{"dialog"}}
        threading.Thread(target=server.serve_forever, daemon=True).start()
        env = {k:v for k,v in os.environ.items() if not k.upper().startswith("HWIGOAT_")}
        env["LOCALAPPDATA"] = tmp
        app = SP.Popen([str(exe), f"--url=http://127.0.0.1:{server.server_port}/start"], cwd=exe.parent, env=env)
        hwnd = None
        try:
            hwnd = win.get_window(app)
            win.focus(hwnd, app)
            wait_shell(win, hwnd, app)
            if not server.events["/start-ready"].wait(10):
                raise SystemExit("Main test page not ready")
            click_center(win, hwnd, Input)
            if not server.events["/return-ready"].wait(10):
                raise SystemExit("Same-tab redirect not observed")
            print("Same-tab control passed.", flush=True)
            click_center(win, hwnd, Input)
            if not server.events["dialog"].wait(10):
                raise SystemExit("Target dialog never loaded")
            event= "/popup-complete" if args.expect=="preserved" else "/popup-no-opener"
            contrary= "/popup-no-opener" if args.expect=="preserved" else "/popup-complete"
            if not server.events[event].wait(8) or server.events[contrary].is_set():
                raise SystemExit("Unexpected opener outcome: "+args.expect)
            print("Observed opener outcome: "+args.expect, flush=True)
        finally:
            if app.poll() is None and hwnd is not None:
                win.message(hwnd, 0x0010, 0, 0)
            try:
                app.wait(timeout=10)
            except SP.TimeoutExpired:
                SP.run(["taskkill.exe","/T","/F","/PID",str(app.pid)], check=False,timeout=10)
                app.wait(timeout=5)
            server.shutdown()

if __name__ == "__main__":
    main()
