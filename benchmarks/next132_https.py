"""Real HTTPS navigation on the exact packaged beta in disposable Windows CI.

No credentials, no user browsing data, no instrumented network or browser flags.
Title callbacks and persisted URL establish live content navigation; not pixel,
site account, YouTube, RAM, Servo, production update, or signature validation.
"""
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time
from urllib.parse import urlsplit
from zipfile import ZipFile

from compare import Windows

EXE = "Hwigoat-Browser-1.3.2-Beta-x64.exe"
PROFILE = "HwigoatTheNext132PublicBeta"


class LocalPage(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        html = b"<!doctype html><title>Hwigoat isolated navigation start</title><p>Begin</p>"
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.send_header("Content-Length", str(len(html)))
        self.end_headers()
        self.wfile.write(html)


def main(zip_path, output):
    def evidence(**row):
        line = json.dumps(row, ensure_ascii=False)
        print(line, flush=True)
        with output.open("a", encoding="utf-8") as f:
            f.write(line + "\n")

    with tempfile.TemporaryDirectory(prefix="hwigoat-https-", ignore_cleanup_errors=True) as tmp, (
        ThreadingHTTPServer(("127.0.0.1", 0), LocalPage)
    ) as server:
        root = Path(tmp)
        exe = root / EXE
        with ZipFile(zip_path) as z:
            assert sorted(z.namelist()) == sorted([EXE, "README-ko.txt", "SHA256SUMS.txt"])
            assert 0 < z.getinfo(EXE).file_size < 150 << 20
            actual = z.read(EXE)
            digest = hashlib.sha256(actual).hexdigest()
            assert z.read("SHA256SUMS.txt").decode().split() == [digest, EXE]
            exe.write_bytes(actual)
        evidence(gate="package-exe-digest", sha256=digest)
        profile = root / "data" / PROFILE / "session.json"
        profile.parent.mkdir(parents=True)
        local = f"http://127.0.0.1:{server.server_port}/"
        profile.write_text(json.dumps({"windows":[{"active":0,"tabs":[{"url":local,"title":"Pending"}]}],
                                       "auto_update":False,"auto_release":False}), encoding="utf-8")
        env = {k:v for k,v in os.environ.items()
               if not k.startswith(("HWIGOAT_", "WEBVIEW2_"))
               and not any(s in k.upper() for s in ("TOKEN","SECRET","PASSWORD","COOKIE","CREDENTIAL","AUTHORIZATION","API_KEY"))}
        env["LOCALAPPDATA"] = str(root / "data")
        env["HWIGOAT_LAUNCH_MARK"] = str(root / "ready.txt")
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        win = Windows()
        app = subprocess.Popen([str(exe)], cwd=root, env=env)
        hwnd = None
        def wait_state(gate, hosts, expected):
            last = {}
            until = time.monotonic() + 50
            while time.monotonic() < until:
                if app.poll() is not None:
                    raise RuntimeError(f"Browser exited early: {app.returncode}")
                try:
                    window = json.loads(profile.read_text(encoding="utf-8"))["windows"][0]
                    tab = window["tabs"][window["active"]]
                    url = urlsplit(tab["url"])
                    title = tab.get("title", "").strip()
                    last = {"host":url.hostname,"scheme":url.scheme,"title":title[:120]}
                    if url.hostname in hosts and url.scheme in ("http" if gate=="fixture-start" else "https",) and expected(title):
                        assert win.foreground() == hwnd
                        evidence(gate=gate, **last)
                        return
                except (ValueError, OSError, KeyError, IndexError):
                    pass
                time.sleep(.25)
            evidence(gate=gate+"-unverified", last=last)
            raise RuntimeError(f"Timed out: {gate}")
        try:
            hwnd = win.get_window(app)
            win.focus(hwnd, app)
            wait_state("fixture-start", {"127.0.0.1"}, lambda t:t=="Hwigoat isolated navigation start")
            win.navigate(hwnd,"example.com")
            wait_state("typed-example", {"example.com","www.example.com"}, lambda t:t=="Example Domain")
            win.navigate(hwnd,"naver.com")
            wait_state("typed-naver", {"naver.com","www.naver.com","m.naver.com"}, lambda t:t.upper() in {"NAVER", "네이버"})
            # Do not treat the temporary address-as-title during navigate() as a
            # document title. Allow site redirects/history state to settle.
            time.sleep(2.0)
            assert win.foreground() == hwnd
            win.keys((0x12,0,0))
            try:
                time.sleep(.15)
                win.keys((0x25,0,1))
                time.sleep(.15)
                win.keys((0x25,0,3))
            finally:
                win.keys((0x12,0,2))
            wait_state("native-back", {"example.com","www.example.com"}, lambda t:t=="Example Domain")
            assert win.message(hwnd,0x10,0,0)
            assert app.wait(30)==0
            evidence(gate="normal-close", exit=0)
        finally:
            if app.poll() is None:
                if hwnd:
                    win.message(hwnd,0x10,0,0)
                try:
                    app.wait(10)
                except subprocess.TimeoutExpired:
                    app.terminate()
                    app.wait(10)
            server.shutdown()
            thread.join(5)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
