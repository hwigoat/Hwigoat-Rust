# Hwigoat Rust 1.3.0 development preview

This is the 1.3.0 **development line**, not an installed update. It brings over the visible 1.2.5 improvements while keeping the Rust redesign. The withdrawn 1.2.5 release is not republished.

## Architecture

- Profile parsing, sanitized session persistence, navigation policy and tab protection are compiled into a Rust core independently of the renderer. Existing session field names stayed compatible. The default preview uses a separate `%LOCALAPPDATA%\HwigoatRust130Preview` profile, distinct application identity, and no auto-updates.
- Windows opens the WebView2 backend for site content; one shared adapter creates controllers and handles private profiles, native media status, GPU-backed content and permissions. The optional, separately packaged **Hwigoat Video Engine** uses sandboxed CEF without WebView2. It does not share the browser profile and it is not the ordinary-tab backend.
- `hwigoat-rust.exe --native-shell` uses Win32 tab and address controls, not HTML, for ordinary browsing. Settings and the recent downloads drawer use the restored 1.2.5 UI; native mode also uses native history suggestions. Both address bars reject stale responses. If controls fail to initialize in a normal session, the browser keeps the compatibility interface. Native drag-and-dock parity and native settings are not complete; the normal preview retains the compatibility UI without the flag.
- Auto-discard is paused rather than risk closing a video/PIP or a tab with input. The saved 1.2.x preference is retained, non-destructive background memory hints still apply, and manual release is still opt-in. Actual memory and response-time changes require benchmarks, not Rust compile checks.

## Build and verify

`cargo test --locked --lib` runs the portable model tests. Use Rust stable MSVC on Windows with an installed WebView2 Runtime for `cargo test --locked`, `cargo build --locked --release`, and the windows-smoke script (run on a Windows machine with a graphical session). Smoke opens an artificial local profile and local in-process test pages. The 1.3 branch workflow builds a portable development binary only; it signs nothing, publishes no release, and never updates a 1.2.x installation.

Do not enable the production in-place build switch unless normal-profile upgrades, multi-window tab restoration, native navigation, accessibility/IME, downloads, video/PIP behavior and 1/5/20-tab performance on Windows have passed. ## Open a video without WebView2

In the combined developer bundle, start the browser and use **Video PIP** (native toolbar) or **휘고트 비디오 엔진** (compatibility toolbar) on a public video page. Or run `Hwigoat_Rust_1.3.0_Dev.exe --open-video=https://example.com/video`. The bundled sidecar opens the URL in its own window; only the address is transferred. It never copies sessions or cookies, and private tabs, authentication URLs and URLs carrying detected tokens are blocked at handoff. In the video window, play a supported HTML5 video and click **Video PIP**. Site policy, codecs and protected media can limit playback.

The main browser still requires WebView2 for normal tabs. The video-engine directory is optional when building from source and required for the Video PIP launch action. The whole development package stays isolated from stable installation and automatic updates.
