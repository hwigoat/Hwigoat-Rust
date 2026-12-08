"""Native click and page continuity on the real installed WebView2 browser."""
import ctypes as C
from ctypes import wintypes as W
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import threading
import time

exe, profile, support = (Path(arg).resolve(strict=True) for arg in sys.argv[1:4])
sys.path.insert(0, str(support))
from compare import Windows, bind
w = Windows()
u = C.WinDLL('user32')
to_screen = bind(u, 'ClientToScreen', W.BOOL, W.HWND, C.POINTER(W.POINT))
dpi = bind(u, 'GetDpiForWindow', C.c_uint, W.HWND)
cursor = bind(u, 'SetCursorPos', W.BOOL, C.c_int, C.c_int)
mouse = bind(u, 'mouse_event', None, W.DWORD, W.DWORD, W.DWORD, W.DWORD, C.c_size_t)
samples = []
body = b"""<!doctype html><meta charset=utf-8><title>Popup continuity fixture</title>
<style>html,body{margin:0;background:#278040;width:100%;height:100%}</style>
<script>
const token=Math.random().toString(36).slice(2);
let clicks=0, measured=0, resizes=0;
window.addEventListener('resize',()=>resizes++);
document.addEventListener('click',()=>clicks++);
setInterval(()=>fetch('/sample',{method:'POST',body:JSON.stringify({token,clicks,resizes,h:innerHeight,w:innerWidth,n:++measured})}).catch(()=>{}),120);
</script>"""

class Fixture(BaseHTTPRequestHandler):
    def log_message(self,*args):
        pass
    def do_GET(self):
        if self.path!='/':
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header('Content-Type','text/html; charset=utf-8')
        self.send_header('Content-Length',str(len(body)))
        self.end_headers()
        self.wfile.write(body)
    def do_POST(self):
        n=int(self.headers.get('Content-Length',0))
        if self.path!='/sample' or not 0<n<300:
            self.send_error(400)
            return
        samples.append(json.loads(self.rfile.read(n)))
        self.send_response(204)
        self.end_headers()

def until(predicate, message, seconds=15):
    limit=time.monotonic()+seconds
    while time.monotonic()<limit:
        if predicate():
            return
        time.sleep(.07)
    raise AssertionError(message)

with ThreadingHTTPServer(('127.0.0.2',0),Fixture) as server:
    worker=threading.Thread(target=server.serve_forever,daemon=True)
    worker.start()
    prefs=json.loads(profile.read_text(encoding='utf-8'))
    fixture={'url':f'http://127.0.0.2:{server.server_port}/','title':'Popup fixture'}
    prefs.update(auto_update=False,light=False,shortcuts=[],tabs=[fixture],active=0,windows=[{'tabs':[fixture],'active':0}])
    profile.write_text(json.dumps(prefs),encoding='utf-8')
    env={k:v for k,v in os.environ.items() if not k.upper().startswith('HWIGOAT_')}
    app=sp.Popen([str(exe)],cwd=exe.parent,env=env)
    try:
        hwnd=w.get_window(app)
        w.focus(hwnd,app)
        until(lambda:len(samples)>=4,'The real patched browser did not render the local page')
        box=W.RECT()
        assert w.rect(hwnd,C.byref(box))
        origin=W.POINT(0,0)
        assert to_screen(hwnd,C.byref(origin))
        scale=dpi(hwnd)/96
        baseline=samples[-1].copy()
        right=origin.x+round(baseline['w']*scale)
        def point(x,y,from_right=False):
            return ((right if from_right else origin.x)+round(x*scale),origin.y+round(y*scale))
        def colors(points):
            dc=w.dc(None)
            assert dc
            try:
                return [w.pixel(dc,*xy) for xy in points]
            finally:
                w.release_dc(None,dc)
        def click(xy):
            assert w.foreground()==hwnd and cursor(*xy)
            mouse(2,0,0,0,0)
            mouse(4,0,0,0,0)
        green=0x408027
        points=[point(48,150),point(-25,152,True),point(-33,210,True)]
        until(lambda:colors(points)==[green]*3,'Initial page is not painted across the viewport')
        click(point(-62,62,True))
        until(lambda:colors(points)[0]==green and all(c!=green for c in colors(points)[1:]),
              'Native download click did not paint a limited popup overlay')
        until(lambda:samples[-1]['n']>=baseline['n']+8,'Underlying page stopped producing samples')
        def verify_samples():
            assert all((s['token'],s['w'],s['h'],s['resizes'])==
                       (baseline['token'],baseline['w'],baseline['h'],baseline['resizes'])
                       for s in samples if s['n']>=baseline['n']), 'Popup navigated or resized the active website'
        verify_samples()
        click(points[0])
        until(lambda:samples[-1]['clicks']>baseline['clicks'],'Popup intercepted an outside content click')
        until(lambda:colors(points)==[green]*3,'Outside click did not close the popup')
        verify_samples()
        print('PASS: actual download toolbar click overlays the same WebView2 page; page bounds, session, and outside clicks preserved.')
        assert w.message(hwnd,0x0010,0,0) and app.wait(timeout=15)==0
    finally:
        if app.poll() is None:
            sp.run(['taskkill.exe','/T','/F','/PID',str(app.pid)],check=False,timeout=10)
            app.wait(timeout=5)
        server.shutdown()
        worker.join(timeout=5)
