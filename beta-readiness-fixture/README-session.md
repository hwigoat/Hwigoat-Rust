# Signed local beta session fixture

This verification-only Windows job builds both the exact readiness-enabled
1.3.2 beta and the real WebView2 1.3.1d source at a pinned commit. A disposable
fixture key signs the exact one-entry beta ZIP. The launcher also independently
requires immutable executable digest pins for both programs after staging.
Production signing, publication, feed polling and local user installs are
not used or changed.

The native session runner requires an explicit `--opt-in` command. If the
fixture's signature, archive, or readiness is invalid it does not start
a visible beta browser; it instead opens the preverified normal 1.3.1d
fixture. When a valid visible beta closes, it likewise opens the independent
normal 1.3.1d. Each process has its own disposable user data and proves normal
IPC plus a localhost content request. Tests close only the exact owned normal
windows. They check preservation of each browser's bookmark, of the stable
ledger/preferences canaries, and absence of beta without explicit opt-in.

This is not managed end-user activation: no persistent consent, updater
discovery, installed shortcut/worker or real stable profile is exercised.
No binary, test signer or bundle is uploaded by the job.
