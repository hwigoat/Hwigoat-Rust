# 1.3.1d / legacy maintenance production readiness (read only)

**Blocked on this layout.** This is a verification-only candidate. It does
not change a release, control tag, deployed client, setting, or signing key.
The latest green integrated Windows fixture
[50204202390](https://github.com/hwigoat/Hwigoat-Rust/actions/runs/50204202390/job/154832582313)
used **two ephemeral independently authenticated domains** for the genuinely
installed 1.2.8 legacy maintenance candidate and native managed 1.3.1d Setup.
It does not establish that shipped updaters accept a future installer. Their
original publisher key explicitly rejected the test-signed candidate.

## Two trust gates, three separate delivery lanes

- **Legacy:** new truly installed legacy successor, provisional numeric wire
  `1.2.8`, old installer name `Hwigoat_Rust_Setup_v1.2.8_x64.exe` and
  exact size/SHA-256 in `update.json` signed as raw legacy Ed25519 bytes into
  `update.sig`. Do not replace an existing published binary. Confirm the
  supported starting cohorts and stable/recovery state separately.
- **Managed:** `Hwigoat-Next-Setup.exe` plus its verified three-file
  `bundle/`; independently signed domain
  `Hwigoat The Next WebView2 update v1` + NUL + canonical manifest bytes.
  The single-entry Windows x64 ZIP and uncompressed browser are both bounded
  to 32 MiB; the authenticated manifest carries the exact canonical tag
  `1.3.1d`, filename, size, SHA-256 and mandatory-notice flag. The helper
  executable, ZIP member, legacy successor/browser and carried fallback
  binaries all need valid timestamped Windows Authenticode under the approved
  publisher. Ed25519 does not replace this Windows check.
- **Publisher control:** if choosing the control-enabled launcher, its
  separate signed policy uses `Hwigoat The Next WebView2 channel policy v1`
  + NUL + canonical JSON. This gate accepts a currently valid higher-intended
  sequence staged as `pause` or one exact approved offer; it checks local
  syntax/signature/eligibility only, not live sequence uniqueness or server
  state. Stage a paused policy first in the owner-approved deployment plan.
  Control code [619732b](https://github.com/hwigoat/Hwigoat-Rust/actions/runs/50201010278)
  passed isolated fixtures; the integrated in-app 50204202390 run used the
  verified bootstrap package without this control integration. Merge and
  rehearse the exact final build before claiming the combined production lane.

[Public key inventory](https://github.com/hwigoat/Hwigoat-Rust/actions/runs/50204543926/job/154833688682)
found the same shipped legacy Ed25519 public fingerprint across 22 pinned
releases: `3e91ad3eb28e20a9328cd6ec6ef3b784dbdf0d20647e88452c16c7954cdd073e`.
The previous production signing recipe exists in the
[pinned Actions source](https://github.com/hwigoat/Hwigoat-Rust/blob/65ceaca21e7f9d82ed5a8099f5d5dbbe216004bb/.github/workflows/verify-optin-126.yml).
That proves the old route existed, not that its non-exportable capability or
current protected runner is still available. Do not create a replacement key
for already installed clients; if the original signer cannot be used, deploy
a separately authorized authenticated first-install route, not a fake OTA.

## Exact historical recovery blocker and preferred next variant

Public `v261211_1.2.6` Setup SHA-256 `e08576…` (8,720,896 bytes) and its
exact embedded historical browser SHA-256 `739e1d…` (2,037,760 bytes) each
have PE Authenticode certificate directory `offset=0,size=0`. These were
checked by parsing and hashing the exact public executable and embedded
browser bytes, without executing either. This does not describe any separate
catalog or local deployment policy; it does establish that the historical
files lack embedded Authenticode. The tested successor embeds and can
restore them under exact pins. This gate rejects that distribution layout.
Signing those old files would change the pins; do not overwrite the
historical release or weaken the verification gate.

Preferred redesign: verify the **already locally installed** historic agent
and browser by exact historical pins, keep them in place when possible, and
offer historic rollback only where the genuine retained pair is available
and ownership/profile checks still pass. The read-only presence check
`python validate_stage.py local-recovery LOCALAPPDATA` checks only the two
known browser paths (active and its `.previous`) and the exact stock-agent
filename, with reparse/type/size and hash checks. It installs, copies,
restores and executes nothing. Presence is not a completed secure recovery
implementation; absence means this tested local-source route is unavailable.
Do not promise rollback for users who never had those bytes. A separately
approved signed replacement needs new pins and a new presence/absence,
wrong-hash, restore and profile-compatibility Windows rehearsal. This
validator is deliberately scoped to the presently tested embedded layout;
a reviewed local-only redesign needs a corresponding new asset profile.

## What the release owner would need to arrange

1. Existing production Ed25519 signing capability under the fingerprint
   above, confined to the original approved signing workflow/runner. Public
   Base64 verification material is sufficient for this preflight. A historical
   workflow using `vars.UPDATE_PUBLIC_KEY` and `secrets.UPDATE_SIGNING_KEY`
   does not prove either is available now. If absent, arrange recovery
   through the existing secure signer owner; never send a seed, token or
   PFX/password through chat or repo files.
2. Controlled Windows signing machine/provider with trusted Code Signing
   certificate, its **public** exact Subject and SHA-1 certificate thumbprint,
   approved HTTPS RFC 3161 endpoint, and SignTool. Already signed snapshots
   can be reviewed without local lending of any signing access.
   No owner permissions or policy settings are changed here.
3. Immutable reviewed legacy and managed source commits and exact final
   Windows acceptance runs. After resolving the old recovery layout, sign
   final owned PEs first, finish the managed ZIP and its signed manifest,
   then build/sign the outer legacy installer with the exact reviewed managed
   Setup + signed bundle embedded, and sign its legacy manifest last.
   Ed25519 signatures are not reordered or regenerated now. Independently
   rehearse authentic legacy acceptance, first setup, rollback and refusal
   cases with **those exact final hashes** in isolated Windows. Do not replace
   any still-working release bytes or expose rollout until review.
4. For the gate, pass public metadata plus unchanged files in this shape:
   `legacy/<installer>,update.json,update.sig`;
   `managed/Hwigoat-Next-Setup.exe,bundle/<three files>`;
   `control/next-webview2-channel-policy.json,.sig`;
   `recovery/descriptor.txt,descriptor.sig,Historical-Setup.exe,Historical-Browser.exe`;
   `review/legacy-public-key.b64,Legacy-Browser.exe,windows-reviewed-bytes.json`.
   The last file is supplied by an independent review, not minted here:
   fields in order `legacy_commit`, `managed_commit`, `windows_run_ids`
   and `sha256`. Its digest map covers all of the staged input files except
   the review JSON/public key, plus the ZIP's inspected `review/Managed-Browser.exe`
   hash. Run references are **provided evidence**, not looked up or a substitute
   for reconciling the source and exact finished output. Recalculate and
   re-review if any byte or signer thumbprint changes.

After receiving those inputs, the read-only Windows audit entry point is
`pwsh -File legacy-maintenance/preflight/verify-release.ps1 -Stage ... -PublisherThumbprint ... -PublisherSubject ... -TimestampUrl ...`.
Use `-CheckLocalPublisher` only on the configured signing machine if you want
a boolean check that the specific identity is usable and SignTool present.
This option does not sign anything. The verifier makes a temporary exact
byte snapshot, checks the existing Authenticode gate plus pinned publisher
thumbprint, and deletes its own scratch copy. No binary is executed, no
certificate is installed, and the endpoint is not contacted by this script to
obtain a timestamp. Windows may consult its normal trust services during
Authenticode verification. There is no publish or upload code.
