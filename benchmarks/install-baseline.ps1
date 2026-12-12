# Disposable GitHub-hosted runners only. Never use a real profile.
[CmdletBinding()]
param([switch]$Historical)
if ($env:GITHUB_ACTIONS -ne 'true' -or !$env:RUNNER_TEMP) { throw 'CI only' }
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$name = if ($Historical) { 'hwigoat-historical-install' } else { 'hwigoat-bench-install' }
$root = Join-Path $env:RUNNER_TEMP $name
New-Item -ItemType Directory -Path $root | Out-Null
$env:LOCALAPPDATA = $root
$tag = 'v261211_1.2.6'
$receipt = '261211_1.2.6'
$label = '1.2.6'
$file = 'Hwigoat_Rust_Setup_v261211_1.2.6_x64.exe'
$expectedSize = 8720896
$expectedHash = 'e08576a95f278864821f94a48a7a65a3bbafc6797b10b8bee892280a40713e21'
$expectedExeHash = '739e1d9d9d3c9551209b0407773b4d479a82f33da15ef6403cd128b5fae24e53'
if ($Historical) {
  $tag = 'v261208_1.2.6b'
  $receipt = '261208_1.2.6b'
  $label = '1.2.5C'
  $file = 'Hwigoat_Rust_Setup_v261208_1.2.6b_x64.exe'
  $expectedSize = 8694272
  $expectedHash = 'ff3a0a42ead084df1f9b2f547b15a1ef9ac2d953201e1e94a9b878a63de8c4ea'
  $expectedExeHash = ''
}
$installer = Join-Path $root $file
$url = "https://github.com/hwigoat/Hwigoat-Rust/releases/download/$tag/$file"
Invoke-WebRequest -Uri $url -OutFile $installer
if ((Get-Item $installer).Length -ne $expectedSize -or (Get-FileHash $installer -Algorithm SHA256).Hash -ine $expectedHash) {
  throw 'Public RC installer size or hash differs from the pinned baseline.'
}
$exe = Join-Path $root 'Programs/Hwigoat Rust/Hwigoat Rust.exe'
# A clean install has no older version ledger. The real installer
# deliberately skips --automatic in that state; use its normal UI
# entry point with a newline for its final console prompt.
$profile = Join-Path $root 'HwigoatRust'
New-Item -ItemType Directory -Path $profile | Out-Null
'{"auto_update":false,"auto_release":false}' | Set-Content -LiteralPath (Join-Path $profile 'session.json') -Encoding utf8NoBOM
$stdin = Join-Path $root 'finish.txt'
"`n" | Set-Content -LiteralPath $stdin -Encoding ascii
$p = Start-Process -WindowStyle Hidden -FilePath $installer -RedirectStandardInput $stdin -PassThru
if (!$p.WaitForExit(150000)) { throw 'The clean installer did not finish' }
$ledger = Join-Path $root 'HwigoatRustSetup/installed-version.txt'
if ($p.ExitCode -ne 0 -or !(Test-Path -LiteralPath $exe) -or !(Test-Path -LiteralPath $ledger) -or (Get-Content -Raw $ledger).Trim() -ne $receipt) {
  Get-Content (Join-Path $root 'HwigoatRustSetup/install.log') -ErrorAction Continue
  throw "Pinned RC failed to install in the runner's test profile."
}
foreach ($browser in @(Get-Process -Name 'Hwigoat Rust' -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $exe })) {
  if (!$browser.CloseMainWindow() -or !$browser.WaitForExit(12000)) { throw 'Could not close the exact test install' }
}
if ($expectedExeHash -and (Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash -ine $expectedExeHash) { throw "Installed baseline executable hash differs from release proof" }
if ($Historical) {
  "HISTORICAL_EXE=$exe" >> $env:GITHUB_ENV
  return
}
"BENCH_BASELINE_LABEL=$label" >> $env:GITHUB_ENV
"BENCH_BASELINE_SHA=$expectedHash" >> $env:GITHUB_ENV
"BENCH_RC=$exe" >> $env:GITHUB_ENV
