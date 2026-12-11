#requires -Version 7.2
[CmdletBinding()]
param([string]$SourceRoot, [string]$OutputRoot, [switch]$PrepareOnly)
Set-StrictMode -Version Latest
$ErrorActionPreference='Stop'
if (!$IsWindows) { throw 'A normal interactive Windows x64 machine is required.' }
if (!$PrepareOnly -and $env:GITHUB_ACTIONS -eq 'true') { throw 'Human site review cannot run on Actions.' }
if (!$OutputRoot) { $OutputRoot=Join-Path ([IO.Path]::GetTempPath()) ('hg126-review-'+[Guid]::NewGuid().ToString('N').Substring(0,8)) }
if (Test-Path -LiteralPath $OutputRoot) { throw 'OutputRoot must be a new directory, never an installed profile.' }
foreach ($tool in @('git','rustup')) { if (!(Get-Command $tool -ErrorAction SilentlyContinue)) { throw "Missing prerequisite: $tool" } }
$command=Get-Command python -ErrorAction SilentlyContinue
if (!$command) { throw 'Python 3.12 must be on PATH.' }
$python=$command.Source
& $python -c 'import sys; assert sys.version_info[:2] == (3,12), "Python 3.12 required"'
if ($LASTEXITCODE) { throw 'Python version check failed' }
New-Item -ItemType Directory -Path $OutputRoot | Out-Null
& $python -m venv (Join-Path $OutputRoot 'venv')
if ($LASTEXITCODE) { throw 'Private helper environment creation failed' }
$python=Join-Path $OutputRoot 'venv/Scripts/python.exe'
& $python -m pip install 'pillow==13.0.0' 'comtypes==1.4.8'
if ($LASTEXITCODE) { throw 'Private test dependencies unavailable' }
$args126=@((Join-Path $PSScriptRoot 'prepare.py'),'--out',(Join-Path $OutputRoot 'candidate'))
if ($SourceRoot) { $args126+=@('--source',(Resolve-Path -LiteralPath $SourceRoot).Path) }
& $python @args126
if ($LASTEXITCODE) { throw 'Pinned candidate build failed; no release attempted' }
$manifest=Join-Path $OutputRoot 'candidate/build-manifest.json'
Write-Host "Build provenance: $manifest"
if (!$PrepareOnly) {
  & $python (Join-Path $PSScriptRoot 'review.py') --manifest $manifest
  if ($LASTEXITCODE) { throw 'Human review is incomplete or blocked; inspect manual-report.json. Do not retry an access restriction.' }
}
