# Legacy update wire compatibility check (not a release)

Run from this branch with Python 3.12, Pillow and Go 1.26.11:
`python legacy-wire/verify.py`.

This reuses the exact shipping build transforms and updater functions for
1.2.5d, 1.2.6 Christmas, the dated 1.2.6 compatibility build, and v1.2.7.
The offline fixture lists the relevant release tags and legacy installer
triplets from the first page of the official release API checked 2026-12-17
KST. Asset names on the manual ZIP releases are omitted because they have
no legacy update triplet. The test generates a fresh ephemeral Ed25519
key and passes it directly to the test-only fetcher, with inert payload
bytes. It does not authenticate historical installer bytes or use a real
installer, credentials, key replacement, update feed, or user profile.

Example wire receipt `1.3.1.4` + tag `v1.3.1.4` would carry display
label `1.3.1d`; the next same-core wire receipt could be `1.3.1.5`, then
`1.3.2` for a new core. This is a hypothetical compatibility alias,
not a tag change or publish request. Stock clients do not recognize
the display suffix. The canonical public release tag can remain separate
from a legacy delivery alias after explicit release coordination. Signed
metadata must exactly match the recognized wire ID and installer filename.
Do not mix dated and undated same-core identities: the legacy comparator
orders date before numeric revision. Each actual rollout still needs a
unique wider-floor monotone identity, authorized signing and native
upgrade/rollback evidence before public use.

The test covers first-page package discovery, ordering, digest/signature,
foreign-key rejection and staging without applying. It does not prove
auto-update for non-updater/manual builds, pre-1.2.5d agents, disabled updates,
an already installed pending queue, new-launcher installation or rollback.
