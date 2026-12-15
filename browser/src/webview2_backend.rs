//! Host adapter for the current production WebView2 runtime.
use super::{
    browser_shortcut, rect, test_origin, trace, ui_origin, GetAsyncKeyState, Msg, ScopedProxy,
    TabAudio, BAR, TEST_HTML, TEST_URL,
};
use hwigoat_rust::navigation::{allowed, auth_url};
use tao::window::Window;
use webview2_com::Microsoft::Web::WebView2::Win32::COREWEBVIEW2_KEY_EVENT_KIND_KEY_DOWN;
use webview2_com::Microsoft::Web::WebView2::Win32::{
    ICoreWebView2_13, ICoreWebView2_19, ICoreWebView2_6, ICoreWebView2_8,
    COREWEBVIEW2_MEMORY_USAGE_TARGET_LEVEL_LOW, COREWEBVIEW2_MEMORY_USAGE_TARGET_LEVEL_NORMAL,
};
use webview2_com::{
    AcceleratorKeyPressedEventHandler, ContainsFullScreenElementChangedEventHandler,
    IsDocumentPlayingAudioChangedEventHandler, IsMutedChangedEventHandler,
};
use windows_core::Interface;
use wry::{
    NewWindowResponse, PageLoadEvent, WebContext, WebView, WebViewBuilder,
    WebViewBuilderExtWindows, WebViewExtWindows,
};
pub fn register_fullscreen_handlers(v: &WebView, id: u64, proxy: ScopedProxy, content: bool) {
    if content {
        let p = proxy.clone();
        let handler =
            ContainsFullScreenElementChangedEventHandler::create(Box::new(move |_, _| {
                let _ = p.send_event(Msg::PageFullscreen(id));
                Ok(())
            }));
        let mut token = 0;
        if let Err(e) = unsafe {
            v.webview()
                .add_ContainsFullScreenElementChanged(&handler, &mut token)
        } {
            trace(&format!("Fullscreen event registration failed: {e}"));
        }
    }
    let handler = AcceleratorKeyPressedEventHandler::create(Box::new(move |_, args| {
        let Some(args) = args else {
            return Ok(());
        };
        let mut key = 0u32;
        let mut kind = Default::default();
        let mut lparam = 0i32;
        unsafe {
            args.VirtualKey(&mut key)?;
            args.KeyEventKind(&mut kind)?;
            args.KeyEventLParam(&mut lparam)?;
        }
        if key == 0x7a {
            // Intercept F11 at the controller (even when the webpage has focus).
            unsafe {
                args.SetHandled(true)?;
            }
            if kind == COREWEBVIEW2_KEY_EVENT_KIND_KEY_DOWN && (lparam & (1 << 30)) == 0 {
                let _ = proxy.send_event(Msg::FullscreenKey(id, false));
            }
        } else if key == 0x1b
            && kind == COREWEBVIEW2_KEY_EVENT_KIND_KEY_DOWN
            && (lparam & (1 << 30)) == 0
        {
            // Leave Escape available to WebView2's native video/DOM handling.
            let _ = proxy.send_event(Msg::FullscreenKey(id, true));
        } else if content {
            let ctrl = (unsafe { GetAsyncKeyState(0x11) }) < 0;
            let shift = (unsafe { GetAsyncKeyState(0x10) }) < 0;
            let alt = (unsafe { GetAsyncKeyState(0x12) }) < 0;
            if let Some((action, arg)) = browser_shortcut(key, ctrl, shift, alt) {
                unsafe {
                    args.SetHandled(true)?;
                }
                // SYSTEM_KEY_DOWN covers Alt+Left/Right.
                if (kind==COREWEBVIEW2_KEY_EVENT_KIND_KEY_DOWN||kind==webview2_com::Microsoft::Web::WebView2::Win32::COREWEBVIEW2_KEY_EVENT_KIND_SYSTEM_KEY_DOWN)&&(lparam&(1<<30))==0{
                    let _=proxy.send_event(Msg::BrowserKey(id,action,arg));
                }
            }
        }
        Ok(())
    }));
    let mut token = 0;
    if let Err(e) = unsafe {
        v.controller()
            .add_AcceleratorKeyPressed(&handler, &mut token)
    } {
        trace(&format!("Fullscreen accelerator registration failed: {e}"));
    }
}
pub fn browser_pid(v: &WebView) -> Option<u32> {
    let mut pid = 0u32;
    unsafe { v.webview().BrowserProcessId(&mut pid) }.ok()?;
    if pid == 0 {
        None
    } else {
        Some(pid)
    }
}
pub fn in_private(v: &WebView) -> bool {
    let Ok(core) = v.webview().cast::<ICoreWebView2_13>() else {
        return false;
    };
    let Ok(profile) = (unsafe { core.Profile() }) else {
        return false;
    };
    let mut enabled = Default::default();
    unsafe { profile.IsInPrivateModeEnabled(&mut enabled) }.is_ok() && enabled.as_bool()
}
pub fn set_webview_mute(v: &WebView, muted: bool) -> windows_core::Result<()> {
    let core = v.webview().cast::<ICoreWebView2_8>()?;
    unsafe { core.SetIsMuted(muted) }
}
pub fn read_tab_audio(v: &WebView) -> Option<TabAudio> {
    let core = v.webview().cast::<ICoreWebView2_8>().ok()?;
    let mut muted = Default::default();
    let mut playing = Default::default();
    unsafe {
        core.IsMuted(&mut muted).ok()?;
        core.IsDocumentPlayingAudio(&mut playing).ok()?;
    }
    Some(TabAudio {
        muted: muted.as_bool(),
        playing: playing.as_bool(),
        unsupported: false,
    })
}
pub fn register_audio_handlers(v: &WebView, id: u64, proxy: ScopedProxy) {
    let Ok(core) = v.webview().cast::<ICoreWebView2_8>() else {
        return;
    };
    let p = proxy.clone();
    let playing = IsDocumentPlayingAudioChangedEventHandler::create(Box::new(move |_, _| {
        let _ = p.send_event(Msg::AudioChanged(id));
        Ok(())
    }));
    let muted = IsMutedChangedEventHandler::create(Box::new(move |_, _| {
        let _ = proxy.send_event(Msg::AudioChanged(id));
        Ok(())
    }));
    let mut playing_token = 0;
    let mut muted_token = 0;
    if let Err(e) = unsafe { core.add_IsDocumentPlayingAudioChanged(&playing, &mut playing_token) }
    {
        trace(&format!("Audio playback event registration failed: {e}"));
    }
    if let Err(e) = unsafe { core.add_IsMutedChanged(&muted, &mut muted_token) } {
        trace(&format!("Audio mute event registration failed: {e}"));
    }
}
pub fn quiet_view(v: &WebView) -> bool {
    // Fail closed if the runtime does not expose an audio state.
    let Ok(core) = v.webview().cast::<ICoreWebView2_8>() else {
        return false;
    };
    let mut playing = Default::default();
    unsafe { core.IsDocumentPlayingAudio(&mut playing) }.is_ok() && !playing.as_bool()
}

pub fn set_memory_target(v: &WebView, low: bool) -> bool {
    let Ok(core) = v.webview().cast::<ICoreWebView2_19>() else {
        return false;
    };
    let level = if low {
        COREWEBVIEW2_MEMORY_USAGE_TARGET_LEVEL_LOW
    } else {
        COREWEBVIEW2_MEMORY_USAGE_TARGET_LEVEL_NORMAL
    };
    unsafe { core.SetMemoryUsageTargetLevel(level) }.is_ok()
}
pub fn open_engine_tasks(v: &WebView) -> bool {
    v.webview()
        .cast::<ICoreWebView2_6>()
        .is_ok_and(|core| unsafe { core.OpenTaskManagerWindow() }.is_ok())
}

pub fn build_content(
    window: &Window,
    ctx: &mut WebContext,
    chrome: &WebView,
    proxy: ScopedProxy,
    id: u64,
    private: bool,
    url: &str,
    bar: u32,
) -> wry::Result<WebView> {
    let auth = std::sync::Arc::new(std::sync::Mutex::new(auth_url(url)));
    let auth_nav = auth.clone();
    let smoke = std::env::var_os("HWIGOAT_SMOKE_FILE").is_some();
    let popup = proxy.clone();
    let titles = proxy.clone();
    let loads = proxy;
    let builder = if private {
        WebViewBuilder::new().with_incognito(true)
    } else {
        WebViewBuilder::new_with_web_context(ctx).with_environment(chrome.environment())
    };
    let builder = if smoke {
        let media_root = std::env::var_os("HWIGOAT_SMOKE_MEDIA_DIR").map(std::path::PathBuf::from);
        builder
            .with_https_scheme(true)
            .with_custom_protocol("hwigoat-test".into(), move |_, req| {
                let (status, content_type, content) = match (req.uri().path(), media_root.as_ref()) {
                    ("/", Some(_)) => (200, "text/html; charset=utf-8", std::borrow::Cow::Borrowed(
                        include_bytes!("../tests/fixtures/webview2-codecs.html").as_slice()
                    )),
                    ("/", None) => (200, "text/html; charset=utf-8", std::borrow::Cow::Borrowed(TEST_HTML.as_bytes())),
                    (path @ ("/h264.mp4" | "/vp9.webm"), Some(root)) => {
                        let file = root.join(&path[1..]);
                        match std::fs::read(file) {
                            Ok(bytes) if bytes.len() <= 4 * 1024 * 1024 => (
                                200, if path == "/h264.mp4" {"video/mp4"} else {"video/webm"},
                                std::borrow::Cow::Owned(bytes)
                            ),
                            _ => (404, "text/plain", std::borrow::Cow::Borrowed(b"fixture missing".as_slice())),
                        }
                    }
                    _ => (404, "text/plain", std::borrow::Cow::Borrowed(b"not found".as_slice())),
                };
                wry::http::Response::builder()
                    .status(status)
                    .header("Content-Type", content_type)
                    .header("X-Content-Type-Options", "nosniff")
                    .body(content)
                    .unwrap()
            })
            .with_url(TEST_URL)
    } else {
        builder.with_url("about:blank")
    };
    trace("Creating content WebView");
    builder
        .with_bounds(rect(window, bar, None))
        .with_devtools(false)
        .with_focused(false)
        .with_hotkeys_zoom(true)
        .with_permission_handler(|_| wry::PermissionResponse::Deny)
        .with_navigation_handler(move |u| {
            if smoke {
                trace(&format!("Test navigation: {u}"));
                return test_origin(&u) || u == "about:blank";
            }
            let valid = allowed(&u);
            if valid {
                if let Ok(mut state) = auth_nav.lock() {
                    *state = auth_url(&u);
                }
            }
            valid || u == "about:blank"
        })
        .with_new_window_req_handler(move |u, _| {
            if smoke {
                return NewWindowResponse::Deny;
            }
            let from_auth = auth.lock().map(|a| *a).unwrap_or(false);
            if !private && (auth_url(&u) || (from_auth && (u == "about:blank" || allowed(&u)))) {
                return NewWindowResponse::Allow;
            }
            if allowed(&u) {
                let _ = popup.send_event(Msg::Popup(id, u));
            }
            NewWindowResponse::Deny
        })
        .with_document_title_changed_handler(move |s| {
            let _ = titles.send_event(Msg::Title(id, s.chars().take(512).collect()));
        })
        .with_on_page_load_handler(move |event, u| {
            if matches!(event, PageLoadEvent::Finished) {
                let _ = loads.send_event(Msg::Loaded(id, u));
            }
        })
        .build_as_child(window)
}

pub fn build_trusted_chrome(
    window: &Window,
    ctx: &mut WebContext,
    template: Option<&WebView>,
    proxy: ScopedProxy,
) -> wry::Result<WebView> {
    let loaded = proxy.clone();
    let builder = WebViewBuilder::new_with_web_context(ctx);
    let builder = if let Some(view) = template {
        builder.with_environment(view.environment())
    } else {
        builder
    };
    builder
        .with_profile_name("HwigoatUI")
        .with_https_scheme(true)
        .with_custom_protocol("hwigoat".into(), |_, _| {
            trace("UI protocol requested");
            let html = if cfg!(feature = "next-webview2") {
                let html = include_str!("ui.html").replace("Hwigoat Rust", "Hwigoat The Next");
                let button = concat!(
                    "<button id=\"videoEngineButton\" class=\"icon\" title=\"휘고트 비디오 엔진 (PIP)\" ",
                    "aria-label=\"휘고트 비디오 엔진\" data-a=\"open_video_engine\" data-icon=\"globe\"></button>"
                );
                std::borrow::Cow::Owned(html.replace(button, "").into_bytes())
            } else {
                std::borrow::Cow::Borrowed(include_bytes!("ui.html").as_slice())
            };
            wry::http::Response::builder()
                .header("Content-Type", "text/html; charset=utf-8")
                .header("Content-Security-Policy", "frame-ancestors 'none'")
                .header("X-Content-Type-Options", "nosniff")
                .header("Referrer-Policy", "no-referrer")
                .body(html)
                .unwrap()
        })
        .with_url("hwigoat://localhost/")
        .with_bounds(rect(window, 0, Some(BAR)))
        .with_navigation_handler(|u| ui_origin(&u) || u == "about:blank")
        .with_new_window_req_handler(|_, _| NewWindowResponse::Deny)
        .with_devtools(false)
        .with_on_page_load_handler(move |event, u| {
            if matches!(event, PageLoadEvent::Finished) {
                let _ = loaded.send_event(Msg::UiLoaded(u));
            }
        })
        .with_ipc_handler(move |request| {
            let source = request.uri().to_string();
            if ui_origin(&source) && request.body().len() < 16384 {
                let _ = proxy.send_event(Msg::Command(request.body().clone()));
            } else {
                trace("Rejected non-chrome UI IPC");
            }
        })
        .build_as_child(window)
}
