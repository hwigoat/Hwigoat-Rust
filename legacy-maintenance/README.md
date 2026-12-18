# Legacy maintenance successor staging (not a release)

This candidate is separate from the existing isolated handoff fixtures and
from the managed updater's publisher control. It prepares a real legacy
app plus updater source change; it does not upload, sign, or claim a verified
production migration. The provisional wire ID is 1.2.8; do not publish this
tag without separate release coordination.

`python stage.py PINNED_V127_CHECKOUT NEW_OUTPUT_DIR AUDITED_NEXT_PACKAGE EXPECTED_SETUP_SHA256`
requires a clean executable source tree at the exact public v1.2.7 commit,
the proposed independently authenticated Next Setup bundle, and the SHA-256
of the exact previously reviewed Setup binary (not a digest supplied by the
download). It builds source only. It never recreates a key, changes a trusted
public anchor, rewrites a real installed receipt, or produces a publishable
asset. Preserve any legitimate production publisher signing and Windows code
signing gates before building final release bytes.

The historical legacy Setup pipeline owns the real newer numeric receipt and
the installed maintenance browser plus updater. The new legacy browser's
explicit choice invokes only its matching maintenance updater. That agent
requires its own legacy signed receipt, validates the calling legacy browser,
waits for ordinary closure, rechecks the old stable installation, and passes
only its own embedded candidate to the independently authenticated Next Setup.
The two receipts, roots, profile data and update preferences stay separate.
The former CEF package verification domain is preserved and an active old CEF
lane is not accepted as a clean maintenance predecessor.

Staging/build tests do not prove successful actual old-client delivery. Next
run isolated Windows tests for actual maintained old browser hashing, honest
receipt/old-profile retention, normal-close gating, legacy recovery markings,
complete Setup, failure and restoration. A new package cannot be verified by an
untouched original client without original publisher signing. Never substitute a
fixture key for a production publisher or serve this package to a real feed.
