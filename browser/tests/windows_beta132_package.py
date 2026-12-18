"""Launch the exact ZIP payload in an isolated Windows profile twice."""
from hashlib import sha256
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
import threading
from zipfile import ZipFile

from windows_next_profile import close_window, wait


EXE = "Hwigoat-Browser-1.3.2-Beta-x64.exe"
PROFILE = "HwigoatTheNext132PublicBeta"
NAMES = {EXE, "README-ko.txt", "SHA256SUMS.txt"}


def verify(zip_path, evidence):
    visits = []
    lock = threading.Lock()

    class Page(BaseHTTPRequestHandler):
        def do_GET(self):
            with lock:
                visits.append(self.path)
            body = b"<!doctype html><title>Beta portability fixture</title><p>Working.</p>"
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_):
            pass

    # WebView2 can briefly hold synthetic profile files after the host exits.
    with tempfile.TemporaryDirectory(prefix="hwigoat-beta-", ignore_cleanup_errors=True) as tmp, (
        ThreadingHTTPServer(("127.0.0.1", 0), Page)
    ) as server:
        root = Path(tmp)
        payload = root / "휘고트 베타 검사"
        payload.mkdir()
        exe = payload / EXE
        with ZipFile(zip_path) as archive:
            rows = archive.infolist()
            assert len(rows) == 3 and {r.filename for r in rows} == NAMES, rows
            for name in sorted(NAMES):
                assert archive.getinfo(name).file_size <= (150 << 20 if name == EXE else 32768)
                (payload / name).write_bytes(archive.read(name))
        exe_bytes = exe.read_bytes()
        digest = sha256(exe_bytes).hexdigest()
        assert (payload / "SHA256SUMS.txt").read_text().split() == [digest, EXE]
        assert exe_bytes[:2] == b"MZ"
        pe_header, = struct.unpack_from("<I", exe_bytes, 0x3C)
        magic, machine = struct.unpack_from("<4sH", exe_bytes, pe_header)
        assert (magic, machine) == (b"PE\0\0", 0x8664), (magic, machine)
        readme = (payload / "README-ko.txt").read_text(encoding="utf-8")
        assert all(text in readme for text in ("WebView2", "별도 로컬 프로필", "Servo"))

        data = root / "local app data"
        markers = {}
        for profile in ("HwigoatRust", "HwigoatTheNext131WebView2", "HwigoatRustSetup"):
            marker = data / profile / "session.json"
            marker.parent.mkdir(parents=True)
            markers[marker] = ("synthetic stable sentinel: " + profile).encode()
            marker.write_bytes(markers[marker])
        session = data / PROFILE / "session.json"
        session.parent.mkdir()
        marker = root / "ready.txt"
        url = f"http://127.0.0.1:{server.server_port}/test-beta"
        session.write_text(json.dumps({
            "windows": [{"active": 0, "tabs": [{"url": url, "title": "Fixture"}]}],
            "bookmarks": [{"url": "https://example.com/", "title": "Preserve me"}],
            "auto_update": True, "light": True,
        }), encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if not k.startswith("HWIGOAT_")}
        env.update(LOCALAPPDATA=str(data), HWIGOAT_LAUNCH_MARK=str(marker))
        checks = ["flat archive: exact allowlist, SHA-256, x64 PE, Korean README"]
        threading.Thread(target=server.serve_forever, daemon=True).start()
        try:
            for launch in range(1, 3):
                marker.unlink(missing_ok=True)
                with lock:
                    visits.clear()
                process = subprocess.Popen([str(exe)], env=env, cwd=payload)
                try:
                    wait(lambda: marker.exists() and marker.read_text(encoding="utf-8").splitlines() == [
                        "version=1.3.2-beta", "normal profile UI IPC and content controller ready",
                    ], process, "real beta shell startup")
                    def loaded():
                        with lock:
                            return "/test-beta" in visits
                    wait(loaded, process, "WebView2 requested isolated profile's restored HTTP page")
                    close_window(process)
                    assert process.returncode == 0, process.returncode
                finally:
                    if process.poll() is None:
                        process.terminate()
                        process.wait(10)
                state = json.loads(session.read_text(encoding="utf-8"))
                assert state["windows"][0]["tabs"][0]["url"] == url
                assert state["bookmarks"][0]["title"] == "Preserve me"
                assert state["light"] is True
                assert state["auto_update"] is False
                for path, content in markers.items():
                    assert path.read_bytes() == content, path
                assert not list(data.rglob("update-agent*.exe"))
                assert not list(data.rglob("upgrade-state.json"))
                checks.append(f"launch {launch}: normal Unicode-path executable, WebView2 request, "
                              "state persisted, stable sentinels unchanged, no updater files")
        finally:
            server.shutdown()
        checks.append(f"verified executable SHA-256: {digest}")
        result = "\n".join(checks) + "\n"
        print(result, end="")
        evidence.write_text(result, encoding="utf-8")


if __name__ == "__main__":
    verify(Path(sys.argv[1]), Path(sys.argv[2]))
