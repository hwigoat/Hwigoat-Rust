"""Validate ordinary/private contexts in the actual installed Windows shell."""
import ctypes as C
from ctypes import wintypes as W
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
from queue import Queue, Empty
import subprocess as sp
import sys
import threading
import time

root = Path(sys.argv[1]).resolve(strict=True)
sys.path.insert(0, str(Path(sys.argv[2]).resolve(strict=True)))
from compare import Windows, bind

exe = (root / "Programs/Hwigoat Rust/cef-engines/1.3.0/HwigoatRustCef.exe").resolve(strict=True)
profile = root / "HwigoatRust-Cef/browser.json"
legacy = root / "HwigoatRust/session.json"
legacy_bytes = legacy.read_bytes()
snapshot = json.loads(profile.read_text(encoding="utf-8"))
snapshot.update(cef_restore_tabs=True, windows=[], tabs=[], active=0)
profile.write_text(json.dumps(snapshot), encoding="utf-8")

routes = {"ordinary": ("A", "set"), "ordinary-check": ("A", "read"),
          "isolated": ("B", "set"), "isolated-check": ("B", "read"), "isolated-fresh": ("C", "read")}
reports = Queue()

class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        name = self.path.lstrip("/")
        if name not in routes:
            self.send_error(404)
            return
        value, action = routes[name]
        body = f"""<!doctype html><meta charset=utf-8><title>Local storage fixture: {name}</title>
<p>Local Windows privacy fixture</p><script>
const before=[document.cookie,localStorage.getItem('fixture')];
if({json.dumps(action)}==='set'){{
    document.cookie='fixture='+{json.dumps(value)}+'; Max-Age=3600; Path=/; SameSite=Lax';
    localStorage.setItem('fixture',{json.dumps(value)});
}}
const after=[document.cookie,localStorage.getItem('fixture')];
fetch('/report/{name}',{{method:'POST',headers:{{'Content-Type':'application/json'}},
    cache:'no-store',body:JSON.stringify({{before,after}})}});
</script>""".encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        name = self.path.removeprefix("/report/")
        size = int(self.headers.get("Content-Length", "0"))
        if name not in routes or not (0 < size <= 1024):
            self.send_error(400)
            return
        report = json.loads(self.rfile.read(size))
        reports.put((name, self.headers.get("Cookie", ""), report))
        self.send_response(204)
        self.end_headers()

def expect(name, before, after):
    def pair(value):
        return [f"fixture={value}", value] if value is not None else ["", None]
    try:
        visited, cookie, report = reports.get(timeout=20)
    except Empty:
        raise RuntimeError(f"No report from local browser for {name}") from None
    expected = {"before": pair(before), "after": pair(after)}
    assert (visited, cookie, report) == (name, pair(after)[0], expected), (visited, cookie, report, expected)

wid = Windows()
u = C.WinDLL("user32", use_last_error=True)
window_title = bind(u, "GetWindowTextW", C.c_int, W.HWND, W.LPWSTR, C.c_int)

@contextmanager
def browser():
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("HWIGOAT_")}
    env["LOCALAPPDATA"] = str(root)
    app = sp.Popen([str(exe)], cwd=exe.parent, env=env)
    hwnd = None
    try:
        hwnd = wid.get_window(app)
        wid.focus(hwnd, app)
        deadline = time.monotonic() + 20
        while app.poll() is None and time.monotonic() < deadline:
            title = C.create_unicode_buffer(512)
            window_title(hwnd, title, len(title))
            if title.value.endswith("CEF UI ready"):
                break
            time.sleep(0.075)
        else:
            raise RuntimeError("Installed shell did not become ready")
        yield hwnd
        assert wid.message(hwnd, 0x0010, 0, 0) and app.wait(timeout=15) == 0
    finally:
        if app.poll() is None:
            if hwnd:
                wid.message(hwnd, 0x0010, 0, 0)
            try:
                app.wait(timeout=5)
            except sp.TimeoutExpired:
                sp.run(["taskkill.exe", "/T", "/F", "/PID", str(app.pid)], timeout=10, check=False)
                app.wait(timeout=5)

def new_private(hwnd):
    assert wid.foreground() == hwnd
    wid.keys((0x11,0,0),(0x10,0,0),(0x4E,0,0),(0x4E,0,2),(0x10,0,2),(0x11,0,2))
    time.sleep(0.55)

# Only loopback traffic. This address is distinct from the app's special
# 127.0.0.1 fixture/history exclusion. Require ordinary history as a
# positive control; do not pass if both contexts are silently excluded.
with ThreadingHTTPServer(("127.0.0.2", 0), Handler) as server:
    worker = threading.Thread(target=server.serve_forever, daemon=True)
    worker.start()
    origin = f"http://127.0.0.2:{server.server_port}/"
    try:
        with browser() as hwnd:
            wid.navigate(hwnd,origin+"ordinary")
            expect("ordinary", None, "A")
            new_private(hwnd)
            wid.navigate(hwnd,origin+"isolated")
            expect("isolated", None, "B")
            wid.navigate(hwnd,origin+"isolated-check")
            expect("isolated-check", "B", "B")
            wid.ctrl(hwnd,0x57)
            time.sleep(0.45)
            wid.navigate(hwnd,origin+"ordinary-check")
            expect("ordinary-check", "A", "A")
            new_private(hwnd)
            wid.navigate(hwnd,origin+"isolated-fresh")
            expect("isolated-fresh", None, None)
            # Quit while this private tab is selected; it still must not restore.
        saved = json.loads(profile.read_text(encoding="utf-8"))
        visited = {row["url"] for row in saved["history"]}
        open_tabs = [row["url"] for win in saved["windows"] for row in win["tabs"]]
        assert {origin+"ordinary", origin+"ordinary-check"} <= visited, "ordinary history missing positive control"
        assert open_tabs == [origin+"ordinary-check"], open_tabs
        assert all(origin+name not in visited for name in ("isolated","isolated-check","isolated-fresh"))
        assert saved["bookmarks"] == snapshot["bookmarks"] and legacy.read_bytes() == legacy_bytes
        with browser():
            expect("ordinary-check", "A", "A")
        print("PASS: installed private tabs isolate cookies and localStorage, leave no history or restored tab, and do not change the ordinary profile on restart.", flush=True)
    finally:
        server.shutdown()
        worker.join(timeout=5)
