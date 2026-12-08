
# Public Beta 1.3.0 transition bridge (verification candidate)

The existing 1.2.4 signed updater accepts only a numeric tag and a <=128 MiB
installer. The release is designed to use `v1.3.0` with the existing
`update.json`, `update.sig` and `Hwigoat_Rust_Setup_v1.3.0_x64.exe`.
The small bridge verifies an independent signed 384 MiB-bounded runtime ZIP
from the same tag. It uses the existing installed Ed25519 trust key, embeds
the exact runtime SHA-256, and checks the staged runtime files and embedded
compatibility launcher against the authenticated bytes before starting them.
The stock updater authenticates the bridge itself through the existing signed
manifest. This bridge does not require Windows Authenticode. Windows security
settings and any separate CEF preview updater checks are unchanged. Never publish a numeric tag before all release gates pass: the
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
2. Stage the exact verified CEF bundle without README.md, PIP-TEST.txt,
   SHA256SUMS.txt or UNSIGNED.txt and compress it as
   Hwigoat_Rust_CEF_Preview_v1.3.0_x64.zip. Sign its manifest with
   public-beta/sign_bundle.py and the existing protected UPDATE_SIGNING_KEY
   and UPDATE_PUBLIC_KEY; never stage a different key for real clients.
3. Build the compatibility launcher with the per-user execution manifest.
   Prepare the generated bridge with public-beta/prepare.py after
   auto-patch/prepare-ci.ps1. Build with the launcher embedded and pass the
   existing updatePublicKey and exact expectedBetaArchiveSHA256 via Go linker
   variables. Use ci/sign_release.py to sign the exact installer manifest.
   Authenticode and Ed25519 are separate: the former is not required for this
   transition; the latter must never be omitted. Windows security prompts may
   still appear independently.
4. Rehearse the exact Ed25519-signed installer on a disposable pinned 1.2.4
   installation and verify release discovery, automatic install, relaunch,
   rollback and rejection of missing or modified packages. The candidate CI
   exercises the real bridge with a generated test key and a local package
   directory; this does not replace verification with the deployed key and
   the stock updater's release discovery. Never publish a test-key build.
5. Upload to an immutable draft prerelease, verify every uploaded asset's
   size and SHA-256, target commit and tag. Only then publish the numeric
   v1.3.0 tag, as a prerelease. A release must not be published before the
   deployed update key and all checks are available.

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

## Recovery gate

The transition bridge is not a repair installer. It refuses a recorded
1.3.0 and a mismatched leftover engine tree. Do not ask users to delete
their profile, launcher, version ledger, or engine folder to force install.

Before distribution, qualify an explicit, signed manual same-version repair
or an equivalent tested recovery. Do not allow same-version or lower-version
packages through normal automatic update. Require the exact authenticated
archive, an inactive installed browser, isolated health checks before a swap,
and no profile or version-ledger changes during repair. Exercise a committed
1.3.0 with a missing runtime executable and a retained 1.2.4 with a damaged
leftover engine tree. Verify the existing shortcut after recovery, exact
original profile bytes, and rollback after a forced recovery failure. An
ordinary transition rollback is not evidence for either recovery case.
