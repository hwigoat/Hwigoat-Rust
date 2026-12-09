"""Physical Windows download acceptance; fail closed if UI evidence is absent."""
import hashlib
import os
from pathlib import Path
import re
import subprocess as sp
import sys
import tempfile
import threading
import time
import json

from pywinauto import Desktop
from pywinauto import mouse
import ctypes as C
from ctypes import wintypes as W
from PIL import ImageGrab
import download_recovery_fixture as f
sys.path.insert(0, str(Path("benchmarks").resolve()))
from compare_125c import Windows

exe = Path(sys.argv[1]).resolve(strict=True)
out = Path(sys.argv[2]).resolve()
out.mkdir(parents=True, exist_ok=True)
desktop = Desktop(backend="uia")
win = Windows()

def wait(fn, label, timeout=25):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        value = fn()
        if value:
            return value
        time.sleep(.2)
    raise AssertionError(label)

def digest(p):
    return hashlib.sha256(p.read_bytes()).hexdigest()

def events():
    with f.LOCK:
        return list(f.EVENTS)

def run(mode):
    f.MODE = mode
    f.RESTORED.clear()
    with f.LOCK:
        f.EVENTS.clear()
    with tempfile.TemporaryDirectory(prefix="hg-download-") as tmp:
        root = Path(tmp)
        profile = root / "HwigoatRust-Cef-Beta3"
        profile.mkdir()
        (profile / "browser.json").write_text(json.dumps({"auto_update":False,"auto_release":False}))
        env = {k:v for k,v in os.environ.items() if not k.upper().startswith("HWIGOAT_")}
        env["LOCALAPPDATA"] = tmp
        with f.ThreadingHTTPServer(("127.0.0.1",0), f.Fixture) as server:
            worker = threading.Thread(target=server.serve_forever, daemon=True)
            worker.start()
            app = sp.Popen([str(exe)], cwd=exe.parent, env=env)
            evidence = {"window": False, "resume_clicked": False, "positive_range_206": False, "sha256_match": False}
            def record(stage, value=True):
                evidence[stage] = value
                (out / (mode+"-stages.json")).write_text(json.dumps(evidence, indent=2))
                print(mode, stage, value, flush=True)
            record("launched")
            hwnd = None
            try:
                hwnd = win.get_window(app)
                win.focus(hwnd, app)
                record("window")
                shell = desktop.window(handle=hwnd)
                def capture(label):
                    rect = W.RECT()
                    assert win.rect(hwnd, C.byref(rect))
                    ImageGrab.grab(bbox=(rect.left,rect.top,rect.right,rect.bottom)).save(out / (mode+"-"+label+".png"))
                    return rect
                capture("window")
                def controls():
                    return shell.descendants()
                def named(name, kind=None):
                    return next((x for x in controls() if x.element_info.name == name and
                                 (kind is None or x.element_info.control_type == kind) and x.is_visible()), None)
                def click(name, kind=None):
                    try:
                        x = wait(lambda: named(name,kind), "Missing visible control: "+name, timeout=8)
                    except AssertionError:
                        capture("missing-control")
                        raise
                    assert win.foreground() == hwnd, "Browser lost foreground"
                    x.click_input()
                def status():
                    return next((x.element_info.name for x in controls() if
                                 x.element_info.name.startswith("중단됨 · ") and x.is_visible()), None)
                def save(name):
                    target = root / name
                    def dialog():
                        return next((w for w in desktop.windows() if w.element_info.class_name == "#32770" and
                                     w.element_info.process_id == app.pid and w.descendants(control_type="Edit")), None)
                    d = wait(dialog, "No native Save As dialog")
                    edit = d.descendants(control_type="Edit")[0]
                    edit.set_edit_text(str(target))
                    edit.type_keys("{ENTER}")
                    return target
                def open_page():
                    win.navigate(hwnd, f"http://127.0.0.1:{server.server_port}/")
                    wait(lambda: named("Start interrupted download"), "Fixture page not visible")
                def pane():
                    win.ctrl(hwnd, 0x4A)
                    wait(lambda: named("완료·취소된 목록 지우기","Button"), "Full download pane not visible")
                open_page()
                click("Start stable download")
                stable = save("hwigoat-stable.bin")
                wait(lambda: stable.exists() and stable.stat().st_size == len(f.DATA), "Stable file missing")
                assert digest(stable) == hashlib.sha256(f.DATA).hexdigest()
                click("Start interrupted download")
                target = save("hwigoat-interrupted.bin")
                wait(lambda: any(p.is_file() and 0 < p.stat().st_size < len(f.DATA)
                                 for p in root.glob("hwigoat-interrupted.bin*")), "No retained partial file")
                pane()
                before = wait(status, "Interrupted byte status missing")
                assert re.search(r"[1-9][0-9.,]*\\s*(?:B|KB|MB|GB)", before.split(" / ")[0], re.I), "No positive displayed bytes"
                assert named("hwigoat-stable.bin") and named("hwigoat-interrupted.bin")
                ImageGrab.grab().save(out / (mode+"-before-clear.png"))
                click("완료·취소된 목록 지우기","Button")
                wait(lambda: not named("hwigoat-stable.bin") and named("hwigoat-interrupted.bin") and status()==before,
                     "Clear did not preserve interrupted row and bytes")
                assert any(p.is_file() and 0 < p.stat().st_size < len(f.DATA) for p in root.glob("hwigoat-interrupted.bin*"))
                ImageGrab.grab().save(out / (mode+"-after-clear.png"))
                record("interrupted_row_preserved")
                f.RESTORED.set()
                time.sleep(3)
                assert not any(p=="/interrupted" and code in (200,206) and i>0 for p,i,code in events()), "Automatic recovery before click"
                assert status()==before
                resume = wait(lambda: named("재개","Button"), "No visible manual Resume button")
                ImageGrab.grab().save(out / (mode+"-before-resume.png"))
                with f.LOCK:
                    boundary = len(f.EVENTS)
                assert win.foreground() == hwnd, "Browser lost foreground before Resume"
                bounds = resume.rectangle()
                rect = capture("resume-target")
                x,y = (bounds.left+bounds.right)//2,(bounds.top+bounds.bottom)//2
                assert rect.left <= x < rect.right and rect.top <= y < rect.bottom
                mouse.move(coords=(x,y))
                time.sleep(.4)
                capture("resume-hover")
                assert win.foreground() == hwnd
                with f.LOCK:
                    assert not any(p=="/interrupted" and code in (200,206) for p,i,code in f.EVENTS[boundary:]), "Automatic recovery during hover"
                    boundary = len(f.EVENTS)
                    mouse.click(coords=(x,y))
                record("resume_clicked", {"method":"Win32 mouse via UIA bounds","relative_x":x-rect.left,"relative_y":y-rect.top})
                def requests():
                    return [e for e in events()[boundary:] if e[0]=="/interrupted"]
                wait(requests, "No request after physical Resume click")
                if mode == "normal":
                    wait(lambda: any(i>0 and code==206 for _,i,code in requests()), "No positive Range/206 after click")
                    record("positive_range_206")
                    wait(lambda: target.exists() and target.stat().st_size==len(f.DATA), "Resumed file missing")
                    assert digest(target)==hashlib.sha256(f.DATA).hexdigest()
                    record("sha256_match", digest(target))
                else:
                    wait(lambda: any(code==(416 if mode=="reject" else 200) for _,_,code in requests()), "Negative response not exercised")
                    time.sleep(5)
                    if target.exists():
                        expected = f.CHANGED if mode=="changed" else f.DATA
                        assert digest(target)==hashlib.sha256(expected).hexdigest(), "Corrupt final file"
                    else:
                        assert status() or any(x.element_info.name.startswith("취소됨 · ") for x in controls()), "No safe failure state"
                ImageGrab.grab().save(out / (mode+"-result.png"))
                print("PASS",mode,"post-click requests",requests(),flush=True)
            finally:
                if hwnd and app.poll() is None:
                    try: capture("last-window")
                    except Exception: pass
                (out / (mode+"-requests.json")).write_text(json.dumps(events()))
                if app.poll() is None:
                    if hwnd:
                        win.message(hwnd,0x0010,0,0)
                    try:
                        app.wait(timeout=10)
                    except sp.TimeoutExpired:
                        sp.run(["taskkill.exe","/T","/F","/PID",str(app.pid)],check=False)
                server.shutdown()
                worker.join()

for mode in ("normal","reject","changed"):
    run(mode)
