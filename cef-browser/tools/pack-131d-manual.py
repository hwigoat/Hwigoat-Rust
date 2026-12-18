"""Build and independently exercise a manual-only Windows ZIP; no signatures or feeds."""
import ctypes as c
from ctypes import wintypes as w
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
from threading import Event, Thread
import time
import zipfile

NAME = "Hwigoat-The-Next-1.3.1d-Manual-Windows-x64.zip"
BROWSER = "Hwigoat-The-Next.exe"
NOTE = """휘고트 더 넥스트 1.3.1d — Windows x64 수동 다운로드

압축을 모두 푼 뒤 Hwigoat-The-Next.exe를 실행하세요. 일반 모드는 WebView2입니다.
별도로 CEF를 사용하려면 CEF 폴더를 유지하고 그 안의 HwigoatRustCef.exe를 실행하세요.
CEF는 별도 실행 파일이며 기본 브라우저 엔진을 바꾸지 않습니다.
기존 휘고트와 분리해서 배포하는 무서명 압축본입니다. 설치기나 자동 업데이트 파일이 아닙니다.
Windows 보안 경고를 우회하지 마세요. SHA256.txt에서 다운로드 무결성을 확인할 수 있습니다.
"""


def require(value, msg):
    if not value:
        raise RuntimeError(msg)


def digest(p):
    with p.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def snapshot(root):
    result = {}
    for p in sorted(root.rglob("*")):
        rel = p.relative_to(root).as_posix()
        flags = getattr(p.lstat(), "st_file_attributes", 0)
        require(not p.is_symlink() and not flags & 0x400, "linked package path")
        if p.is_dir():
            require(rel in {"CEF", "CEF/locales"}, "extra directory: " + rel)
            continue
        require(p.is_file() and re.fullmatch(r"(?:CEF/(?:locales/)?)?[A-Za-z0-9_.-]+", rel)
                and p.name not in {".", ".."} and p.stat().st_size > 0, "bad package path: " + rel)
        require(p.name.lower() not in {"update.json", "update.sig", "next-webview2-update.json",
                "next-webview2-update.sig", "setup.exe", "hwigoat-next-setup.exe", "hwigoat-next.exe"}
                and not p.name.lower().endswith((".msi", ".msix", ".pfx", ".pem")), "forbidden asset")
        result[rel] = digest(p)
    require(set(k for k in result if "/" not in k) == {BROWSER, "README-KO.txt"}, "extra top-level asset")
    require({"CEF/HwigoatRustCef.exe", "CEF/HwigoatRustCef.dll", "CEF/libcef.dll",
             "CEF/LICENSE.txt", "CEF/CREDITS.html", "CEF/UNSIGNED-DEV.txt"} <= result.keys(), "CEF incomplete")
    require(len(result) == len({k.lower() for k in result}), "duplicate paths")
    return result


def smoke(exe, tag):
    user32 = c.WinDLL("user32", use_last_error=True)
    enum_cb = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    user32.EnumWindows.argtypes = [enum_cb, w.LPARAM]
    user32.GetWindowThreadProcessId.argtypes = [w.HWND, c.POINTER(w.DWORD)]
    user32.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, c.c_int]
    user32.IsWindowVisible.argtypes = [w.HWND]
    user32.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
    loaded = Event()

    class Fixture(BaseHTTPRequestHandler):
        def do_GET(self):
            data = b"<!doctype html><title>Manual release fixture</title><main>WebView2</main>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            if self.path == "/manual-fixture":
                loaded.set()

        def log_message(self, *_):
            pass

    with tempfile.TemporaryDirectory() as td, ThreadingHTTPServer(("127.0.0.2", 0), Fixture) as srv:
        srv.daemon_threads = True
        t = Thread(target=srv.serve_forever, daemon=True)
        t.start()
        profile = Path(td) / "HwigoatTheNext131WebView2"
        profile.mkdir()
        url = f"http://127.0.0.2:{srv.server_port}/manual-fixture"
        session = profile / "session.json"
        session.write_text(json.dumps({"tabs": [{"url":url, "title":"Manual fixture"}], "active":0}), encoding="utf-8")
        env = {k:v for k,v in os.environ.items() if not k.upper().startswith(("HWIGOAT_", "WEBVIEW2_"))}
        env["LOCALAPPDATA"] = td
        proc = subprocess.Popen([str(exe)], cwd=exe.parent, env=env)
        try:
            deadline = time.monotonic() + 90
            matching = []
            @enum_cb
            def visit(hwnd, _):
                owner = w.DWORD()
                user32.GetWindowThreadProcessId(hwnd, c.byref(owner))
                title = c.create_unicode_buffer(512)
                user32.GetWindowTextW(hwnd, title, len(title))
                if owner.value == proc.pid and user32.IsWindowVisible(hwnd) and "Hwigoat The Next" in title.value:
                    matching.append((hwnd,title.value))
                return True
            while time.monotonic() < deadline and proc.poll() is None:
                matching.clear()
                user32.EnumWindows(visit, 0)
                if loaded.is_set() and matching:
                    break
                time.sleep(0.15)
            require(loaded.is_set() and matching, "normal extracted WebView2 EXE did not open and request content")
            require(user32.PostMessageW(matching[0][0], 0x0010, 0, 0), "failed native normal close")
            require(proc.wait(timeout=35) == 0 and "manual-fixture" in session.read_text(encoding="utf-8"),
                    "normal close or session save failed")
            require(not (Path(td)/"HwigoatTheNextUpdater").exists(), "manual launch created servicing state")
            print(f"PASS actual {tag} WebView2 launch: {matching[0][1]}; loopback content; normal close")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            srv.shutdown()


if __name__ == "__main__":
    browser, cef, work, out, commit = sys.argv[1:]
    browser, cef, work, out = map(Path, (browser, cef, work, out))
    require(bool(re.fullmatch(r"[a-f0-9]{40}", commit)), "source not pinned")
    stage = work / "layout"
    stage.mkdir(parents=True)
    out.mkdir()
    shutil.copyfile(browser, stage / BROWSER)
    (stage / "README-KO.txt").write_text(NOTE, encoding="utf-8")
    shutil.copytree(cef, stage / "CEF")
    expected = snapshot(stage)
    archive = out / NAME
    with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for member in sorted(expected):
            z.write(stage / member, member)
    before = digest(archive)
    extracted = work / "frozen"
    with zipfile.ZipFile(archive) as z:
        require(sorted(z.namelist()) == sorted(expected), "unexpected committed archive members")
        z.extractall(extracted)
    require(snapshot(extracted) == expected, "archive payload hash mismatch")
    smoke(extracted / BROWSER, "1.3.1d")
    subprocess.run([sys.executable,"cef-browser/tools/smoke-relaunch.py",str(extracted / "CEF" / "HwigoatRustCef.exe")],check=True)
    require(snapshot(extracted) == expected and digest(archive) == before, "frozen asset changed")
    (out/"SHA256.txt").write_text(f"{before}  {NAME}\n",encoding="ascii",newline="\n")
    (out/"MANUAL-PROVENANCE.json").write_text(json.dumps(dict(commit=commit, name=NAME, size=archive.stat().st_size,
        sha256=before, files=expected, deployment="unsigned-manual-only", update_feed=False),indent=2,sort_keys=True)+"\n",encoding="utf-8")
    print(f"PASS frozen combined manual ZIP {NAME}: {before}; members={len(expected)}")
