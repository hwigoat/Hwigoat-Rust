# 2026-12-26 stable release readiness (NO RELEASE AUTHORIZATION)

User requested preparation and verification only. Production publishing, signing exceptions, final signing, live update-feed edits, and release tags remain on hold. This document records testing and recovery requirements; no candidate binary is distributed from this branch.

## Frozen evidence and artifact deadlines

| Component | Reviewed source | Immutable internal Actions artifact | SHA-256 of Actions outer archive | Expires UTC |
|---|---|---|---|---|
| Independent updater (owner-unprovisioned, unsigned Windows publisher) | 3717391652f5f825c7c6507a97e45ec85d024122 | 17839435345, [51761538304](https://github.com/hwigoat/Hwigoat-Rust/actions/runs/51761538304) | 7dd51f7cf4b29cd6f1bb85f594fffc5264d9d7263b97e304967fd1f14947844c | 2027-01-01 09:17:27 |
| 1.3.1d manual-only product-manifest-signed internal package; Windows publisher not signed | bea17c8cb55e504c7fca98f435ddea50197d6acc | 17749828621, [51544218383](https://github.com/hwigoat/Hwigoat-Rust/actions/runs/51544218383) | 23b4375110a96e857ed9fe373efe71e1306aa24409e4d36711a58aa9edcd9dc4 | 2026-12-27 08:20:36 |

Both were present and unexpired at review. Internal artifacts are NOT FOR DISTRIBUTION. An Actions archive digest is not the digest of the contained Setup ZIP. Do not rename, retag, publish, or extend an unsigned internal package as a production release. Expiration of artifacts does not authorize re-signing. When future signing is authorized, rebuild from reviewed code, record new byte hashes, rerun the final-byte tests and verify all digests; old evidence does not bless new bytes.

Exact 1.3.1d nested ZIP SHA-256 e769743ef198aac6b523b1480ca47facbe2dedb70fb05854bc238bff7c3cf7ae; runtime 840d090291332477acd81f32c3ded09eb69922b0d3b8d7fd04ff888494403424; product manifest b91f36ea7ab6cd869c2790e05e8b92e12f5a9923a0603f745ba391f7732335e5; manifest signature 71fa0ce4c45b56c4baa8f449742f633fb4bae447a36faf2dc4ac7ca45b71f622. Prior verify logs record these separately.

## Verified scenarios and limits

- [50721536489](https://github.com/hwigoat/Hwigoat-Rust/actions/runs/50721536489): three Windows historical installer cohorts passed (22 published EXE installers), explicit user transition to fixture package, same managed installer-created shortcut. No proof all portable ZIPs migrate automatically; no cookie/login/history migration.
- [51760212156](https://github.com/hwigoat/Hwigoat-Rust/actions/runs/51760212156/job/160013414742): authentic pre-existing product signature and package verified; actual independent updater GUI enrolled internal 1.3.1d, native app opened/closed normally, compatible existing app adoption retained active version/profile. No new signer or live feed.
- [51761538304](https://github.com/hwigoat/Hwigoat-Rust/actions/runs/51761538304): current unsigned companion package and public identity provenance checked, native Windows companion-owned launch shortcut, preservation/refusal of foreign occupied shortcut, tamper refusal; owner-unprovisioned status reports not connected.
- [51761861145](https://github.com/hwigoat/Hwigoat-Rust/actions/runs/51761861145/job/160018721249): explicitly chosen GUI and automatic normal-last-close transition from compiled compatible 1.3.1c fixture to signed 1.3.1d fixture. Same dispatcher/worker/shortcut and unchanged profile sentinel. Test key and isolated feed only; not historical 1.3.1c public ZIP or live OTA.
- [51545764974](https://github.com/hwigoat/Hwigoat-Rust/actions/runs/51545764974/job/159305411387): native exact previously signed manual Setup core checks printed PASS (fresh install, default-off choice, enable/disable, repair, tamper rejection, explicit import and actual Programs entry), overall job failed because residual WebView2 log handle prevented teardown. On isolated verifier branch e0a8034edf177dc9defe2573cbdd2c7871e7e868, bounded 60s teardown retry (no unrelated process termination) passed [51825534419 / exact-native job 160222140486](https://github.com/hwigoat/Hwigoat-Rust/actions/runs/51825534419/job/160222140486). Logs explicitly confirmed fixture directory removed and immutable exact original candidate unchanged. Overall native verification GREEN.

## Release gates — HOLD

- [x] Candidate build identity and exact original product-signature evidence captured.
- [x] Test-only Windows native independent updater launch, enrollment, repair, migrated compatible app, normal-close automatic transition, tamper refusal and profile persistence.
- [x] Exact manual Setup fixture teardown rerun GREEN; original product-manifest-signed bytes unchanged. Windows publisher remains unsigned.
- [ ] Owner authorizes precise scope and distribution decision. Windows publisher signature or any one-time exception is explicitly NOT granted now. Existing product manifest signing and package integrity requirements remain.
- [ ] Prepare final production installer from reviewed source with independently verified original product public trust identity and Windows publisher signing/timestamp, keeping private signing material inaccessible to consumer packages, chat and logs. Final signed worker bytes hashed before dispatcher compilation; final signed dispatcher bytes hashed before Setup compilation. Verify all final bytes and repeat native checks. Previous verification of unsigned bytes is not a final release sign-off.
- [ ] Distinguish product-only enrollment mode from a provisioned production owner console. Owner operations are app-only and require separate authenticated enrollment; no OS control, arbitrary commands, or hidden user-machine enrollment. Until provisioned, show disconnected state; no claim of live Dot linkage.
- [ ] Create and verify signed compatible product offer/control policy on the fixed official channel only after approval; prove opted-out exclusion, eligible installed client update, exact target minimum before activation, signature/hash/readiness, rollback and profile retention. Missing or invalid offer must preserve active build. Unmanaged portable copies are not silently hijacked.
- [ ] Reconfirm public release currently 1.3.1c (manual next branch) and older legacy channel untouched. After future separate publication authorization only, check exact final release assets via independent download against the final verified manifest and hashes. Nothing changed in production by this record.

Current recommendation: keep HOLD. Complete isolated proof; then await a legitimate signing and release decision. No real user PC, live update tag, live maintenance policy, or signing key was changed in this check.
