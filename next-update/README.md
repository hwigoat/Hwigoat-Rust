# Windows WebView2 update candidate

This branch is an isolated signed-archive and staging proof. It is not a
release channel and is not called by the shipped browser, a launcher, or the
old update agents. No signing secret, production feed, program execution,
installation directory, or updater preference is touched.

`SelectRelease` picks a formal release only if all three WebView2 assets are
listed. `Verify` binds that exact tag, version, SHA-256, archive size, channel
and required-update setting to the pinned Ed25519 key. `Stage` verifies the
archive, writes the one regular payload as `payload.bin` under a fresh
directory in the current user's OS cache root (%LOCALAPPDATA% on Windows),
then reopens and hashes what it wrote. It does not overwrite or launch the
installed browser. Staged files have no activation semantics.

A future trusted launcher still must: confirm this is the installed WebView2
lane, use fixed HTTPS origins, stage only after a verified check, exclude
running browser work before switching, reverify immediately before switching,
verify the new normal window starts, and preserve/restore the previous
executable and profile on failure. A dedicated legacy compatibility installer
is necessary for reachable 1.2.x versions. Existing portable versions without
a helper cannot receive a forced update from this protocol.

Run offline fixtures with `GO111MODULE=off go test -v ./next-update` (PowerShell:
set `$env:GO111MODULE = "off"` first). The branch-only Windows workflow uses
synthetic signing keys and does not upload or deploy anything.
