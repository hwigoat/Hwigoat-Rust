# Experimental engine integration handoff (1.3.2 lab)

**Current status:** WebView2 is the default beta content renderer. Servo is a separate
real Windows ANGLE experiment, not an embedded beta tab. Keep the two paths distinct.
Run 51832532056 verified WebView2 + Future Glass and profile sentinels; Servo
example.com, naver.com, Back and synthetic/alternative search passed strict screenshot
gates. Real NAVER Korean search rendered the result/weather card in the owned HWND,
but did not satisfy strict screenshot readiness within 65s. This is partial evidence,
not a production compatibility claim.

## Why a toggle alone is not an integration

- `browser/src/main.rs` owns each tab as `Option<wry::WebView>`, not a pluggable
  renderer. Navigation, history, visibility, zoom, audio, private-controller
  verification, download events, full-screen, and saving/restoring all directly
  use that handle. Future Glass and trusted chrome also use separate WebViews.
- The normal omnibox goes through `browser-core/src/navigation.rs::safe_address`
  (HTTP(S), credential rejection; Google search). The lab has a narrower independent
  exact-document policy, a NAVER search route, native Win32 address controls, a
  separately owned Servo viewport, and separately guarded network egress.
- A shared renderer abstraction is a valid eventual seam, but neither a safe
  production Servo child-process host nor a comparable complete storage/private/
  media/download/permissions model exists today. Changing the renderer handle type
  simultaneously with UI/state persistence would conceal regressions.

## Safe implementation order

1. Land an isolated compile-time developer command and explicit runtime opt-in;
   leave ordinary WebView2 tabs, profile and saved choices untouched. Explain
   experimental scope (only approved HTTPS test destinations, no login/private
   tab import, no automatic browsing-data transfer). Persist no lab choice or URL
   into the normal session. Missing component -> visible unavailable state.
2. Keep a trusted native chrome/address bar outside the Servo content viewport.
   Route validated requests via the lab's own exact-document/network guards;
   never feed the ordinary WebView2 allowlist into the lab. The extracted
   `lab_navigation.rs` is used by the actual native proof and has offline tests,
   not a general-purpose browser URL parser. Its malformed-URL handling rejects
   rather than leaking a failed explicit address to the search provider.
3. Introduce an explicit tab/renderer capability model independent of UI. Track
   requested origin vs committed URL/title, per-renderer back/forward and epoch
   for stale callbacks. Maintain origin isolation, TLS/certificate errors,
   untrusted content IPC isolation, and deny privileged schemes/request methods
   by default. Do not expose trusted chrome IPC to site scripts.
4. Launch the experimental renderer from a version-pinned, integrity-verified
   component with a hardened process/sandbox boundary. A disposable CI firewall,
   isolated profile and transport allowlist are not a substitute for production
   browser isolation. Never bypass security policy because a site is blocked.
5. On unsupported navigation, render an explicit explanation in the trusted
   host, with a separate user-action **Open in normal browser**. That action
   validates the URL under normal browser policy, opens a new ordinary tab, and
   starts fresh; no silent switching, cookies, credentials, or history handoff.
   For an invalid/disallowed URL, do not offer a fallback that sends the input to
   a search provider. Closing the experiment does not change the default.
6. Only expose a real public opt-in after Windows sandbox/multiprocess tests,
   exact origin and profile separation, permissions/storage, crash recovery,
   forward/back/reload and IME/keyboard focus, actual rendered dynamic pages,
   downloads/audio/video and safe window shutdown. Keep WebView2 as default
   until independent compatibility/performance evidence supports promotion.

## Offline contract

`cargo test --manifest-path browser-core/Cargo.toml --locked --test servo_lab_navigation`
loads the exact pure lab input module that the Servo harness includes. The fixture
only models the current main-frame allowlist; it does not certify transport,
actual rendering, process isolation, or a production engine switch.
