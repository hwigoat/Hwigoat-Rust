# Stable release readiness

1.2.x releases are release candidates, not stable releases. Passing CI is necessary but insufficient. The maintainer must record the actual device, version and outcome of each applicable test before removing the prerelease flag.

## Automated gates
- [ ] Build clean Windows x64 release from the tagged commit.
- [ ] Rust, Go, Chromium UI regression tests and Python syntax checks.
- [ ] Verify installer version, hash, Ed25519 manifest and matching embedded public key.
- [ ] Ensure prior published binaries and tags are unchanged.
- [ ] Verify release assets uploaded into the draft match the tested and signed package before the public transition.
- [ ] Review the Windows x64 RustSec audit report for the exact built lockfile; no unresolved known vulnerabilities. Review warnings and explain any necessary exceptions; do not bypass the gate.
- [ ] Confirm Go toolchain and installed WebView2 Runtime are still receiving security fixes.

## Windows end-to-end gates
- [ ] Clean install, update from 1.0.3 and the latest beta, uninstall/reinstall without unintended profile deletion.
- [ ] Native WebView2 initialization, restart, network error/recovery, multiple launches and session restoration.
- [ ] Signed update check/download/apply after all windows close, blocked invalid signature/hash and downgrade, interrupted update/reopen handling.
- [ ] 1.2.3+: exactly one startup lookup and one final-exit lookup; no periodic/manual network polling. Verify startup offer, dismiss/continue, update-center restart, disabled auto-update and no duplicate offers across windows.
- [ ] Silent automatic installer, hidden WebView2 smoke window, normal-profile session save/relaunch, active-download protection, install gate, offline/failed signature handling and rollback. Test 1.2.3 to a later signed RC on Windows (the first transition from an older agent may show its legacy console).
- [ ] Normal and private cookies/history/session isolation, popup ownership, private tab transfer and close. Do not claim anonymity.
- [ ] Keyboard shortcuts with content focus, Korean IME, AltGr, text entry, copy/paste and native find.
- [ ] Tab detach/dock/reorder/cancel with media/forms/downloads, last-tab close, minimized/maximized windows, mixed-DPI monitors.
- [ ] YouTube player fullscreen and F11/Esc restoration across monitors.
- [ ] Two tabs playing audio independently; mute/unmute one background tab, navigate and move it between windows, verify sleeping-tab mute and private-tab behavior.
- [ ] Bookmark add/remove, per-item history delete, tab search, settings navigation, theme readability at 100/125/150% scaling.
- [ ] Confirm supported site login flows and document blocked OAuth providers; never bypass their policy.
- [ ] Confirm Windows Defender and SmartScreen behavior on the actual installer; Authenticode signing is recommended before general availability.
- [ ] Collect memory/CPU measurements using a reproducible 1/5/20-tab workload; do not advertise unmeasured performance. Follow PERFORMANCE.md.
- [ ] Test a read-only/full profile directory and final-window close; confirm no lost live tabs when saving fails. Verify session restart after successful save.
- [ ] Test invalid schemes, credential URLs, reserved chrome origins, HTTP warning, OAuth callback URLs in history/suggestions/restore, malformed or oversized local update metadata, and signed update origin restrictions.
- [ ] Review the trusted UI/content boundary, permission-deny policy, native auth popup exceptions and WebView2 runtime security update path. Independent security review and Authenticode signing are recommended before broad distribution.

## Release decision
Review blocking data-loss, privacy, update, startup or navigation defects. Resolve them before stable release. Preserve signing keys, publish clear known limitations and rollback/recovery steps, and keep prior signed releases immutable. Release candidate channel is still served by the existing updater. Starting with 1.2.5, 1.2.x RCs are automatically published only after the Windows build, regression tests, RustSec gate, signature and uploaded-asset digest verification succeed. This does not certify Windows end-to-end behavior. Keep the manual QA requirements for stable release; a stable release remains a separate explicit approval.

- [ ] Download a known-size and unknown-size file; verify pause/resume/cancel, completion, folder reveal and closing protection; check native warnings and private scope.
- [ ] Address prefix/title suggestions, no-match search, deletion, stale reply, keyboard navigation, Korean IME, private scope, history deletion and small-window layout.

- [ ] 1.2.5+: category switching/search, keyboard shortcuts to each category, 620px minimum and 125/150% DPI; ensure no missing controls or duplicate IPC.
- [ ] Enter successive address characters and Korean IME text on a live WebView2 page; verify no repeated content resize, stale suggestion navigation, focus loss, or tab-switch URL mismatch. Check opening/closing the reserved drawer separately.
- [ ] Recent download panel and Ctrl+J full view, active download progress, pause/resume/cancel, private scope, Esc/blur close, folder reveal, and download protection during restart.
- [ ] With 20 tabs and several windows, compare retained tab state, UI input latency, idle CPU and private working-set/commit against 1.2.4. Record actual measurements rather than estimating savings.
