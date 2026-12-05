# Hwigoat Rust 1.3.0 development preview

This branch supersedes 1.2.5 as the **development line**, not as an installed update. It takes the browser source from the 1.2.4 baseline and does not replay the 1.2.5 UI patch. Existing 1.2.x releases and their automatic update channel are unchanged.

## Architecture

- Profile parsing, sanitized session persistence, navigation policy and tab protection are compiled into a Rust core independently of the renderer. Existing session field names stayed compatible. The default preview uses a separate `%LOCALAPPDATA%\HwigoatRust130Preview` profile, distinct application identity, and no auto-updates.
- Windows opens the WebView2 backend for site content; one shared adapter creates controllers and handles private profiles, native media status, GPU-backed content and permissions. No experimental CEF files build with production source.
- `hwigoat-rust.exe --native-shell` uses Win32 tab and address controls, not HTML, for ordinary browsing. Settings and downloads still use the trusted compatibility UI. If controls fail to initialize in a normal session, the browser keeps the compatibility interface. Native drag-and-dock parity and native settings are not complete; the normal preview retains the compatibility UI without the flag.
- Auto-discard is paused rather than risk closing a video/PIP or a tab with input. The saved 1.2.x preference is retained, non-destructive background memory hints still apply, and manual release is still opt-in. Actual memory and response-time changes require benchmarks, not Rust compile checks.

## Build and verify

`cargo test --locked --lib` runs the portable model tests. Use Rust stable MSVC on Windows with an installed WebView2 Runtime for `cargo test --locked`, `cargo build --locked --release`, and the windows-smoke script (run on a Windows machine with a graphical session). Smoke opens an artificial local profile and local in-process test pages. The 1.3 branch workflow builds a portable development binary only; it signs nothing, publishes no release, and never updates a 1.2.x installation.

Do not enable the production in-place build switch unless normal-profile upgrades, multi-window tab restoration, native navigation, accessibility/IME, downloads, video/PIP behavior and 1/5/20-tab performance on Windows have passed. The CEF engine experiment is intentionally a separate project and has no part in this release workflow.
