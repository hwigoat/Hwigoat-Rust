# Isolated local build, never feed this package to signing, artifacts or updates.
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or
    $env:GITHUB_REF -ne 'refs/heads/verify/v1.3.0-work-integration') { throw 'Wrong CI scope' }
$root = $env:CODEC_ROOT
$receipt = Get-Content -Raw (Join-Path $root 'build-receipt.json') | ConvertFrom-Json
if ($receipt.run -cne $env:GITHUB_RUN_ID -or $receipt.cef_revision -cne '89004482e7003e635a6178275ac8c294c1512103' -or
    $receipt.sdk -cne 'cef_binary_158.0.7+g8900448+chromium-158.0.8127.108_windows64_minimal.tar.bz2') { throw 'Wrong build provenance' }
$archive = Join-Path $root "work/chromium/src/cef/binary_distrib/$($receipt.sdk)"
if ((Get-FileHash $archive -Algorithm SHA256).Hash -ine $receipt.sha256) { throw 'Archive changed' }
$raw = Join-Path $root 'local-sdk'
$out = Join-Path $root 'codec-test'
New-Item -ItemType Directory -Path $raw,$out | Out-Null
tar.exe -xjf $archive -C $raw --strip-components 1
if ($LASTEXITCODE -ne 0) { throw 'SDK unpack failed' }
$version = Get-Content -Raw (Join-Path $raw 'include/cef_version.h')
if (!$version.Contains('#define CEF_VERSION "158.0.7+g8900448+chromium-158.0.8127.108"')) { throw 'CEF version mismatch' }
$header = Get-FileHash (Join-Path $raw 'include/cef_api_versions.h') -Algorithm SHA256
if ($header.Hash -ine '38940a6e2d6a03b2ac397a967ce5a84ca9cd010f63899b6590214912482490f3') { throw 'ABI mismatch' }
$release = Join-Path $raw 'Release'
$resources = Join-Path $raw 'Resources'
Get-ChildItem -LiteralPath $release,$resources -File | Where-Object {
    $_.Extension -in '.dll','.pak','.dat','.bin','.json'
} | Copy-Item -Destination $out
Copy-Item (Join-Path $release 'bootstrap.exe') (Join-Path $out 'HwigoatRustCef.exe')
Copy-Item (Join-Path $resources 'locales') $out -Recurse
Copy-Item (Join-Path $raw 'CREDITS.html'),(Join-Path $raw 'LICENSE.txt') $out
Copy-Item bench-cef/HwigoatRustCef.dll,bench-cef/HwigoatRustCef.exe.manifest $out
foreach ($name in 'libcef.dll','chrome_elf.dll','resources.pak','icudtl.dat','v8_context_snapshot.bin','locales/en-US.pak','HwigoatRustCef.exe','HwigoatRustCef.dll') {
    Get-FileHash (Join-Path $out $name) -Algorithm SHA256 | Format-List
}
if ((Get-FileHash (Join-Path $out 'libcef.dll')).Hash -eq (Get-FileHash 'bench-cef/libcef.dll').Hash) { throw 'Unexpected stock CEF' }
"CODEC_BROWSER=$out/HwigoatRustCef.exe" >> $env:GITHUB_ENV
