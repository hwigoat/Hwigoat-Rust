"""Windows desktop input: the recent download popup must not resize a real page."""
import ctypes as C
from ctypes import wintypes as W
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import subprocess as sp
import sys
import tempfile
import threading
import time

sys.path.insert(0, str(Path(sys.argv[2]).resolve(strict=True)))
from compare import Input, Windows, bind
exe = Path(sys.argv[1]).resolve(strict=True)
wid = Windows()
u = C.WinDLL("user32", use_last_error=True)
cursor = bind(u, "SetCursorPos", W.BOOL, C.c_int, C.c_int)
coordinates = bind(u, "ClientToScreen", W.BOOL, W.HWND, C.POINTER(W.POINT))
dpi_for = bind(u, "GetDpiForWindow", W.UINT, W.HWND)
title = bind(u, "GetWindowTextW", C.c_int, W.HWND, W.LPWSTR, C.c_int)
samples = []
page = b"""<!doctype html><meta charset=utf-8><title>Recent overlay fixture</title>
<style>body{min-height:1800px} input,button{position:fixed;left:16px;top:52px}
button{top:100px;width:140px;height:54px} </style>
<input value=unsaved-draft><button onclick="clicks++">Outside target</button>
<script>
const nonce=Math.random().toString(36);
let clicks=0,resizes=0; addEventListener('resize',()=>resizes++);
scrollTo(0,400);
let send=()=>fetch('/report',{method:'POST',body:JSON.stringify({
  nonce,resizes,w:innerWidth,h:innerHeight,scroll:scrollY,
  draft:document.querySelector('input').value,clicks
})}).catch(()=>{});
setInterval(send,120);
</script>"""

class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass
    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(page)))
        self.end_headers()
        self.wfile.write(page)
    def do_POST(self):
        if self.path != "/report":
            self.send_error(404)
            return
        samples.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
        self.send_response(204)
        self.end_headers()

def wait(app, condition, failure, seconds=15):
    stop=time.monotonic()+seconds
    while app.poll() is None and time.monotonic()<stop:
        if condition():
            return
        time.sleep(.08)
    raise RuntimeError(f"{failure}; exit={app.poll()}")

def click(x,y):
    assert cursor(x,y)
    for flag in (2,4):
        ev=Input()
        ev.kind=0
        ev.payload.mouse.flags=flag
        assert wid.input(1,C.byref(ev),C.sizeof(Input))==1
        time.sleep(.08)

with tempfile.TemporaryDirectory(prefix="hg-recent-") as tmp, ThreadingHTTPServer(("127.0.0.1",0),Fixture) as server:
    worker=threading.Thread(target=server.serve_forever,daemon=True)
    worker.start()
    root=Path(tmp)
    trace=root/"chrome.log"
    env={k:v for k,v in os.environ.items() if not k.upper().startswith("HWIGOAT_")}
    env.update(LOCALAPPDATA=tmp,HWIGOAT_CHROME_DIAGNOSTICS=str(trace),HWIGOAT_TEST_RECENT_OVERLAY="1")
    app=sp.Popen([str(exe)],cwd=exe.parent,env=env)
    hwnd=None
    try:
        hwnd=wid.get_window(app)
        wid.focus(hwnd,app)
        def log():
            return trace.read_text(encoding="utf-8",errors="replace") if trace.exists() else ""
        def ready():
            b=C.create_unicode_buffer(512)
            title(hwnd,b,len(b))
            return b.value.endswith("CEF UI ready")
        wait(app,ready,"Chrome did not render")
        wid.navigate(hwnd,f"http://127.0.0.1:{server.server_port}/fixture")
        wait(app,lambda:len(samples)>=5 and samples[-1]["scroll"]==400,"Fixture did not report stable viewport")
        baseline=samples[-1]
        start=len(samples)
        get_points=lambda: re.findall(r"recent-test: x=(-?\d+) y=(-?\d+)",log())
        wait(app,get_points,"Toolbar geometry not logged")
        scale=dpi_for(hwnd)/96
        left=W.RECT()
        assert wid.rect(hwnd,C.byref(left))
        def open_popup(previous):
            dx,dy=(round(int(i)*scale) for i in get_points()[-1])
            p=W.POINT(dx,dy)
            assert coordinates(hwnd,C.byref(p))
            for x,y in dict.fromkeys([(p.x,p.y),(left.left+dx,left.top+dy)]):
                # Move off the button inside the same chrome renderer. The
                # page below the toolbar is a separate BrowserView and a
                # native popup may have intercepted its pointerleave.
                assert cursor(x-round(96*scale),y)
                time.sleep(.20)
                hover=log().count("recent-test: hovered")
                assert cursor(x,y)
                try:
                    wait(app,lambda:log().count("recent-test: hovered")>hover,"Native hover missed",1.8)
                except RuntimeError:
                    continue
                click(x,y)
                wait(app,lambda:log().count("recent-native: shown")>previous,"Native popup did not open")
                return
            raise RuntimeError("Failed to identify rendered toolbar button through actual hover")
        open_popup(0)
        wait(app,lambda:len(samples)>=start+6,"Page stopped reporting while popup open")
        hidden=log().count("recent-native: hidden")
        outside=W.POINT(round(76*scale),round(209*scale))
        assert coordinates(hwnd,C.byref(outside))
        click(outside.x,outside.y)
        wait(app,lambda:samples[-1]["clicks"]==1,"Outside click did not reach page exactly once")
        wait(app,lambda:log().count("recent-native: hidden")>hidden,"Outside click did not dismiss popup")
        open_popup(1)
        hidden=log().count("recent-native: hidden")
        wid.keys((0x1B,0,0),(0x1B,0,2))
        wait(app,lambda:log().count("recent-native: hidden")>hidden,"Escape did not dismiss popup")
        assert all(all(sample[k]==baseline[k] for k in ("nonce","resizes","w","h","scroll","draft")) for sample in samples[start:])
        assert samples[-1]["clicks"]==1
        print("PASS: real toolbar clicks; preserved viewport, scroll, draft and nonce; outside click delivered once; Escape",flush=True)
        assert wid.message(hwnd,0x0010,0,0) and app.wait(timeout=15)==0
    except Exception:
        print(log()[-10000:],flush=True)
        print("Page reports:",samples[-8:],flush=True)
        raise
    finally:
        server.shutdown()
        worker.join(timeout=3)
        if app.poll() is None:
            sp.run(["taskkill.exe","/T","/F","/PID",str(app.pid)],timeout=10,check=False)
