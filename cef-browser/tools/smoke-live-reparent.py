"""Run the isolated two-window Alloy view-transfer verification."""
import argparse
import os
from pathlib import Path
import subprocess
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

PAGE = b"<!doctype html><title>reparent-fixture</title><input aria-label='unsaved form'>"

class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path != "/fixture":
            self.send_error(404)
            return
        self.server.request_count += 1
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(PAGE)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(PAGE)

def main():
    p = argparse.ArgumentParser()
    p.add_argument("browser", type=Path)
    exe = p.parse_args().browser.resolve(strict=True)
    with tempfile.TemporaryDirectory(prefix="hwigoat-reparent-qa-") as tmp, ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        server.request_count = 0
        worker = threading.Thread(target=server.serve_forever, daemon=True)
        worker.start()
        marker = Path(tmp) / "result.txt"
        env = {k:v for k,v in os.environ.items() if not k.upper().startswith("HWIGOAT_")}
        env.update(LOCALAPPDATA=tmp, HWIGOAT_REPARENT_PROBE="1")
        process = subprocess.Popen([str(exe), "--lab-fixtures",
            f"--lab-url=http://127.0.0.1:{server.server_port}/fixture",
            f"--cef-smoke-marker={marker}"], cwd=exe.parent, env=env)
        try:
            try:
                result = process.wait(timeout=45)
            except subprocess.TimeoutExpired:
                subprocess.run(["taskkill.exe", "/T", "/F", "/PID", str(process.pid)],
                    check=False, timeout=10)
                process.wait(timeout=10)
                raise
            output = marker.read_text(encoding="utf-8").strip() if marker.exists() else "(missing marker)"
            print(output)
            if result or not output.startswith("PASS ") or server.request_count != 1:
                raise SystemExit(f"live transfer failed: exit={result}, main fixture requests={server.request_count}")
            print("Exactly one main document request; test used the sandboxed Windows bootstrap.")
        finally:
            server.shutdown()

if __name__ == "__main__":
    main()
