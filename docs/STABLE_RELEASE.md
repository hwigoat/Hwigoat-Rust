# Stable release readiness

1.2.x releases are release candidates, not stable releases. Passing CI is necessary but insufficient. The maintainer must record the actual device, version and outcome of each applicable test before removing the prerelease flag.

## Automated gates
- [ ] Build clean Windows x64 release from the tagged commit.
- [ ] Rust, Go, Chromium UI regression tests and Python syntax checks.
- [ ] Verify installer version, hash, Ed25519 manifest and matching embedded public key.
- [ ] Ensure prior published binaries and tags are unchanged.

## Windows end-to-end gates
- [ ] Clean install, update from 1.0.3 and the latest beta, uninstall/reinstall without unintended profile deletion.
- [ ] Native WebView2 initialization, restart, network error/recovery, multiple launches and session restoration.
- [ ] Signed update check/download/apply after all windows close, blocked invalid signature/hash and downgrade, interrupted update/reopen handling.
- [ ] Normal and private cookies/history/session isolation, popup ownership, private tab transfer and close. Do not claim anonymity.
- [ ] Keyboard shortcuts with content focus, Korean IME, AltGr, text entry, copy/paste and native find.
- [ ] Tab detach/dock/reorder/cancel with media/forms/downloads, last-tab close, minimized/maximized windows, mixed-DPI monitors.
- [ ] YouTube player fullscreen and F11/Esc restoration across monitors.
- [ ] Two tabs playing audio independently; mute/unmute one background tab, navigate and move it between windows, verify sleeping-tab mute and private-tab behavior.
- [ ] Bookmark add/remove, per-item history delete, tab search, settings navigation, theme readability at 100/125/150% scaling.
- [ ] Confirm supported site login flows and document blocked OAuth providers; never bypass their policy.
- [ ] Confirm Windows Defender and SmartScreen behavior on the actual installer; Authenticode signing is recommended before general availability.
- [ ] Collect memory/CPU measurements using a reproducible 1/5/20-tab workload; do not advertise unmeasured performance.

## Release decision
Review blocking data-loss, privacy, update, startup or navigation defects. Resolve them before stable release. Preserve signing keys, publish clear known limitations and rollback/recovery steps, and keep prior signed releases immutable. Release candidate channel is still served by the existing updater; publishing a prerelease can update existing users, so test before publishing. A stable release is a separate explicit approval.

- [ ] Download a known-size and unknown-size file; verify pause/resume/cancel, completion, folder reveal and closing protection; check native warnings and private scope.
- [ ] Address prefix/title suggestions, no-match search, deletion, stale reply, keyboard navigation, Korean IME, private scope, history deletion and small-window layout.
