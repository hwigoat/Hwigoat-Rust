# Managed startup and graceful last-close candidate (isolated)

A brand-new or previously unset launcher is **off** for automatic updates.
Nothing in normal launch creates a setting or reads the older application's
preferences. The explicit policy command is
`--auto-updates required-after-close` for this managed installation, or
`--auto-updates off` to revoke it. Malformed/unreadable settings fail closed.
The setting command itself does not connect to the feed.

When enabled, normal launch starts one metadata-only signed check in the
background after successfully launching the verified browser. There are no
periodic checks. If the browser closes before the check completes, it is
canceled; a failed ordinary browser exit never applies anything. An optional
notice remains display-only, and an automatic download does not start while
another managed browser lease is live. The updater never closes user windows.

An already completed, signed required notice can be downloaded and staged
after the last existing window and both normal process leases have closed.
The unchanged exact offer, gate, durable high-water and hidden disposable
native readiness are rechecked before an atomic switch. The user's real
browser is not relaunched and a probe never presents a visible window. An
explicit policy disable stops an uncommitted apply at the final policy guard.
Explicit local recovery and its anti-replay floor are unchanged.

A branch-only Windows workflow verifies routine startup/state and failure
paths with package-private in-memory feed fixtures. It separately tests actual
native hidden readiness, ordinary visible managed launch, crash-resistant
last-close coordination, 1.3.1d activation and recovery. The real launcher
fixture stays off; no production URL is contacted by its update path,
no old install is migrated, and no release/signing/shortcut is changed.
Product UI for first-run policy, production signing, live deployment/feed
strategy and the supported old-version bootstrap still need integration.
