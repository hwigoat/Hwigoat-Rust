#requires -Version 7.2
[CmdletBinding()]
param([Parameter(Mandatory)][string]$OutputDir)
$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest
$archive = 'cef_binary_158.0.6+g23f1736+chromium-158.0.8127.89_windows64_minimal.tar.bz2'
$sha256 = '1da0b9fe0e915bd41448939f944003d848f8d9e4d15c7d85d7a17cce656b1a9a'
$sha1 = '2abb78fcd3b07ea0fb2014e3867a0902f19f1731'
$out = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputDir)
if (Test-Path $out) { throw "SDK output already exists: $out" }
$temp = Join-Path ([IO.Path]::GetTempPath()) ('hwigoat-cef-' + [Guid]::NewGuid().ToString('N'))
try {
  New-Item -ItemType Directory -Path $temp | Out-Null
  $download = Join-Path $temp $archive
  & curl.exe --fail --silent --show-error --location --retry 2 --proto '=https' --proto-redir '=https' --output $download "https://cef-builds.spotifycdn.com/$archive"
  if ($LASTEXITCODE -ne 0) { throw 'Pinned CEF SDK download failed' }
  if ((Get-FileHash $download -Algorithm SHA256).Hash -ine $sha256 -or (Get-FileHash $download -Algorithm SHA1).Hash -ine $sha1) {
    throw 'Pinned CEF archive digest mismatch. Build stopped before extraction.'
  }
  $raw = Join-Path $temp 'raw'
  New-Item -ItemType Directory -Path $raw | Out-Null
  & tar.exe -xjf $download -C $raw --strip-components 1
  if ($LASTEXITCODE -ne 0) { throw 'Verified CEF SDK extraction failed' }
  $flat = Join-Path $temp 'sdk'
  New-Item -ItemType Directory -Path $flat | Out-Null
  foreach ($folder in @('Release','Resources')) {
    Get-ChildItem (Join-Path $raw $folder) | Move-Item -Destination $flat
  }
  foreach ($part in @('CMakeLists.txt','cmake','include','libcef_dll','CREDITS.html','LICENSE.txt')) {
    Move-Item (Join-Path $raw $part) $flat
  }
  @{ type='minimal'; name=$archive; sha1=$sha1 } | ConvertTo-Json | Set-Content -Encoding utf8NoBOM (Join-Path $flat 'archive.json')
  New-Item -ItemType Directory -Force -Path (Split-Path -Parent $out) | Out-Null
  Move-Item $flat $out
  Write-Output $out
} finally {
  if (Test-Path -LiteralPath $temp) { Remove-Item -LiteralPath $temp -Recurse -Force }
}
