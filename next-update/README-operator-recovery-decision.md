# Owner recovery decision verifier (isolated design fixture, not shipped)

This branch adds only a package-private verifier and tests. No caller, policy fetch,
release destination, launcher argument, UI, side effect, or remote rollback exists.
Normal user local recovery and ordinary signed update controls are untouched.

- Pin the product's operator-owner public key separately from the normal release
  publisher key. A signed ordinary update/offer does not authorize recovery.
  No key is provisioned here. A command chooses one exact verified active version
  and digest and one exact *older* signed archive/version, not just the previous
  release. The command is bound to one exact pre-provisioned installation scope and
  this managed Windows channel. No wildcards, paths, URLs, arguments, unsigned
  targets or automatic download fields exist.
- An optional owner-signed delegate grant binds key, one exact command sequence,
  exact source/target/scope and expiry. Fresh owner-signed status must say that
  exact grant is active, must bind its body digest and generation and lasts at
  most two minutes. Revoked, missing, stale and mismatched proofs fail closed.
  A completed command cannot replay against the updated local command/lease
  counters. No standing delegate authority is represented.
- The verifier accepts only already-authenticated local active state and a known
  anti-replay ledger from a trusted caller. It re-verifies the separately signed
  cached archive and its executable, and only returns the chosen identity and a
  fresh isolated-profile requirement. A dirty/unknown last exit, any browser
  window, active downloads or unavailable separate profile blocks the proposal.
  **No existing profile, program, release, data or floor is changed.**

Before this could be shipped, the updater would need durable corruption-resistant
per-install ledger provisioning/locking, an authenticated protected owner-status
channel with live revocation, and an exact owned cached archive catalog. It must
then re-read current active/idle/profile state and revalidate current grant, deny
missing/revoked status, and consume the sequence under a last-close transaction
before a change. The two-minute offline proof alone is *not* instant revocation.
The fresh-profile restriction is a decision condition, not proof of an implemented
allocator or old schema conversion. Retain a verified original version and fail
without writes if that current state cannot be established. Production signing,
publication and fleet control are outside this branch.
