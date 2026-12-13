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
BASELINE_SHA = os.environ.get("BENCH_BASELINE_SHA", "d2e14f372027a7c06bf37f675aa6c5924ddf478f7e010c0f2d00061192ab4d63")
BASELINE_LABEL = os.environ.get("BENCH_BASELINE_LABEL", "1.2.4 RC")
ARTIFACT_RUN = os.environ.get("GITHUB_RUN_ID", "local")
ARTIFACT_ID = os.environ.get("BETA_ARTIFACT_ID", "same-run build")
URL = re.compile(r"^/(page|paint)/([a-z0-9-]{1,60})/([1-9]|1[0-9]|20)(?:/([a-f0-9]{12}))?$")
SECONDS_TO_SETTLE = 4
SAMPLES = 6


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


def descendants(rows, pid, read_created):
    """Traverse only live ancestry. Toolhelp parent PIDs can outlive their owner.

    The reader gets the validated parent birth time. Never visit a subtree
    rooted at a process older than its purported parent, even if that subtree
    contains newer processes. Do not filter descendants by image or memory size.
    """
    children = {}
    for child, (parent, _) in rows.items():
        # A recycled PID can even point back to the measuring process.
        # The launched root has independent identity and no incoming edge.
        if child != pid:
            children.setdefault(parent, []).append(child)
    if pid not in rows:
        raise ValueError("missing trial root")
    pending = [(pid, 0)]
    result = set()
    while pending:
        current, parent_start = pending.pop()
        if current in result:
            raise ValueError("cycle in process ancestry")
        start = read_created(current, parent_start)
        if not isinstance(start, int) or start <= 0:
            raise ValueError("missing process creation time")
        if start < parent_start:
            continue
        result.add(current)
        pending.extend((child, start) for child in children.get(current, ()))
    return result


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
        self.process_times = bind(k, "GetProcessTimes", W.BOOL, W.HANDLE, *([C.POINTER(W.FILETIME)] * 4))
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

    def private_bytes(self, root, name, details=False):
        rows = self.rows()
        if root not in rows:
            raise RuntimeError("Browser exited before memory sampling")
        total = 0
        evidence = []

        def sample(pid, parent_start):
            nonlocal total
            handle = self.open(0x1000, False, pid)  # PROCESS_QUERY_LIMITED_INFORMATION
            if not handle:
                raise RuntimeError(f"Cannot open descendant (PID {pid})")
            try:
                created, exited, kernel, user = (W.FILETIME() for _ in range(4))
                if not self.process_times(handle, C.byref(created), C.byref(exited), C.byref(kernel), C.byref(user)):
                    raise RuntimeError(f"Cannot identify descendant creation time (PID {pid})")
                start = (created.dwHighDateTime << 32) | created.dwLowDateTime
                if start < parent_start:
                    print(f"STALE-PARENT child={pid} parent={rows[pid][0]} older_by_100ns={parent_start-start}")
                    return start
                counters = Counters()
                counters.size = C.sizeof(Counters)
                if not self.memory(handle, C.byref(counters), counters.size):
                    raise RuntimeError(f"Cannot read descendant private bytes (PID {pid})")
                total += counters.private
                if details:
                    evidence.append({"pid": pid, "parent": rows[pid][0], "image": rows[pid][1],
                                     "private_bytes": int(counters.private), "working_set": int(counters.work),
                                     "created_filetime_100ns": start})
                return start
            finally:
                self.close(handle)

        tree = descendants(rows, root, sample)
        expected = "msedgewebview2.exe" if name == "webview2" else "hwigoatrustcef.exe"
        if not any(pid != root and rows[pid][1] == expected for pid in tree):
            raise RuntimeError(f"No attributable {expected} engine descendants")
        if total <= 0:
            raise RuntimeError("Invalid Private Bytes counter")
        return (total, len(tree), evidence) if details else (total, len(tree))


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


def run_trial(win, fixture, exe, name, repeat, count, root, *, chrome_mode=None):
    if chrome_mode not in (None, "html", "native") or (chrome_mode is not None and name != "cef"):
        raise ValueError("Chrome A/B requires the same CEF executable")
    label = f"cef-{chrome_mode}" if chrome_mode else name
    trial = f"{label}-{repeat}-{count}"
    directory = root / trial
    directory.mkdir(parents=True)
    first = fixture.address(trial, 1)
    prepare_profile(directory, name, first)
    env = dict(os.environ, LOCALAPPDATA=str(directory))
    for key in list(env):
        if key.upper().startswith("HWIGOAT_"):
            del env[key]
    trace = directory / "chrome.log"
    if chrome_mode:
        env["HWIGOAT_CHROME_DIAGNOSTICS"] = str(trace)
        if chrome_mode == "native":
            env["HWIGOAT_DEV_NATIVE_CHROME"] = "1"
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
            ImageGrab.grab(bbox=(rect.left,rect.top,rect.right,rect.bottom)).save(root / (label+"-desktop.png"))
        if name == "cef" and chrome_mode != "native":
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
        if chrome_mode:
            native_marker = "dev native chrome: skipping dedicated chrome BrowserView/context"
            deadline = time.monotonic() + 8
            while time.monotonic() < deadline and app.poll() is None:
                trace_text = trace.read_text(encoding="utf-8", errors="replace") if trace.exists() else ""
                actual_native = native_marker in trace_text
                actual_html = "command: ui_rendered" in trace_text
                correct = (actual_native and not actual_html) if chrome_mode == "native" else (actual_html and not actual_native)
                if correct and win.get_color(hwnd) == rgb(1):
                    break
                time.sleep(0.1)
            else:
                raise RuntimeError(f"{chrome_mode} chrome mode or real initial paint was not confirmed")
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
                    samples.append(win.private_bytes(app.pid, name, details=True))
                    break
                except RuntimeError:
                    if attempt == 2:
                        raise
                    time.sleep(0.25)
            time.sleep(1)
        if not fixture.loaded_once(trial, count):
            raise RuntimeError("Unexpected tab reload during memory sampling")
        result = {"browser": label, "trial": repeat, "tabs": count, "private_bytes": [s[0] for s in samples],
                  "process_counts": [s[1] for s in samples], "warm_pixels_ms": times if pixels else [], "first_paint_ms":first_paint_ms}
        result["process_tree_samples"] = [s[2] for s in samples]
        if chrome_mode:
            if win.get_color(hwnd) != rgb(count):
                raise RuntimeError("Final live page was not visible during memory sampling")
            result["chrome_mode_verified"] = chrome_mode
            if not win.message(hwnd, 0x0010, 0, 0) or app.wait(timeout=12) != 0:
                raise RuntimeError("A/B candidate did not close cleanly")
        return result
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
        f"{BASELINE_LABEL} installer SHA-256 `{BASELINE_SHA}`; Beta 3 artifact `{ARTIFACT_ID}` from run `{ARTIFACT_RUN}`.",
        "Fresh local profiles, default balanced/no-reclaim policies, identical loopback pages, alternating run order.",
        "Memory is the median of per-trial medians (six 1-second Private Bytes samples after settling), totaling the complete application-descendant process tree.",
        "Warm switching is reported only when every switch was observed as the expected new pixel in the foreground window. This includes keyboard dispatch and display sampling (~8 ms polling), not browser-internal time.",
        "",
        f"| Resident tabs | Verified trials per browser | {BASELINE_LABEL} Private MiB | Beta 3 Private MiB | Beta vs baseline | Baseline warm pixel median | Beta warm pixel median |",
        "| ---: | :--- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for count in sorted({row["tabs"] for row in results} | {1, 5, 20}):
        a = [row for row in results if row["tabs"] == count and row["browser"] == "webview2"]
        b = [row for row in results if row["tabs"] == count and row["browser"] == "cef"]
        if len(a) != 3 or len(b) != 3:
            lines.append(f"| {count} | {len(a)} RC / {len(b)} Beta; incomplete | — | — | — | — | — |")
            continue
        x, y = median_private(a), median_private(b)
        lat_a = [ms for row in a for ms in row["warm_pixels_ms"]]
        lat_b = [ms for row in b for ms in row["warm_pixels_ms"]]
        timing = count > 1 and len(lat_a) == len(lat_b) == 3 * count
        text_a = f"{S.median(lat_a):.0f} ms" if timing else "not measured"
        text_b = f"{S.median(lat_b):.0f} ms" if timing else "not measured"
        lines.append(f"| {count} | 3 / 3 | {x:.1f} | {y:.1f} | {(y / x - 1) * 100:+.1f}% | {text_a} | {text_b} |")
    first = {name:[r["first_paint_ms"] for r in results if r["browser"]==name and r["tabs"]==1] for name in ("webview2","cef")}
    if all(len(values)==3 for values in first.values()):
        lines += ["",f"Launch to first visible loopback paint acknowledgement (median of three fresh-profile launches): {BASELINE_LABEL} {S.median(first['webview2']):.0f} ms; Beta 3 {S.median(first['cef']):.0f} ms."]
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
            for rep in range(1, 4):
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
        "baseline_label": BASELINE_LABEL, "baseline_installer_sha256": BASELINE_SHA,
        "binary_sha256": {name: sha(path) for name, path in names.items()}}, indent=2), encoding="utf-8")
    print(document)
    return 0 if all(
        sum(r["browser"] == name and r["tabs"] == count for r in results) == 3
        for name in names for count in (1, 5, 20)) else 1


if __name__ == "__main__":
    raise SystemExit(main())
