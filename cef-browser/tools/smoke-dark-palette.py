"""Check rendered CEF chrome colors in dark and unchanged light modes on Windows."""
import ctypes as C
from ctypes import wintypes as W
import importlib
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import tempfile
import time

exe = Path(sys.argv[1]).resolve(strict=True)
sys.path.insert(0, str(Path(sys.argv[2]).resolve(strict=True)))
windows = importlib.import_module("compare").Windows()

with tempfile.TemporaryDirectory(prefix="hwigoat-native-palette-") as scratch:
    for light, toolbar in ((False, 0x0A0A0A), (True, 0xFFFFFF)):
        profile_root = Path(scratch) / ("light" if light else "dark")
        profile = profile_root / "HwigoatRust-Cef-Beta3"
        profile.mkdir(parents=True)
        (profile / "browser.json").write_text(json.dumps({"light": light}), encoding="utf-8")
        env = {key: value for key, value in os.environ.items() if not key.upper().startswith("HWIGOAT_")}
        env["LOCALAPPDATA"] = str(profile_root)
        log = profile_root / "chrome.log"
        env["HWIGOAT_CHROME_DIAGNOSTICS"] = str(log)
        app = sp.Popen([str(exe)], cwd=exe.parent, env=env)
        try:
            hwnd = windows.get_window(app)
            windows.focus(hwnd, app)
            deadline = time.monotonic() + 20
            toolbar_samples = []
            while time.monotonic() < deadline and app.poll() is None:
                if log.exists() and "command: ui_rendered" in log.read_text(encoding="utf-8"):
                    box = W.RECT()
                    if not windows.rect(hwnd, C.byref(box)):
                        raise RuntimeError("Could not locate the CEF window")
                    dc = windows.dc(None)
                    if not dc:
                        raise RuntimeError("Could not sample Windows desktop")
                    try:
                        # Sweep the toolbar's left side across DPIs; controls occupy
                        # only part of this area, so require repeated exact matches.
                        toolbar_samples = [
                            windows.pixel(dc, box.left + x, box.top + y)
                            for x in range(16, 146, 10) for y in range(42, 126, 3)
                        ]
                    finally:
                        windows.release_dc(None, dc)
                    if toolbar_samples.count(toolbar) >= 15:
                        print(f"PASS: {'light' if light else 'dark'} toolbar #{toolbar:06x}", flush=True)
                        break
                time.sleep(0.15)
            else:
                raise RuntimeError(f"CEF toolbar #{toolbar:06x} not rendered; saw {set(toolbar_samples)!r}")
            if not windows.message(hwnd, 0x0010, 0, 0) or app.wait(timeout=12):
                raise RuntimeError("Could not close the CEF browser cleanly")
        finally:
            if app.poll() is None:
                sp.run(["taskkill.exe", "/T", "/F", "/PID", str(app.pid)], timeout=10, check=False)
                app.wait(timeout=5)
