# Hwigoat Video Engine, 1.3.0 developer preview

A separate, sandboxed CEF companion for the browser's **Open in Video Engine** action. Main tabs remain on WebView2. The companion receives one HTTP(S) page URL, opens that page in its own window, and offers **Video PIP** for eligible HTML5 videos in that page. A direct download, pop-up, cross-origin embedded video, proprietary codec or DRM playback is not promised. Some sites cannot be used without their normal sign-in pop-ups. WebView2 sessions, cookies, history, settings and downloads are not transferred.

## Windows x64 build and staging

Use PowerShell 7.2+, stable Rust with target `x86_64-pc-windows-msvc`, Visual Studio C++ Build Tools in its x64 Developer PowerShell, Windows SDK, CMake, and Ninja. The locked CEF crate fetches and validates its matching SDK at build time; keep the pinned 158.0.6 Windows x64 runtime and its CEF license notices together. An SDK download may take time. No package is created if the sandbox bootstrap, Rust DLL entry point, required runtime files, locale files, or SDK provenance is missing.

```powershell
./tools/build-windows.ps1 -OutputDir .\dist\video-engine
& .\dist\video-engine\HwigoatVideoEngine.exe '--video-url=https://example.com/watch'
```

The chosen output directory must not already exist. Keep `HwigoatVideoEngine.exe`, the same-basename `HwigoatVideoEngine.dll`, manifest, CEF runtime and `locales` together. The executable is the official locked CEF sandbox bootstrap, not the Cargo console bin. Do not substitute an unsandboxed launcher or add --no-sandbox. The parent starts a process using the trusted path beside its own executable (subdirectory `video-engine`) and passes the URL as one argument, not via a shell.

Each process creates a unique OS temporary profile (no profile-path argument). CEF site storage is in-memory when cache_path is empty. Normal exit removes the disposable temp root; an OS crash or forced termination can leave it behind. Never point it at the installed browser profile. Normal navigation supports HTTP(S) only, and the UI does not install itself, update the user browser, or modify its defaults.

## Validation

- `cargo test --locked --lib --features cef-preview` and the Node tests under `tools` cover the launch policy, tab holds, benchmark markers and video selection logic.
- In a Windows interactive user session, run `./tools/smoke-windows.ps1 -Executable .\dist\video-engine\HwigoatVideoEngine.exe`. It uses an ephemeral loopback HTTP server, waits for Chromium's video-frame callback on a local VP9 file, and requires the companion to exit cleanly. No Internet content, credentials, other user processes, or sandbox bypass. A failure should block presenting the bundle as Windows-tested.
- This smoke validates sandboxed native startup and local video decode scheduling, not the view of a topmost OS window, PIP transfer, proprietary video formats, or speed against WebView2. Manually exercise PIP toggle/restore and the browser-to-companion launcher on a Windows desktop before promotion.
- See `docs/VALIDATION.md` for the isolated benchmark procedure.
