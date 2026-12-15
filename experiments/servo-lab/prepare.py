"""Compile two fixed browser-like fixtures into the pinned Servo embedding example."""
from pathlib import Path
from urllib.parse import quote
import subprocess
import sys

PIN = "d3c09dcb1e33f1106af961a2bb2e9db953b1edf8"

def fixture(layout_page):
    panel, title, topic, color, selected = (
        ("HWIGOAT_SERVO_LAYOUT_OK", "Renderer", "HTML · CSS · JS", "#26388c", "layout")
        if layout_page else
        ("HWIGOAT_SERVO_NAVIGATION_OK", "Second page", "Navigation · history", "#7b2b68", "navigation")
    )
    docs = (
        '<div class="cards"><article><b>01 HTML</b><p>Real DOM, not a static screenshot.</p></article>'
        '<article><b>02 CSS</b><p>Grid computes this viewport.</p></article>'
        '<article><b>03 JavaScript</b><p id="js">Waiting for JS…</p></article></div>'
        if layout_page else
        '<div class="cards"><article><b>Offline navigation</b><p>This is a separately loaded document. '
        'Use Back or select Renderer to return.</p></article><article><b>Servo history</b>'
        '<p id="js">Waiting for JS…</p></article></div>'
    )
    return f"""<!doctype html><html lang="en"><head><meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; form-action 'none'; base-uri 'none'">
<title>{title} · Hwigoat Servo Lab</title>
<style>
*{{box-sizing:border-box}}body{{margin:0;background:#0b0f1f;color:#eef0ff;font:15px system-ui,sans-serif}}
nav{{height:46px;display:flex;align-items:stretch;background:#12182d;border-bottom:1px solid #303a60}}
nav span{{display:grid;place-items:center;width:45px;flex:none;color:#a6b6ff}}
nav span.tab{{width:115px;color:#e2e7ff;border-left:1px solid #2a3559}}
nav span[data-selected]{{background:#243057;color:#fff;box-shadow:inset 0 -3px #adbbff}}
.address{{color:#c5cdf6;padding:11px 18px;background:{color};min-height:40px;font-family:monospace}}
main{{display:grid;gap:20px;max-width:960px;margin:auto;padding:38px 22px}}
h1{{font-size:clamp(30px,7vw,74px);margin:0;line-height:1.05;letter-spacing:-0.05em}}p{{line-height:1.5}}
small{{color:#a5b7ff;letter-spacing:.12em}}.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(170px,1fr));gap:12px}}
article{{border:1px solid #33416c;border-radius:15px;padding:14px;background:#171f38}}article p{{color:#c9d2f5}}
</style></head><body><nav aria-label="Offline browser controls"><span title="Back">←</span><span title="Forward">→</span><span title="Reload (F5)">↻</span><span class="tab"{' data-selected' if layout_page else ''}>Renderer (F1)</span><span class="tab"{' data-selected' if not layout_page else ''}>Second page (F2)</span></nav>
<div class="address" aria-label="Read-only fixture address">OFFLINE · lab/{selected}</div>
<main><small>HWIGOAT THE NEXT / 1.3.2 DEV · SERVO LAB</small><h1>{topic}</h1>{docs}
<footer>Fixed internal pages only. No address input or product browser profile.</footer></main>
<script>
const main = document.querySelector('main');
const status = document.getElementById('js');
if (getComputedStyle(main).display === 'grid' && main.querySelectorAll('article').length >= 2) {{
  status.textContent = 'JavaScript running in Servo.';
  document.title = '{panel}';
}}
</script></body></html>"""

def replace_once(content, old, new):
    if content.count(old) != 1:
        raise RuntimeError(f"Unexpected upstream example structure for {old!r}")
    return content.replace(old, new, 1)

def generate(src):
    a, b = [f'data:text/html;charset=utf-8,{quote(fixture(x), safe="")}' for x in (True, False)]
    fixtures = f'const FIXTURE: &str = "{a}";\nconst SECOND: &str = "{b}";\n'
    src = replace_once(src, "fn main() ->", fixtures + "\nfn main() ->")
    src = replace_once(src, "Window::default_attributes()", """Window::default_attributes()
                    .with_title("Hwigoat The Next 1.3.2 / Servo Lab")
                    .with_inner_size(winit::dpi::LogicalSize::new(880.0, 570.0))
                    .with_min_inner_size(winit::dpi::LogicalSize::new(480.0, 350.0))""")
    src = replace_once(src, 'Url::parse("https://demo.servo.org/experiments/twgl-tunnel/")', "Url::parse(FIXTURE)")
    src = replace_once(src, "    webviews: RefCell<Vec<WebView>>,", """    webviews: RefCell<Vec<WebView>>,
    pointer: std::cell::Cell<(f64, f64)>,
    smoke_stage: std::cell::Cell<u8>,
    capture_pending: Rc<std::cell::Cell<bool>>,
    verified: Rc<std::cell::Cell<bool>>,""")
    src = replace_once(src, "                webviews: Default::default(),", """                webviews: Default::default(),
                pointer: Default::default(),
                smoke_stage: std::cell::Cell::new(if std::env::args_os().any(|arg| arg == "--verify-offline") { 1 } else { 0 }),
                capture_pending: Default::default(),
                verified: Default::default(),""")
    src = replace_once(src, """    fn notify_new_frame_ready(&self, _: WebView) {
        self.window.request_redraw();
    }""", """    fn notify_new_frame_ready(&self, _: WebView) {
        self.window.request_redraw();
    }

    fn notify_page_title_changed(&self, _: WebView, _: Option<String>) {
        self.window.request_redraw();
    }

    fn request_navigation(&self, _: WebView, request: servo::NavigationRequest) {
        if matches!(request.url.as_str(), FIXTURE | SECOND) {
            request.allow();
        } else {
            request.deny();
        }
    }""")
    src = replace_once(src, "                    state.rendering_context.present();", """                    state.rendering_context.present();
                    let view = state.webviews.borrow().last().unwrap().clone();
                    let stage = state.smoke_stage.get();
                    if state.verified.replace(false) {
                        match stage {
                            1 => {
                                println!("HWIGOAT_SERVO_DEV: DOM_CSS_FRAME_PRESENTED");
                                state.smoke_stage.set(2);
                                show_fixture(&view, SECOND);
                            }
                            2 => {
                                println!("HWIGOAT_SERVO_DEV: SECOND_FIXTURE_PRESENTED");
                                state.smoke_stage.set(3);
                                view.go_back(1);
                            }
                            3 => {
                                println!("HWIGOAT_SERVO_DEV: OFFLINE_HISTORY_PRESENTED");
                                state.smoke_stage.set(4);
                            }
                            _ => (),
                        }
                    } else if (1..=3).contains(&stage) && !state.capture_pending.get() {
                        let (url, title, rgb) = if stage == 2 {
                            (SECOND, "HWIGOAT_SERVO_NAVIGATION_OK", [123u8, 43, 104])
                        } else {
                            (FIXTURE, "HWIGOAT_SERVO_LAYOUT_OK", [38u8, 56, 140])
                        };
                        if view.url().as_ref().map(Url::as_str) == Some(url)
                            && view.page_title().as_deref() == Some(title) {
                            state.capture_pending.set(true);
                            let wake = state.clone();
                            view.take_screenshot(None, move |result| {
                                wake.capture_pending.set(false);
                                if let Ok(image) = result {
                                    // The forced-color URL strip proves a nonblank Servo frame from
                                    // the expected document, not simply a JS title or a window open.
                                    let count = image.pixels().filter(|pixel| {
                                        pixel.0[..3].iter().zip(rgb).all(|(got, target)| got.abs_diff(target) <= 12)
                                    }).take(200).count();
                                    wake.verified.set(count == 200);
                                }
                                wake.window.request_redraw();
                            });
                        }
                    }""")
    src = replace_once(src, "            WindowEvent::MouseWheel { delta, .. } => {", """            WindowEvent::CursorMoved { position, .. } => {
                if let Self::Running(state) = self {
                    let p = position.to_logical::<f64>(state.window.scale_factor());
                    state.pointer.set((p.x, p.y));
                }
            }
            WindowEvent::MouseInput {
                state: winit::event::ElementState::Released,
                button: winit::event::MouseButton::Left,
                ..
            } => {
                if let Self::Running(state) = self {
                    let (x, y) = state.pointer.get();
                    if state.smoke_stage.get() == 0 && (0.0..46.0).contains(&y) && (0.0..365.0).contains(&x) {
                        if let Some(view) = state.webviews.borrow().last() {
                            if x < 45.0 && view.can_go_back() { view.go_back(1); }
                            else if (45.0..90.0).contains(&x) && view.can_go_forward() { view.go_forward(1); }
                            else if (90.0..135.0).contains(&x) { view.reload(); }
                            else if (135.0..250.0).contains(&x) { show_fixture(view, FIXTURE); }
                            else if (250.0..365.0).contains(&x) { show_fixture(view, SECOND); }
                        }
                    }
                }
            }
            WindowEvent::KeyboardInput { event, .. } => {
                use winit::keyboard::{Key, NamedKey};
                if let Self::Running(state) = self {
                    if state.smoke_stage.get() == 0 && event.state.is_pressed() && !event.repeat {
                        if let Some(view) = state.webviews.borrow().last() {
                            match event.logical_key {
                                Key::Named(NamedKey::F1) => show_fixture(view, FIXTURE),
                                Key::Named(NamedKey::F2) => show_fixture(view, SECOND),
                                Key::Named(NamedKey::F5) => view.reload(),
                                _ => (),
                            }
                        }
                    }
                }
            }
            WindowEvent::MouseWheel { delta, .. } => {""")
    src = replace_once(src, "#[derive(Clone)]\nstruct Waker(", """fn show_fixture(view: &WebView, fixture: &'static str) {
    if view.url().as_ref().map(Url::as_str) != Some(fixture) {
        view.load(Url::parse(fixture).expect("built-in fixture"));
    }
}

#[derive(Clone)]
struct Waker(""")
    return src

def prepare(root):
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root, text=True).strip()
    if head != PIN:
        raise RuntimeError(f"Servo source must be exactly {PIN}, got {head}")
    path = root / "components/servo/examples/winit_minimal.rs"
    path.write_text(generate(path.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")

if __name__ == "__main__":
    prepare(Path(sys.argv[1]).resolve(strict=True))
