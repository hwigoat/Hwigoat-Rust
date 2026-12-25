"""Separate local/alternative search controls without weakening the real NAVER gate."""
from prepare import replace_once

CONTROL = r'''
static MODE: std::sync::atomic::AtomicU8 = std::sync::atomic::AtomicU8::new(0);
static NAVER_TRACE: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);
static DENIED_TRACE: std::sync::atomic::AtomicU8 = std::sync::atomic::AtomicU8::new(0);
const SYNTHETIC: &str = "https://hwigoat-test.invalid/search";
const ALTERNATIVE: &str = "https://lite.duckduckgo.com/lite/";

fn control_destination() -> Option<Url> {
    let origin = match MODE.load(Ordering::Relaxed) {
        1 => SYNTHETIC,
        2 => ALTERNATIVE,
        _ => return None,
    };
    let mut url = Url::parse(origin).unwrap();
    url.query_pairs_mut().append_pair("q", "청주 날씨");
    Some(url)
}

fn control_document(url: &Url) -> u8 {
    if control_destination().as_ref() != Some(url) { return 0; }
    match MODE.load(Ordering::Relaxed) {
        1 => 8,
        2 => 16,
        _ => 0,
    }
}
'''

PROBE = r'''                    let wake = state.clone();
                    let inspected = view.clone();
                    view.evaluate_javascript(
                        r#"(() => {
                            const body = document.body;
                            return (isSecureContext ? 1 : 0) | (location.protocol === 'https:' ? 2 : 0)
                                | (body ? 4 : 0) | (body && (body.innerText || '').length >= 10 ? 8 : 0)
                                | (document.querySelectorAll('body *').length >= 3 ? 16 : 0)
                                | (document.readyState === 'complete' ? 32 : 0)
                                | (document.querySelector('#main_pack, #content') ? 64 : 0)
                                | (document.getElementById('hwigoat-fixture') ? 128 : 0)
                                | (document.querySelector('a.result-link') ? 256 : 0)
                                | (document.readyState === 'interactive' ? 512 : 0)
                                | (document.scripts.length > 0 ? 1024 : 0)
                                | (document.head && document.head.children.length > 0 ? 2048 : 0);
                        })()"#,
                        move |result| {
                            let flags = match result {
                                Ok(embedder_traits::JSValue::Number(n)) => n as i32,
                                _ => -1,
                            };
                            let accepted = flags >= 0 && flags & 31 == 31
                                && (bit != 8 || flags & 128 != 0)
                                && (bit != 16 || flags & 256 != 0);
                            let diagnostic = bit >= 4 && wake.last_diag.replace(flags) != flags;
                            let samples = wake.dom_samples.get() + 1;
                            wake.dom_samples.set(samples);
                            if diagnostic || bit == 4 && samples % 12 == 0 {
                                println!("HWIGOAT_TYPED_DIAG DOM case={case} flags={flags} accepted={accepted} samples={samples}");
                            }
                            if !accepted {
                                // The pinned Servo screenshot API waits for *all* render
                                // blockers. Never queue speculative diagnostic screenshots.
                                wake.capture_pending.set(false);
                                return;
                            }
                            let ready = wake.clone();
                            ready.screenshot_pending.set(true);
                            println!("HWIGOAT_TYPED_DIAG SCREENSHOT_REQUESTED case={case} flags={flags}");
                            inspected.take_screenshot(None, move |result| {
                                ready.screenshot_pending.set(false);
                                ready.capture_pending.set(false);
                                println!("HWIGOAT_TYPED_DIAG SCREENSHOT_CALLBACK case={case}");
                                if let Ok(image) = result {
                                    let (width, height) = image.dimensions();
                                    let count = image.pixels().step_by(29).map(|pixel| pixel.0)
                                        .take(50_000).collect::<std::collections::HashSet<_>>().len();
                                    let good = width >= 200 && height >= 200 && count >= 3;
                                    if diagnostic {
                                        println!("HWIGOAT_TYPED_DIAG RASTER case={case} width={width} height={height} colors={count} accepted={good}");
                                    }
                                    if let Some(dir) = std::env::var_os("HWIGOAT_TYPED_EVIDENCE") && (diagnostic || accepted && good) {
                                        let name = if accepted && good { format!("{case}-servo-content.png") }
                                            else { format!("{case}-diagnostic-{flags}.png") };
                                        image.save(std::path::PathBuf::from(dir).join(name)).expect("save gate evidence");
                                    }
                                    if accepted && good {
                                        println!("HWIGOAT_TYPED_SERVO PIXELS case={case} width={width} height={height} colors={count}");
                                        ready.verified.set(true);
                                        ready.window.request_redraw();
                                    }
                                } else if diagnostic {
                                    println!("HWIGOAT_TYPED_DIAG SCREENSHOT_CALLBACK_FAILED case={case}");
                                }
                            });
                        },
                    );
'''

def augment(src):
    src = replace_once(src, "fn main() ->", CONTROL + "\nfn main() ->")
    src = replace_once(src, "    let mut app = App::new(&event_loop);", """    let args: Vec<_> = std::env::args_os().collect();
    MODE.store(if args.iter().any(|a| a == "--local-search-control") { 1 }
        else if args.iter().any(|a| a == "--alternative-search-control") { 2 } else { 0 },
        Ordering::Relaxed);
    let proxy = event_loop.create_proxy();
    std::thread::spawn(move || loop {
        std::thread::sleep(std::time::Duration::from_millis(350));
        if proxy.send_event(WakerEvent::ProbePulse).is_err() { break; }
    });
    let mut app = App::new(&event_loop);""")
    src = replace_once(src, "    capture_pending: Rc<std::cell::Cell<bool>>,", "    capture_pending: Rc<std::cell::Cell<bool>>,\n    last_diag: std::cell::Cell<i32>,\n    dom_samples: std::cell::Cell<u32>,\n    diagnostic_pending: std::cell::Cell<bool>,\n    screenshot_pending: std::cell::Cell<bool>,\n    last_screenshot_status: std::cell::Cell<i32>,")
    src = replace_once(src, "                capture_pending: Default::default(),", "                capture_pending: Default::default(),\n                last_diag: std::cell::Cell::new(-2),\n                dom_samples: Default::default(),\n                diagnostic_pending: Default::default(),\n                screenshot_pending: Default::default(),\n                last_screenshot_status: std::cell::Cell::new(-2),")
    src = replace_once(src, "enum WakerEvent { Tick, Command(Command) }", "enum WakerEvent { Tick, ProbePulse, Command(Command) }")
    src = replace_once(src, "            let WakerEvent::Command(command) = event else { return; };", """            if matches!(event, WakerEvent::ProbePulse) && (1..=6).contains(&state.smoke_stage.get()) {
                state.window.request_redraw();
            }
            let WakerEvent::Command(command) = event else { return; };""")
    src = replace_once(src, "                    let Some(url) = typed_destination(&raw) else {",
                       "                    let Some(mut url) = typed_destination(&raw) else {")
    src = replace_once(src, "                    let target = allowed_document(url.as_str());", """                    if allowed_document(url.as_str()) == 4 && raw.trim() == "청주 날씨" {
                        if let Some(replacement) = control_destination() { url = replacement; }
                    }
                    let target = allowed_document(url.as_str());
                    state.last_diag.set(-2);
                    state.dom_samples.set(0);
                    state.last_screenshot_status.set(-2);
                    NAVER_TRACE.store(target == 4, Ordering::Relaxed);""")
    src = replace_once(src, "                        (13, 4) => 4,", """                        (13, 4) => 4,
                        (0, 8) => 5,
                        (0, 16) => 6,""")
    src = replace_once(src, '                        4 => (4, "search"),', """                        4 => (4, "search"),
                        5 => (8, "synthetic"),
                        6 => (16, "alternative"),""")
    src = replace_once(src, '''                    if (bit == 1 && title != "Example Domain") ||
                       (bit != 1 && !title.to_lowercase().contains("naver") && !title.contains("네이버")) {
                        return;
                    }''', '''                    let title_matches = match bit {
                        1 => title == "Example Domain",
                        2 | 4 => title.to_lowercase().contains("naver") || title.contains("네이버"),
                        8 => title == "Hwigoat Search Fixture",
                        16 => title.to_lowercase().contains("duckduckgo"),
                        _ => false,
                    };
                    if !title_matches { return; }''')
    src = replace_once(src, "            let Ok(url) = Url::parse(url) else { return 0; };",
                       """            let Ok(url) = Url::parse(url) else { return 0; };
            let control = control_document(&url);
            if control != 0 { return control; }""")
    src = replace_once(src, '    host == "example.com" || [', '''    (host == "lite.duckduckgo.com" && MODE.load(Ordering::Relaxed) == 2)
        || host == "example.com" || [''')
    src = replace_once(src, '    if request.is_for_main_frame && url.domain() == Some("search.naver.com") {', """    if request.is_for_main_frame && document == 8 && method_ok && no_credentials {
        let mut response = embedder_traits::WebResourceResponse::new(url);
        response.headers.insert("content-type", "text/html; charset=utf-8".parse().unwrap());
        response.headers.insert("content-security-policy", "default-src 'none'; style-src 'unsafe-inline'".parse().unwrap());
        let mut intercepted = load.intercept(response);
        intercepted.send_body_data(br#"<!doctype html><meta charset="utf-8"><title>Hwigoat Search Fixture</title>
<style>body{background:#173759;color:#fff;font:22px system-ui;padding:48px}h1{color:#ffcd65}p{background:#14665e;padding:14px}</style>
<main><h1>Deterministic Servo search control</h1><p id="hwigoat-fixture">Locally intercepted HTTPS document.</p>
<p>No external provider or NAVER compatibility claim.</p></main>"#.to_vec());
        intercepted.finish();
        GUARDED.fetch_or(8, Ordering::Relaxed);
        println!("HWIGOAT_TYPED_DIAG SYNTHETIC_HTTPS_INTERCEPTED_NO_NETWORK");
        return;
    }
    if NAVER_TRACE.load(Ordering::Relaxed) && !request.is_for_main_frame {
        let allowed_host = allowed_resource(&url);
        if (!allowed_host || !method_ok || !no_credentials)
            && DENIED_TRACE.load(Ordering::Relaxed) < 12
            && DENIED_TRACE.fetch_add(1, Ordering::Relaxed) < 12 {
            let host = url.domain().filter(|domain| domain.len() <= 80 && domain.contains('.')
                && domain.bytes().all(|b| b.is_ascii_alphanumeric() || b == b'.' || b == b'-')
                && !domain.ends_with(".local") && !domain.ends_with(".internal")).unwrap_or("redacted");
            println!("HWIGOAT_TYPED_DIAG SUBRESOURCE_DENIED host={host} https={} allowed_host={allowed_host} method_ok={method_ok} no_credentials={no_credentials}", url.scheme() == "https");
        }
    }
    if request.is_for_main_frame && url.domain() == Some("search.naver.com") {""")
    # Screenshot readiness is deliberately observed separately from DOM acceptance.
    # Servo's async screenshot API can wait forever on a dynamic page; never
    # queue another capture or change the required screenshot/presentation gate.
    src = replace_once(src, "                    if state.capture_pending.replace(true) { return; }", r'''                    if state.capture_pending.replace(true) {
                        if state.screenshot_pending.get()
                            && !state.diagnostic_pending.replace(true) {
                            let observed = state.clone();
                            view.evaluate_javascript(
                                r#"(() => {
                                    const root = document.documentElement;
                                    return (document.readyState === 'complete' ? 1 : 0)
                                        | (document.readyState === 'interactive' ? 2 : 0)
                                        | (document.fonts && document.fonts.status === 'loaded' ? 4 : 0)
                                        | (Array.from(document.images).every(i => i.complete) ? 8 : 0)
                                        | (document.querySelectorAll('iframe, frame').length === 0 ? 16 : 0)
                                        | (root && !root.classList.contains('reftest-wait') &&
                                            !root.classList.contains('test-wait') ? 32 : 0);
                                })()"#,
                                move |result| {
                                    observed.diagnostic_pending.set(false);
                                    let status = match result {
                                        Ok(embedder_traits::JSValue::Number(n)) => n as i32,
                                        _ => -1,
                                    };
                                    if observed.last_screenshot_status.replace(status) != status {
                                        println!("HWIGOAT_TYPED_DIAG SCREENSHOT_WAIT case={case} readiness_flags={status}");
                                    }
                                },
                            );
                        }
                        return;
                    }''')
    start = src.index("                    let wake = state.clone();")
    end = src.index("                }\n            },\n            WindowEvent::KeyboardInput", start)
    return src[:start] + PROBE + src[end:]

def allow_alternative_transport(root):
    path = root / "components/net/connector.rs"
    src = path.read_text(encoding="utf-8")
    src = replace_once(src, '            let allowed = host == "example.com" || [',
        '''            let allowed = (host == "lite.duckduckgo.com" &&
                std::env::args_os().any(|arg| arg == "--alternative-search-control"))
                || host == "example.com" || [''')
    path.write_text(src, encoding="utf-8", newline="\n")
