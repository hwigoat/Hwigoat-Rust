"""Create a CI-only, exactly-two-document HTTPS probe in the existing Servo Lab."""
from pathlib import Path
import sys

from prepare import generate, prepare, replace_once

PREFIX = r'''
const PUBLIC_CONTROL: &str = "https://example.com/";
const PUBLIC_NAVER: &str = "https://www.naver.com/";
static GUARDED: std::sync::atomic::AtomicU8 = std::sync::atomic::AtomicU8::new(0);
use std::sync::atomic::Ordering;

fn allowed_document(url: &str) -> u8 {
    match url {
        PUBLIC_CONTROL => 1,
        PUBLIC_NAVER => 2,
        _ => 0,
    }
}

fn allowed_resource(url: &Url) -> bool {
    if url.scheme() != "https" || !url.username().is_empty() || url.password().is_some()
        || url.port_or_known_default() != Some(443) {
        return false;
    }
    let Some(host) = url.domain() else { return false; };
    host == "example.com" || ["naver.com", "naver.net", "pstatic.net"].iter().any(|&suffix| {
        host == suffix || host.strip_suffix(suffix).is_some_and(|prefix| prefix.ends_with('.'))
    })
}

fn guard_load(load: servo::WebResourceLoad) {
    let request = load.request();
    let url = Url::parse(request.url.as_str()).expect("Servo request URL serialized by Servo");
    let document = allowed_document(url.as_str());
    let method_ok = matches!(request.method.as_str(), "GET" | "HEAD");
    let no_credentials = ["authorization", "proxy-authorization", "cookie"].iter()
        .all(|&key| !request.headers.contains_key(key));
    if !allowed_resource(&url) || !method_ok || !no_credentials
        || (request.is_for_main_frame && document == 0) {
        load.intercept(embedder_traits::WebResourceResponse::new(url)).cancel();
    } else if request.is_for_main_frame {
        GUARDED.fetch_or(document, Ordering::Relaxed);
    }
}

struct BackgroundPolicy;
impl servo::ServoDelegate for BackgroundPolicy {
    fn load_web_resource(&self, load: servo::WebResourceLoad) { guard_load(load); }
}

fn assert_policy() {
    for bad in [
        "http://example.com/", "https://example.com:444/", "https://user@example.com/",
        "https://127.0.0.1/", "https://[::1]/", "https://192.168.1.1/",
        "file:///C:/Windows/", "https://evilnaver.com/", "https://naver.com.example.org/",
    ] {
        assert_eq!(allowed_document(bad), 0);
        assert!(!allowed_resource(&Url::parse(bad).unwrap()));
    }
    assert_eq!(allowed_document("https://www.naver.com/unknown"), 0);
    assert_eq!(allowed_document("https://example.com/?unknown"), 0);
    for good in [PUBLIC_CONTROL, PUBLIC_NAVER, "https://ssl.pstatic.net/x"] {
        assert!(allowed_resource(&Url::parse(good).unwrap()));
    }
    println!("HWIGOAT_INTEGRATED_HTTPS POLICY_SELF_CHECK_OK");
}
'''

PROOF_REDRAW = r'''                    state.rendering_context.present();
                    let view = state.webviews.borrow().last().unwrap().clone();
                    let stage = state.smoke_stage.get();
                    if !matches!(stage, 1 | 2) {
                        return;
                    }
                    let (expected_url, case) = if stage == 1 {
                        (PUBLIC_CONTROL, "control")
                    } else {
                        (PUBLIC_NAVER, "naver")
                    };
                    if view.url().as_ref().map(Url::as_str) != Some(expected_url) {
                        return;
                    }
                    let title = view.page_title().unwrap_or_default();
                    if (stage == 1 && title != "Example Domain")
                        || (stage == 2 && !title.to_lowercase().contains("naver") && !title.contains("네이버")) {
                        return;
                    }
                    if state.verified.replace(false) {
                        assert_ne!(GUARDED.load(Ordering::Relaxed) & stage, 0);
                        println!("HWIGOAT_INTEGRATED_HTTPS PRESENTED case={case} url={expected_url}");
                        state.smoke_stage.set(stage + 1);
                        if stage == 1 {
                            show_fixture(&view, PUBLIC_NAVER);
                        } else {
                            event_loop.exit();
                        }
                        return;
                    }
                    if state.capture_pending.replace(true) {
                        return;
                    }
                    let wake = state.clone();
                    let inspected = view.clone();
                    view.evaluate_javascript(
                        "isSecureContext && location.protocol === 'https:' && document.body !== null && document.body.innerText.length >= 10 && document.querySelectorAll('body *').length >= 3",
                        move |result| {
                            if !matches!(result, Ok(embedder_traits::JSValue::Boolean(true))) {
                                wake.capture_pending.set(false);
                                return;
                            }
                            let ready = wake.clone();
                            inspected.take_screenshot(None, move |result| {
                                ready.capture_pending.set(false);
                                if let Ok(image) = result {
                                    let dimensions = image.dimensions();
                                    let colors: std::collections::HashSet<_> = image.pixels()
                                        .step_by(29).map(|pixel| pixel.0).take(50_000).collect();
                                    if dimensions.0 >= 200 && dimensions.1 >= 200 && colors.len() >= 3 {
                                        println!(
                                            "HWIGOAT_INTEGRATED_HTTPS PIXELS case={case} png={}x{} colors={}",
                                            dimensions.0, dimensions.1, colors.len()
                                        );
                                        ready.verified.set(true);
                                        ready.window.request_redraw();
                                    }
                                }
                            });
                        },
                    );
'''

def generate_https(raw):
    src = generate(raw)
    src = replace_once(src, "fn main() ->", PREFIX + "\nfn main() ->")
    src = replace_once(src, "    rustls::crypto::aws_lc_rs::default_provider()", """    if !std::env::args_os().any(|arg| arg == "--ci-exact-https-proof") {
        return Err("This verifier only runs in its dedicated CI job".into());
    }
    assert_policy();
    rustls::crypto::aws_lc_rs::default_provider()""")
    src = replace_once(src, "            servo.setup_logging();", """            servo.setup_logging();
            servo.set_delegate(Rc::new(BackgroundPolicy));""")
    src = replace_once(src, "Url::parse(FIXTURE)", "Url::parse(PUBLIC_CONTROL)")
    src = replace_once(src, r'smoke_stage: std::cell::Cell::new(if std::env::args_os().any(|arg| arg == "--verify-offline") { 1 } else { 0 }),', "smoke_stage: std::cell::Cell::new(1),")
    src = replace_once(src, "        if matches!(request.url.as_str(), FIXTURE | SECOND) {", "        if allowed_document(request.url.as_str()) > 0 {")
    src = replace_once(src, "    fn request_navigation(&self", """    fn load_web_resource(&self, _: WebView, load: servo::WebResourceLoad) {
        guard_load(load);
    }

    fn request_navigation(&self""")
    start = src.index("                    state.rendering_context.present();")
    end = src.index("                }\n            },\n            WindowEvent::CursorMoved", start)
    src = src[:start] + PROOF_REDRAW + src[end:]
    start = src.index("            WindowEvent::CursorMoved")
    end = src.index("            WindowEvent::MouseWheel", start)
    src = src[:start] + src[end:]
    src = replace_once(src, "    pointer: std::cell::Cell<(f64, f64)>,\n", "")
    src = replace_once(src, "                pointer: Default::default(),\n", "")
    # The test-only binary has no local menu, file, navigation input, or reachable synthetic fallback.
    src = "\n".join(line for line in src.split("\n") if not line.startswith(("const FIXTURE:", "const SECOND:")))
    return src


TCP_GUARD = r'''    fn call(&mut self, dest: Destination) -> Self::Future {
        // CI proof only: preserve the original destination for the outer rustls
        // connector. Connect this TCP stream to an already validated IPv4 peer,
        // without a second hostname resolution between the check and connect.
        Box::pin(async move {
            fn err(kind: std::io::ErrorKind, message: &'static str) -> ConnectionError {
                ConnectionError::HttpError(BoxError::from(std::io::Error::new(kind, message)))
            }
            let authority = dest.authority().ok_or_else(|| err(
                std::io::ErrorKind::PermissionDenied, "HTTPS proof requires a named peer"))?;
            let host = authority.host();
            let allowed = host == "example.com" || ["naver.com", "naver.net", "pstatic.net"].iter().any(|&suffix| {
                host == suffix || host.strip_suffix(suffix).is_some_and(|prefix| prefix.ends_with('.'))
            });
            if !allowed || authority.port_u16().unwrap_or(443) != 443 || dest.scheme_str() != Some("https") {
                return Err(err(std::io::ErrorKind::PermissionDenied, "HTTPS proof scope rejected connection"));
            }
            let connect = async {
                let addresses = tokio::net::lookup_host((host, 443)).await?;
                let mut socket_error = std::io::Error::new(
                    std::io::ErrorKind::PermissionDenied, "HTTPS proof found no permitted public IPv4 peer");
                for peer in addresses {
                    let std::net::IpAddr::V4(ip) = peer.ip() else { continue; };
                    let [a, b, c, d] = ip.octets();
                    if ip.is_private() || ip.is_loopback() || ip.is_link_local() || ip.is_documentation()
                        || a == 0 || a >= 224 || (a == 100 && (64..=127).contains(&b))
                        || (a == 192 && b == 0 && c == 0)
                        || (a == 198 && (b == 18 || b == 19)) || [a, b, c, d] == [168, 63, 129, 16] {
                        continue;
                    }
                    match TcpStream::connect(peer).await {
                        Ok(stream) => return Ok(TokioIo::new(stream)),
                        Err(e) => socket_error = e,
                    }
                }
                Err(socket_error)
            };
            // Copy the scalar and drop the Preferences guard before awaiting.
            let timeout_seconds = pref!(network_connection_timeout);
            tokio::time::timeout(Duration::from_secs(timeout_seconds), connect)
                .await
                .map_err(|e| ConnectionError::HttpError(BoxError::from(e)))?
                .map_err(|e| ConnectionError::HttpError(BoxError::from(e)))
        })
    }
'''

def guard_transports(root):
    path = root / "components/net/connector.rs"
    src = path.read_text(encoding="utf-8")
    start = src.index("    fn call(&mut self, dest: Destination) -> Self::Future {")
    end = src.index("    fn poll_ready(", start)
    if "replace_host(host)" not in src[start:end] or ".call(new_dest)" not in src[start:end]:
        raise RuntimeError("Pinned Servo HTTP connector differs")
    src = src[:start] + TCP_GUARD + src[end:]
    path.write_text(src, encoding="utf-8", newline="\n")
    ws = root / "components/net/websocket_loader.rs"
    ws_src = ws.read_text(encoding="utf-8")
    ws_src = replace_once(
        ws_src,
        "let try_socket = TcpStream::connect((&*domain.to_string(), port)).await;",
        'let try_socket: std::io::Result<TcpStream> = Err(std::io::Error::new(std::io::ErrorKind::PermissionDenied, "WebSockets are disabled in this HTTPS proof"));',
    )
    ws.write_text(ws_src, encoding="utf-8", newline="\n")

if __name__ == "__main__":
    root = Path(sys.argv[1]).resolve(strict=True)
    path = root / "components/servo/examples/winit_minimal.rs"
    raw = path.read_text(encoding="utf-8")
    generated = generate_https(raw)
    prepare(root)  # Exact pinned-HEAD check before writing the separate proof variant.
    guard_transports(root)
    path.write_text(generated, encoding="utf-8", newline="\n")
