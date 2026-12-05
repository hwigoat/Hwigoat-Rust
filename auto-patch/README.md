# Hwigoat Rust update preview

This branch is an **unsigned developer preview**. It does not publish a release, change
the 1.2.x updater in the field, or change the user’s installed browser or production profile.

* Start `HwigoatRust130CefPreview.exe` beside `HwigoatRustCefUpdatePreview.exe`.
  The compatibility preview shows the last update check, progress, verification, and restart
  in Settings → About and in recent downloads. Normal close never applies a CEF preview.
* Preview checks only tags such as `v1.3.0-cef-preview`, with
  `cef-preview.json`, `cef-preview.sig` and `Hwigoat_Rust_CEF_Preview_v1.3.0_x64.zip`.
  The manifest must have Kind `cef-preview-win64`. The stable channel never consumes it.
  The archive is streamed to disk, with a 384 MiB wire limit and 768 MiB expanded limit.
  Signed file size, Ed25519 signature and SHA‑256 are checked before eligibility.
* Explicit restart checks that the same package is still offered. It tests all PE signatures
  and timestamps with Windows trust, pins the publisher of Hwigoat’s Rust DLL, and proves
  two ordinary embedded CEF tabs can play a local video. Failed candidates do not replace any
  existing application, and the compatibility preview is reopened.
* Signing is deliberately not configured in the CI artifact. A licensed preview release
  must use an independent, pinned Ed25519 **public** key for the preview channel and a Windows
  publisher identity. Both are build-time values; never put private signing material in the repo.
* Stable rollout is separate. The installed 1.2.x updater has a 128 MiB signed installer limit,
  so it first needs to receive a small, signed, verified bridge. The CEF preview still has a
  separate temporary profile. Until profile and settings compatibility are tested, no stable
  version, shortcut or profile should switch to this preview.
