# Dev-only managed beta readiness supervisor

The isolated Windows workflow builds the real Browser with `next-managed-beta132`,
then pins the exact fixture SHA-256 into this distinct Go supervisor. The caller
does not discover/download anything, nor does the verification run upload binaries.
Go's `hwigoat_beta_fixture` build tag is required. The checked file is copied to a
new disposable staging directory; a deny-write/deny-delete read handle remains
open across the launch. Neither process uses a real user profile.

This supervisor is not evidence of a signed production update. The compile-time
pin models the verified payload boundary in this fixture; a production coordinator
must authenticate the release manifest and final Windows executable and enforce a
persisted managed opt-in and healthy independent beta activation/return policy.

The two inherited pipes bind one `HWIGOAT-NEXT-BETA-READY/1` response and one ACK
to a fresh random nonce, exact `1.3.2_pb` tag and beta AppID. The supervisor
verifies that the declared HWND belongs to the process it actually spawned and
that the window is hidden. Only then does it acknowledge the child. The optional
ACK channel preserves earlier probe tooling while letting a real coordinator
avoid racing a fast exit. The child and supervisor both time out; only the exact
disposable child is stopped on failure. No stable pointer, feed, profile, or
shortcut is used. No signing or publishing runs here.
