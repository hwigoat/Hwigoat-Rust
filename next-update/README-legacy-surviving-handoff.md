# Surviving legacy updater handoff (verification only)

This lane must not be published. It does not prepare a distributable installer
nor sign with a production key. No release edits, fake release endpoint, name
alias in live feeds, credentials, publisher substitution in exact stock
binaries, or update receipt rewrite are permitted.

* A source-equivalent v1.2.7 wire test reconstructs the precise tagged
  transport and activation source. Its offline fixtures use one ephemeral
  signing key for legacy metadata and a different ephemeral key for the
  independently authenticated Windows Next 1.3.1d bundle. Output is confined to
  disposable local roots. A tampered inner signature must not install Next.
  A supported inner bundle may initialize the isolated native Next slot;
  the legacy transaction still refuses to claim success because the old
  on-disk legacy receipt was intentionally not advanced. This demonstrates why
  a real maintenance successor is required, rather than fabricating a receipt.
* The untouched stock lane uses hash-pinned public 1.2.6 and 1.2.7 assets and
  their original key. It stages the already published signed offer offline,
  runs native restart against exact updater binaries, and tests the updater
  rejects the fixture-signed successor and relaunches unchanged old browser.
  This is not acceptance of any new production payload by the old updater.

For production build a genuine, separately reviewed and signed legacy
maintenance successor, with its own payload and accurate monotonic numeric
legacy receipt. Rehearse old CEF-to-Christmas rollback and signed recovery
with exact files per supported cohort before preserving or replacing any prior
recovery behavior. Keep that separate from the Next bootstrap and continue
using the original keys; approval for publication is not approval to fake
legacy receipt or silently move profiles.

Operator-only emergency rollback is a distinct control protocol. Do not
reuse ordinary offer or target repoint. It should bind an exact affected
active version and an already locally retained independently verified slot to
an expiring, monotonically signed command. Gate on last normal close and
safe profile compatibility or reversible snapshot; abort if prerequisites
cannot be proven. Do not lower the accepted version floor, revive stale offers,
or accept arbitrary executables, URLs, commands or user paths. No such live
operator path is connected by this fixture.
