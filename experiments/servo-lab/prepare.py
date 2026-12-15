"""Prepare a fixed-document Hwigoat Servo viewport inside the pinned upstream checkout."""
from pathlib import Path
from urllib.parse import quote
import subprocess
import sys

PIN = "d3c09dcb1e33f1106af961a2bb2e9db953b1edf8"
DOC = """<!doctype html><html lang="en"><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'">
<title>Hwigoat Servo Lab</title><style>
body{margin:0;min-height:100vh;display:grid;place-items:center;background:#101325;color:#edeeff;font:20px system-ui}
main{border:1px solid #8c9ef5;border-radius:24px;padding:48px;background:#171d38}
small{color:#acbaff}
</style><main><small>HWIGOAT THE NEXT / 1.3.2 DEV</small><h1>Servo Lab</h1>
<p>Offline renderer fixture. No browser profile or external content.</p></main>
<script>if (getComputedStyle(document.querySelector('main')).display === 'block' &&
getComputedStyle(document.body).display === 'grid') document.title = 'HWIGOAT_SERVO_LAYOUT_OK';</script></html>"""

def replace_once(content, old, new):
    if content.count(old) != 1:
        raise RuntimeError(f"Unexpected upstream example structure for {old!r}")
    return content.replace(old, new, 1)

def prepare(root):
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    if head != PIN:
        raise RuntimeError(f"Servo source must be exactly {PIN}, got {head}")
    path = root / "components/servo/examples/winit_minimal.rs"
    src = path.read_text(encoding="utf-8")
    literal = "data:text/html;charset=utf-8," + quote(DOC, safe="")
    doc_code = f'const FIXTURE: &str = "{literal}";\n'
    src = replace_once(src, "fn main() ->", doc_code + "\nfn main() ->")
    src = replace_once(src, "Window::default_attributes()", 'Window::default_attributes().with_title("Hwigoat The Next 1.3.2 / Servo Lab")')
    src = replace_once(src, 'Url::parse("https://demo.servo.org/experiments/twgl-tunnel/")', "Url::parse(FIXTURE)")
    src = replace_once(src, "    webviews: RefCell<Vec<WebView>>,", """    webviews: RefCell<Vec<WebView>>,
    layout_ok: std::cell::Cell<bool>,
    frame_ready: std::cell::Cell<bool>,
    reported: std::cell::Cell<bool>,""")
    src = replace_once(src, "                webviews: Default::default(),", """                webviews: Default::default(),
                layout_ok: Default::default(),
                frame_ready: Default::default(),
                reported: Default::default(),""")
    src = replace_once(src, """    fn notify_new_frame_ready(&self, _: WebView) {
        self.window.request_redraw();
    }""", """    fn notify_new_frame_ready(&self, _: WebView) {
        self.frame_ready.set(true);
        self.window.request_redraw();
    }

    fn notify_page_title_changed(&self, _: WebView, title: Option<String>) {
        if title.as_deref() == Some("HWIGOAT_SERVO_LAYOUT_OK") {
            self.layout_ok.set(true);
            self.window.request_redraw();
        }
    }

    fn request_navigation(&self, _: WebView, request: servo::NavigationRequest) {
        if request.url.as_str() == FIXTURE {
            request.allow();
        } else {
            request.deny();
        }
    }""")
    src = replace_once(src, "                    state.rendering_context.present();", """                    state.rendering_context.present();
                    if state.layout_ok.get() && state.frame_ready.get() && !state.reported.replace(true) {
                        println!("HWIGOAT_SERVO_DEV: DOM_CSS_FRAME_PRESENTED");
                    }""")
    path.write_text(src, encoding="utf-8", newline="\n")

if __name__ == "__main__":
    prepare(Path(sys.argv[1]).resolve(strict=True))
