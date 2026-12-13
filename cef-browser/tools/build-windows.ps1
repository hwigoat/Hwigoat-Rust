#requires -Version 7.2
[CmdletBinding()]
param(
  [switch]$PublicBeta,
  [Alias('Output')][string]$OutputDir = 'dist/hwigoat-rust-cef-win64'
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if (-not $IsWindows) { throw 'A Windows x64 MSVC build host is required.' }
# Resolve command-line paths against the caller, not the script directory.
$outputPath = $ExecutionContext.SessionState.Path.GetUnresolvedProviderPathFromPSPath($OutputDir)
$repo = Split-Path -Parent $PSScriptRoot
$target = Join-Path $repo 'target'
$release = Join-Path $target 'x86_64-pc-windows-msvc/release'
$previousCargoTarget = $env:CARGO_TARGET_DIR
$stageDir = $null

function Require-Command([string]$Name, [string]$Help) {
  if (-not (Get-Command $Name -ErrorAction SilentlyContinue)) { throw "$Name is missing. $Help" }
}

try {
  if (Test-Path -LiteralPath $outputPath) { throw "Output already exists: $outputPath" }
  Require-Command cargo 'Install stable Rust using the MSVC toolchain.'
  Require-Command rustup 'Install stable Rust using rustup.'
  Require-Command cmake 'Install CMake and add it to PATH.'
  Require-Command ninja 'Install Ninja and add it to PATH.'
  Require-Command cl.exe 'Open the Visual Studio Developer PowerShell configured for x64.'
  Require-Command dumpbin.exe 'Install Visual Studio C++ Build Tools and the Windows SDK.'
  $installed = @(rustup target list --installed)
  if ($LASTEXITCODE -ne 0 -or $installed -notcontains 'x86_64-pc-windows-msvc') {
    throw 'Missing Rust target. Run rustup target add x86_64-pc-windows-msvc.'
  }

  try {
    Push-Location -LiteralPath $repo
    $env:CARGO_TARGET_DIR = $target
    $features = if ($PublicBeta) { 'public-beta' } else { 'cef-preview' }
    cargo build --locked --release --features $features --lib --target x86_64-pc-windows-msvc
    if ($LASTEXITCODE -ne 0) { throw "Cargo integrated CEF browser build failed (exit $LASTEXITCODE)." }
  } finally {
    Pop-Location
    $env:CARGO_TARGET_DIR = $previousCargoTarget
  }

  $dll = Join-Path $release 'hwigoat_rust_cef.dll'
  if (-not (Test-Path -LiteralPath $dll -PathType Leaf)) { throw "Missing browser DLL: $dll" }
  $exports = @(dumpbin.exe /nologo /exports $dll)
  if ($LASTEXITCODE -ne 0 -or -not ($exports -match '\bRunWinMain\b')) {
    throw 'The DLL does not export the CEF sandbox bootstrap entry point RunWinMain.'
  }

  $required = @(
    'bootstrap.exe','libcef.dll','chrome_elf.dll','resources.pak','icudtl.dat',
    'chrome_100_percent.pak','chrome_200_percent.pak','v8_context_snapshot.bin',
    'CREDITS.html','archive.json','locales/en-US.pak'
  )
  $runtime = @($release, (Join-Path $release 'build')) | Where-Object {
    $dir = $_
    $missing = @($required | Where-Object { -not (Test-Path -LiteralPath (Join-Path $dir $_) -PathType Leaf) })
    $missing.Count -eq 0
  } | Select-Object -First 1

  if (-not $runtime) {
    throw 'The matched CEF SDK runtime and sandbox bootstrap were not staged. No bundle generated.'
  }
  $provenance = Get-Content -Raw -LiteralPath (Join-Path $runtime 'archive.json') | ConvertFrom-Json
  if ($provenance.name -notmatch '^cef_binary_158\.0\.6\+.+_windows64_(minimal|standard)\.tar\.bz2$') {
    throw 'CEF browser runtime does not match locked Windows x64 SDK version 158.0.6.'
  }

  $parent = Split-Path -Parent $outputPath
  New-Item -ItemType Directory -Force -Path $parent | Out-Null
  $stageDir = Join-Path $parent ('.hwigoat-video-stage-' + [Guid]::NewGuid().ToString('N'))
  New-Item -ItemType Directory -Path $stageDir | Out-Null
  Get-ChildItem -LiteralPath $runtime -File | Where-Object {
    $_.Extension -in '.dll','.pak','.dat','.bin','.json' -or
    $_.Name -in 'CREDITS.html','LICENSE.txt'
  } | Copy-Item -Destination $stageDir
  Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'CEF-LICENSE.txt') -Destination (Join-Path $stageDir 'LICENSE.txt') -Force
  Copy-Item -LiteralPath (Join-Path $runtime 'locales') -Destination $stageDir -Recurse
  Copy-Item -LiteralPath (Join-Path $runtime 'bootstrap.exe') -Destination (Join-Path $stageDir 'HwigoatRustCef.exe')
  Copy-Item -LiteralPath $dll -Destination (Join-Path $stageDir 'HwigoatRustCef.dll')
  Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'HwigoatRustCef.exe.manifest') -Destination $stageDir
  Move-Item -LiteralPath $stageDir -Destination $outputPath
  $stageDir = $null
  Write-Output (Join-Path $outputPath 'HwigoatRustCef.exe')
} finally {
  if ($stageDir -and (Test-Path -LiteralPath $stageDir)) {
    Remove-Item -LiteralPath $stageDir -Recurse -Force
  }
}
