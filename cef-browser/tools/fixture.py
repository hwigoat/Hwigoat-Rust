"""Local-only, reproducible browser fixture. Requires Python 3."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from argparse import ArgumentParser
from pathlib import Path

PAGE = b"""<!doctype html><meta charset="utf-8"><title>Hwigoat fixture</title>
<style>body{font:18px system-ui;margin:3em;background:#edf4ef;color:#163026}
main{display:grid;grid-template-columns:1fr 1fr;gap:12px}p{margin:0;padding:6px;background:white}
canvas,video{max-width:100%;height:auto}h1{margin:.2em 0}</style>
<h1>Hwigoat local renderer fixture</h1>
<p>This page has no accounts, requests to other hosts or forms.</p>
<p><a href="/fixture-download.txt" download="fixture-download.txt">Download a harmless test file</a></p>
<video controls muted loop preload="metadata" width="480" src="/pip-test.webm"></video><br><canvas width="840" height="300"></canvas><main></main>
<script>
__FIXTURE_PROBE__
const canvas=document.querySelector("canvas"), ctx=canvas.getContext("2d"),
  grid=document.querySelector("main");
for(let n=0;n<480;n++){ const row=document.createElement("p"); row.textContent="Layout test "+n; grid.append(row); }
if (ctx && getComputedStyle(grid).display==="grid") {
  for(let n=0;n<150;n++){ctx.fillStyle=n%2?"#234a3b":"#4f8a73";ctx.fillRect(n*17%840,n*n%300,21,17);}
  requestAnimationFrame(()=>requestAnimationFrame(()=>{document.title="HWIGOAT_FIXTURE_READY";}));
}
__VIDEO_SMOKE__
__FULLSCREEN_SMOKE__
</script>""".replace(
    b"__FIXTURE_PROBE__", Path(__file__).with_name("fixture-probe.js").read_bytes()
)

VIDEO_SMOKE = b"""
const proofVideo = document.querySelector("video");
if ("requestVideoFrameCallback" in proofVideo) {
  proofVideo.muted = true;
  proofVideo.requestVideoFrameCallback(() => {
    if (proofVideo.videoWidth > 0 && proofVideo.videoHeight > 0) {
      requestAnimationFrame(() => {
        document.title = "HWIGOAT_FIXTURE_VIDEO_READY";
      });
    }
  });
  proofVideo.play().catch(() => {});
}
"""


FULLSCREEN_SMOKE = b"""
const fullscreenVideo = document.querySelector("video");
const fullButton = document.createElement("button");
fullButton.textContent = "Enter video fullscreen (V)";
fullButton.style.cssText = "position:fixed;top:35%;left:46%;width:200px;height:54px;z-index:10;background:#e913d3;color:#000;border:0;";
fullscreenVideo.before(fullButton);
const enterVideo = () => fullscreenVideo.requestFullscreen().catch(() => {
  document.title = "HWIGOAT_FIXTURE_FS_ERROR";
});
fullButton.addEventListener("click", enterVideo);
window.addEventListener("keydown", (event) => {
  if (event.repeat) return;
  if (event.code === "KeyV" && !document.fullscreenElement) {
    event.preventDefault();
    enterVideo();
  } else if (event.code === "KeyX" && document.fullscreenElement) {
    event.preventDefault();
    document.exitFullscreen();
  }
}, {capture: true});
fullscreenVideo.addEventListener("click", (event) => {
  if (document.fullscreenElement === fullscreenVideo) {
    event.preventDefault();
    document.exitFullscreen().catch(() => { document.title = "HWIGOAT_FIXTURE_FS_ERROR"; });
  }
});
document.addEventListener("fullscreenchange", () => {
  const active = document.fullscreenElement === fullscreenVideo;
  fullscreenVideo.controls = !active;
  document.title = active ? "HWIGOAT_FIXTURE_FS_VIDEO" : "HWIGOAT_FIXTURE_FS_OFF";
});
"""


class Handler(BaseHTTPRequestHandler):
    page = PAGE.replace(b"__VIDEO_SMOKE__", b"").replace(b"__FULLSCREEN_SMOKE__", b"")

    def do_HEAD(self):
        self.serve(False)

    def do_GET(self):
        self.serve(True)

    def serve(self, send_body):
        if self.path == "/pip-test.webm":
            data = Path(__file__).with_name("pip-test.webm").read_bytes()
            first, last = 0, len(data) - 1
            byte_range = self.headers.get("Range")
            if byte_range:
                try:
                    unit, span = byte_range.split("=", 1)
                    start, end = span.split("-", 1)
                    if unit != "bytes" or not start and not end or "," in span:
                        raise ValueError("unsupported range")
                    first = int(start) if start else max(0, len(data) - int(end))
                    if start and end:
                        last = min(int(end), last)
                    if not 0 <= first <= last:
                        raise ValueError("out of bounds")
                except ValueError:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{len(data)}")
                    self.end_headers()
                    return
            self.send_response(206 if byte_range else 200)
            self.send_header("Content-Type", "video/webm")
            self.send_header("Content-Length", str(last - first + 1))
            self.send_header("Accept-Ranges", "bytes")
            if byte_range:
                self.send_header("Content-Range", f"bytes {first}-{last}/{len(data)}")
            self.end_headers()
            if send_body:
                self.wfile.write(data[first:last + 1])
            return
        if self.path == "/fixture-download.txt":
            data = b"Hwigoat Rust Beta 2 fixture download\n"
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Disposition", 'attachment; filename="fixture-download.txt"')
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            if send_body:
                self.wfile.write(data)
            return
        if self.path != "/fixture":
            self.send_error(404)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(self.page)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; media-src 'self';")
        self.end_headers()
        if send_body:
            self.wfile.write(self.page)


if __name__ == "__main__":
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("port", nargs="?", default=18751, type=int)
    parser.add_argument("--render-smoke", action="store_true")
    parser.add_argument("--fullscreen-smoke", action="store_true")
    args = parser.parse_args()
    Handler.page = (PAGE.replace(b"__VIDEO_SMOKE__", VIDEO_SMOKE if args.render_smoke else b"")
                    .replace(b"__FULLSCREEN_SMOKE__", FULLSCREEN_SMOKE if args.fullscreen_smoke else b""))
    with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
        print(f"http://127.0.0.1:{server.server_port}/fixture", flush=True)
        server.serve_forever()
