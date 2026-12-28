"""Native Windows UX parity on an exact published baseline and a built beta.
Only loopback synthetic pages, disposable profiles and real keyboard input.
No DevTools, production updater, accounts, user data or distribution.
"""
from collections import defaultdict
from contextlib import contextmanager
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import unquote, urlsplit
from zipfile import ZipFile
from compare import Windows

BASE_URL = "https://github.com/hwigoat/Hwigoat-Rust/releases/download/1.3.1d/Hwigoat-The-Next-1.3.1d-Windows-x64.zip"
BASE_ZIP = "363ce6681fadacd68134eb046b4802f374777161212101c4d3a321613e96097b"
BASE_EXE = "840d090291332477acd81f32c3ded09eb69922b0d3b8d7fd04ff888494403424"
COLORS = {"start": (27,90,135), "한글입력": (123,51,93), "second": (45,123,68), "private": (89,52,143)}

def digest(path):
    return sha256(path.read_bytes()).hexdigest()

def baseline(root):
    zip_path = root / "baseline.zip"
    subprocess.run(["curl.exe","--proto","=https","--proto-redir","=https","-fLsS","--max-time","90","--retry","2","-o",str(zip_path),BASE_URL],check=True,timeout=220)
    assert digest(zip_path) == BASE_ZIP
    with ZipFile(zip_path) as z:
        hits = [z.read(i) for i in z.infolist() if i.filename.lower().endswith("/hwigoat-rust.exe") or i.filename.lower()=="hwigoat-rust.exe"]
    assert len(hits)==1 and sha256(hits[0]).hexdigest()==BASE_EXE
    path=root/"baseline-1.3.1d.exe"
    path.write_bytes(hits[0])
    return path

@contextmanager
def fixture():
    visits=[]
    lock=threading.Lock()
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*_): pass
        def do_GET(self):
            key=unquote(urlsplit(self.path).path.strip("/"))
            if key not in COLORS:
                self.send_error(404); return
            with lock: visits.append((key,self.headers.get("Cookie",""),time.monotonic()))
            color=COLORS[key]
            data=(f'<!doctype html><meta charset=utf-8><title>Fixture {key}</title>'
                  f'<style>html,body{{margin:0;width:100%;height:100%;background:rgb{color}}}</style>'
                  f'<p>Fixture {key}</p>').encode()
            self.send_response(200)
            self.send_header("Content-Type","text/html; charset=utf-8")
            self.send_header("Cache-Control","no-store")
            if key=="start": self.send_header("Set-Cookie","normal=synthetic; Max-Age=3600; Path=/; HttpOnly; SameSite=Lax")
            if key=="private": self.send_header("Set-Cookie","private=synthetic; Max-Age=3600; Path=/; HttpOnly; SameSite=Lax")
            self.send_header("Content-Length",str(len(data)))
            self.end_headers()
            try: self.wfile.write(data)
            except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError): pass
    with ThreadingHTTPServer(("127.0.0.1",0),Handler) as server:
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        def hits(key,after): 
            with lock: return [v for v in visits if v[0]==key and v[2]>=after]
        try: yield f"http://127.0.0.1:{server.server_port}",hits
        finally: server.shutdown();thread.join(5)

def wait(f,app,label,seconds=30):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        if app.poll() is not None: raise RuntimeError(f"{label}: exited {app.returncode}")
        if f(): return
        time.sleep(.06)
    raise RuntimeError(f"{label}: timed out")

def chord(win,hwnd,key,*mods,extended=False):
    assert win.foreground()==hwnd
    e=1 if extended else 0
    win.keys(*[(m,0,0) for m in mods],(key,0,e),(key,0,e|2),*[(m,0,2) for m in reversed(mods)])

def trial(win,exe,profile_name,root,emit):
    with fixture() as (base,hits):
        profile=root/profile_name/"session.json"
        profile.parent.mkdir(parents=True)
        profile.write_text(json.dumps({"windows":[{"active":0,"tabs":[{"title":"Pending","url":base+"/start"}]}],
                                       "auto_update":False,"auto_release":False}),encoding="utf-8")
        env={k:v for k,v in os.environ.items() if not k.upper().startswith(("HWIGOAT_","WEBVIEW2_"))
             and not any(s in k.upper() for s in ("TOKEN","SECRET","PASSWORD","COOKIE","CREDENTIAL","AUTHORIZATION","API_KEY"))}
        env["LOCALAPPDATA"]=str(root)
        app=None;hwnd=None
        def state():
            try: return json.loads(profile.read_text(encoding="utf-8"))
            except (ValueError,OSError): return {}
        def tab_ok(key,count):
            try:
                w=state()["windows"][0];t=w["tabs"][w["active"]]
                return len(w["tabs"])==count and unquote(urlsplit(t["url"]).path)=="/"+key and t["title"]=="Fixture "+key
            except (KeyError,IndexError,TypeError,ValueError): return False
        def tab_count():
            try: return len(state()["windows"][0]["tabs"])
            except (KeyError,IndexError,TypeError): return 0
        def paint(key):
            c=win.get_color(hwnd)
            return c is not None and all(abs(a-b)<=5 for a,b in zip(c,COLORS[key]))
        def visible(key,count=None):
            return paint(key) and (count is None or tab_ok(key,count))
        def gate(name,action,check):
            t=time.monotonic()
            action()
            wait(check,app,name)
            emit(gate=name,ok=True,ms=round((time.monotonic()-t)*1000,1))
        def launch(key,count):
            nonlocal app,hwnd
            t=time.monotonic()
            app=subprocess.Popen([str(exe)],cwd=exe.parent,env=env)
            hwnd=win.get_window(app);win.focus(hwnd,app)
            wait(lambda:visible(key,count),app,"startup/raster")
            emit(gate="startup" if key=="start" else "relaunch",ok=True,ms=round((time.monotonic()-t)*1000,1))
        def close():
            assert win.message(hwnd,0x10,0,0)
            assert app.wait(timeout=30)==0
        try:
            since=time.monotonic();launch("start",1)
            assert hits("start",since), "no actual initial load"
            gate("unicode-address",lambda:win.navigate(hwnd,base+"/한글입력"),lambda:visible("한글입력",1))
            assert any("normal=synthetic" in c for _,c,_ in hits("한글입력",since))
            gate("back",lambda:chord(win,hwnd,0x25,0x12,extended=True),lambda:visible("start",1))
            gate("forward",lambda:chord(win,hwnd,0x27,0x12,extended=True),lambda:visible("한글입력",1))
            # A reload must reach the actual fixture again, not merely preserve the color.
            t=time.monotonic()
            gate("reload",lambda:win.ctrl(hwnd,0x52),lambda:bool(hits("한글입력",t)) and visible("한글입력",1))
            gate("bookmark",lambda:win.ctrl(hwnd,0x44),lambda:any(unquote(urlsplit(x["url"]).path)=="/한글입력" for x in state().get("bookmarks",[])))
            gate("new-tab",lambda:win.ctrl(hwnd,0x54),lambda:tab_count()==2)
            gate("second-address",lambda:win.navigate(hwnd,base+"/second"),lambda:visible("second",2))
            gate("switch-tab-1",lambda:win.ctrl(hwnd,0x31),lambda:visible("한글입력",2))
            gate("switch-tab-2",lambda:win.ctrl(hwnd,0x32),lambda:visible("second",2))
            gate("close-tab",lambda:win.ctrl(hwnd,0x57),lambda:visible("한글입력",1))
            gate("restore-tab",lambda:chord(win,hwnd,0x54,0x11,0x10),lambda:visible("second",2))
            # Private navigation is tested against HTTP and raster; private tabs are
            # intentionally excluded from the saved session. Never use real accounts.
            chord(win,hwnd,0x4e,0x11,0x10);time.sleep(1)
            t=time.monotonic()
            gate("private-address",lambda:win.navigate(hwnd,base+"/private"),lambda:paint("private") and bool(hits("private",t)))
            assert all("normal=synthetic" not in c for _,c,_ in hits("private",t)), "normal cookie leaked into private"
            win.ctrl(hwnd,0x44);time.sleep(.5)
            s=state()
            assert "/private" not in json.dumps(s), "private URL persisted"
            emit(gate="private-isolation",ok=True)
            gate("private-close",lambda:win.ctrl(hwnd,0x57),lambda:visible("second",2))
            close();emit(gate="normal-close",ok=True)
            t=time.monotonic();launch("second",2)
            wait(lambda:bool(hits("second",t)),app,"relaunch actual request")
            assert any("normal=synthetic" in c and "private=synthetic" not in c for _,c,_ in hits("second",t)), "cookie persistence/isolation"
            assert any(unquote(urlsplit(x["url"]).path)=="/한글입력" for x in state().get("bookmarks",[])), "bookmark lost"
            emit(gate="restart-cookie-bookmark",ok=True)
            close();emit(gate="relaunch-close",ok=True)
        finally:
            if app and app.poll() is None:
                if hwnd: win.message(hwnd,0x10,0,0)
                try: app.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    app.terminate();app.wait(timeout=8)

def main(candidate,output):
    output.mkdir(parents=True,exist_ok=True)
    rows=[]
    def record(**row):
        rows.append(row)
        line=json.dumps(row,ensure_ascii=True)
        print("UX_RESULT "+line,flush=True)
        with (output/"ux.jsonl").open("a",encoding="utf-8") as f:f.write(line+"\n")
    win=Windows()
    with tempfile.TemporaryDirectory(prefix="hwigoat-ux-parity-",ignore_cleanup_errors=True) as tmp:
        root=Path(tmp);base=baseline(root)
        record(gate="provenance",baseline_sha=BASE_EXE,candidate_sha=digest(candidate),runtime_engine="WebView2 in both; not Servo")
        lanes=[("1.3.1d",base,"HwigoatTheNext131WebView2"),("1.3.2-beta",candidate,"HwigoatTheNext132PublicBeta")]
        for n in range(1,4):
            for label,exe,profile in (lanes if n%2 else list(reversed(lanes))):
                folder=root/f"{label}-{n}";folder.mkdir()
                try:
                    trial(win,exe,profile,folder,lambda **r:record(lane=label,repeat=n,**r))
                    record(lane=label,repeat=n,gate="trial-complete",ok=True)
                except Exception as exc:
                    record(lane=label,repeat=n,gate="trial-failed",ok=False,reason=f"{type(exc).__name__}: {exc}")
                time.sleep(2)
        assert digest(base)==BASE_EXE
    counts={label:sum(r.get("lane")==label and r.get("gate")=="trial-complete" for r in rows) for label,_,_ in lanes}
    timing=defaultdict(lambda:defaultdict(list))
    for r in rows:
        if r.get("ok") and "ms" in r:timing[r["gate"]][r["lane"]].append(r["ms"])
    medians={gate:{label:round(statistics.median(v),1) for label,v in group.items()} for gate,group in timing.items() if all(len(group.get(lane,[]))==3 for lane in counts)}
    record(gate="summary",completed=counts,paired_median_ms=medians,valid_full_comparison=all(n==3 for n in counts.values()))
    assert all(n==3 for n in counts.values()),"Native UX parity incomplete or failed; inspect per-lane evidence"

if __name__=="__main__":
    main(Path(sys.argv[1]).resolve(strict=True),Path(sys.argv[2]).resolve())
