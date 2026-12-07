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
        # Use real native Views bounds, real Win32 input and the native
        # callback trace. No DOM click, synthetic command or maximize bypass.
        u=C.WinDLL("user32",use_last_error=True)
        set_cursor=support.bind(u,"SetCursorPos",W.BOOL,C.c_int,C.c_int)
        get_cursor=support.bind(u,"GetCursorPos",W.BOOL,C.POINTER(W.POINT))
        zoomed=support.bind(u,"IsZoomed",W.BOOL,W.HWND)
        iconic=support.bind(u,"IsIconic",W.BOOL,W.HWND)
        from_point=support.bind(u,"WindowFromPoint",W.HWND,W.POINT)
        ancestor=support.bind(u,"GetAncestor",W.HWND,W.HWND,W.UINT)
        send_input=support.bind(u,"SendInput",W.UINT,W.UINT,C.POINTER(support.Input),C.c_int)
        def trace_text():
            return chrome_log.read_text(encoding="utf-8",errors="replace") if chrome_log.exists() else ""
        def owns_target(target):
            if not target:return False
            pid=W.DWORD()
            wid.pid(target,C.byref(pid))
            return pid.value==app.pid and (target==hwnd or ancestor(target,2)==hwnd or ancestor(target,3)==hwnd)
        def caption_position(mode):
            until=time.monotonic()+10
            while time.monotonic()<until and app.poll() is None:
                rows=re.findall(r"caption-native: (minimize|maximize|restore|close) x=(-?\d+) y=(-?\d+)",trace_text())
                relevant=[(k,int(x),int(y)) for k,x,y in rows if k==mode or (mode in ("maximize","restore") and k in ("maximize","restore"))]
                if relevant and relevant[-1][0]==mode:
                    _,x,y=relevant[-1]
                    p=W.POINT(x,y)
                    if owns_target(from_point(p)):return p
                time.sleep(0.075)
            raise RuntimeError("Native caption geometry missing or not owned by browser: "+mode)
        def mouse_event(flag):
            ev=support.Input()
            ev.kind=0
            ev.payload.mouse.flags=flag
            if send_input(1,C.byref(ev),C.sizeof(ev))!=1:
                raise RuntimeError(f"SendInput rejected mouse event {flag}: Win32 {C.get_last_error()}")
        def click_caption(mode):
            p=caption_position(mode)
            if not owns_target(wid.foreground()):
                raise RuntimeError("Browser lost foreground before native caption click")
            if not set_cursor(p.x,p.y):
                raise RuntimeError("Cannot move real cursor to native caption")
            time.sleep(0.12)
            actual=W.POINT()
            if not get_cursor(C.byref(actual)) or (actual.x,actual.y)!=(p.x,p.y) or not owns_target(from_point(actual)):
                raise RuntimeError("Cursor did not reach the actual native control")
            print(f"Native caption click: {mode} x={p.x} y={p.y}",flush=True)
            mouse_event(0x0002)
            time.sleep(0.08)
            mouse_event(0x0004)
        def wait_native(mode,predicate):
            until=time.monotonic()+10
            command="caption-native: "+mode+" requested"
            while time.monotonic()<until and app.poll() is None:
                if predicate() and command in trace_text():return
                time.sleep(0.075)
            raise RuntimeError(f"Native caption {mode} failed: callback={command in trace_text()}, zoomed={bool(zoomed(hwnd))}, minimized={bool(iconic(hwnd))}")
        click_caption("maximize");wait_native("maximize",lambda:bool(zoomed(hwnd)))
        click_caption("restore");wait_native("restore",lambda:not zoomed(hwnd))
        click_caption("minimize");wait_native("minimize",lambda:bool(iconic(hwnd)))
        wid.focus(hwnd,app)
        if iconic(hwnd) or zoomed(hwnd):
            raise RuntimeError("Normal window placement was not restored after minimizing")
        caption_position("maximize")
        print("PASS: native caption callbacks and actual Windows maximize, restore and minimize states.",flush=True)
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
        # Exercise both branches of the toolbar Back action with actual
        # mouse input and two distinct, non-cacheable pages in the same tab.
        client_rect = support.bind(u,"GetClientRect",W.BOOL,W.HWND,C.POINTER(W.RECT))
        client_to_screen = support.bind(u,"ClientToScreen",W.BOOL,W.HWND,C.POINTER(W.POINT))
        get_dpi = support.bind(u,"GetDpiForWindow",W.UINT,W.HWND)
        def click_toolbar(mode):
            r=W.RECT()
            dpi=get_dpi(hwnd)
            if not dpi or not client_rect(hwnd,C.byref(r)):
                raise RuntimeError("Could not measure native toolbar")
            inset=round(26*dpi/96)
            p=W.POINT(inset if mode=="back" else r.right-inset,round(64*dpi/96))
            if not client_to_screen(hwnd,C.byref(p)) or not owns_target(from_point(p)):
                raise RuntimeError("Toolbar pointer target does not belong to browser")
            if wid.foreground()!=hwnd or not set_cursor(p.x,p.y):
                raise RuntimeError("Could not point to foreground toolbar")
            time.sleep(0.12)
            mouse_event(0x0002)
            time.sleep(0.08)
            mouse_event(0x0004)
        def wait_for(pred, message):
            until=time.monotonic()+12
            while time.monotonic()<until and app.poll() is None:
                if pred():
                    return
                time.sleep(0.075)
            raise RuntimeError(message)
        wid.navigate(hwnd,fixture.address(trial,2))
        page_b=fixture.wait(trial,2)
        if not page_b:
            raise RuntimeError("Second fixture page did not paint")
        wait_for(lambda:wid.get_color(hwnd)==support.rgb(2),"Second fixture page not visible")
        click_toolbar("settings")
        wait_for(lambda:"settings: opened" in trace_text()
                 and wid.get_color(hwnd) not in (None,support.rgb(1),support.rgb(2)),
                 "Native toolbar menu did not show Settings over the current page")
        click_toolbar("back")
        wait_for(lambda:"navigation: back dismissed panel" in trace_text()
                 and wid.get_color(hwnd)==support.rgb(2),
                 "First Back did not dismiss Settings to the same page")
        if not fixture.loaded_once(trial,2):
            raise RuntimeError("Settings Back unexpectedly reloaded a fixture page")
        click_toolbar("back")
        wait_for(lambda:wid.get_color(hwnd)==support.rgb(1),
                 "Second Back did not navigate normal site history back to page A")
        print("PASS: real toolbar Back returned to the same page from Settings, then navigated site history.")
        click_caption("close")
        if app.wait(timeout=12) != 0 or "caption-native: close requested" not in trace_text():
            raise RuntimeError("Native close button did not close the browser cleanly")
        print("PASS: native close; address committed once; ordinary page had no exposed chrome bridge.")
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
