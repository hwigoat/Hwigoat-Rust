# Standalone updater distribution handoff — REVIEW ONLY / NOT RELEASED

## Current decision

The independently installable updater's Windows publisher signature exception was authorized once, for a manual standalone installer, not for weakening product authenticity or publishing 1.3.1d/1.3.2. The latest useful offline bootstrap contains an actual 1.3.1d browser payload. Its inclusion requires explicit distribution authorization even if no separate browser release tag is made. A launcher-only package without a compatible signed offer cannot automatically manage today's old public browser and is not a truthful substitute.

Freeze source `f13a4014aa6a4c0436ca03c1caefa38aa9eb9298` branch `verify/standalone-initial-interruption-repair`. Native [CI 51834594512 / job 160251011334](https://github.com/hwigoat/Hwigoat-Rust/actions/runs/51834594512/job/160251011334) passed. See DEC26-STABLE-READINESS.md. This document is a recipe, not a public package, and executes no production operation.

## Exact inputs and clean packaging

- Source recipe: [native fixture build and checks](https://github.com/hwigoat/Hwigoat-Rust/blob/f13a4014aa6a4c0436ca03c1caefa38aa9eb9298/next-update/test-fixtures/verify-initial-consent-ux.ps1), using Go 1.26.11, GO111MODULE=off, GOPROXY=off, GOTOOLCHAIN=local on isolated Windows. Fixture is not a release installer script; use as build provenance and post-build validation model. Do not run the process interruption fixture on a user's PC.
- Original reviewed signed-product source: run 51544218383, artifact 17749828621, outer archive SHA-256 `23b4375110a96e857ed9fe373efe71e1306aa24409e4d36711a58aa9edcd9dc4`; nested Manual-Setup ZIP digest `e769743ef198aac6b523b1480ca47facbe2dedb70fb05854bc238bff7c3cf7ae`. That nested ZIP is distinct from the actual product ZIP below.
- Exact immutable product components already independently verified by [51832516680](https://github.com/hwigoat/Hwigoat-Rust/actions/runs/51832516680) and the latest run. Supply these original bytes only from authorized custody after approval, **not** a relabelled internal artifact and never an altered manifest/signature:
  - `next-webview2-update.json`: SHA-256 `b91f36ea7ab6cd869c2790e05e8b92e12f5a9923a0603f745ba391f7732335e5`
  - `next-webview2-update.sig`: SHA-256 `71fa0ce4c45b56c4baa8f449742f633fb4bae447a36faf2dc4ac7ca45b71f622`
  - `Hwigoat-The-Next-1.3.1d-Windows-x64.zip`: SHA-256 `363ce6681fadacd68134eb046b4802f374777161212101c4d3a321613e96097b`
  - contained runtime SHA-256 `840d090291332477acd81f32c3ded09eb69922b0d3b8d7fd04ff888494403424`.
- Latest internal review artifact ID 17867955641, outer digest `e18b742adb6b112287ace2ca809c290ee538e83ff003269f046ad38f93e0caf8`, expires 2027-01-01 19:13:44Z. **Do not download/transmit it publicly or rename it to a distribution asset.** Artifact expiry is not authorization for new signing; missing original bytes means stop until authoritatively restored.
- The original product public key is anchored against the historical published 1.2.6 installer using the audited public-only extraction script. It is not a private key or a replacement test key. The product signature verification and version floor must remain unchanged. No owner trust key, signer credential, policy key, fixture feed, environment secret, or test-only command is included in the release packaging. Owner provisioning remains disconnected.
- After exact combined scope approval, run the release build from the reviewed source in clean isolated Windows, using the verified product public identity and exact initial tag/manifest digest as worker build inputs. Hash final worker bytes, embed that digest in dispatcher; hash final dispatcher, embed both final digests and initial product tag in Setup, preserving this order. If Windows publisher signing is ever added to any of these executables, it must occur before hashing that executable and before building the next component. Do not re-sign embedded browser bytes: that changes the product ZIP/manifest and requires original-authority re-signing and full validation.
- Create a clean staging directory (not a copied internal candidate directory) with these six exact payload files:
```
Hwigoat-Updater-Setup.exe
bundle/dispatcher.exe
bundle/worker.exe
initial-product/next-webview2-update.json
initial-product/next-webview2-update.sig
initial-product/Hwigoat-The-Next-1.3.1d-Windows-x64.zip
```
  Setup expects exactly the two ordinary files under bundle and the worker exactly the three ordinary initial-product components. No symlink/reparse point, extra component, alternate directory path or arbitrary executable input. Add only root-level truthful README and independent SHA256SUMS for six files/manifest of provenance, including exact source, new run, version, Windows publisher status; package once and record outer ZIP hash separately. Do not market the combined package as signed Windows software or existing automatic rollout.
- A new build is not automatically certified by old CI: require all final bytes hashed and checked, authentic product envelope and unpacked runtime independently verified, package extract/re-hash against published inventory, Windows Authenticode status of Setup/worker/dispatcher/runtime truthfully recorded, and fresh end-to-end disposable Windows native validation using the exact staged final bytes. A source match or identical worker digest alone does not attest to a new ZIP. No release or live feed changes prior to final owner authorization.

## Final native verification checklist (new exact distribution bytes)

- [ ] Normal extracted folder user starts Setup without command-line arguments; declines first consent with no managed install; accepts updater then declines browser with no managed browser; accepts genuine exact included signed browser after closing existing windows; separate auto-update choice defaults No and is durably recorded. No silent install.
- [ ] Actual Start Menu updater and managed browser links work, runtime opens then normally closes; fresh installation and repeat same Setup preserve data, active pointer and user-selected auto policy. No overwrite of old public/custom links. Normal beta channel isolated.
- [ ] On a disposable Windows 11 desktop with an existing 1.3.1c shortcut or taskbar pin, confirm a first-time user can distinguish the newly created `Hwigoat Updater → Hwigoat Browser (managed)` Start entry from the deliberately unchanged legacy shortcut/pin, and launch the managed browser directly. Repeat after an isolated signed fixture successor using that managed entry. If the first launch path is not obvious, improve the setup completion guidance or explicit managed-browser launch action, then revalidate final bytes. The prior same-icon test proves the managed launcher, NOT old taskbar pin migration; never silently redirect or claim automatic repinning.
- [ ] Test one disposed worker interruption after verified active commit but before auto choice; repeat Setup prompts pending choice; wrong/stale owner receipt and corrupt policy fail closed and unchanged. Before-commit partial/ambiguous retained slots are manual recovery, not automatic success.
- [ ] Test swapped/tampered manifest, signature, ZIP/runtime, worker, dispatcher, unexpected folder/files; all applicable checks refuse without replacing active version or degrading profile. Confirm owner unavailable and no OS or external app control, no public feed demand for first enrollment, no owner console or Dot live connection claimed.
- [ ] Repeat native known-old public 1.3.1c profile session sentinel and local URL retention, old EXE byte hash unchanged. Previous exact historical-profile proof was on picker candidate 51832968857, not latest bootstrap bytes; final-byte retest is warranted.
- [ ] If separate signed fixture successor transition is tested, use isolated fixture trust/feed only, never new production keys/feed. Exact 1.3.1d→synthetic 1.3.1e successor previously passed (not a release). Future actual OTA requires a real separately authorized signed compatible offer/control route and final proof. Existing unmanaged installations do not automatically migrate just because Setup is released.
- [ ] Document supported uninstall/removal only after native verification. Existing Setup exposes no reviewed tested uninstall command or Windows Installed Apps removal entry for this standalone mode; **do not promise one-click uninstall yet**. Keep old browser and data for recovery, close all browser/managed updater windows normally; do not delete profile or reset owner receipts/ledger to force recovery. Report exact error and use reviewed same Setup to repair healthy verified active installation/unfinished consent. If recovery fails or ambiguous slots remain, preserve state and offer explicit support; design/test dedicated profile-preserving uninstall separately.

## Korean release/install notes — draft only, after exact combined approval and native final-byte gate

### 휘고트 브라우저 독립 업데이터 — 초기 연결 설치본

이제 브라우저와 업데이터를 분리해 앞으로 업데이트를 보다 편리하고 안전하게 관리할 수 있도록 준비했습니다. 이번 설치본은 초기 연결을 위해 **휘고트 더 넥스트 1.3.1d** 브라우저 파일을 함께 제공합니다. 기존에 설치된 브라우저를 몰래 바꾸거나 사용자 설정을 초기화하지 않습니다.

**설치 방법**
1. 기존 휘고트 브라우저의 창을 모두 정상 종료합니다. 기존 브라우저 및 사용자 데이터는 삭제하지 마세요.
2. 공식 배포 ZIP을 전체 압축 해제합니다. 하위 폴더를 옮기거나 파일을 따로 꺼내지 말고 `Hwigoat-Updater-Setup.exe`를 실행합니다.
3. 업데이터 설치 확인 후 포함된 초기 브라우저 설치 여부를 별도로 선택합니다. 거절하면 업데이터만 설치됩니다.
4. 자동 업데이트 여부를 별도로 선택합니다. 기본값은 꺼짐이며 기존 선택은 재설치 시 유지됩니다.
5. 시작 메뉴의 **Hwigoat Updater → Hwigoat Browser (managed)**를 통해 관리되는 브라우저를 실행합니다. 업데이터 상태는 같은 폴더의 **Hwigoat Updater**에서 확인할 수 있습니다. 기존 브라우저 바로가기는 자동 교체되지 않습니다.

**기존 버전에서 전환 시** 기존 프로그램과 바로가기는 그대로 남습니다. 사용자별 저장 위치는 `%LOCALAPPDATA%\\HwigoatTheNextUpdater`(관리 프로그램과 고정 실행 진입점) 및 기존 `%LOCALAPPDATA%\\HwigoatTheNext131WebView2`(브라우저 프로필)입니다. 1.3.1c 테스트에서는 기존 세션 URL과 프로필 보존, 기존 실행 파일 미변경을 확인했으나 모든 쿠키·로그인·방문 기록, 다른 버전의 데이터 이전 및 사용자 지정 바로가기 전환까지 입증된 것은 아닙니다.

**설치 중 문제가 발생할 경우** 오류가 나면 기존 파일이나 프로필을 임의로 삭제하지 말고 동일한 공식 설치본을 다시 실행하세요. 정상으로 확인된 관리 브라우저는 유지하고 미완료 선택을 다시 확인합니다. 손상된 기록 또는 불명확한 설치 상태에서는 자동 덮어쓰기를 거부하므로 담당자에게 오류를 알려주세요. 자동 설치를 원하지 않으면 선택에서 끌 수 있습니다. 이 설치본의 완전 제거 기능은 아직 검증하지 않았습니다.

**서명 및 업데이트 안내** 이번 수동 설치본은 Windows 게시자 Authenticode 서명이 없어 Windows에서 게시자 확인 또는 경고가 나타날 수 있습니다. 제품 자체의 기존 암호학적 배포 서명 및 파일 무결성 검증은 그대로 유지됩니다. 두 종류의 서명은 다릅니다. 공식 배포처와 제공된 해시가 일치하지 않거나 예상하지 못한 경고가 나타나면 실행하지 마세요. 첫 초기 설치는 포함된 제품을 검증하므로 온라인에 실제 업데이트가 게시되어 있지 않아도 가능합니다. 이후 자동 업데이트는 실제 공식 서명된 호환 배포가 제공되어야 작동합니다. 현재 운영자 콘솔 또는 Dot에 원격 연결된 상태는 아니며 PC 원격 종료·임의 명령 기능은 제공하지 않습니다.

---

No new run was started for this checklist: source and latest native evidence were read-only, no binaries fetched or restaged, no current live user entry execution or final-byte package exists. Previous native user-entry proof is expressly cited above. Public wording must only be finalized after exact package and release authorization, and if implementation changes, corresponding claims must be updated.
