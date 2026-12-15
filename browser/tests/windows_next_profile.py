"""Validate explicit metadata import and relaunch via the real Windows entry point."""
import ctypes
from ctypes import wintypes as w
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import time


def wait(check, process, description):
    for _ in range(240):
        if process.poll() is not None:
            raise RuntimeError(f"Browser exited early ({process.returncode}): {description}")
        if check():
            return
        time.sleep(0.25)
    raise RuntimeError(f"Timed out: {description}")


def close_window(process):
    user = ctypes.WinDLL("user32", use_last_error=True)
    cb_type = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    for name, args, result in (
        ("EnumWindows", (cb_type, w.LPARAM), w.BOOL),
        ("GetWindowThreadProcessId", (w.HWND, ctypes.POINTER(w.DWORD)), w.DWORD),
        ("IsWindowVisible", (w.HWND,), w.BOOL),
        ("GetWindow", (w.HWND, w.UINT), w.HWND),
        ("GetWindowTextW", (w.HWND, w.LPWSTR, ctypes.c_int), ctypes.c_int),
        ("GetClassNameW", (w.HWND, w.LPWSTR, ctypes.c_int), ctypes.c_int),
        ("PostMessageW", (w.HWND, w.UINT, w.WPARAM, w.LPARAM), w.BOOL),
    ):
        f = getattr(user, name)
        f.argtypes, f.restype = args, result

    windows = []
    matches = []

    @cb_type
    def find(hwnd, _):
        pid = w.DWORD()
        user.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value == process.pid:
            title = ctypes.create_unicode_buffer(256)
            cls = ctypes.create_unicode_buffer(256)
            user.GetWindowTextW(hwnd, title, len(title))
            user.GetClassNameW(hwnd, cls, len(cls))
            owner = user.GetWindow(hwnd, 4)  # GW_OWNER
            visible = bool(user.IsWindowVisible(hwnd))
            windows.append((hex(hwnd), title.value, cls.value, owner, visible))
            if visible and not owner and title.value == "Hwigoat The Next":
                matches.append(hwnd)
        return True

    def collect():
        windows.clear()
        matches.clear()
        if not user.EnumWindows(find, 0):
            raise ctypes.WinError(ctypes.get_last_error())
        return len(matches) == 1

    try:
        wait(collect, process, "one visible, unowned Hwigoat The Next window")
    except RuntimeError as exc:
        raise RuntimeError(f"{exc}; candidate windows: {windows!r}") from exc
    print(f"Closing main window {hex(matches[0])}; candidate windows: {windows!r}", flush=True)
    if not user.PostMessageW(matches[0], 0x0010, 0, 0):  # WM_CLOSE
        raise RuntimeError("Could not post WM_CLOSE to main window") from ctypes.WinError(ctypes.get_last_error())
    try:
        if process.wait(30):
            raise RuntimeError(f"Nonzero exit on closing: {process.returncode}")
    except subprocess.TimeoutExpired as exc:
        raise RuntimeError("WM_CLOSE was posted but the browser did not exit") from exc


def verify(exe, kind):
    visits = []
    lock = threading.Lock()

    class LocalPage(BaseHTTPRequestHandler):
        def do_GET(self):
            with lock:
                visits.append(self.path)
            reply = b"<!doctype html><title>Profile restart fixture</title><p>Test</p>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(reply)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(reply)

        def log_message(self, *_):
            pass

    with tempfile.TemporaryDirectory(prefix="hwigoat-profile-") as tmp:
        with ThreadingHTTPServer(("127.0.0.1", 0), LocalPage) as server:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                base = Path(tmp)
                old_beta = Path("HwigoatRust-Cef-1.3.0-PublicBeta/browser.json")
                paths = {
                    "manual": (base / old_beta, "--import-130-beta-profile"),
                    "bridged": (base / "HwigoatRustSetup/next-130b/installed/data" / old_beta, "--import-130-bridged-profile"),
                    "stable": (base / "HwigoatRust/session.json", "--import-legacy-stable-profile"),
                }
                source, flag = paths[kind]
                dest = base / "HwigoatTheNext131WebView2" / "session.json"
                legacy = base / "HwigoatRust" / "untouched-profile-sentinel.txt"
                marker = base / "launch.ok"
                for file in (source, legacy):
                    file.parent.mkdir(parents=True, exist_ok=True)
                legacy.write_bytes(b"stable profile sentinel\n")
                prefix = f"http://127.0.0.1:{server.server_port}"
                src = {
                    "windows": [{"active": 2, "tabs": [
                        {"url": prefix + "/first", "title": "first"},
                        {"url": prefix + "/must-not-load#access_token=synthetic", "title": "discard"},
                        {"url": prefix + "/second", "title": "second"},
                    ]}],
                    "bookmarks": [{"url": "https://example.org/kept", "title": "keep"}],
                    "light": True, "memory_saver": False, "release_minutes": 30,
                    "cef_restore_tabs": True, "untrusted_extra": "must not migrate",
                }
                source.write_text(json.dumps(src), encoding="utf-8")
                original = source.read_bytes()
                env = os.environ.copy()
                for key in ("HWIGOAT_SMOKE_FILE", "HWIGOAT_SMOKE_MEDIA_DIR", "HWIGOAT_130_TEST_PROFILE",
                            "HWIGOAT_NATIVE_FRAME", "HWIGOAT_NATIVE_SHELL"):
                    env.pop(key, None)
                env.update(LOCALAPPDATA=str(base), HWIGOAT_LAUNCH_MARK=str(marker))
                for attempt, flags in enumerate(([flag], [], [flag])):
                    marker.unlink(missing_ok=True)
                    with lock:
                        visits.clear()
                    process = subprocess.Popen([str(exe), *flags], env=env)
                    try:
                        wait(lambda: marker.exists() and "version=1.3.1" in
                             marker.read_text(encoding="utf-8"), process, "normal startup marker")
                        def reached_selected():
                            with lock:
                                return "/second" in visits
                        wait(reached_selected, process, "restored selected tab HTTP request")
                        close_window(process)
                    finally:
                        if process.poll() is None:
                            process.terminate()
                            process.wait(10)

                    output = json.loads(dest.read_text(encoding="utf-8"))
                    state = output["windows"][0]
                    assert [t["url"] for t in state["tabs"]] == [prefix + "/first", prefix + "/second"], state
                    assert state["active"] == 1, state
                    assert output["bookmarks"][0]["title"] == ("keep" if attempt == 0 else "changed in Next")
                    assert output["light"] is True and output["memory_saver"] is False
                    assert output["release_minutes"] == 30 and output["auto_update"] is False
                    assert "untrusted_extra" not in output and source.read_bytes() == original
                    assert legacy.read_bytes() == b"stable profile sentinel\n"
                    with lock:
                        assert not any(x in visits for x in ("/first", "/must-not-load")), visits
                    stage = ("initial import", "plain relaunch", "repeat import")[attempt]
                    print(f"{stage}: selected tab requested; metadata persisted", flush=True)

                    if attempt == 0:
                        output["bookmarks"][0]["title"] = "changed in Next"
                        dest.write_text(json.dumps(output), encoding="utf-8")
            finally:
                server.shutdown()


if __name__ == "__main__":
    for kind in ("manual", "bridged", "stable"):
        print(f"Testing {kind} source", flush=True)
        verify(Path(sys.argv[1]).resolve(strict=True), kind)
