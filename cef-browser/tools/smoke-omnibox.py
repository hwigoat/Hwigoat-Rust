"""Verify a single explicit address commit using the Windows benchmark's proven input driver."""
import importlib
import ctypes as C
from ctypes import wintypes as W
import os
from pathlib import Path
import subprocess as sp
import sys
import tempfile
import time

exe = Path(sys.argv[1]).resolve(strict=True)
sys.path.insert(0, str(Path(sys.argv[2]).resolve(strict=True)))
support = importlib.import_module("compare")
# The fixture only acknowledges paint when ordinary site JavaScript cannot see
# the privileged chrome capability or the legacy bridge.
base_page = support.page
def unprivileged_page(tab, trial):
    body = base_page(tab, trial)
    return body.replace(b"if(document.visibilityState!=='visible') return;", b"if(document.visibilityState!=='visible'||typeof window.hwigoatChromeSend!=='undefined'||typeof window.ipc!=='undefined') return;")
support.page=unprivileged_page
wid = support.Windows()
window_title = support.bind(C.WinDLL("user32"),"GetWindowTextW", C.c_int,W.HWND,W.LPWSTR,C.c_int)
def title(hwnd):
    buf=C.create_unicode_buffer(512)
    window_title(hwnd,buf,len(buf))
    return buf.value

def wait_shell(app,hwnd):
    deadline=time.monotonic()+25
    while time.monotonic()<deadline and app.poll() is None:
        if title(hwnd).endswith("CEF UI ready"):
            print("PASS: isolated HTML chrome rendered initial state",flush=True)
            return
        time.sleep(0.075)
    raise RuntimeError(f"Trusted chrome did not acknowledge initial render; title={title(hwnd)!r}, exit={app.poll()}")
with tempfile.TemporaryDirectory(prefix="hwigoat-native-omnibox-") as temporary, support.Fixture() as fixture:
    profile = Path(temporary)
    support.prepare_profile(profile, "cef", "")
    env = {key: value for key, value in os.environ.items() if not key.upper().startswith("HWIGOAT_")}
    env["LOCALAPPDATA"] = str(profile)
    trial = "cef-0-1"
    url = fixture.address(trial, 1)
    app = sp.Popen([str(exe)], cwd=exe.parent, env=env)
    hwnd = None
    try:
        hwnd = wid.get_window(app)
        wid.focus(hwnd, app)
        wait_shell(app,hwnd)
        wid.ctrl(hwnd, 0x4C)
        time.sleep(0.7)
        wid.keys(*[(0, ord(char), flags) for char in url for flags in (4, 6)])
        time.sleep(0.6)
        if fixture.loaded_once(trial, 0) is not True:
            raise RuntimeError("Typing in the native address field navigated before Enter")
        wid.keys((13, 0, 0), (13, 0, 2))
        if not fixture.wait(trial, 1):
            with fixture.lock:
                loads=sum(name==trial and tab==1 for name,tab in fixture.loads)
            if loads==0:
                raise RuntimeError("Enter did not issue any HTTP navigation after trusted UI startup")
            raise RuntimeError(f"Enter issued {loads} HTTP navigation(s), but no visible paint/security acknowledgement")
        time.sleep(0.6)
        if not fixture.loaded_once(trial, 1):
            raise RuntimeError("One native Enter issued more than one navigation")
        if not wid.message(hwnd, 0x0010, 0, 0) or app.wait(timeout=12) != 0:
            raise RuntimeError("The normal CEF browser did not close cleanly")
        print("PASS: normal shell address committed once; ordinary page had no exposed chrome bridge.")
    finally:
        if app.poll() is None:
            if hwnd:
                wid.message(hwnd, 0x0010, 0, 0)
            try:
                app.wait(timeout=6)
            except sp.TimeoutExpired:
                sp.run(["taskkill.exe", "/T", "/F", "/PID", str(app.pid)], timeout=10, check=False)
                app.wait(timeout=5)
