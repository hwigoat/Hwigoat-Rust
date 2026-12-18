# Managed update control (verification candidate; no deployment)

The new managed launcher requires a signed policy before any network update.
It reads only `next-webview2-channel-policy.json` and its separate
`next-webview2-channel-policy.sig` at the fixed first-party release asset
location with tag `next-channel-control-v1`. Do not attach a legacy installer
or manifest to that control tag. Missing or inconsistent files temporarily stop
network updates; no release-list fallback exists for the installed launcher.
Normal offline launch, explicit local recovery, and the installed browser
remain unaffected by a stopped feed.

One compact JSON object, canonical field order, no final newline:
```
{"schema":1,"channel":"next-webview2-win64-v1","sequence":1,"issued_at":1780000000,"expires_at":1780086400,"action":"offer","target":"1.3.1d","minimum_floor":"1.3.1"}
```
Timestamps above are placeholders. Use integer UTC epoch seconds; policies
are valid for at most 14 days and never before their signed issue time.
For a stop publish a higher sequence with `"action":"pause","target":"","minimum_floor":""`.
For resume/repoint publish a higher sequence with the new exact formal tag.
Use the same pinned existing Ed25519 publisher, with the separate signing
domain `Hwigoat The Next WebView2 channel policy v1` followed by one NUL and
the raw JSON. Signature encoding is canonical standard Base64 without a final
newline. Package manifest, exact release status, signature and ZIP hash are
still checked independently. This branch neither provisions nor accesses a
production signing credential.

Reserve monotonically increasing sequence numbers per channel. Same bytes can
be fetched repeatedly, but lower sequence numbers and different content under the
same sequence are refused after first observation across launcher invocations.
Failed or partial asset edits stop affected checks; use the next sequence to
correct a policy rather than restoring older signed bytes. An offline machine
cannot observe a new pause; it still cannot execute a downloaded update without
fresh online authorization. First contact has no history and relies on the
initial immutable key, bounded expiry and fixed origin. Do not claim instant
global revocation, and do not put signed targets on ordinary release metadata
alone until their package is explicitly approved and staging is verified.

Eligibility is per managed install: the minimum and target are checked
against the durable version floor, not the currently running roll-back slot.
A target can never lower that floor. Recovery is still separately confirmed,
limited to the locally retained independently verified slot, and never resets
the floor or rewrites the normal profile. This is not a remotely installable
historic-version catalog.

| Existing installation | Compatible route |
|---|---|
| New managed launcher built from this candidate | Channel policy governs explicit/automatic official updates. Existing opt-in and normal last-close requirements remain. |
| 1.3.1b/c portable ZIP | No running managed updater. One-time authenticated installer, preserving the existing Next profile. |
| 1.2.5d, 1.2.6, v1.2.7 | Old published receipt and legacy trust must stay intact. Separate compatibility bridge required for direct old in-app transition. Offline legacy parser fixtures do not prove a production migration. The candidate adds no legacy alias. |
| Old CEF/preview releases | Different track. No implicit conversion or package mixing. |

Before any deployment use isolated signed test policy first. Coordinate the
controlled launcher, in-app consent, production signing and exact published
assets as one release gate. Validate clean install, paused and resumed policy,
stale/replaced policy, old clients, and recovery on known Windows cohorts.
