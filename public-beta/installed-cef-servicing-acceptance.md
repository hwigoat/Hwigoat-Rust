# Installed CEF servicing acceptance

This is a release gate, not an enabled feature. Candidate `b68fc23` can replace a 1.2.4 installation, but its installed launcher uses the 1.3.0 runtime path, the HTML shell exposes no update controls, and automatic CEF servicing is not enabled. A successful 1.2.4 migration does not mean a migrated browser can receive the next security fix. Do not substitute the separate CEF preview channel or its publisher policy.

## Implementation contract

- Keep shortcuts stable. Plan a version-independent launcher and a validated, transactionally committed active-engine record. Resolve only expected local versioned directories; do not let an arbitrary path or unverified runtime become executable. Keep a verified previous runtime for rollback.
- Reuse the existing pinned update trust key and exact signed installer/runtime manifest checks. Limit by product, channel, target architecture, version, size and digest. Refuse partial, modified or unverified packages before switching the active engine. Keep Windows security settings unchanged.
- Preserve the user's startup choice and update progress: check at startup, offer a verified update without forcing a restart, and silently apply a valid pending update only after the browser exits when automatic updates are enabled. Handle multiple windows, active downloads and a newly reopened browser without force-closing or replacing in-use files.
- Preserve profile and existing shortcut targets. If the new engine fails to start or complete its health check, keep or restore the previous engine and report the failure. Treat engine/profile compatibility explicitly, never silently overwrite settings or clear live data.
- If a manual-only beta is deliberately chosen, disclose the limitation and validate a signed manual updater that works from an already-migrated installation before redirecting existing users to the beta. The transition installer alone is not that path.

## End-to-end acceptance

On one disposable Windows profile, exercise **1.2.4 → 1.3.0 → next signed CEF test version** without touching the live feed. Start from the public 1.2.4 installer and use a private feed fixture. Use the actual installed CEF UI and launcher on the second leg rather than just a helper command. Record all of:

1. Startup discovery, notification, deferral, and preference persistence; successful download and verification without interrupting browsing.
2. Normal exit applies a pending update only after the final browser window closes; reopen through the same shortcut and confirm the new engine and existing settings/browsing data.
3. Bad signature, tampered or missing runtime, interrupted staging and failed health check leave the previously working browser launchable. Test an offline start and a second browser opening during the update.
4. Keep a two-window saved session with distinct tabs, active selection and a new-tab shortcut. The current importer restores only eligible tabs from the first legacy window; the original file must retain the second window unchanged. Once cross-window tab support exists, extend the same fixture to assert both windows and active selections are visible after normal startup.
5. Before public rollout verify with the actual authorized production signer. Never use a test key in the public feed. Do not interpret a private feed fixture as successful public discovery.
