"""Verify a single explicit address commit using the Windows benchmark's proven input driver."""
import importlib
import ctypes as C
from ctypes import wintypes as W
import os
from pathlib import Path
import subprocess as sp
import sys
import tempfile
from PIL import ImageGrab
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
    diagnostics=Path(os.environ.get("HWIGOAT_TEST_OUTPUT", "shell-diagnostics")).resolve()
    diagnostics.mkdir(parents=True,exist_ok=True)
    env["HWIGOAT_CHROME_DIAGNOSTICS"]=str(diagnostics/"chrome.log")
    trial = "cef-0-1"
    url = fixture.address(trial, 1)
    app = sp.Popen([str(exe)], cwd=exe.parent, env=env)
    hwnd = None
    try:
        hwnd = wid.get_window(app)
        wid.focus(hwnd, app)
        wait_shell(app,hwnd)
        # Use actual native mouse input and Win32 state: no DOM-only mock.
        u=C.WinDLL("user32")
        client_rect=support.bind(u,"GetClientRect",W.BOOL,W.HWND,C.POINTER(W.RECT))
        client_to_screen=support.bind(u,"ClientToScreen",W.BOOL,W.HWND,C.POINTER(W.POINT))
        set_cursor=support.bind(u,"SetCursorPos",W.BOOL,C.c_int,C.c_int)
        mouse=support.bind(u,"mouse_event",None,W.DWORD,W.DWORD,W.DWORD,W.DWORD,C.c_size_t)
        zoomed=support.bind(u,"IsZoomed",W.BOOL,W.HWND)
        def click_maximize():
            r=W.RECT()
            if not client_rect(hwnd,C.byref(r)):
                raise RuntimeError("Cannot read native client size")
            p=W.POINT(r.right-69,20)
            if not client_to_screen(hwnd,C.byref(p)) or not set_cursor(p.x,p.y):
                raise RuntimeError("Cannot target the integrated maximize button")
            mouse(2,0,0,0,0);mouse(4,0,0,0,0)
        def wait_zoom(expected):
            until=time.monotonic()+6
            while time.monotonic()<until and app.poll() is None:
                if bool(zoomed(hwnd))==expected:return
                time.sleep(0.1)
            raise RuntimeError("Integrated maximize/restore control failed")
        time.sleep(0.5)
        click_maximize();wait_zoom(True)
        time.sleep(0.5)
        click_maximize();wait_zoom(False)
        time.sleep(0.5)
        print("PASS: integrated frame maximizes and restores via native input.",flush=True)
        rect=W.RECT()
        if wid.rect(hwnd,C.byref(rect)):
            ImageGrab.grab(bbox=(rect.left,rect.top,rect.right,rect.bottom)).save(diagnostics/"startup.png")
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
    except Exception:
        if hwnd:
            rect=W.RECT()
            if wid.rect(hwnd,C.byref(rect)):
                try:
                    ImageGrab.grab(bbox=(rect.left,rect.top,rect.right,rect.bottom)).save(diagnostics/"failure.png")
                except Exception as exc:
                    print("Desktop screenshot failed:",exc,flush=True)
        log=diagnostics/"chrome.log"
        if log.exists():
            print(log.read_text(encoding="utf-8",errors="replace")[-16000:],flush=True)
        raise
    finally:
        if app.poll() is None:
            if hwnd:
                wid.message(hwnd, 0x0010, 0, 0)
            try:
                app.wait(timeout=6)
            except sp.TimeoutExpired:
                sp.run(["taskkill.exe", "/T", "/F", "/PID", str(app.pid)], timeout=10, check=False)
                app.wait(timeout=5)
