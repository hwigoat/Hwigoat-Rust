"""Build an isolated, allow-listed, real native omnibox acceptance harness (Windows CI only)."""
from pathlib import Path
import sys

from prepare import prepare, replace_once
from prepare_https_proof import generate_https, guard_transports
from search_controls import augment, allow_alternative_transport

BODY = r'''                    state.rendering_context.present();
                    let view = state.webviews.borrow().last().unwrap().clone();
                    let stage = state.smoke_stage.get();
                    let (bit, case) = match stage {
                        1 => (1, "control"),
                        2 => (2, "naver"),
                        3 => (1, "back"),
                        4 => (4, "search"),
                        _ => return,
                    };
                    let Some(url) = view.url() else { return; };
                    if allowed_document(url.as_str()) != bit {
                        return;
                    }
                    let title = view.page_title().unwrap_or_default();
                    if (bit == 1 && title != "Example Domain") ||
                       (bit != 1 && !title.to_lowercase().contains("naver") && !title.contains("네이버")) {
                        return;
                    }
                    if state.verified.replace(false) {
                        assert_ne!(GUARDED.load(Ordering::Relaxed) & bit, 0);
                        if stage == 3 {
                            assert!(view.can_go_forward());
                        }
                        println!("HWIGOAT_TYPED_SERVO PRESENTED case={case} url={url}");
                        state.smoke_stage.set(stage + 10);
                        return;
                    }
                    if state.capture_pending.replace(true) { return; }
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
                                        if let Some(dir) = std::env::var_os("HWIGOAT_TYPED_EVIDENCE") {
                                            image.save(std::path::PathBuf::from(dir).join(format!("{case}-servo-content.png")))
                                                .expect("save raster evidence");
                                        }
                                        println!("HWIGOAT_TYPED_SERVO PIXELS case={case} width={} height={} colors={}",
                                            dimensions.0, dimensions.1, colors.len());
                                        ready.verified.set(true);
                                        ready.window.request_redraw();
                                    }
                                }
                            });
                        },
                    );
'''

COMMAND = r'''    fn user_event(&mut self, _event_loop: &winit::event_loop::ActiveEventLoop, event: WakerEvent) {
        if let Self::Running(state) = self {
            state.servo.spin_event_loop();
            let WakerEvent::Command(command) = event else { return; };
            let Some(view) = state.webviews.borrow().last().cloned() else { return; };
            let stage = state.smoke_stage.get();
            match command {
                Command::Go(raw) => {
                    let Some(url) = typed_destination(&raw) else {
                        println!("HWIGOAT_TYPED_SERVO INPUT_REJECTED");
                        state.chrome.developer_navigation_rejected();
                        return;
                    };
                    let target = allowed_document(url.as_str());
                    println!("HWIGOAT_TYPED_DIAG SUBMITTED target={target} from={stage}");
                    let next = match (stage, target) {
                        (0, 1) => 1,
                        (11, 2) => 2,
                        (13, 4) => 4,
                        _ => 0,
                    };
                    state.smoke_stage.set(next);
                    state.verified.set(false);
                    state.chrome.developer_navigation_submitted();
                    state.chrome.show_url(&url);
                    view.load(url);
                }
                Command::Back if view.can_go_back() => {
                    state.smoke_stage.set(if stage == 12 { 3 } else { 0 });
                    state.verified.set(false);
                    view.go_back(1);
                }
                Command::Forward if view.can_go_forward() => {
                    state.smoke_stage.set(0);
                    view.go_forward(1);
                }
                Command::Reload => {
                    state.smoke_stage.set(0);
                    view.reload();
                }
                Command::Back | Command::Forward => (),
            }
            state.window.request_redraw();
        }
    }'''

def generate_typed(raw):
    src = generate_https(raw)
    lab_policy = Path(__file__).with_name("lab_navigation.rs").read_text(encoding="utf-8")
    typed_toolbar = Path(__file__).with_name("typed_address.rs").read_text(encoding="utf-8")
    src = replace_once(src, "const PUBLIC_CONTROL:",
                       "mod lab_navigation {\n" + lab_policy + "\n}\n" + typed_toolbar + "\nconst PUBLIC_CONTROL:")
    src = replace_once(src, """        _ => 0,
    }
}

fn allowed_resource""", """        _ => {
            let Ok(url) = Url::parse(url) else { return 0; };
            if url.scheme() != "https" || url.domain() != Some("search.naver.com")
                || !url.username().is_empty() || url.password().is_some() || url.port().is_some()
                || url.path() != "/search.naver" || url.fragment().is_some() {
                return 0;
            }
            let mut query = url.query_pairs();
            match (query.next(), query.next()) {
                (Some((key, value)), None) if key == "query" && !value.is_empty() && value.len() <= 768
                    && !value.chars().any(char::is_control) => 4,
                _ => 0,
            }
        }
    }
}

fn allowed_resource""")
    src = replace_once(src, '"--ci-exact-https-proof"', '"--ci-typed-https-proof"')
    src = replace_once(src, "    assert_policy();", """    if !developer_launch_confirm() { return Ok(()); }
    assert_policy();
    assert_eq!(typed_destination("naver.com").unwrap().as_str(), PUBLIC_NAVER);
    assert_eq!(typed_destination("example.com").unwrap().as_str(), PUBLIC_CONTROL);
    for bad in ["http://example.com", "file:///C:/Windows/", "127.0.0.1", "evilnaver.com", "https://example.com@naver.com/"] {
        assert!(typed_destination(bad).is_none());
    }
    let search = typed_destination("청주 날씨").unwrap();
    assert_eq!(allowed_document(search.as_str()), 4);
    assert_eq!(search.query_pairs().next().unwrap().1, "청주 날씨");""")
    src = replace_once(src, "struct AppState {\n    window: Window,", "struct AppState {\n    chrome: Chrome,\n    host: Window,\n    window: Window,")
    src = replace_once(src, '            let window = event_loop\n                .create_window(Window::default_attributes()\n                    .with_title("Hwigoat The Next 1.3.2 / Servo Lab")\n                    .with_inner_size(winit::dpi::LogicalSize::new(880.0, 570.0))\n                    .with_min_inner_size(winit::dpi::LogicalSize::new(480.0, 350.0)))\n                .expect("Failed to create winit Window");', """            let host = event_loop.create_window(Window::default_attributes()
                .with_title(if developer_launch_mode() { DEVELOPER_WINDOW_TITLE } else { "Hwigoat The Next 1.3.2 / Servo Acceptance" })
                .with_inner_size(winit::dpi::LogicalSize::new(1024.0, 700.0))
                .with_min_inner_size(winit::dpi::LogicalSize::new(640.0, 450.0)))
                .expect("create trusted browser chrome");
            // The native host owns controls; a child window keeps remote painting out of the toolbar.
            let renderer = unsafe { Window::default_attributes().with_parent_window(Some(parent_handle(&host))) };
            let window = event_loop.create_window(renderer.with_decorations(false))
                .expect("create Servo child viewport");
            let chrome = Chrome::new(&host, waker);
            chrome.layout(&host, &window);""")
    src = replace_once(src, "            let app_state = Rc::new(AppState {\n                window,", "            let app_state = Rc::new(AppState {\n                chrome,\n                host,\n                window,")
    src = replace_once(src, "smoke_stage: std::cell::Cell::new(1)", "smoke_stage: std::cell::Cell::new(0)")
    src = replace_once(src, "Url::parse(PUBLIC_CONTROL)\n", 'Url::parse("about:blank")\n')
    src = replace_once(src, "        if allowed_document(request.url.as_str()) > 0 {", """        let kind = allowed_document(request.url.as_str());
        if self.smoke_stage.get() == 4 {
            println!("HWIGOAT_TYPED_DIAG NAVIGATION_POLICY target={kind} search_host={}",
                Url::parse(request.url.as_str()).is_ok_and(|url| url.domain() == Some("search.naver.com")));
        }
        if request.url.as_str() == "about:blank" || kind > 0 {""")
    src = replace_once(src, "    if !allowed_resource(&url) || !method_ok || !no_credentials", """    if request.is_for_main_frame && url.domain() == Some("search.naver.com") {
        println!("HWIGOAT_TYPED_DIAG SEARCH_REQUEST target={document} allowed_host={} method_ok={method_ok} no_credentials={no_credentials}",
            allowed_resource(&url));
    }
    if !allowed_resource(&url) || !method_ok || !no_credentials""")
    src = replace_once(src, "    fn notify_page_title_changed(&self, _: WebView, _: Option<String>) {",
        """    fn notify_page_title_changed(&self, _: WebView, title: Option<String>) {
        if self.smoke_stage.get() == 4 {
            let s = title.as_deref().unwrap_or_default();
            println!("HWIGOAT_TYPED_DIAG SEARCH_TITLE expected={} nonempty={}",
                s.contains("네이버") || s.to_lowercase().contains("naver"), !s.is_empty());
        }""")
    src = replace_once(src, "    fn notify_page_title_changed(", """    fn notify_url_changed(&self, _: WebView, url: Url) {
        let target = allowed_document(url.as_str());
        if self.smoke_stage.get() == 4 { println!("HWIGOAT_TYPED_DIAG URL_CHANGED target={target}"); }
        if target > 0 { self.chrome.show_url(&url); }
        self.window.request_redraw();
    }

    fn notify_history_changed(&self, _: WebView, entries: Vec<Url>, current: usize) {
        self.chrome.history(current > 0, current.saturating_add(1) < entries.len());
        self.window.request_redraw();
    }

    fn notify_page_title_changed(""")
    start = src.index("    fn user_event(")
    end = src.index("\n\n    fn window_event(", start)
    src = src[:start] + COMMAND + src[end:]
    src = replace_once(src, "        _window_id: winit::window::WindowId,", "        window_id: winit::window::WindowId,")
    src = replace_once(src, "            state.servo.spin_event_loop();\n        }\n\n        match event", """            state.servo.spin_event_loop();
            if window_id == state.host.id() {
                match event {
                    WindowEvent::CloseRequested => event_loop.exit(),
                    WindowEvent::Resized(_) | WindowEvent::ScaleFactorChanged { .. } => {
                        state.chrome.layout(&state.host, &state.window);
                    }
                    _ => (),
                }
                return;
            }
        }

        match event""")
    start = src.index("                    state.rendering_context.present();")
    end = src.index("                }\n            },\n            WindowEvent::MouseWheel", start)
    src = src[:start] + BODY + src[end:]
    src = replace_once(src, "            WindowEvent::MouseWheel", """            WindowEvent::KeyboardInput { event, .. } => {
                if let Self::Running(state) = self {
                    if event.state.is_pressed() && !event.repeat {
                        let select_address = event.logical_key == winit::keyboard::Key::Named(winit::keyboard::NamedKey::F6);
                        if select_address { state.chrome.focus_address(); }
                    }
                }
            },
            WindowEvent::MouseWheel""")
    src = replace_once(src, "struct WakerEvent;", "enum WakerEvent { Tick, Command(Command) }")
    src = replace_once(src, "send_event(WakerEvent)", "send_event(WakerEvent::Tick)")
    start = src.index("fn show_fixture(")
    end = src.index("#[derive(Clone)]\nstruct Waker(", start)
    return src[:start] + src[end:]

if __name__ == "__main__":
    root = Path(sys.argv[1]).resolve(strict=True)
    path = root / "components/servo/examples/winit_minimal.rs"
    generated = augment(generate_typed(path.read_text(encoding="utf-8")))
    prepare(root)
    guard_transports(root)
    allow_alternative_transport(root)
    path.write_text(generated, encoding="utf-8", newline="\n")
