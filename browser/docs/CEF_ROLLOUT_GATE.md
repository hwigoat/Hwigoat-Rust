# CEF rollout: existing 1.2.4 installations

Beta 2 runs CEF with a separate profile and a preview update channel. Its Windows
download is 212,035,110 bytes; the public 1.2.x updater accepts a signed
installer of at most 134,217,728 bytes. The updater also expects an executable,
not the preview ZIP. Publishing that ZIP as a release asset would not upgrade
an existing installation.

## Required Windows acceptance before switching the public channel

1. Start with the digest-verified public 1.2.4 x64 setup in a clean Windows test
   account, not a portable executable and not a branch build. Seed synthetic
   settings, tabs, history and bookmarks; give the old site profile a canary
   file. Capture the initial executable and each shortcut target, and select an
   existing profile directory. Never source real user data for CI.
2. Deliver a small supported installer through the **existing signed update
   protocol**. Test actual discovery, staging and restart, not a manual
   replacement or a test override of the production public key. That first
   installer is the path to a new updater which supports the CEF asset size.
3. Offer the CEF engine through the new updater. Confirm real byte progress,
   successful verification before restart, an unchanged old data directory,
   and the expected settings/bookmarks on first launch where implemented.
   Require an actual rendered local page in the new browser's normal-profile
   window. WebView2 cookies and saved credentials are not implicitly portable.
4. Repeat with a failed new launch after a valid download. The original browser
   must start from the same shortcut, with files and ledger restored; incomplete,
   withdrawn, tampered, unsigned and downgraded packages must never activate.
5. Require Windows publisher signing as well as the release-manifest signature.
   Keep the portable Beta separate until these checks, native behavior and
   the Windows performance comparison are complete. No SmartScreen bypasses
   are part of acceptance.

The verified Beta 2 Windows artifact is not evidence that these existing-install
rollout gates passed.
