# Native WebView2 launcher candidate (not released)

This exact branch is 1.3.1c WebView2 source with 1.3.1d version metadata
and a native launcher/host readiness contract. It does not include CEF, a
CFI investigation, legacy 1.2.x installers, or a deployed update feed. The combined branch adds
independently triggered commands without changing ordinary launcher startup.

The launcher takes its Ed25519 public key only at compile time and rejects a
missing key. Offline installation accepts independent signed WebView2 bundles;
an immutable leaf slot and a shared Windows lease protect a running browser.
A legitimate browser launched by the companion acquires its own second read
lease, so termination of the companion cannot make an open browser unprotected.
The normal browser uses the existing Next profile and unchanged AppUserModelID.

The bounded readiness command starts the signed exe with a one-shot native
nonce on an explicitly inherited native pipe handle and a disposable profile containing a local
loopback page only. The response originates in Rust after trusted UI IPC,
native content-controller creation and successful identity registration, not
from a web page or a writable readiness marker. A separate loopback request
proves the content path reached a real page. The launcher sends WM_CLOSE only
to the exact trusted visible HWND after checking it belongs to the child PID,
then requires final profile save, window drop and successful exit before
authorizing the switch. It performs no automatic old-version recovery.

The Windows verification builds an actual 1.3.1d executable and a separate
launcher-compatible 1.3.1c fixture; the latter is not the publicly released
1.3.1c bitstream. A fixture-only signer creates disposable local manifests.
No fixture key, executable, or feed is published. Exercise the actual commands
with the branch-only PowerShell runner, which verifies normal last-close
behavior, launch health, recovery, and high-water replay protection.
