"""Real installed WebView2: engine supplies decoded PNG; workflow status arrives from real run summaries."""
import base64
import ctypes as C
from ctypes import wintypes as W
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import os
from pathlib import Path
import subprocess as sp
import sys
import threading
import time
from PIL import Image

exe, support = (Path(p).resolve(strict=True) for p in sys.argv[1:])
sys.path.insert(0,str(support))
from compare import Windows, bind

image=BytesIO()
Image.new("RGBA",(32,32),(242,35,200,255)).save(image,format="PNG")
png=image.getvalue()
class Fixture(BaseHTTPRequestHandler):
    def log_message(self,*a): pass
    def do_GET(self):
        if self.path in ("/icon.png","/favicon.ico"):
            kind,data="image/png",png
        else:
            kind,data="text/html; charset=utf-8",b'<!doctype html><title>Site icon fixture</title><link rel="icon" type="image/png" href="/icon.png"><p>content page</p>'
        self.send_response(200);self.send_header("Content-Type",kind);self.send_header("Content-Length",str(len(data)))
        self.end_headers();self.wfile.write(data)
def wait(app, pred, text, seconds=30):
    end=time.monotonic()+seconds
    while app.poll() is None and time.monotonic()<end:
        if pred(): return
        time.sleep(.15)
    raise RuntimeError(text)
windows=Windows()
u=C.WinDLL("user32")
client=bind(u,"ClientToScreen",W.BOOL,W.HWND,C.POINTER(W.POINT))
dpi=bind(u,"GetDpiForWindow",W.UINT,W.HWND)
with ThreadingHTTPServer(("127.0.0.2",0),Fixture) as server:
    threading.Thread(target=server.serve_forever,daemon=True).start()
    log=Path(os.environ["LOCALAPPDATA"])/"125c-visual.txt"
    log.unlink(missing_ok=True)
    env=os.environ.copy()
    env["HWIGOAT_125C_VISUAL_DIAGNOSTICS"]=str(log)
    app=sp.Popen([str(exe)],cwd=exe.parent,env=env)
    try:
        hwnd=windows.get_window(app)
        windows.focus(hwnd,app)
        time.sleep(2.0)
        windows.navigate(hwnd,f"http://127.0.0.2:{server.server_port}/")
        def rows():return log.read_text(encoding="utf-8",errors="replace").splitlines() if log.exists() else []
        def painted():
            p=W.POINT()
            assert client(hwnd,C.byref(p))
            s=dpi(hwnd)/96
            dc=windows.dc(None)
            assert dc
            try:
                count=0
                for x in range(7,90,2):
                    for y in range(6,36,2):
                        if windows.pixel(dc,p.x+round(x*s),p.y+round(y*s))==0xc823f2:count+=1
                return count>=6
            finally: windows.release_dc(None,dc)
        wait(app,painted,"The actual native tab did not paint the site-provided magenta favicon")
        print("PASS: real Windows tab painted the site's decoded PNG, not a generic glyph",flush=True)
        for run,status in ((48058641417,"success"),(48056877766,"failure")):
            prior=len(rows())
            windows.navigate(hwnd,f"https://github.com/hwigoat/Hwigoat-Rust/actions/runs/{run}")
            wait(app,lambda:any(r.endswith("workflow="+status) for r in rows()[prior:]),
                 f"Real GitHub run summary {run} did not yield {status}",55)
        print("PASS: exact public GitHub success and failure were read through the real WebView2 run pages",flush=True)
        assert windows.message(hwnd,0x0010,0,0) and app.wait(timeout=15)==0
    except Exception:
        print(log.read_text(encoding="utf-8",errors="replace")[-4000:] if log.exists() else "No status callbacks",flush=True)
        raise
    finally:
        if app.poll() is None:
            sp.run(["taskkill.exe","/T","/F","/PID",str(app.pid)],timeout=10,check=False)
            app.wait(timeout=5)
