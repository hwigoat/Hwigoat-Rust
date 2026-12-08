"""Exercise actual local media render output; do not record or publish sound samples."""
from array import array
import ctypes as C
from ctypes import wintypes as W
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import math
import os
from pathlib import Path
from queue import Queue
import subprocess as sp
import sys
import tempfile
import threading
import time
import wave

exe, meter, support = (Path(arg).resolve(strict=True) for arg in sys.argv[1:4])
sys.path.insert(0, str(support))
from compare import Windows, bind

wid = Windows()
u = C.WinDLL("user32")
cursor = bind(u, "SetCursorPos", W.BOOL, C.c_int, C.c_int)
mouse = bind(u, "mouse_event", None, W.DWORD, W.DWORD, W.DWORD, W.DWORD, C.c_size_t)
iconic = bind(u, "IsIconic", W.BOOL, W.HWND)
samples = array("h", (round(12000 * math.sin(math.tau * 440 * n / 44100)) for n in range(44100 * 2)))
tone = io.BytesIO()
with wave.open(tone, "wb") as wav:
    wav.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
    wav.writeframes(samples.tobytes())
wave_bytes = tone.getvalue()
reports = Queue()
page = b"""<!doctype html><meta charset=utf-8><title>Audio smoke</title>
<style>body{background:#fafafa}button{position:fixed;left:42%;top:42%;width:18vw;height:15vh;background:#e913d3;color:black;border:0}</style>
<audio id="tone" src="/tone.wav" preload="auto" loop></audio><button id="toggle">Audio control</button>
<script>
const tone = document.getElementById('tone');
let stage = 0;
document.getElementById('toggle').onclick = async () => {
  try {
    if (stage === 0) await tone.play();
    if (stage === 1) tone.muted = true;
    if (stage === 2) tone.muted = false;
    if (stage === 3) tone.pause();
    await fetch('/state/' + stage++, {method:'POST'});
  } catch (_) { await fetch('/state/error', {method:'POST'}); }
};
</script>"""

class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_GET(self):
        data = {"/audio": ("text/html", page),
                "/quiet": ("text/html", b"<!doctype html><title>Quiet control tab</title><p>No media</p>"),
                "/tone.wav": ("audio/wav", wave_bytes)}.get(self.path)
        if data is None:
            self.send_error(404)
            return
        kind, body = data
        self.send_response(200)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)
        if self.path == "/quiet":
            reports.put("quiet")

    def do_POST(self):
        if self.path not in {"/state/" + s for s in ("0", "1", "2", "3", "error")}:
            self.send_error(404)
            return
        reports.put(self.path.rsplit("/", 1)[1])
        self.send_response(204)
        self.end_headers()

def observe(pid):
    run = sp.run([str(meter), str(pid)], capture_output=True, text=True, timeout=10, check=True)
    return json.loads(run.stdout)

def measure(pid, label, expected):
    time.sleep(0.25)
    v = observe(pid)
    print(f"{label}: {v}", flush=True)
    if expected:
        assert v["frames"] >= 35000 and v["active"] >= 26000 and v["rms"] > 450, label
    else:
        assert v["peak"] < 200, label

def click(hwnd, report):
    assert wid.foreground() == hwnd and not iconic(hwnd)
    end = time.monotonic() + 12
    while time.monotonic() < end:
        box = W.RECT()
        assert wid.rect(hwnd, C.byref(box))
        width, height = box.right - box.left, box.bottom - box.top
        dc = wid.dc(None)
        assert dc
        try:
            point = next(((x, y) for x in range(box.left + width*44//100, box.left + width*56//100, 8)
                          for y in range(box.top + height*39//100, box.top + height*72//100, 8)
                          if all(wid.pixel(dc, x+dx, y+dy) == 0xd313e9
                                 for dx, dy in ((0,0),(-4,0),(4,0),(0,-4),(0,4)))), None)
        finally:
            wid.release_dc(None, dc)
        if point:
            assert cursor(*point)
            mouse(2, 0, 0, 0, 0)
            mouse(4, 0, 0, 0, 0)
            assert reports.get(timeout=15) == report, f"Wrong fixture event for {report}"
            return
        time.sleep(0.15)
    raise RuntimeError("Audio fixture mouse target not visible")

with tempfile.TemporaryDirectory(prefix="hwigoat-audio-smoke-") as scratch:
    control = sp.Popen([str(meter), "--render-control"], stdout=sp.PIPE, stderr=sp.PIPE, text=True)
    try:
        line = control.stdout.readline().strip()
        if line != "READY_RENDER":
            details = control.communicate(timeout=8)[1].strip()
            raise RuntimeError(details or "No native render readiness signal")
        measure(control.pid, "Windows WASAPI direct tone positive control", True)
        assert control.wait(timeout=8) == 0, control.stderr.read()
        # The same probe against a live, deliberately silent process must
        # register no output. Do not test a stale PID after the tone exits.
        measure(os.getpid(), "Windows silent process negative control", False)
    except (RuntimeError, AssertionError, sp.SubprocessError, json.JSONDecodeError) as error:
        print(f"UNMEASURED: Windows render loopback control failed ({error})", flush=True)
        sys.exit(77)
    finally:
        if control.poll() is None:
            control.kill()
            control.wait(timeout=5)

    with ThreadingHTTPServer(("127.0.0.2", 0), Fixture) as server:
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        url = f"http://127.0.0.2:{server.server_port}/"
        env = {k: v for k, v in os.environ.items() if not k.upper().startswith("HWIGOAT_")}
        env["LOCALAPPDATA"] = scratch
        app = sp.Popen([str(exe), "--url=" + url + "audio"], cwd=exe.parent, env=env)
        try:
            hwnd = wid.get_window(app)
            wid.focus(hwnd, app)
            measure(app.pid, "initial no autoplay", False)
            click(hwnd, "0")
            measure(app.pid, "foreground actual media", True)
            click(hwnd, "1")
            measure(app.pid, "intentional page mute", False)
            click(hwnd, "2")
            measure(app.pid, "unmute restored output", True)
            wid.ctrl(hwnd, 0x54)  # Ctrl+T
            time.sleep(0.35)
            wid.navigate(hwnd, url + "quiet")
            assert reports.get(timeout=15) == "quiet"
            measure(app.pid, "playing tab in background", True)
            wid.show(hwnd, 6)  # SW_MINIMIZE
            assert iconic(hwnd), "Window did not minimize"
            measure(app.pid, "minimized while audio tab stayed in background", True)
            wid.focus(hwnd, app)
            assert not iconic(hwnd), "Window did not restore"
            measure(app.pid, "restored but audio tab still in background", True)
            wid.ctrl(hwnd, 0x57)  # Close quiet tab; visible fixture control must return.
            click(hwnd, "3")
            measure(app.pid, "intentional pause", False)
            assert wid.message(hwnd, 0x0010, 0, 0) and app.wait(timeout=15) == 0
            print("PASS: native audio continued on tab switch, minimize, and restore", flush=True)
        finally:
            if app.poll() is None:
                sp.run(["taskkill.exe", "/T", "/F", "/PID", str(app.pid)], timeout=10, check=False)
                app.wait(timeout=5)
            server.shutdown()
            t.join(timeout=5)
