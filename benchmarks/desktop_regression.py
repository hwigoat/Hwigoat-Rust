"""Disposable Windows runner only. Exercise the public UI, no DevTools or credentials."""
import argparse
from array import array
from contextlib import contextmanager
import ctypes as C
from ctypes import wintypes as W
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import math
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import threading
import time
from urllib.parse import unquote, urlsplit
import wave

from compare import Windows, bind


def wave_fixture():
    buf = io.BytesIO()
    # Soft generated audio. No microphone, loopback recording or system volume change.
    with wave.open(buf, "wb") as out:
        out.setparams((1, 2, 16000, 0, "NONE", ""))
        single = array("h", (round(900*math.sin(math.tau*330*i/16000)) for i in range(16000)))
        out.writeframes(single.tobytes()*90)
    return buf.getvalue()


PLAYER = b"""<!doctype html><title>Media continuity</title>
<style>body{margin:0;background:#fff} button{position:fixed;inset:0;width:100%;height:100%}</style>
<button>Play a local clip</button><audio preload=auto src="/clip.wav"></audio>
<script>
const sound=document.querySelector("audio"), id=crypto.randomUUID();
function report(){
  fetch("/media",{method:"POST",body:JSON.stringify({id,t:sound.currentTime,
      hidden:document.hidden,paused:sound.paused,muted:sound.muted,
      err:sound.error?.code || 0})}).catch(()=>{});
}
document.querySelector("button").onclick=()=>sound.play().then(report).catch(report);
document.addEventListener("visibilitychange",report);
setInterval(report,500);
</script>"""


@contextmanager
def server():
    requests, media = [], []
    clip = wave_fixture()

    class Fixture(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            path = unquote(urlsplit(self.path).path)
            if path == "/clip.wav":
                body = clip
                kind = "audio/wav"
            else:
                requests.append((path, self.headers.get("Cookie", "")))
                kind = "text/html; charset=utf-8"
                body = PLAYER if path == "/player" else b"<!doctype html><title>Test site</title>Ready"
            self.send_response(200)
            if path == "/start":
                self.send_header("Set-Cookie", "fixture=returning; Max-Age=3600; HttpOnly; SameSite=Lax; Path=/")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            try:
                self.wfile.write(body)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass

        def do_POST(self):
            size = int(self.headers.get("Content-Length", 0))
            if self.path != "/media" or not 0 < size <= 2048:
                self.send_error(400)
                return
            media.append(dict(json.loads(self.rfile.read(size)), wall=time.monotonic()))
            self.send_response(204)
            self.end_headers()

    with ThreadingHTTPServer(("127.0.0.2", 0), Fixture) as srv:
        worker = threading.Thread(target=srv.serve_forever, daemon=True)
        worker.start()
        try:
            yield f"http://127.0.0.2:{srv.server_port}", requests, media
        finally:
            srv.shutdown()
            worker.join()


def until(check, message, app, timeout=18):
    end = time.monotonic()+timeout
    while time.monotonic()<end and app.poll() is None:
        if check():
            return
        time.sleep(0.07)
    raise RuntimeError(f"{message}, process exit {app.poll()}")


class Desktop:
    def __init__(self, bundle, root):
        self.win = Windows()
        self.root = root
        install = root / "Programs/Hwigoat Rust/cef-engines/1.3.0"
        shutil.copytree(bundle, install)
        self.exe = install / "HwigoatRustCef.exe"
        self.profile = root / "HwigoatRust-Cef/browser.json"
        self.profile.parent.mkdir()
        self.title = bind(C.WinDLL("user32"), "GetWindowTextW", C.c_int, W.HWND, W.LPWSTR, C.c_int)

    def seed(self, groups):
        state = dict(auto_update=False, cef_restore_tabs=True,
                     windows=[dict(tabs=[dict(url=url, title="Fixture") for url in group], active=0)
                              for group in groups])
        self.profile.write_text(json.dumps(state), encoding="utf8")

    def windows(self, pid):
        result = {}
        @self.win.callback
        def visit(hwnd, _):
            who = W.DWORD()
            self.win.pid(hwnd, C.byref(who))
            if who.value == pid and self.win.visible(hwnd) and self.win.title_len(hwnd):
                buf = C.create_unicode_buffer(500)
                self.title(hwnd, buf, len(buf))
                result[hwnd] = buf.value
            return True
        self.win.enum(visit, 0)
        return result

    @contextmanager
    def launch(self, multiple=False):
        env = {k:v for k,v in os.environ.items() if not k.upper().startswith("HWIGOAT_")}
        env["LOCALAPPDATA"] = str(self.root)
        app = subprocess.Popen([str(self.exe)], env=env, cwd=self.exe.parent)
        main = None
        try:
            def primary():
                return next((h for h,t in self.windows(app.pid).items() if t.endswith("CEF UI ready")), None)
            until(primary, "default HTML chrome did not render", app, 30)
            main = primary()
            self.win.focus(main, app)
            yield app, main
            if not multiple:
                assert self.win.message(main, 0x10, 0, 0) and app.wait(timeout=20) == 0
        finally:
            if app.poll() is None:
                # Only this disposable process and its children. Multi-window fixtures
                # deliberately have no durable user data; no primary-close claim.
                subprocess.run(["taskkill.exe", "/T", "/F", "/PID", str(app.pid)], timeout=15, check=True)
                app.wait(timeout=8)

    def persistence(self, base, requests):
        self.seed([[base+"/start"]])
        with self.launch() as (app, hwnd):
            until(lambda: ("/start", "") in requests, "seed not loaded", app)
            self.win.navigate(hwnd, base+"/한글입력")
            until(lambda: ("/한글입력", "fixture=returning") in requests, "Unicode path or cookie missing", app)
            time.sleep(1)
        requests.clear()
        with self.launch() as (app, hwnd):
            until(lambda: ("/한글입력", "fixture=returning") in requests, "persistent cookie or session restore failed", app)
            assert sum(r[0]=="/한글입력" for r in requests) == 1
        print("PASS: Korean Unicode address, navigation, cookie retained after clean restart (not physical IME or provider sign-in)", flush=True)

    def multi(self, base, requests):
        self.seed([[base+"/primary", base+"/warm"], [base+"/secondary"]])
        with self.launch(multiple=True) as (app, hwnd):
            until(lambda: len(self.windows(app.pid))>=2 and
                  all(any(p==path for p,_ in requests) for path in ("/primary","/secondary")),
                  "primary and secondary page did not both load", app)
            self.win.focus(hwnd, app)
            self.win.ctrl(hwnd, 9)
            until(lambda: any(p=="/warm" for p,_ in requests), "primary Ctrl+Tab did not select local tab", app)
            time.sleep(1.5)
            saved = json.loads(self.profile.read_text("utf8"))["windows"]
            assert [[t["url"] for t in w["tabs"]] for w in saved] == [
                [base+"/primary", base+"/warm"], [base+"/secondary"]], saved
            assert [w["active"] for w in saved] == [1, 0], saved
            print("PASS: restored two windows, primary tab rotation retained secondary ownership and persisted active indices", flush=True)

    def playback(self, base, requests, media):
        self.seed([[base+"/player"]])
        with self.launch() as (app, hwnd):
            until(lambda: len(media) >= 2, "no player", app)
            u = C.WinDLL("user32")
            cursor = bind(u, "SetCursorPos", W.BOOL, C.c_int, C.c_int)
            mouse = bind(u, "mouse_event", None, W.DWORD,W.DWORD,W.DWORD,W.DWORD,C.c_size_t)
            iconic = bind(u, "IsIconic", W.BOOL, W.HWND)
            rect = W.RECT()
            assert self.win.rect(hwnd, C.byref(rect)) and self.win.foreground()==hwnd
            assert cursor((rect.left+rect.right)//2,(rect.top+rect.bottom)//2)
            mouse(2,0,0,0,0)
            time.sleep(.08)
            mouse(4,0,0,0,0)
            until(lambda: media[-1]["t"] > 1, "audio did not start", app)
            doc = media[-1]["id"]

            def observe(phase, hidden):
                start = len(media)
                until(lambda: len(media)>start+1 and media[-1]["wall"]-media[start]["wall"]>=3,
                      f"no live media clock during {phase}", app)
                rows = media[start:]
                assert all(r["id"]==doc and not (r["paused"] or r["muted"] or r["err"])
                           and r["hidden"]==hidden for r in rows), rows
                elapsed = rows[-1]["wall"]-rows[0]["wall"]
                advanced = rows[-1]["t"]-rows[0]["t"]
                assert .90 <= advanced/elapsed <= 1.10, (phase,elapsed,advanced)
                print(f"PASS {phase}: local audio clock advanced {advanced:.2f}s in {elapsed:.2f}s", flush=True)

            observe("foreground",False)
            self.win.ctrl(hwnd,0x54)
            time.sleep(.8)
            self.win.navigate(hwnd, base+"/quiet")
            until(lambda: any(p=="/quiet" for p,_ in requests) and media[-1]["hidden"], "tab did not switch",app)
            observe("background tab",True)
            self.win.show(hwnd, 6)
            until(lambda: iconic(hwnd),"window not minimized",app)
            observe("minimized",True)
            self.win.focus(hwnd, app)
            self.win.ctrl(hwnd, 0x57)
            until(lambda: not media[-1]["hidden"],"original player not restored",app)
            observe("restored",False)
            assert sum(p=="/player" for p,_ in requests)==1
            print("Local playback timeline only. Output device and YouTube Music require separate evidence.", flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("bundle", type=Path)
    parser.add_argument("case", choices=("playback", "persistence", "multi"))
    args = parser.parse_args()
    if os.environ.get("GITHUB_ACTIONS")!="true" or os.name!="nt" or not __debug__:
        parser.error("requires a disposable Windows Actions desktop with assertions enabled")
    with tempfile.TemporaryDirectory() as folder, server() as (base, requests, media):
        desktop = Desktop(args.bundle.resolve(strict=True), Path(folder))
        if args.case == "playback":
            desktop.playback(base, requests, media)
        else:
            getattr(desktop, args.case)(base, requests)
