#requires -Version 7.2
[CmdletBinding()]
param(
  [Parameter(Mandatory)][string]$Bundle,
  [Parameter(Mandatory)][string]$LinkSdk
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if (-not $IsWindows) { throw 'The Windows x64 candidate requires Windows.' }
# The Rust binding package currently locks SDK 158.0.6. Use the ABI-equivalent
# .7 SDK's entire redistributable set, as one unit, for isolated runtime testing.
# Never substitute only libcef.dll or alter the binding package's version check.
$asset = 'cef_binary_158.0.7+g8900448+chromium-158.0.8127.108_windows64_minimal.tar.bz2'
$sha1 = '2b5634cb982bdac9463a161e009240fcb2601726'
$sha256 = '023833365c59078555fc083642083dfdd047213bc91f2fbf54074089bfc3e9af'
$cefApiHash = '30117326d4dc19db39e31a890ef52c85b8680e76'
$oldApiHeader = 'fd8422bb36af3d3673aa6ef71ed8e9bfc6f4c11627f6dc80c80e2a2eb57c84b6'
$newApiHeader = '38940a6e2d6a03b2ac397a967ce5a84ca9cd010f63899b6590214912482490f3'
$bundlePath = (Resolve-Path -LiteralPath $Bundle).Path
$oldSdk = (Resolve-Path -LiteralPath $LinkSdk).Path
$root = Split-Path -Parent $bundlePath
$work = Join-Path $root ('.cef-candidate-' + [Guid]::NewGuid().ToString('N'))
$raw = Join-Path $work 'raw'
$out = Join-Path $work 'new'
$backup = Join-Path $work 'original'
function Assert-Hash([string]$Path, [string]$Hash, [string]$Algorithm = 'SHA256') {
  if ((Get-FileHash -LiteralPath $Path -Algorithm $Algorithm).Hash -ine $Hash) {
    throw "Digest did not match for $Path."
  }
}
try {
  New-Item -ItemType Directory -Path $raw,$out | Out-Null
  $download = Join-Path $work $asset
  & curl.exe --fail --silent --show-error --location --retry 2 --proto '=https' --proto-redir '=https' --output $download "https://cef-builds.spotifycdn.com/$asset"
  if ($LASTEXITCODE -ne 0) { throw 'Patched official CEF SDK download failed.' }
  Assert-Hash $download $sha1 'SHA1'
  Assert-Hash $download $sha256
  & tar.exe -xjf $download -C $raw --strip-components 1
  if ($LASTEXITCODE -ne 0) { throw 'Patched official CEF SDK extraction failed.' }

  $oldApi = Join-Path $oldSdk 'include/cef_api_versions.h'
  $newApi = Join-Path $raw 'include/cef_api_versions.h'
  Assert-Hash $oldApi $oldApiHeader
  Assert-Hash $newApi $newApiHeader
  foreach ($api in @($oldApi, $newApi)) {
    $apiText = Get-Content -LiteralPath $api -Raw
    if ($apiText -notmatch '#define CEF_API_VERSION_LAST CEF_API_VERSION_15800' -or
        $apiText -notmatch ('#define CEF_API_HASH_15800 "' + $cefApiHash + '"')) {
      throw 'CEF Windows API checked at link time changed.'
    }
  }
  $version = Get-Content -Raw -LiteralPath (Join-Path $raw 'include/cef_version.h')
  if ($version -notmatch '#define CEF_VERSION "158\.0\.7\+g8900448\+chromium-158\.0\.8127\.108"') {
    throw 'Patched SDK Chromium version does not match the verified release.'
  }
  # Require the same public headers, excluding two pinned version headers.
  function Headers([string]$Root) {
    $include = Join-Path $Root 'include'
    @(Get-ChildItem -LiteralPath $include -File -Recurse | ForEach-Object {
      $name = [IO.Path]::GetRelativePath($include, $_.FullName)
      if ($name -notin @('cef_api_versions.h','cef_version.h')) {
        $name + ' ' + (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash
      }
    } | Sort-Object)
  }
  $baseHeaders = @(Headers $oldSdk)
  $newHeaders = @(Headers $raw)
  if ($baseHeaders.Count -lt 250 -or (Compare-Object $baseHeaders $newHeaders)) {
    throw 'CEF declarations have changed; await matching bindings.'
  }
  $release = Join-Path $raw 'Release'
  $resources = Join-Path $raw 'Resources'
  Get-ChildItem -LiteralPath $release,$resources -File | Where-Object {
    $_.Extension -in '.dll','.pak','.dat','.bin','.json'
  } | Copy-Item -Destination $out
  Copy-Item -LiteralPath (Join-Path $resources 'locales') -Destination $out -Recurse
  Copy-Item -LiteralPath (Join-Path $release 'bootstrap.exe') -Destination (Join-Path $out 'HwigoatRustCef.exe')
  Copy-Item -LiteralPath (Join-Path $raw 'CREDITS.html') -Destination $out
  foreach ($appFile in @('HwigoatRustCef.dll','HwigoatRustCef.exe.manifest','LICENSE.txt')) {
    Copy-Item -LiteralPath (Join-Path $bundlePath $appFile) -Destination $out
  }
  foreach ($file in @('HwigoatRustCef.exe','HwigoatRustCef.dll','libcef.dll','chrome_elf.dll','resources.pak','icudtl.dat',
                     'chrome_100_percent.pak','chrome_200_percent.pak','v8_context_snapshot.bin','locales/en-US.pak')) {
    if (-not (Test-Path -LiteralPath (Join-Path $out $file) -PathType Leaf)) { throw "Missing runtime file $file." }
  }
  @{type='minimal'; name=$asset; sha1=$sha1; sha256=$sha256; cef='158.0.7'; chromium='158.0.8127.108';
    rust_binding_package='158.0.0+158.0.6'; windows_cef_api='15800'; windows_cef_api_hash=$cefApiHash } |
    ConvertTo-Json | Set-Content -LiteralPath (Join-Path $out 'archive.json') -Encoding utf8NoBOM
  "Verification-only candidate. Chromium 158.0.8127.108; stock CEF 158.0.7; ABI 15800."
  "All CEF redistributables and the sandbox bootstrap were taken from the same pinned .7 archive."
  Move-Item -LiteralPath $bundlePath -Destination $backup
  try {
    Move-Item -LiteralPath $out -Destination $bundlePath
  } catch {
    Move-Item -LiteralPath $backup -Destination $bundlePath
    throw
  }
} finally {
  if (Test-Path -LiteralPath $work) {
    # On an abnormal failed rollback, keep the prior package available for inspection.
    if ((Test-Path -LiteralPath $bundlePath) -or (-not (Test-Path -LiteralPath $backup))) {
      Remove-Item -LiteralPath $work -Recurse -Force
    }
  }
}
