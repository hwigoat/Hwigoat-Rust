# Hwigoat Browser / The Next: per-user Setup release

This branch never publishes to Releases and never changes an update feed.
Its CI key and Setup ZIP exist only inside the hosted Windows test job.
The official package remains blocked until a Windows publisher signs both
first-party executable bytes and the same tested bundle is independently verified.

## Build and sign

Pin the candidate Git commit and use a controlled clean Windows x64 checkout.
Build the WebView2 app with `cargo build --locked --release --features next-webview2`
from `browser`. Copy `hwigoat-rust.exe` into a new staging directory. From the
repository root, build the launcher first with its pinned product Ed25519 public
key (standard base64, 32 raw bytes) from the verified publisher configuration:

```powershell
$env:GO111MODULE = 'off'
$env:GOPROXY = 'off'
$env:GOTOOLCHAIN = 'local'
go build -trimpath -ldflags "-s -w -H=windowsgui -X main.publisherKey=$NextPublicKey" -o "$Stage/Hwigoat-Next-Setup.exe" ./next-update/launcher
if ($LASTEXITCODE -ne 0) { throw 'Native Setup build failed' }
./windows-security/sign-staged-binaries.ps1 -BundleRoot $Stage -OwnedBinary @('Hwigoat-Next-Setup.exe','hwigoat-rust.exe') -CertificateThumbprint $PublisherThumbprint -PublisherSubject $PublisherSubject -TimestampUrl $TimestampUrl
```

The publisher certificate must already be enrolled under CurrentUser\My on the
controlled signer, chain to ordinary Windows trust, have the code-signing EKU
and a private key, and use an HTTPS RFC 3161 timestamp endpoint. Fail closed
on every gate. Do not import an untrusted root, issue a replacement Windows
publisher, embed a fixture signing key, or waive existing protections.
The setup EXE becomes the installed helper byte-for-byte; do not post-process
the signed setup after signing.

Create the one-file browser ZIP from the **signed** browser binary, with exactly
`hwigoat-rust.exe` as the root entry. Next's manifest contains `channel`
(`next-webview2-win64-v1`), `version`, `archive`, `size`, `sha256`, and
`required`. The archive name is
`Hwigoat-The-Next-1.3.1d-Windows-x64.zip` for this release. The protected
operational Ed25519 signing step signs the exact JSON bytes prefixed by
`Hwigoat The Next WebView2 update v1\x00`, outputting a canonical base64
signature to `next-webview2-update.sig`. The manifest is separate from
Authenticode; do not reuse the fixture script, legacy manifest, or legacy
parser aliases as authentication for Next. The product signer and immutable
launcher public key must be independently matched before assembly.

## Package and verify without publishing

The user extracts the Setup ZIP, then runs the top-level Setup EXE:

```text
Hwigoat-Next-Setup.exe
bundle/
  Hwigoat-The-Next-1.3.1d-Windows-x64.zip
  next-webview2-update.json
  next-webview2-update.sig
```

Extract the exact final outer ZIP in a fresh staging directory; separately
extract the inner ZIP. Run `windows-security/verify-authenticode.ps1` with the
expected subject and explicit owned paths against the two extracted executable
files (use their common parent as BundleRoot). Independently match the pinned
certificate thumbprint and the expected exact executable SHA-256 values
generated at signing. Verify the Next manifest against the embedded public key
and hash, then run the extracted double-click Setup and all four Start-menu
paths in a clean Windows x64 profile. Verify tampered bundle rejection, a
normal launch by the installed helper, normal last close, and preservation of
a previous version and its data. Record commit, test run IDs, two executable
SHA-256 values, ZIP digests, certificate fingerprint, and inspection results
before publication.

No administrator or default browser changes are required. Initial automatic
updates default off until an explicit user choice. The package does not update
old installations by itself or silently read their profile. If migration is wanted,
open **Import previous data** from Start before first launching the new browser.
It imports supported saved metadata into a new profile only after explicit approval. The signed Next
feed and each legacy cohort are distinct operational rollout decisions.
