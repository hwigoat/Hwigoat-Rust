# Installed CEF follow-up update verification

This package is a verification building block, not an installer, UI, release
publisher, or automatic updater. Its signature domain and archive type are
deliberately different from the 1.2.x transition and the portable CEF preview.

1. The installed application supplies the pinned Ed25519 release public key
   and the currently active, trusted version. Metadata cannot set either.
2. Sign the canonical UTF-8 JSON from the Go `Manifest` structure with the
   domain prefix defined in `manifest.go`; no keys are written to the repository.
3. Verify the signature, serialized fields, exact archive name, forward
   version, size, and archive digest before the ZIP staging/health-check layer.
   The manifest does not supply an executable path or download hostname.
4. The future transaction still needs independent ZIP and filesystem safety,
   re-verification at apply time, rollback, a validated activation record,
   and a Windows 1.2.4 → 1.3.0 → signed successor install test. The portable
   preview helper cannot activate an installed CEF application.

Run `GO111MODULE=off go test ./public-beta/servicing`. These tests use only
synthetic bytes and disposable keys; they do not release or launch software.

The fixture now stages a verified archive without extracting it and rechecks
the exact staged manifest through a caller-provided fresh listing at restart.
Definitive absence/draft/withdrawal or a replacement manifest invalidates the
offer. Transport loss defers install; it does not authorize cached bytes. A
matching online offer reuses the staged file after checking its hash again.
This branch contains no product feed implementation, UI, or activation code.

The following stage extracts the signed app and CEF runtime into a private,
temporary directory, checks the exact file inventory and hashes, and
revalidates the tree after any consumer-side smoke check. The archive must
include the staged-runtime provenance record (`archive.json`) produced by
packaging, not just the compiler SDK metadata. Files outside the allowlist,
case collisions, special paths and oversized expansions are rejected.
The fixture uses placeholder bytes; there is no application launch or
installation transaction on this branch.
