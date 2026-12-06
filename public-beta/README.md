
# Public Beta 1.3.0 transition bridge (verification candidate)

The existing 1.2.4 signed updater accepts only a numeric tag and a <=128 MiB
installer. The release is designed to use `v1.3.0` with the existing
`update.json`, `update.sig` and `Hwigoat_Rust_Setup_v1.3.0_x64.exe`.
The small bridge verifies an independent signed 384 MiB-bounded runtime ZIP
from the same tag. It also embeds the exact runtime SHA-256, uses the existing
Ed25519 trust key, and checks every staged PE's Authenticode signature and
timestamp. Never publish a numeric tag before all release gates pass: the
1.2.4 updater also sees prereleases, not only stable tags.

The installed CEF runtime lives under
`%LOCALAPPDATA%/Programs/Hwigoat Rust/cef-engines/1.3.0`.
The original `Hwigoat Rust.exe` paths become small launchers only after
runtime signature, video and normal-shell tests succeed. Existing shortcuts
keep their targets. Existing executable backups and legacy WebView2 data are
retained. The original installation transaction restores replaced binaries if
an installed launcher check fails. The version ledger is committed last.
No automatic CEF future-version feed is enabled by this candidate.

## Verification and publication

1. Complete the Windows candidate workflow, including exact 1.2.4 -> CEF
   bridge test and deliberately failed upgrade rollback. Review PiP outcome
   separately; the shell-only diagnostic permits a failure, but the upgrade
   branch treats it as mandatory. Its verification gate also requires RustSec
   audits of both release lockfiles. Do not publish if native
   window, navigation, data migration, fullscreen, security audit or supported
   functionality fails.
2. On a controlled signing Windows machine, stage the exact verified CEF
   bundle without README.md, PIP-TEST.txt, SHA256SUMS.txt or UNSIGNED.txt.
   Sign the first-party DLL and validate all runtime PEs using
   windows-security/sign-staged-binaries.ps1 and verify-authenticode.ps1.
   Build the launcher and embed the existing per-user execution manifest;
   sign it as "Hwigoat Rust.exe". Do not overwrite a valid vendor signature.
3. Compress the signed runtime as
   Hwigoat_Rust_CEF_Preview_v1.3.0_x64.zip. Run public-beta/sign_bundle.py
   using the existing protected UPDATE_SIGNING_KEY and UPDATE_PUBLIC_KEY.
   Prepare the generated bridge with public-beta/prepare.py after
   auto-patch/prepare-ci.ps1 and build with the signed launcher embedded,
   passing the same updatePublicKey, cefPublisherSubject and exact
   expectedBetaArchiveSHA256 via Go linker variables. Sign the installer,
   then generate its SHA-256 and use ci/sign_release.py for update.json/sig.
   Do not publish unsigned candidates or invent a publisher credential.
4. Test the actual signed installer with --automatic --bundle-dir <signed
   package directory> in a disposable pinned 1.2.4 installation. This mode
   still verifies the same signatures and embedded archive hash. Test
   tampered/missing archive rejection, rollback and fresh/restart behavior.
5. Upload to an immutable draft prerelease, verify every uploaded asset's
   size and SHA-256, target commit and tag. Only then publish the numeric
   v1.3.0 tag, as a prerelease. A release must not be published before the
   signer and all checks are available.

Known limitations: only selected legacy session metadata is imported;
WebView2 cookie/password/site storage is never copied. Multi-window and
future signed CEF OTA updates require further verification. A fresh install
does not yet register new desktop/start-menu shortcuts; existing shortcuts
are preserved by the in-place bridge. The automatic installation is not
enabled by a GitHub Actions verification artifact.

## Stock 1.2.4 rollout acceptance

Run the published 1.2.4 install in a disposable Windows desktop profile,
including another case with a previously staged but withdrawn 1.2.5 manifest.
The normal 1.2.4 lifecycle fetches the current feed before comparing cached
packages; also check the distinct explicit restart path for an already-visible
offer. Do not change live release visibility just to test a feed. The mock
feed may prove selection, but only the exact release artifacts can prove their
signatures, installation and relaunch behavior.

Record the same-build results for tab drag between windows and detachment,
tab mute and audible YouTube playback across tab switch and minimization,
download actions including local completed-folder reveal, Korean IME
composition, and the existing Windows fullscreen/PiP checks. A disabled UI
control or a muted video fixture does not satisfy these gates. The published
Windows updater must remain on 1.2.4 until the functional and signing gates pass.
