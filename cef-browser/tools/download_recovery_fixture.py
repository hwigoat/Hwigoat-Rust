"""Loopback-only Windows desktop download QA fixture; no real user data."""
import hashlib
import re
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

DATA = bytes(range(256)) * 32768  # 8 MiB of inert, deterministic bytes
ETAG = '"hwigoat-fixture-v1"'
RESTORED = threading.Event()
MODE = 'normal'
EVENTS = []
LOCK = threading.Lock()
CHANGED = bytes(b ^ 255 for b in DATA)

PAGE = b"""<!doctype html><meta charset=utf-8><title>Download recovery fixture</title>
<p><a href=/stable>Start stable download</a></p>
<p><a href=/interrupted>Start interrupted download</a></p>
<form method=POST action=/restore><button>Restore network and return</button></form>
<form method=POST action=/reset><button>Reset interruption and return</button></form>"""

class Fixture(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def do_POST(self):
        if self.path == "/restore":
            RESTORED.set()
        elif self.path == "/reset":
            RESTORED.clear()
        else:
            self.send_error(404)
            return
        self.send_response(303)
        self.send_header("Location", "/")
        self.end_headers()

    def do_GET(self):
        if self.path == "/":
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(PAGE)))
            self.end_headers()
            self.wfile.write(PAGE)
            return
        if self.path not in {"/stable", "/interrupted"}:
            self.send_error(404)
            return
        ranges = self.headers.get("Range")
        match = re.fullmatch(r"bytes=(\d+)-", ranges or "")
        start = int(match[1]) if match else 0
        if (ranges is not None and not match) or start >= len(DATA):
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{len(DATA)}")
            self.end_headers()
            return
        data = CHANGED if self.path == "/interrupted" and RESTORED.is_set() and MODE == "changed" else DATA
        etag = '"hwigoat-fixture-v2"' if data is CHANGED else ETAG
        if self.path == "/interrupted" and RESTORED.is_set() and match and MODE == "reject":
            with LOCK:
                EVENTS.append((self.path, start, 416))
            self.send_response(416)
            self.send_header("Content-Range", f"bytes */{len(DATA)}")
            self.end_headers()
            return
        if data is CHANGED and match:
            start, match = 0, None  # Changed representation: full 200, never append.
        fail = self.path == "/interrupted" and not RESTORED.is_set()
        limit = min(start + 2 * 1024 * 1024, len(DATA)) if fail and start == 0 else len(DATA)
        outcome = "drop-before-headers" if fail and start else "truncated" if fail else "complete"
        status = 0 if fail and start else 206 if match else 200
        with LOCK:
            EVENTS.append((self.path, start, status))
        print(f"transfer={self.path[1:]} offset={start} status={status} outcome={outcome}", flush=True)
        if fail and start:
            self.connection.shutdown(socket.SHUT_RDWR)
            return
        self.send_response(206 if match else 200)
        self.send_header("Content-Type", "application/octet-stream")
        name = "hwigoat-stable.bin" if self.path == "/stable" else "hwigoat-interrupted.bin"
        self.send_header("Content-Disposition", f'attachment; filename="{name}"')
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("ETag", etag)
        self.send_header("Content-Length", str(len(DATA) - start))
        if match:
            self.send_header("Content-Range", f"bytes {start}-{len(DATA) - 1}/{len(DATA)}")
        self.end_headers()
        try:
            for pos in range(start, limit, 256 * 1024):
                self.wfile.write(data[pos:min(pos + 256 * 1024, limit)])
                self.wfile.flush()
                threading.Event().wait(0.04)
            if fail and limit < len(DATA):
                self.connection.shutdown(socket.SHUT_RDWR)
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

if __name__ == "__main__":
    with ThreadingHTTPServer(("127.0.0.1", 0), Fixture) as server:
        print(f"http://127.0.0.1:{server.server_port}/", flush=True)
        print("Expected SHA256:", hashlib.sha256(DATA).hexdigest(), flush=True)
        server.serve_forever()
