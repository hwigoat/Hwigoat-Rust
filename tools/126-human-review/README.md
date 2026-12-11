# Hwigoat Rust 1.2.6: attended verification handoff (source only)

Candidate source: `9b1d623145c6a38d9092e41e2301e6a3195523fd`.
The application, production workflow, existing tags, updater trust, and release gates are unchanged.
The helper rebuilds that exact source; this is not a claim of bit-identical output to the earlier runner.
Original tested executable SHA-256: `acd6e1e5bf758b91189a8b097219dac3768ffee5eca1e992d5ef0944bbb4c554`.
The local executable hash is recorded independently in `build-manifest.json`.

## Why no executable download is provided
The repository is public, and its Actions artifacts are not a private delivery channel.
No verified private file-transfer connection is available for this preparation.
Therefore this kit contains source and instructions only, not an unverified EXE or installer.
The preparation workflow uploads only two allowlisted diagnostic JSON files.

## Start on a normal, permitted Windows machine
Prerequisites: Windows x64, PowerShell 7.2+, Python 3.12 on PATH, Git, Rustup,
Visual Studio C++ MSVC build tools/Windows SDK, and the normal Microsoft WebView2 runtime.
The helper creates a private Python virtual environment; it installs the pinned Rust toolchain
without changing the default toolchain. It does not install or replace your browser.

From this folder:

```powershell
pwsh -NoProfile -File .\Start-Review.ps1
```

The command checks out the pinned commit, validates the historical source ZIP, checks all
generated source hashes against the known Windows artifact, verifies the dependency lock,
runs Rust tests, builds, records hashes, then asks you to type `START` before opening YouTube.
An existing clean exact checkout can be supplied with `-SourceRoot C:\path\to\checkout`.
`-PrepareOnly` builds without any real-site review. A failure stops; no release is attempted.

The browser is launched directly, without installer/updater agents, from a new temporary
folder. LOCALAPPDATA, APPDATA and temporary directories are separate child-process values.
No existing profile/cookies are copied. The only initial session entry is the public YouTube
home page; product feature defaults stay unchanged. Do not sign in or use credentials.
Close only the disposable browser normally. Its temporary folder is printed and can be
removed after the browser is closed and you have kept the evidence; no automatic deletion
or changes to installed profiles are performed.

## Human verification sequence
Leave the test browser in the foreground while using these hotkeys. They record evidence;
they do not click, type a URL, run website scripts, control video quality, or change browser flags.

| Step | Human action and evidence key |
|---|---|
| Home | On the signed-out home page, Ctrl+Shift+F5. |
| First video | Open a video normally (normal site search is allowed). Before touching its address field, Ctrl+Shift+F6. |
| First copy | Click the address field once, Ctrl+C, then Ctrl+Shift+F7. Do not repair the text or use Ctrl+A. |
| Recommendation | Return focus to the page, hover an actual recommendation link/title, Ctrl+Shift+F8. Its exact accessible target is recorded. |
| Second video | Click that recommendation yourself. Before touching the address field, Ctrl+Shift+F6. |
| Second copy | Click the address field once, Ctrl+C, then Ctrl+Shift+F7. |
| Restriction | On a bot/age/access check, stop with Ctrl+Shift+F10. Do not retry, log in, change routing, or bypass the restriction. |

The helper requires a single selected tab. Each pre-click full URL must equal the independently
exposed native Document URL, preserving path, ID, query and fragment. The second video ID
must match the recorded recommendation and differ from the first. It checks a new clipboard
sequence and exact copied text, without storing unrelated clipboard contents. Missing native
URL evidence is a failure, never replaced with a guessed link.

Evidence is saved locally in `candidate/human-evidence-*/`: candidate-window-only PNGs,
read-only native UIA JSON, hashes, build provenance and `manual-report.json`.
Successful collection is labeled `evidence_collected_pending_review`, not a release approval.
Send this evidence through the existing private conversation after checking that you did not
sign in or expose unrelated private information. Do not upload it to the public repository.

## Preparation versus release
The preparation branch never contacts YouTube automatically and has no publish job or private
signing key. It can verify the existing public signature anchor and prove that the shipped
agent rejects a modified signed manifest, in a disposable installed profile. It does not
claim that a new valid signed candidate patch was installed. That remains pending the real
site verification and existing production signing/rehearsal gates. No `release-proof.json`
is forged; no gate is changed. Public old-client discovery can only be checked after actual
publication and is deliberately not counted here.
