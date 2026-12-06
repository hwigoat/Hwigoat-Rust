"""Verify a single explicit address commit using the Windows benchmark's proven input driver."""
import importlib
import ctypes as C
from ctypes import wintypes as W
import os
import re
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
    chrome_log=diagnostics/"chrome.log"
    chrome_log.unlink(missing_ok=True)
    env["HWIGOAT_CHROME_DIAGNOSTICS"]=str(chrome_log)
    trial = "cef-0-1"
    url = fixture.address(trial, 1)
    app = sp.Popen([str(exe)], cwd=exe.parent, env=env)
    hwnd = None
    try:
        hwnd = wid.get_window(app)
        wid.focus(hwnd, app)
        wait_shell(app,hwnd)
        # Ask the trusted embedded UI for its actual button geometry and let
        # CEF convert view/DIP coordinates into screen pixels. Never substitute
        # a synthetic DOM click or a window-state API for a user's mouse click.
        u=C.WinDLL("user32")
        set_cursor=support.bind(u,"SetCursorPos",W.BOOL,C.c_int,C.c_int)
        mouse=support.bind(u,"mouse_event",None,W.DWORD,W.DWORD,W.DWORD,W.DWORD,C.c_size_t)
        zoomed=support.bind(u,"IsZoomed",W.BOOL,W.HWND)
        from_point=support.bind(u,"WindowFromPoint",W.HWND,W.POINT)
        ancestor=support.bind(u,"GetAncestor",W.HWND,W.HWND,W.UINT)
        def trace_text():
            return chrome_log.read_text(encoding="utf-8",errors="replace") if chrome_log.exists() else ""
        def caption_position(mode):
            until=time.monotonic()+10
            while time.monotonic()<until and app.poll() is None:
                rows=re.findall(r"caption: (maximize|unmaximize) x=(-?\d+) y=(-?\d+) hit=([01])",trace_text())
                if rows and rows[-1][0]==mode:
                    _,x,y,hit=rows[-1]
                    if hit=="1":
                        p=W.POINT(int(x),int(y))
                        target=from_point(p)
                        if target and ancestor(target,2)==hwnd:
                            return p
                time.sleep(0.075)
            raise RuntimeError("Rendered caption geometry missing, occluded or not clickable: "+mode)
        def click_maximize(mode):
            p=caption_position(mode)
            if wid.foreground()!=hwnd:
                raise RuntimeError("Browser lost foreground before caption click")
            if not set_cursor(p.x,p.y):
                raise RuntimeError("Cannot target rendered maximize button")
            print(f"Native caption click: {mode} x={p.x} y={p.y}",flush=True)
            time.sleep(0.12)
            mouse(2,0,0,0,0)
            time.sleep(0.09)
            mouse(4,0,0,0,0)
        def wait_zoom(expected):
            until=time.monotonic()+10
            command="window: maximize requested" if expected else "window: restore requested"
            while time.monotonic()<until and app.poll() is None:
                if bool(zoomed(hwnd))==expected and command in trace_text():
                    caption_position("unmaximize" if expected else "maximize")
                    return
                time.sleep(0.1)
            raise RuntimeError(f"Integrated maximize/restore failed: expected={expected}, native={bool(zoomed(hwnd))}, command_received={command in trace_text()}")
        time.sleep(0.5)
        click_maximize("maximize");wait_zoom(True)
        time.sleep(0.25)
        click_maximize("unmaximize");wait_zoom(False)
        time.sleep(0.25)
        print("PASS: actual caption clicks maximize and restore; Win32 state and rendered control agree.",flush=True)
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
