# Shipped agent must reject altered bytes, then install the exact signed candidate.
[CmdletBinding()]
param([Parameter(Mandatory)][string]$WorkRoot,[Parameter(Mandatory)][string]$AnchorRoot)
$ErrorActionPreference='Stop'
Set-StrictMode -Version Latest
$work=(Resolve-Path -LiteralPath $WorkRoot).Path
$anchor=(Resolve-Path -LiteralPath $AnchorRoot).Path
$dist=Join-Path $work 'dist'
$id='261211_1.2.6'
$lab=Join-Path $env:RUNNER_TEMP ('christmas-delivery-'+[Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $lab | Out-Null
$env:LOCALAPPDATA=$lab
Remove-Item Env:HWIGOAT_LAUNCH_MARK -ErrorAction SilentlyContinue
Remove-Item Env:HWIGOAT_SMOKE_FILE -ErrorAction SilentlyContinue
$prefDir=Join-Path $lab 'HwigoatRust'
New-Item -ItemType Directory -Path $prefDir | Out-Null
$pref=Join-Path $prefDir 'session.json'
'{"auto_update":false,"auto_release":false,"tabs":[{"url":"about:blank","title":"Offline patch rehearsal"}],"active":0,"windows":[{"tabs":[{"url":"about:blank","title":"Offline patch rehearsal"}],"active":0}],"bookmarks":[{"title":"Preserved delivery bookmark","url":"https://example.org/"}],"light":true}' | Set-Content -LiteralPath $pref -Encoding utf8NoBOM
$stdin=Join-Path $lab 'finish.txt'
"`n" | Set-Content -LiteralPath $stdin -Encoding ascii
$oldInstaller=Join-Path $anchor 'Hwigoat_Rust_Setup_v1.2.5d_pb_x64.exe'
$p=Start-Process -FilePath $oldInstaller -RedirectStandardInput $stdin -PassThru
if (!$p.WaitForExit(150000) -or $p.ExitCode -ne 0) { throw 'Shipped 1.2.5d installer did not finish' }
$exe=Join-Path $lab 'Programs/Hwigoat Rust/Hwigoat Rust.exe'
$setup=Join-Path $lab 'HwigoatRustSetup'
$ledger=Join-Path $setup 'installed-version.txt'
if (!(Test-Path $exe) -or (Get-Content -Raw $ledger).Trim() -cne '261209_1.2.6b') { throw 'Wrong baseline installation receipt' }
function Close-TestBrowser {
  foreach($process in @(Get-Process -Name 'Hwigoat Rust' -ErrorAction SilentlyContinue | Where-Object {$_.Path -eq $exe})) {
    # Same normal-close readiness fix verified by preparation run 48698381338.
    # Never force-terminate a browser and report that as a successful close.
    $deadline=[DateTime]::UtcNow.AddSeconds(45);$accepted=$false
    while (!$process.HasExited -and [DateTime]::UtcNow -lt $deadline) {
      $process.Refresh()
      if ($process.HasExited) { break }
      if ($process.MainWindowHandle -ne [IntPtr]::Zero) {
        $accepted=$process.CloseMainWindow()
        if ($accepted) { break }
      }
      Start-Sleep -Milliseconds 150
    }
    if (!$process.HasExited -and !$accepted) { throw 'Exact disposable window did not accept normal close' }
    if (!$process.HasExited -and !$process.WaitForExit(15000)) { throw 'Exact disposable browser did not close normally' }
  }
}
Close-TestBrowser
$oldHash=(Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash
$agent=Join-Path $setup 'update-agent-261209_1.2.6b.exe'
if (!(Test-Path $agent)) { throw 'Shipped update agent missing' }
$pending=Join-Path $setup 'pending-update'
New-Item -ItemType Directory -Path $pending | Out-Null
Copy-Item -LiteralPath (Join-Path $dist 'update.json'),(Join-Path $dist 'update.sig'),(Join-Path $dist "Hwigoat_Rust_Setup_v${id}_x64.exe") -Destination $pending
$manifest=Join-Path $pending 'update.json'
$bytes=[IO.File]::ReadAllBytes($manifest)
[IO.File]::WriteAllBytes($manifest,($bytes+[byte]32))
$parent=[string]$p.Id
$check=Start-Process -FilePath $agent -ArgumentList '--upgrade-restart',$parent,$id,'126-1' -PassThru
if (!$check.WaitForExit(150000)) { throw 'Signed rejection check did not finish' }
Close-TestBrowser
$state=Get-Content -Raw (Join-Path $setup 'upgrade-state.json') | ConvertFrom-Json
if ($state.phase -cne 'error' -or (Get-Content -Raw $ledger).Trim() -cne '261209_1.2.6b' -or (Get-FileHash $exe).Hash -cne $oldHash) { throw 'Shipped agent accepted tampered data or changed the previous browser' }
Copy-Item -LiteralPath (Join-Path $dist 'update.json') -Destination $manifest -Force
$check=Start-Process -FilePath $agent -ArgumentList '--upgrade-restart',$parent,$id,'126-2' -PassThru
if (!$check.WaitForExit(150000)) { throw 'Valid signed automatic patch did not finish' }
if ((Get-Content -Raw $ledger).Trim() -cne $id) {
  Get-Content (Join-Path $setup 'upgrade-state.json') -ErrorAction Continue
  throw 'Shipped agent did not commit the new delivery receipt'
}
if (Test-Path $pending) { throw 'Verified pending queue was not consumed' }
$candidate=Join-Path $work 'project/target/x86_64-pc-windows-msvc/release/hwigoat-rust.exe'
if ((Get-FileHash $exe).Hash -cne (Get-FileHash $candidate).Hash -or (Get-FileHash "$exe.previous").Hash -cne $oldHash) { throw 'Installed or rollback binary differs from exact tested bytes' }
Close-TestBrowser
$env:HWIGOAT_LAUNCH_MARK=Join-Path $lab 'candidate-ready.txt'
$p=Start-Process -FilePath $exe -PassThru
$until=[DateTime]::UtcNow.AddSeconds(45)
while (!(Test-Path $env:HWIGOAT_LAUNCH_MARK) -and !$p.HasExited -and [DateTime]::UtcNow -lt $until) {Start-Sleep -Milliseconds 150}
if (!(Test-Path $env:HWIGOAT_LAUNCH_MARK) -or (Get-Content -Raw $env:HWIGOAT_LAUNCH_MARK) -notmatch '(?m)^version=1\.2\.6$') { throw 'Patched browser failed normal startup' }
Close-TestBrowser
$preferences=Get-Content -Raw $pref | ConvertFrom-Json
if ($preferences.auto_update -ne $false -or $preferences.light -ne $true -or !($preferences.bookmarks | Where-Object {$_.url -ceq 'https://example.org/'})) { throw 'Automatic patch lost existing preferences or bookmark' }
$proof=Get-Content -Raw (Join-Path $dist 'release-proof.json') | ConvertFrom-Json
$proof | Add-Member -NotePropertyName signed_upgrade_rehearsal -NotePropertyValue 'passed'
$proof | Add-Member -NotePropertyName shipped_agent_signature_rejection -NotePropertyValue 'passed'
$proof | Add-Member -NotePropertyName preserved_previous_binary -NotePropertyValue $oldHash.ToLower()
$proof | ConvertTo-Json -Depth 8 | Set-Content (Join-Path $dist 'release-proof.json') -Encoding utf8NoBOM
Remove-Item Env:HWIGOAT_LAUNCH_MARK -ErrorAction SilentlyContinue
Write-Output 'PASS: shipped agent rejected altered signature bytes, installed exact signed candidate, preserved rollback/profile, and relaunched 1.2.6'
