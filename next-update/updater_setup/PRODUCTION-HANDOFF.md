# Standalone Hwigoat Updater — production handoff (NOT RELEASED)

Baseline native fixture 42eb671, Windows run 51548865830; correlated Dot fixture 51549772291. Product source unchanged by this preflight branch. This is not an update for the paused 1.3.1d browser release.

## Authority and user experience

- Existing product public Ed25519 key must match audited SHA-256 `3e91ad3eb28e20a9328cd6ec6ef3b784dbdf0d20647e88452c16c7954cdd073e`. Separate owner Ed25519 key; generate under owner-controlled personal Windows signer or protected service. Record public-key SHA-256 independently under owner approval. Never place private material in GitHub repo, chat, consumer installer, or CI logs.
- Dot operates only through owner-signed app-domain grants: distinct operator public key, narrow sequence range, expiration, and exact app scope. Sign grants using authorized owner signer and policy using the delegated protected operator signer. No OS shutdown, arbitrary commands, URLs, scripts, or third-party processes. A grant expiry/rotation stops new delegated policies; existing signed receipt retains bounded expiry. Owner retains direct policy signing/neutral resume authority.
- Client embeds the verified owner public key, not any user credentials; fixed HTTPS endpoint only, `https://github.com/hwigoat/Hwigoat-Rust/releases/download/hwigoat-app-policy/next-app-maintenance.json`. Initial policy must be owner-signed effective **resume**, no delegation/maintenance or forced update. Live endpoint is not provisioned by this work.
- User launches Setup, reads app-only notice, explicitly selects Yes. No manual connection code/public key/config. Standalone companion installs pinned fixed dispatcher and worker plus its own status shortcut, no changes to existing unmanaged browser files. A managed app must be launched through the compatible verified updater entry; installer does not silently enroll arbitrary older app installations. Automatic updater network consent and existing explicit update safety rules remain in effect. A user with an older unsupported binary needs an authorized compatible-app transition; don't claim universal migration from standalone install.
- A new production updater must be verified to preserve exact owned entry/active managed app and its data; current standalone entry refuses modified/foreign occupied files. No destructive repair or user shortcut hijack. Provisioning new managed-compatible packages is separate from this paused browser release.

## Byte-order signing and assembly

On a controlled clean Windows x64 checkout of reviewed source, require separately authorized original product public identity, owner public identity + out-of-band fingerprint, valid trusted Windows code-signing publisher with timestamp, and exact initial signed resume envelope. Run `go run ./next-update/updater_setup/preflight PRODUCT_PUBLIC_FILE OWNER_PUBLIC_FILE OWNER_SHA256 INITIAL_SIGNED_RESUME_FILE` before any build. Use `GO111MODULE=off GOPROXY=off GOTOOLCHAIN=local`. Build worker with linker pins `-X main.publisherKey=<product public b64> -X main.ownerPolicyKey=<owner public b64>`; sign and timestamp final worker with authorized Windows publisher. Hash final signed worker. Build dispatcher using `-X main.initialWorkerDigest=<signed worker sha256>`; sign/timestamp and hash dispatcher. Build Setup with `-X main.workerDigest=<signed worker sha256> -X main.entryDigest=<signed dispatcher sha256>`; sign/timestamp last. Never mutate signed bytes afterward. Authenticode check remains mandatory; previous browser-only signing exception is not authority here.

Outer ZIP has exactly these 3 files:

```
Hwigoat-Updater-Setup.exe
bundle/dispatcher.exe
bundle/worker.exe
```

No outer legacy update.json, browser bundle, executable download URL override, or test credentials. Independently record SHA-256 of signed worker, dispatcher, setup and ZIP; exact compiler pins and signed package matching verified by `preflight/Verify-FinalPackage.ps1` using explicit public files, owner-approved initial signed neutral receipt, ZIP SHA-256, publisher Subject and certificate Thumbprint. Signer service, publisher identities, feed, and final native tests are not provided by this branch. Production preflight remains read-only.

## Release sequence

1. Owner verifies provisioned public identities and initial signed neutral resume bytes; authorize creation of app-only policy asset on dedicated tag, separate from product update channels. No broad maintenance, required update, legacy feed change, or browser release.
2. Verify remote exact fixed HTTPS asset bytes and signature against compiled pinned owner key; do not publish a consumer package if initial signed endpoint is absent or mismatched. Verify final ZIP against actual Windows native fresh install/status+explicit managed transition and preserved-data tests on exact final signed bytes, tamper/foreign refusal, and live neutral receipt on consenting managed app. Check that fixture keys are not embedded. Verify an opted-out app remains offline.
3. Use legitimate repository release mechanism for a clearly labeled standalone updater package, not latest browser release and not automatic legacy feed. Independently download final public asset; compare byte SHA and signature, confirm no browser tag/feed was mutated. User gets installation link plus scope, no hidden OS control. No claims of installation on all older clients until separately verified.
4. Runtime success/failure status must distinguish installed updater, managed compatible app, locally cached signed policy, and real signed endpoint receipt. No real-time user-PC telemetry has been installed. A live Dot grant needs owner-controlled signer and authorized policy publication route; until then report fixture only.

No live signer, production public owner key, owner grant, signed initial feed, or Windows publisher approval is presumed. Handoff explicitly blocks publication until all are present.
