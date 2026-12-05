# Hwigoat Rust 1.3.0, integrated CEF developer preview

This alternative browser build is one native application window: the native
Rust/CEF Views toolbar and tab strip own a single content panel, and CEF
BrowserViews paint ordinary site content directly into that panel. Normal tabs
in this executable use CEF, not WebView2. There is no URL handoff to a video-only
companion window. Chromium still uses multiple sandboxed OS processes internally.

The prototype includes foreground/background tabs without reloading them on
switch, an address bar, back/forward/reload, native shortcuts, HTTP(S) link
navigation, and HTML5 video PIP where CEF and the website allow it. A clicked
popup link becomes a normal tab without a popup/opener relationship.
`Ctrl+L`, `Ctrl+T`, `Ctrl+W`, and `Ctrl+Tab` focus the address, open/close a
tab, and cycle tabs. Starting without a URL or opening a new tab makes
`about:blank`; an explicit startup URL must be HTTP(S). Address shorthand
like `example.org` uses HTTPS; no external search provider is used.

The CEF backend reuses the sibling `browser-core` crate's 1.3 navigation and
foreground tab-visibility rules. Its isolated preview profile does not import
or modify any WebView2 data, user defaults, stable executable, or update
channel. The normal preview does not discard background tabs automatically.
Closing an explicit tab can lose unsaved page state. Existing settings,
downloads, history, bookmarks, session restoration, extensions, authentication
popups, proprietary codecs, and DRM are not at parity. PIP itself is a normal
small floating overlay, not a second browser window.

## Windows x64 packaging

Keep this directory beside `browser-core`. Use PowerShell 7.2+, stable Rust
with `x86_64-pc-windows-msvc`, x64 Visual Studio Developer PowerShell with
C++ Build Tools and Windows SDK, CMake and Ninja. The build uses the locked
CEF 158.0.6 Windows x64 SDK. Set `CEF_PATH` to the verified unpacked SDK
(e.g. via the included `tools/get-pinned-sdk.ps1` helper).

```powershell
./tools/build-windows.ps1 -OutputDir .\dist\hwigoat-rust-cef
& .\dist\hwigoat-rust-cef\HwigoatRustCef.exe '--url=https://example.org/'
```

The output directory must not already exist. Keep matching
`HwigoatRustCef.exe`, `HwigoatRustCef.dll`, manifest, CEF DLLs/resources,
license and `locales` together. The EXE is the pinned CEF sandbox bootstrap
using the browser DLL's exported `RunWinMain`. Vendor binaries are copied
byte-for-byte; do not replace them with unsigned/sandbox-disabled substitutes.
Any approval, signing, and deployment are separate gates external to this
source project. This package is not an installer or a WebView2 overwrite.

## Tests

- Rust and Node tests cover the accepted URL/blank/fixture boundaries, CEF
  tab policy and PIP/fixture logic. Compile tests do not verify desktop pixels.
- In Windows desktop session run `./tools/smoke-windows.ps1 -Executable <path-to-HwigoatRustCef.exe>`.
  The script uses a loopback-only fixture with VP9, and the app reports success
  only after two distinct CEF views decode a video frame while belonging to
  the same content panel with one visible pane. There is no Internet page,
  user profile, or desktop automation bypass in this smoke. It does not prove
  OS PIP behavior or performance parity.
- Measure native layout, PIP and actual tab/memory behavior on a Windows desktop
  before promotion; the fixture benchmark protocol in `docs/VALIDATION.md`
  is not a benchmark result.
