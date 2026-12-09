"""Benchmark exact Windows browser binaries on one controlled loopback fixture."""
from __future__ import annotations

import argparse
import ctypes as C
from ctypes import wintypes as W
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import statistics as S
import subprocess as SP
import threading
import time

MIB = 1 << 20
BASELINE_SHA = "ff3a0a42ead084df1f9b2f547b15a1ef9ac2d953201e1e94a9b878a63de8c4ea"
ARTIFACT_RUN = "48068085972"
ARTIFACT_ID = "16171314954"
URL = re.compile(r"^/(page|paint)/([a-z0-9-]{1,60})/([1-9]|1[0-9]|20)(?:/([a-f0-9]{12}))?$")
SECONDS_TO_SETTLE = 4
SAMPLES = 6
REPEATS = {1: 5, 5: 3, 20: 3}


def rgb(tab):
    return (32 + tab * 9, 55 + tab * 5, 199 - tab * 6)


def page(tab, trial):
    base = "/paint/" + trial + "/" + str(tab) + "/"
    return f"""<!doctype html><meta charset=utf-8><title>Hwigoat benchmark tab {tab}</title>
<style>html,body{{margin:0;height:100%;background:rgb{rgb(tab)}}}
main{{width:300px;height:170px;overflow:hidden;color:white;contain:strict}}</style>
<main><h1>Hwigoat loopback fixture</h1></main><script>
const marker = [...crypto.getRandomValues(new Uint8Array(6))].map(x=>x.toString(16).padStart(2,'0')).join('');
const main = document.querySelector('main'), frag = document.createDocumentFragment();
for(let i=0;i<600;i++) {{let e=document.createElement('span');e.textContent=' fixture-'+i;frag.append(e);}}
main.append(frag);
window.fixtureBuffer = new Uint8Array(2*1024*1024);
for(let i=0;i<window.fixtureBuffer.length;i+=4096) window.fixtureBuffer[i]=i/4096;
function visible() {{
  if(document.visibilityState!=='visible') return;
  requestAnimationFrame(()=>requestAnimationFrame(()=>{{
    if(document.visibilityState==='visible') fetch({json.dumps(base)}+marker,{{cache:'no-store'}}).catch(()=>{{}});
  }}));
}}
addEventListener('load',visible);
document.addEventListener('visibilitychange',visible);
</script>""".encode()


class Fixture:
    def __init__(self):
        self.lock = threading.Lock()
        self.events = []
        self.loads = []
        fixture = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                match = URL.fullmatch(self.path)
                if not match:
                    self.send_error(404)
                    return
                kind, trial, tab, nonce = match.groups()
                tab = int(tab)
                if kind == "page" and nonce is None:
                    body = page(tab, trial)
                    with fixture.lock:
                        fixture.loads.append((trial, tab))
                elif kind == "paint" and nonce is not None:
                    body = b""
                    with fixture.lock:
                        fixture.events.append((trial, tab, nonce, time.perf_counter()))
                else:
                    self.send_error(404)
                    return
                self.send_response(200 if body else 204)
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                if body:
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                self.end_headers()
                if body:
                    self.wfile.write(body)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.worker = threading.Thread(target=self.server.serve_forever, daemon=True)

    def __enter__(self):
        self.worker.start()
        return self

    def __exit__(self, *_):
        self.server.shutdown()
        self.server.server_close()
        self.worker.join()

    def address(self, trial, tab):
        return f"http://127.0.0.1:{self.server.server_port}/page/{trial}/{tab}"

    def wait(self, trial, tab, since=0, timeout=18):
        end = time.perf_counter() + timeout
        while time.perf_counter() < end:
            with self.lock:
                hits = [e for e in self.events if e[0] == trial and e[1] == tab and e[3] >= since]
                if hits:
                    return hits[0][2]
            time.sleep(0.025)
        return None

    def loaded_once(self, trial, count):
        with self.lock:
            return sorted(tab for name, tab in self.loads if name == trial) == list(range(1, count + 1))


class Keyboard(C.Structure):
    _fields_ = [("vk", W.WORD), ("scan", W.WORD), ("flags", W.DWORD), ("time", W.DWORD), ("extra", C.c_size_t)]


class Mouse(C.Structure):
    _fields_ = [("x", W.LONG), ("y", W.LONG), ("data", W.DWORD), ("flags", W.DWORD), ("time", W.DWORD), ("extra", C.c_size_t)]


class Payload(C.Union):
    _fields_ = [("keyboard", Keyboard), ("mouse", Mouse)]


class Input(C.Structure):
    _fields_ = [("kind", W.DWORD), ("payload", Payload)]


class Entry(C.Structure):
    _fields_ = [("size", W.DWORD), ("usage", W.DWORD), ("pid", W.DWORD),
                ("heap", C.c_size_t), ("module", W.DWORD), ("threads", W.DWORD),
                ("parent", W.DWORD), ("priority", W.LONG), ("flags", W.DWORD),
                ("exe", W.WCHAR * 260)]


class Counters(C.Structure):
    _fields_ = [("size", W.DWORD), ("faults", W.DWORD)] + [
        (name, C.c_size_t) for name in ("peak_work", "work", "peak_pool", "pool", "peak_nonpaged",
                                       "nonpaged", "pagefile", "peak_pagefile", "private")
    ]


def bind(dll, name, restype, *args):
    f = getattr(dll, name)
    f.restype, f.argtypes = restype, list(args)
    return f


def descendants(rows, pid):
    """Only processes whose ancestry reaches this exact trial root."""
    result = {pid}
    while True:
        expanded = result | {child for child, (parent, _) in rows.items() if parent in result}
        if expanded == result:
            return result
        result = expanded


class UnicodeString(C.Structure):
    _fields_ = [("length", W.USHORT), ("maximum_length", W.USHORT),
                ("buffer", C.c_void_p)]


def process_role(args, image, is_root):
    if is_root:
        return "browser" if image == "hwigoatrustcef.exe" else "app"
    if image not in ("hwigoatrustcef.exe", "msedgewebview2.exe"):
        return "other"
    if args is None:
        return "unknown"
    roles = {"renderer", "gpu-process", "utility", "crashpad-handler",
             "broker", "zygote", "ppapi", "ppapi-broker"}
    for i, arg in enumerate(args[1:], 1):
        if arg.startswith("--type="):
            role = arg.partition("=")[2]
        elif arg == "--type":
            role = args[i + 1] if i + 1 < len(args) else ""
        else:
            continue
        return role if role in roles else "other"
    return "browser"


class Windows:
    def __init__(self):
        u, g, k, p = map(C.WinDLL, ("user32", "gdi32", "kernel32", "psapi"))
        self.callback = C.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
        self.enum = bind(u, "EnumWindows", W.BOOL, self.callback, W.LPARAM)
        self.visible = bind(u, "IsWindowVisible", W.BOOL, W.HWND)
        self.pid = bind(u, "GetWindowThreadProcessId", W.DWORD, W.HWND, C.POINTER(W.DWORD))
        self.title_len = bind(u, "GetWindowTextLengthW", C.c_int, W.HWND)
        self.foreground = bind(u, "GetForegroundWindow", W.HWND)
        self.fore = bind(u, "SetForegroundWindow", W.BOOL, W.HWND)
        self.show = bind(u, "ShowWindow", W.BOOL, W.HWND, C.c_int)
        self.pos = bind(u, "SetWindowPos", W.BOOL, W.HWND, W.HWND, C.c_int, C.c_int, C.c_int, C.c_int, W.UINT)
        self.rect = bind(u, "GetWindowRect", W.BOOL, W.HWND, C.POINTER(W.RECT))
        self.input = bind(u, "SendInput", W.UINT, W.UINT, C.POINTER(Input), C.c_int)
        self.message = bind(u, "PostMessageW", W.BOOL, W.HWND, W.UINT, W.WPARAM, W.LPARAM)
        self.dc = bind(u, "GetDC", W.HDC, W.HWND)
        self.release_dc = bind(u, "ReleaseDC", C.c_int, W.HWND, W.HDC)
        self.pixel = bind(g, "GetPixel", W.DWORD, W.HDC, C.c_int, C.c_int)
        self.snapshot = bind(k, "CreateToolhelp32Snapshot", W.HANDLE, W.DWORD, W.DWORD)
        self.first = bind(k, "Process32FirstW", W.BOOL, W.HANDLE, C.POINTER(Entry))
        self.next = bind(k, "Process32NextW", W.BOOL, W.HANDLE, C.POINTER(Entry))
        self.open = bind(k, "OpenProcess", W.HANDLE, W.DWORD, W.BOOL, W.DWORD)
        self.close = bind(k, "CloseHandle", W.BOOL, W.HANDLE)
        self.memory = bind(p, "GetProcessMemoryInfo", W.BOOL, W.HANDLE, C.POINTER(Counters), W.DWORD)
        self.process_times = bind(k, "GetProcessTimes", W.BOOL, W.HANDLE,
                                  *([C.POINTER(W.FILETIME)] * 4))
        self.query_process = bind(C.WinDLL("ntdll"), "NtQueryInformationProcess",
                                  W.LONG, W.HANDLE, W.ULONG, C.c_void_p,
                                  W.ULONG, C.POINTER(W.ULONG))
        self.argv = bind(C.WinDLL("shell32"), "CommandLineToArgvW",
                         C.POINTER(W.LPWSTR), W.LPCWSTR, C.POINTER(C.c_int))
        self.local_free = bind(k, "LocalFree", C.c_void_p, C.c_void_p)
        bind(u, "SetProcessDPIAware", W.BOOL)()

    def get_window(self, app):
        end = time.perf_counter() + 30
        while time.perf_counter() < end and app.poll() is None:
            matched = []

            @self.callback
            def visit(hwnd, _):
                pid = W.DWORD()
                self.pid(hwnd, C.byref(pid))
                if pid.value == app.pid and self.visible(hwnd) and self.title_len(hwnd):
                    matched.append(hwnd)
                return True

            self.enum(visit, 0)
            if matched:
                return matched[0]
            time.sleep(0.1)
        raise RuntimeError(f"No visible desktop window for PID {app.pid} (exit {app.poll()})")

    def keys(self, *events):
        seq = (Input * len(events))()
        for i, (vk, scan, flags) in enumerate(events):
            seq[i].kind = 1
            seq[i].payload.keyboard = Keyboard(vk, scan, flags, 0, 0)
        if self.input(len(seq), seq, C.sizeof(Input)) != len(seq):
            raise RuntimeError("Windows did not accept native keyboard input")

    def focus(self, hwnd, app):
        self.show(hwnd, 9)  # SW_RESTORE
        if self.foreground() != hwnd:
            self.fore(hwnd)
            if self.foreground() != hwnd:
                # The same native AppActivate path used by the project's PiP smoke.
                SP.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                        f"if (!(New-Object -ComObject WScript.Shell).AppActivate({app.pid})) {{ exit 1 }}"],
                       check=True, timeout=10, creationflags=SP.CREATE_NO_WINDOW)
        if self.foreground() != hwnd:
            raise RuntimeError("Browser is not the foreground desktop window")
        # Both normal browser windows are sampled at identical outer size.
        w = bind(C.WinDLL("user32"), "GetSystemMetrics", C.c_int, C.c_int)
        width, height = min(1000, w(0) - 40), min(740, w(1) - 80)
        if width < 760 or height < 520 or not self.pos(hwnd, None, 15, 15, width, height, 0x14):
            raise RuntimeError("Desktop is too small to compare equivalent windows")

    def ctrl(self, hwnd, vk):
        if self.foreground() != hwnd:
            raise RuntimeError("Foreground changed before native shortcut")
        self.keys((0x11, 0, 0), (vk, 0, 0), (vk, 0, 2), (0x11, 0, 2))

    def navigate(self, hwnd, url):
        self.ctrl(hwnd, 0x4C)  # Ctrl+L
        time.sleep(0.13)
        chars = [(0, ord(char), flags) for char in url for flags in (4, 6)]
        self.keys(*chars)
        time.sleep(0.10)
        self.keys((13, 0, 0), (13, 0, 2))

    def get_color(self, hwnd):
        if self.foreground() != hwnd:
            raise RuntimeError("Foreground changed during switch sampling")
        rect = W.RECT()
        if not self.rect(hwnd, C.byref(rect)):
            return None
        dc = self.dc(None)
        if not dc:
            return None
        try:
            color = self.pixel(dc, (rect.left + rect.right) // 2, (rect.top + rect.bottom) // 2)
        finally:
            self.release_dc(None, dc)
        return None if color == 0xFFFFFFFF else (color & 255, (color >> 8) & 255, (color >> 16) & 255)

    def rows(self):
        handle = self.snapshot(2, 0)  # TH32CS_SNAPPROCESS
        if handle in (None, C.c_void_p(-1).value):
            raise RuntimeError("Windows process inventory failed")
        entry, result = Entry(), {}
        entry.size = C.sizeof(Entry)
        try:
            if not self.first(handle, C.byref(entry)):
                raise RuntimeError("Windows process inventory was empty")
            while True:
                result[entry.pid] = (entry.parent, entry.exe.casefold())
                if not self.next(handle, C.byref(entry)):
                    break
        finally:
            self.close(handle)
        return result

    def process_diagnostics(self, handle, image, is_root):
        # Query the same handle as the memory counter, never reopen by PID.
        times = [W.FILETIME() for _ in range(4)]
        created = None
        if self.process_times(handle, *(C.byref(t) for t in times)):
            created = (times[0].dwHighDateTime << 32) | times[0].dwLowDateTime
        role = process_role(None, image, is_root)
        if role == "unknown":
            # ProcessCommandLineInformation (60). Keep raw text transient;
            # only the allowlisted role is emitted. Never log query contents.
            needed = W.ULONG()
            self.query_process(handle, 60, None, 0, C.byref(needed))
            if C.sizeof(UnicodeString) <= needed.value <= 262144:
                buf = C.create_string_buffer(needed.value)
                if self.query_process(handle, 60, buf, len(buf), C.byref(needed)) == 0:
                    value = UnicodeString.from_buffer(buf)
                    start = C.addressof(buf)
                    if (value.buffer and value.length % 2 == 0 and
                            start <= value.buffer <= start + len(buf) and
                            value.length <= start + len(buf) - value.buffer):
                        raw = C.wstring_at(value.buffer, value.length // 2)
                        argc = C.c_int()
                        argv = self.argv(raw, C.byref(argc))
                        if argv:
                            try:
                                role = process_role([argv[i] for i in range(argc.value)],
                                                    image, is_root)
                            finally:
                                self.local_free(C.cast(argv, C.c_void_p))
        return {"process_type": role, "created_filetime_100ns": created}

    def private_bytes(self, root, name):
        rows = self.rows()
        if root not in rows:
            raise RuntimeError("Browser exited before memory sampling")
        tree = descendants(rows, root)
        expected = "msedgewebview2.exe" if name == "webview2" else "hwigoatrustcef.exe"
        if not any(pid != root and rows[pid][1] == expected for pid in tree):
            raise RuntimeError(f"No attributable {expected} engine descendants")
        total = 0
        evidence = []
        for pid in sorted(tree):
            handle = self.open(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
            if not handle:
                raise RuntimeError(f"Cannot read descendant private bytes (PID {pid})")
            try:
                counters = Counters()
                counters.size = C.sizeof(Counters)
                if not self.memory(handle, C.byref(counters), counters.size):
                    raise RuntimeError(f"Cannot read descendant private bytes (PID {pid})")
                total += counters.private
                parent, image = rows[pid]
                diagnostic = {"process_type": "unknown", "created_filetime_100ns": None}
                try:
                    diagnostic = self.process_diagnostics(handle, image, pid == root)
                except (OSError, ValueError, OverflowError):
                    pass  # Optional metadata must not reject a memory sample.
                evidence.append(dict(pid=pid, parent=parent, image=image,
                                     private_bytes=counters.private, **diagnostic))
            finally:
                self.close(handle)
        if total <= 0:
            raise RuntimeError("Invalid Private Bytes counter")
        return total, len(tree), evidence


def pixel_transition(win, hwnd, tab, timeout=0.45):
    start = time.perf_counter()
    win.ctrl(hwnd, 9)
    end = start + timeout
    while time.perf_counter() < end:
        if win.get_color(hwnd) == rgb(tab):
            return (time.perf_counter() - start) * 1000
        time.sleep(0.008)
    return None


def prepare_profile(base, name, url):
    if name == "webview2":
        profile = base / "HwigoatRust" / "session.json"
        seeds = {"tabs": [{"title": "Hwigoat loopback fixture", "url": url}], "active": 0}
    else:
        profile = base / "HwigoatRust-Cef-Beta3" / "browser.json"
        seeds = {}
    profile.parent.mkdir(parents=True)
    profile.write_text(json.dumps(dict(seeds, auto_update=False, auto_release=False)), encoding="utf-8")


def run_trial(win, fixture, exe, name, repeat, count, root):
    trial = f"{name}-{repeat}-{count}"
    directory = root / trial
    directory.mkdir(parents=True)
    first = fixture.address(trial, 1)
    prepare_profile(directory, name, first)
    env = dict(os.environ, LOCALAPPDATA=str(directory))
    for key in list(env):
        if key.upper().startswith("HWIGOAT_"):
            del env[key]
    cmd = [str(exe)]
    if name == "cef":
        cmd.append("--url=" + first)
    log = (directory / "trial.log").open("w", encoding="utf-8")
    launched = time.perf_counter()
    app = SP.Popen(cmd, env=env, cwd=exe.parent, stdout=log, stderr=log)
    hwnd = None
    try:
        hwnd = win.get_window(app)
        win.focus(hwnd, app)
        tokens = {}
        tokens[1] = fixture.wait(trial, 1)
        if not tokens[1]:
            raise RuntimeError("Initial loopback document did not become visible")
        with fixture.lock:
            first_paint_ms = min((e[3]-launched)*1000 for e in fixture.events if e[0]==trial and e[1]==1)
        if repeat == 1 and count == 1:
            from PIL import ImageGrab
            rect = W.RECT()
            if not win.rect(hwnd, C.byref(rect)):
                raise RuntimeError("Could not obtain window capture bounds")
            ImageGrab.grab(bbox=(rect.left,rect.top,rect.right,rect.bottom)).save(root / (name+"-desktop.png"))
        if name == "cef":
            get_title=bind(C.WinDLL("user32"),"GetWindowTextW",C.c_int,W.HWND,W.LPWSTR,C.c_int)
            deadline=time.monotonic()+20
            while time.monotonic()<deadline and app.poll() is None:
                title=C.create_unicode_buffer(512)
                get_title(hwnd,title,len(title))
                if title.value.endswith("CEF UI ready"):
                    break
                time.sleep(0.05)
            else:
                raise RuntimeError("CEF shell did not acknowledge its initial render")
        for tab in range(2, count + 1):
            win.ctrl(hwnd, 0x54)  # Ctrl+T
            time.sleep(0.33)
            win.navigate(hwnd, fixture.address(trial, tab))
            tokens[tab] = fixture.wait(trial, tab)
            if not tokens[tab]:
                raise RuntimeError(f"Native tab {tab} did not load the fixture")
        # Verify an entire warm cycle before sampling memory. The observed
        # document nonce must match first load, and no extra HTTP reload is allowed.
        pixels = count > 1 and win.get_color(hwnd) == rgb(count)
        times = []
        last = count
        for tab in range(1, count + 1) if count > 1 else ():
            since = time.perf_counter()
            if pixels and win.get_color(hwnd) == rgb(last):
                switched = pixel_transition(win, hwnd, tab)
                if switched is None:
                    pixels = False
                else:
                    times.append(switched)
            else:
                pixels = False
                win.ctrl(hwnd, 9)
            observed = fixture.wait(trial, tab, since, timeout=10)
            if observed != tokens[tab]:
                raise RuntimeError(f"Tab {tab} did not return the same visible live document")
            last = tab
        if not fixture.loaded_once(trial, count):
            raise RuntimeError("Loopback tab loads differed from the exact requested count")
        time.sleep(SECONDS_TO_SETTLE)
        samples = []
        for _ in range(SAMPLES):
            for attempt in range(3):
                try:
                    samples.append(win.private_bytes(app.pid, name))
                    break
                except RuntimeError:
                    if attempt == 2:
                        raise
                    time.sleep(0.25)
            time.sleep(1)
        if not fixture.loaded_once(trial, count):
            raise RuntimeError("Unexpected tab reload during memory sampling")
        return {"browser": name, "trial": repeat, "tabs": count, "private_bytes": [a for a, _, _ in samples],
                "process_counts": [b for _, b, _ in samples], "process_tree_samples": [c for _, _, c in samples], "warm_pixels_ms": times if pixels else [], "first_paint_ms":first_paint_ms}
    finally:
        if app.poll() is None:
            if hwnd:
                win.message(hwnd, 0x0010, 0, 0)  # WM_CLOSE, not a forced shutdown
            try:
                app.wait(timeout=8)
            except SP.TimeoutExpired:
                SP.run(["taskkill.exe", "/T", "/F", "/PID", str(app.pid)], timeout=10, check=False)
                app.wait(timeout=5)
        log.close()
        time.sleep(1.0)


def median_private(rows):
    return S.median(S.median(row["private_bytes"]) for row in rows) / MIB


def report(results, failures):
    lines = [
        "# Hwigoat Rust same-runner browser benchmark",
        "",
        f"1.2.5C installer SHA-256 `{BASELINE_SHA}`; CEF candidate artifact `{ARTIFACT_ID}` from run `{ARTIFACT_RUN}`.",
        "Fresh local profiles, default balanced/no-reclaim policies, identical loopback pages, alternating run order.",
        "Memory is the median of per-trial medians (six 1-second Private Bytes samples after settling), totaling the complete application-descendant process tree.",
        "Warm switching is reported only when every switch was observed as the expected new pixel in the foreground window. This includes keyboard dispatch and display sampling (~8 ms polling), not browser-internal time.",
        "",
        "| Resident tabs | Verified trials per browser | 1.2.5C Private MiB | CEF candidate Private MiB | Beta vs 1.2.5C | 1.2.5C warm pixel median | Beta warm pixel median |",
        "| ---: | :--- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for count in sorted({row["tabs"] for row in results} | {1, 5, 20}):
        a = [row for row in results if row["tabs"] == count and row["browser"] == "webview2"]
        b = [row for row in results if row["tabs"] == count and row["browser"] == "cef"]
        n = REPEATS[count]
        if len(a) != n or len(b) != n:
            lines.append(f"| {count} | {len(a)} 1.2.5C / {len(b)} Beta; incomplete | — | — | — | — | — |")
            continue
        x, y = median_private(a), median_private(b)
        lat_a = [ms for row in a for ms in row["warm_pixels_ms"]]
        lat_b = [ms for row in b for ms in row["warm_pixels_ms"]]
        timing = count > 1 and len(lat_a) == len(lat_b) == n * count
        text_a = f"{S.median(lat_a):.0f} ms" if timing else "not measured"
        text_b = f"{S.median(lat_b):.0f} ms" if timing else "not measured"
        lines.append(f"| {count} | {n} / {n} | {x:.1f} | {y:.1f} | {(y / x - 1) * 100:+.1f}% | {text_a} | {text_b} |")
        a_mib = [S.median(r["private_bytes"])/MIB for r in a]
        b_mib = [S.median(r["private_bytes"])/MIB for r in b]
        print(f"TRIAL MEDIANS {count}: 1.2.5C {a_mib!r}; CEF {b_mib!r}", flush=True)
    first = {name:[r["first_paint_ms"] for r in results if r["browser"]==name and r["tabs"]==1] for name in ("webview2","cef")}
    if all(len(values)==REPEATS[1] for values in first.values()):
        lines += ["",f"Launch to first visible loopback paint acknowledgement (median of five fresh-profile launches): 1.2.5C {S.median(first['webview2']):.0f} ms; CEF candidate {S.median(first['cef']):.0f} ms."]
    else:
        lines += ["","Startup comparison incomplete; no inferred numbers."]
    lines += ["", "One Windows CI machine and synthetic pages only. Startup includes process creation, engine initialization, first page rendering, foreground state and fixture acknowledgement; no conclusion on real websites, video/PiP, battery or CPU."]
    if failures:
        lines += ["", "Incomplete trials (excluded):"] + [f"- {item}" for item in failures]
    return "\n".join(lines) + "\n"


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--rc", type=Path, required=True)
    parser.add_argument("--cef", type=Path, required=True)
    parser.add_argument("--scratch", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if os.name != "nt":
        parser.error("requires a Windows desktop")
    names = {"webview2": args.rc.resolve(strict=True), "cef": args.cef.resolve(strict=True)}
    args.scratch.mkdir(parents=True, exist_ok=False)
    args.out.mkdir(parents=True, exist_ok=False)
    results, failures = [], []
    with Fixture() as fixture:
        win = Windows()
        for count in (1, 5, 20):
            for rep in range(1, REPEATS[count]+1):
                order = ("webview2", "cef") if (rep + (count != 1)) % 2 else ("cef", "webview2")
                for name in order:
                    try:
                        row = run_trial(win, fixture, names[name], name, rep, count, args.scratch.resolve())
                        results.append(row)
                        print(f"PASS {name} {count} tab(s) repeat {rep}: {S.median(row['private_bytes'])/MIB:.1f} MiB", flush=True)
                    except (OSError, RuntimeError, SP.SubprocessError) as err:
                        failure = f"{name} {count} tab(s) repeat {rep}: {err}"
                        failures.append(failure)
                        print(f"UNMEASURED {failure}", flush=True)
    for image in args.scratch.glob("*-desktop.png"):
        (args.out/image.name).write_bytes(image.read_bytes())
    document = report(results, failures)
    (args.out / "report.md").write_text(document, encoding="utf-8")
    (args.out / "samples.json").write_text(json.dumps({"results": results, "failures": failures,
        "binary_sha256": {name: sha(path) for name, path in names.items()}}, indent=2), encoding="utf-8")
    print(document)
    return 0 if all(
        sum(r["browser"] == name and r["tabs"] == count for r in results) == repeats
        for name in names for count,repeats in REPEATS.items()) else 1


if __name__ == "__main__":
    raise SystemExit(main())
