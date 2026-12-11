#requires -Version 7.2
# Disposable hosted-runner preparation only. No production private key or publish call.
[CmdletBinding()]
param([Parameter(Mandatory)][string]$BuildManifest,[Parameter(Mandatory)][string]$Results)
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
if (!$IsWindows -or $env:GITHUB_ACTIONS -ne 'true') { throw 'Use only the dedicated disposable Windows preparation job.' }
if (!$env:UPDATE_PUBLIC_KEY) { throw 'Existing public verification key is missing; no trust substitution allowed.' }
$manifest=Get-Content -Raw -LiteralPath $BuildManifest | ConvertFrom-Json
if ($manifest.source_sha -cne '9b1d623145c6a38d9092e41e2301e6a3195523fd') { throw 'Wrong candidate source' }
if ((Get-FileHash -LiteralPath $manifest.executable -Algorithm SHA256).Hash -ine $manifest.binary_sha256) { throw 'Candidate binary identity changed' }
$report=[ordered]@{source_sha=$manifest.source_sha;binary_sha256=$manifest.binary_sha256;status='incomplete';public_release=$false;production_signing='not_run';candidate_signed_patch='pending_real_site_verification';download_discovery='not_tested_prepublication';stage='start';close_events=@()}
New-Item -ItemType Directory -Force -Path $Results | Out-Null
$lab=Join-Path $env:RUNNER_TEMP ('hr-update-'+[Guid]::NewGuid().ToString('N').Substring(0,8))
$anchor=Join-Path $lab 'anchor'
New-Item -ItemType Directory -Path $anchor | Out-Null
$originalLocal=$env:LOCALAPPDATA;$originalRoaming=$env:APPDATA;$oldGo=$env:GO111MODULE
$exe=$null
function Close-LabBrowser {
    param([string]$Reason='cleanup')
    if (!$exe) { return }
    $targets=@(Get-Process -Name 'Hwigoat Rust' -ErrorAction SilentlyContinue | Where-Object {$_.Path -eq $exe})
    foreach($process in $targets) {
        # Install/restart may return before the new top-level window exists.
        # Refresh cached Process metadata and wait for the real owning window.
        $deadline=[DateTime]::UtcNow.AddSeconds(45)
        $accepted=$false
        $entry=[ordered]@{reason=$Reason;pid=$process.Id;window_ready=$false;close_accepted=$false;exited=$false}
        $report.close_events+=,$entry
        while (!$process.HasExited -and [DateTime]::UtcNow -lt $deadline) {
            $process.Refresh()
            if ($process.HasExited) { break }
            if ($process.MainWindowHandle -ne [IntPtr]::Zero) {
                $entry.window_ready=$true
                $accepted=$process.CloseMainWindow()
                $entry.close_accepted=$accepted
                if ($accepted) { break }
            }
            Start-Sleep -Milliseconds 150
        }
        if (!$process.HasExited -and !$accepted) { throw "No normal browser window accepted close during $Reason" }
        if (!$process.HasExited -and !$process.WaitForExit(15000)) { throw "Exact disposable browser accepted close but did not exit during $Reason" }
        $entry.exited=$true
        Write-Host ("LAB_CLOSE: "+($entry | ConvertTo-Json -Compress))
    }
}

try {
    $report.stage='unchanged-updater-tests'
    $env:GO111MODULE='off'
    Push-Location -LiteralPath $manifest.work_root
    try {
        Copy-Item -LiteralPath $manifest.executable -Destination prebuilt.exe
        go test -v ./...
        if ($LASTEXITCODE) { throw 'Unchanged updater tests failed' }
        go vet ./...
        if ($LASTEXITCODE) { throw 'Unchanged updater static checks failed' }
    } finally { Pop-Location }
    $report.updater_tests='passed'
    $report.stage='existing-signature-anchor'
    $pins=@{
        'Hwigoat_Rust_Setup_v1.2.5d_pb_x64.exe'='90850329efd3cf8f824c9e92560d9f28d4fcd3316577772caa1634485f1e4893'
        'update.json'='44b7b94ec4e1d6c14a4865e875072363c0cbfa6440154f1b6b321865de37436a'
        'update.sig'='fab2249fbcec9371d8a01d69cef902e16ce759b3b48ed7295757fd583e782266'
    }
    foreach($name in $pins.Keys) {
        $target=Join-Path $anchor $name
        Invoke-WebRequest "https://github.com/hwigoat/Hwigoat-Rust/releases/download/1.2.5d_pb/$name" -OutFile $target
        if ((Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash -ine $pins[$name]) { throw "Pinned trust anchor mismatch: $name" }
    }
    $env:HR_ANCHOR=$anchor
    @'
import base64, hashlib, json, os
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
root=Path(os.environ['HR_ANCHOR']); raw=(root/'update.json').read_bytes()
key=Ed25519PublicKey.from_public_bytes(base64.b64decode(os.environ['UPDATE_PUBLIC_KEY'],validate=True))
key.verify(base64.b64decode((root/'update.sig').read_bytes(),validate=True),raw)
p=root/'Hwigoat_Rust_Setup_v1.2.5d_pb_x64.exe'
assert json.loads(raw)==dict(Version='1.2.5d_pb',SHA256=hashlib.sha256(p.read_bytes()).hexdigest(),Size=p.stat().st_size,File=p.name)
print('PASS: exact already-published anchor verifies under the existing public key')
'@ | python -
    if ($LASTEXITCODE) { throw 'Shipped signature verification failed' }
    $report.shipped_trust_anchor='passed'
    $env:LOCALAPPDATA=Join-Path $lab 'local';$env:APPDATA=Join-Path $lab 'roaming'
    New-Item -ItemType Directory -Path $env:LOCALAPPDATA,$env:APPDATA | Out-Null
    Get-ChildItem Env: | Where-Object { $_.Name -like 'HWIGOAT_*' } | ForEach-Object { Remove-Item ('Env:'+ $_.Name) }
    $preferences=Join-Path $env:LOCALAPPDATA 'HwigoatRust'
    New-Item -ItemType Directory -Path $preferences | Out-Null
    $pref=Join-Path $preferences 'session.json'
    '{"auto_update":false,"auto_release":false,"tabs":[{"title":"Offline installation check","url":"http://127.0.0.1:9/"}],"active":0,"windows":[{"tabs":[{"title":"Offline installation check","url":"http://127.0.0.1:9/"}],"active":0}],"bookmarks":[{"title":"Preserved fixture","url":"https://example.org/"}],"light":true}' | Set-Content -LiteralPath $pref -Encoding utf8NoBOM
    $stdin=Join-Path $lab 'finish.txt'; "`n" | Set-Content -LiteralPath $stdin -Encoding ascii
    $installer=Join-Path $anchor 'Hwigoat_Rust_Setup_v1.2.5d_pb_x64.exe'
    $report.stage='install-published-baseline'
    $baseline=Start-Process -FilePath $installer -RedirectStandardInput $stdin -PassThru
    if (!$baseline.WaitForExit(150000) -or $baseline.ExitCode -ne 0) { throw 'Disposable old installer rehearsal failed' }
    $exe=Join-Path $env:LOCALAPPDATA 'Programs/Hwigoat Rust/Hwigoat Rust.exe'
    $setup=Join-Path $env:LOCALAPPDATA 'HwigoatRustSetup';$ledger=Join-Path $setup 'installed-version.txt'
    if (!(Test-Path $exe) -or (Get-Content -Raw $ledger).Trim() -cne '261209_1.2.6b') { throw 'Wrong baseline installation' }
    $report.stage='close-published-baseline'
    Close-LabBrowser -Reason 'after-baseline-install'
    $report.baseline_installation='passed'
    $before=(Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash
    $pending=Join-Path $setup 'pending-update';New-Item -ItemType Directory -Path $pending | Out-Null
    Copy-Item -LiteralPath (Join-Path $anchor 'update.json'),(Join-Path $anchor 'update.sig'),$installer -Destination $pending
    $altered=Join-Path $pending 'update.json'
    $bytes=[IO.File]::ReadAllBytes($altered);[IO.File]::WriteAllBytes($altered,($bytes+[byte]32))
    $agent=Join-Path $setup 'update-agent-261209_1.2.6b.exe'
    $report.stage='shipped-agent-reject-altered-signature'
    $test=Start-Process -FilePath $agent -ArgumentList '--upgrade-restart',([string]$baseline.Id),'261211_1.2.6','126-901' -PassThru
    if (!$test.WaitForExit(150000)) { throw 'Shipped rejection check timed out' }
    $report.stage='close-baseline-reopened-by-agent'
    Close-LabBrowser -Reason 'after-agent-restart'
    $state=Get-Content -Raw (Join-Path $setup 'upgrade-state.json') | ConvertFrom-Json
    if ($state.phase -cne 'error' -or $state.message -notmatch 'update signature invalid') { throw 'Did not prove rejection by the actual signature check' }
    if ((Get-Content -Raw $ledger).Trim() -cne '261209_1.2.6b' -or (Get-FileHash -LiteralPath $exe).Hash -cne $before) { throw 'Rejected update changed the installed browser or receipt' }
    $saved=Get-Content -Raw -LiteralPath $pref | ConvertFrom-Json
    if ($saved.auto_update -ne $false -or $saved.light -ne $true -or !($saved.bookmarks | Where-Object {$_.url -ceq 'https://example.org/'})) { throw 'Rejection lost test preferences' }
    $report.shipped_agent_altered_manifest_rejection='passed'
    $report.previous_installation_and_profile_preserved='passed'
    $report.candidate_not_installed_or_signed=$true
    $report.stage='preparation-complete'
    $report.status='preparation_checks_passed_not_release_approved'
    Write-Host 'PASS: unchanged updater tests, public trust anchor and shipped-agent tampered-signature rejection. Candidate production signing/patch remains blocked.'
} catch {
    $report.status='failed';$report.error=$_.Exception.Message
    throw
} finally {
    try { Close-LabBrowser -Reason 'final-cleanup' } catch {
        $report.cleanup_error=$_.Exception.Message
        Write-Warning $report.cleanup_error
    } finally {
        $report | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath (Join-Path $Results 'update-readiness.json') -Encoding utf8NoBOM
        $env:LOCALAPPDATA=$originalLocal;$env:APPDATA=$originalRoaming;$env:GO111MODULE=$oldGo
        Remove-Item Env:HR_ANCHOR -ErrorAction SilentlyContinue
    }
}
