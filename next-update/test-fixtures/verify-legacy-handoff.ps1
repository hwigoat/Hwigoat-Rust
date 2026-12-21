param([switch]$ProveSuccessor,[ValidateSet('embedded','present','absent')][string]$LocalRecovery='embedded',[switch]$Census,[switch]$FixedEntry)
if ($LocalRecovery -ne 'embedded' -and !$ProveSuccessor) { throw 'A local recovery test must install the actual successor' }
if ($Census -and (!$ProveSuccessor -or $LocalRecovery -eq 'embedded')) {
  throw 'Census test requires the real no-embed successor; never fall back to the smaller original eligibility list.'
}
if ($FixedEntry -and !$Census) {throw 'Fixed entry is tested only through the actual local-only census successor'}
$ErrorActionPreference='Stop'
$PSNativeCommandUseErrorActionPreference=$false
function Native([string]$Label) {
  if ($LASTEXITCODE -ne 0) { throw "$Label failed with exit code $LASTEXITCODE" }
}
$repo=(Resolve-Path "$PSScriptRoot/../..").Path
$root=Join-Path $env:RUNNER_TEMP ('bridge-handoff-'+[Guid]::NewGuid().ToString('n'))
$fixture=Join-Path $root 'launcher'
$archiveSrc=Join-Path $root 'exact-old-source'
$old=Join-Path $root 'reconstructed-old'
$legacySources=$old
New-Item -ItemType Directory -Path @($root,$fixture,$archiveSrc) | Out-Null
$oldHash='ca4eb58ff76f4893758b5427ddc0fd9b3c1438a3'
if ((git rev-parse 'refs/tags/v1.2.7^{}').Trim() -cne $oldHash) {throw 'Wrong pinned old source'}
git archive --format tar --output (Join-Path $root 'old-source.tar') $oldHash
Native 'Freeze exact v1.2.7 source'
tar -xf (Join-Path $root 'old-source.tar') -C $archiveSrc
Native 'Materialize exact v1.2.7 source'
Push-Location $archiveSrc
$aga=$env:GITHUB_ACTIONS
try {
  # Reconstruct build-time source only. The original CEF opt-in asset is not
  # linked or invoked by the exact source-equivalent OTA test.
  Remove-Item Env:GITHUB_ACTIONS
  python opt-in/build.py $old
  Native 'Reconstruct original legacy stages'
} finally { $env:GITHUB_ACTIONS=$aga; Pop-Location }
foreach($name in @('prebuilt.exe','christmas.bin','christmas-agent.bin')){
  Set-Content -LiteralPath (Join-Path $old $name) -NoNewline 'INERT TEST EMBED; NEVER EXECUTED'
}
if (!(Select-String -Quiet -Path (Join-Path $old 'setup.go') -Pattern 'const deploymentID = "1.2.7"')) {throw 'Wrong reconstructed legacy release'}
Push-Location (Join-Path $repo 'browser')
try {
  cargo build --locked --release --features next-webview2
  Native 'Exact managed browser build'
  Copy-Item 'target/release/hwigoat-rust.exe' (Join-Path $fixture 'hwigoat-rust.exe')
} finally { Pop-Location }
$browser=Join-Path $fixture 'hwigoat-rust.exe'
$setup=Join-Path $fixture 'Hwigoat-Next-Setup.exe'
$pub=go run ./next-update/test-fixtures/sign-local.go '1.3.1c' $browser '1.3.1d' $browser
Native 'Create ephemeral managed bundle'
if ($pub -notmatch '^[A-Za-z0-9+/]{43}=$') {throw 'Bad fixture public key'}
go build -ldflags "-X main.publisherKey=$pub" -o $setup ./next-update/launcher
Native 'Build native Setup fixture'
$wrapper=Join-Path $root 'wrapper'
$inputs=Join-Path $wrapper 'fixture_payload'
New-Item -ItemType Directory -Path @($wrapper,$inputs) | Out-Null
Copy-Item "$PSScriptRoot/legacy-setup-wrapper.go.txt" (Join-Path $wrapper 'main.go')
Copy-Item $setup $inputs
Copy-Item "$fixture/test-bundle-1.3.1d/*" $inputs
$env:NEXT_FIXTURE_HELPER=$setup
$env:NEXT_FIXTURE_BRIDGE=Join-Path $root 'legacy-signed-test.exe'
$env:NEXT_FIXTURE_INNER_REJECT=Join-Path $root 'legacy-signed-invalid-inner-test.exe'
$env:NEXT_FIXTURE_OUT=Join-Path $root 'old-fixture-pending'
go build -o $env:NEXT_FIXTURE_BRIDGE (Join-Path $wrapper 'main.go')
Native 'Build exact valid fixture wrapper'
Set-Content -LiteralPath (Join-Path $inputs 'next-webview2-update.sig') -NoNewline -Value ('z'*88)
go build -o $env:NEXT_FIXTURE_INNER_REJECT (Join-Path $wrapper 'main.go')
Native 'Build separately signed invalid managed fixture'
Copy-Item "$PSScriptRoot/legacy-setup-handoff_test.go.txt" (Join-Path $old 'legacy_setup_handoff_test.go')
Push-Location $old
try {
  go test -count=1 -v -run '^TestSignedBridgeBoundaries$' .
  Native 'Old transaction and independently authenticated Setup'
} finally { Pop-Location }

# This lane uses immutable original installers and their original embedded key.
# No network interception and no bridge-signing override. Download only known
# production bytes to runner fixtures; never publish or edit any release.
function PinnedAsset([string]$Tag,[string]$Name,[string]$SHA,[string]$Dest) {
  curl.exe -fsSL --proto '=https' --proto-redir '=https' --max-time 90 "https://github.com/hwigoat/Hwigoat-Rust/releases/download/$Tag/$Name" -o $Dest
  Native 'Read immutable original asset'
  if ((Get-FileHash -LiteralPath $Dest -Algorithm SHA256).Hash.ToLowerInvariant() -cne $SHA) {throw "Unexpected stock asset $Name"}
}
$local=Join-Path $root 'stock'
$stockProfile=Join-Path $local 'HwigoatRust'
$legacy=Join-Path $local 'HwigoatRustSetup'
$legacyExe=Join-Path $local 'Programs/Hwigoat Rust/Hwigoat Rust.exe'
$receipt=Join-Path $legacy 'installed-version.txt'
$session=Join-Path $stockProfile 'session.json'
$pending=Join-Path $legacy 'pending-update'
$stockSetup=Join-Path $root 'OriginalChristmas-Setup.exe'
$stockTag='v261211_1.2.6'
PinnedAsset $stockTag 'Hwigoat_Rust_Setup_v261211_1.2.6_x64.exe' 'e08576a95f278864821f94a48a7a65a3bbafc6797b10b8bee892280a40713e21' $stockSetup
function BrowserAt([string]$Path) {
  $end=[DateTime]::UtcNow.AddSeconds(75)
  do {
    $p=Get-Process -Name 'Hwigoat Rust' -ErrorAction SilentlyContinue | Where-Object { $_.Path -and $_.Path -ieq $Path -and $_.MainWindowHandle -ne 0 } | Select-Object -First 1
    if ($p) {return $p}
    Start-Sleep -Milliseconds 300
  } while ([DateTime]::UtcNow -lt $end)
  throw 'Expected original browser window did not appear'
}
function CloseNormally($p,[string]$phase) {
  if (!$p.Path -or $p.Path -ine $legacyExe) { throw "$phase did not identify the exact disposable stock browser" }
  if ($p.HasExited) { return }
  try { [void]$p.WaitForInputIdle(6000) } catch {}
  Write-Output "Closing immutable fixture browser normally: $phase"
  # A cold WebView can expose its HWND before its browser event loop/services
  # are ready. Retry only an ordinary close of this exact known process.
  Start-Sleep -Seconds 2
  for($i=0; $i -lt 4; $i++) {
    if ($p.HasExited) { return }
    $p.Refresh()
    if ($p.MainWindowHandle -ne 0) { [void]$p.CloseMainWindow() }
    if ($p.WaitForExit(17000)) { return }
  }
  throw "The exact disposable browser did not close normally: $phase"
}
$previous=$env:LOCALAPPDATA
try {
  New-Item -ItemType Directory -Path $stockProfile | Out-Null
  Set-Content -LiteralPath $session -Encoding utf8NoBOM -NoNewline -Value '{"auto_update":false,"tabs":[{"url":"http://127.0.0.1:1/stock","title":"Disposable stock"}],"bookmarks":[{"url":"https://example.org/stock","title":"Keep stock bookmark"}]}'
  $env:LOCALAPPDATA=$local
  $stdin=Join-Path $root 'installer-input.txt'
  Set-Content -LiteralPath $stdin -Value '' -Encoding ascii
  $job=Start-Process -FilePath $stockSetup -RedirectStandardInput $stdin -RedirectStandardOutput (Join-Path $root 'stock-setup.log') -RedirectStandardError (Join-Path $root 'stock-setup.err') -PassThru
  if (!$job.WaitForExit(130000) -or $job.ExitCode -ne 0) {
    Get-Content (Join-Path $root 'stock-setup.log') -Tail 70
    Get-Content (Join-Path $root 'stock-setup.err') -Tail 30
    throw 'Original Christmas setup failed'
  }
  $window=BrowserAt $legacyExe
  $pid126=$window.Id
  CloseNormally $window 'post-Christmas installation'
  if ((Get-Content $receipt -Raw).Trim() -cne '261211_1.2.6') {throw 'Expected authentic Christmas receipt'}
  if ($ProveSuccessor) {
    $recoveryBrowser=Join-Path $root 'Christmas-recovery-browser.exe'
    Copy-Item -LiteralPath $legacyExe -Destination $recoveryBrowser
    if ((Get-FileHash -LiteralPath $recoveryBrowser).Hash.ToLowerInvariant() -cne '739e1d9d9d3c9551209b0407773b4d479a82f33da15ef6403cd128b5fae24e53') {throw 'Bad original recovery browser fixture'}
  }
  $agent126=Join-Path $legacy 'update-agent-261211_1.2.6.exe'
  if ((Get-FileHash $agent126).Hash.ToLowerInvariant() -cne 'e08576a95f278864821f94a48a7a65a3bbafc6797b10b8bee892280a40713e21') {throw 'Original Christmas agent changed'}
  if (Test-Path $pending) {throw 'Unexpected preexisting stock pending update'}
  New-Item -ItemType Directory -Path $pending | Out-Null
  PinnedAsset 'v1.2.7' 'Hwigoat_Rust_Setup_v1.2.7_x64.exe' '492f8ffe64cba26909d09c8fee03fe861b622d4170c935e137b74ef3f5700e35' (Join-Path $pending 'Hwigoat_Rust_Setup_v1.2.7_x64.exe')
  PinnedAsset 'v1.2.7' 'update.json' '4c724e4a77cc3ffba58e4e42267acea2fdf2efbe4e63a5bd5869062a8e4169c3' (Join-Path $pending 'update.json')
  PinnedAsset 'v1.2.7' 'update.sig' 'b48a4d0ab11636cf0a862247be318ff94830b9ab2b77db3566cece0290277140' (Join-Path $pending 'update.sig')
  $old=Start-Process -FilePath $agent126 -ArgumentList @('--upgrade-restart',$pid126,'1.2.7','126-1') -PassThru
  if (!$old.WaitForExit(140000)) {throw 'Original signed update did not complete'}
  if ((Get-Content $receipt -Raw).Trim() -cne '1.2.7') {throw "Published v1.2.7 was not installed: $(Get-Content "$legacy/upgrade-last-error.txt" -Raw -ErrorAction SilentlyContinue)"}
  $window=BrowserAt $legacyExe
  $pid127=$window.Id
  CloseNormally $window 'post-authentic v1.2.7 iteration'
  $baseline=(Get-FileHash $legacyExe).Hash
  if ($FixedEntry -or $env:GITHUB_REF_NAME -ceq 'verify/next-131d-normal-shortcut-handoff') {
    # Independently exercise the unmodified shipped v1.2.7 selector through
    # its original installer-created shortcut, before introducing the bridge.
    $shell=New-Object -ComObject WScript.Shell
    $links=@(foreach($folder in @([Environment]::GetFolderPath('Programs'),[Environment]::GetFolderPath('Desktop')) | Select-Object -Unique) {
      if (!$folder) {continue}
      $candidate=Join-Path $folder 'Hwigoat Rust.lnk'
      if (!(Test-Path -LiteralPath $candidate -PathType Leaf)) {continue}
      $l=$shell.CreateShortcut($candidate)
      if ($l.TargetPath -ine $legacyExe -or $l.Arguments -or $l.WorkingDirectory -ine (Split-Path -Parent $legacyExe)) {
        throw 'Historic shortcut does not match the documented installed selector target'
      }
      $candidate
    })
    if (!$links.Count) {throw 'No genuine historic shortcut was provisioned'}
    $hashes=@($links | ForEach-Object {(Get-FileHash -LiteralPath $_ -Algorithm SHA256).Hash})
    Start-Process -FilePath $links[0]
    $stockViaLink=BrowserAt $legacyExe
    CloseNormally $stockViaLink 'untouched v1.2.7 via original icon'
    $pid127=$stockViaLink.Id
    if ((Get-Content $receipt -Raw).Trim() -cne '1.2.7' -or
        (Get-FileHash -LiteralPath $legacyExe).Hash -cne $baseline -or
        (Test-Path (Join-Path $local 'HwigoatTheNextUpdater')) -or
        (Compare-Object $hashes @($links | ForEach-Object {(Get-FileHash -LiteralPath $_ -Algorithm SHA256).Hash}))) {
      throw 'Read-only historic shortcut probe changed trusted installed version or links'
    }
    Write-Output 'PASS: exact shipped v1.2.7 in its stable lane opened normally from the immutable legacy shortcut, no managed install.'
  }
  $agent127=Join-Path $legacy 'update-agent-1.2.7.exe'
  if ((Get-FileHash $agent127).Hash.ToLowerInvariant() -cne '492f8ffe64cba26909d09c8fee03fe861b622d4170c935e137b74ef3f5700e35') {throw 'Wrong v1.2.7 updater bytes'}
  if (Test-Path $pending) {throw 'Expected cleared authentic pending slot'}
  New-Item -ItemType Directory -Path $pending | Out-Null
  Copy-Item "$env:NEXT_FIXTURE_OUT/*" $pending
  $bad=Start-Process -FilePath $agent127 -ArgumentList @('--upgrade-restart',$pid127,'1.2.8','127-1') -PassThru
  if (!$bad.WaitForExit(70000)) {throw 'Original launcher did not reject fixture signature'}
  $err=Get-Content "$legacy/upgrade-last-error.txt" -Raw
  if ($err -notmatch 'update signature invalid') {throw "Wrong stock refusal: $err"}
  $window=BrowserAt $legacyExe
  CloseNormally $window 'post-signature-rejection relaunch'
  if ((Get-Content $receipt -Raw).Trim() -cne '1.2.7' -or (Get-FileHash $legacyExe).Hash -cne $baseline) {throw 'Fixture altered original browser or receipt'}
  if (Test-Path (Join-Path $local 'HwigoatTheNextUpdater')) {throw 'Original publisher key accepted test-signed setup'}
  if ((Get-Content $session -Raw) -notmatch 'Keep stock bookmark') {throw 'Existing stock bookmark lost'}
  Write-Output 'PASS: exact Christmas updater accepted existing production-signed v1.2.7; exact v1.2.7 refused the test-signed new bridge and relaunched unmodified legacy browser.'
  if ($ProveSuccessor) {
    $checked=Join-Path $root 'stock-source-checkout'
    $maintenance=Join-Path $root 'maintenance'
    git worktree add --detach $checked $oldHash
    Native 'Open exact legacy source checkout'
    $package=Join-Path $root 'managed-setup-package'
    $packageBundle=Join-Path $package 'bundle'
    New-Item -ItemType Directory -Path $packageBundle -Force | Out-Null
    Copy-Item "$fixture/test-bundle-1.3.1d/*" $packageBundle
    $packagedSetup=Join-Path $package 'Hwigoat-Next-Setup.exe'
    if ($FixedEntry) {
      $worker=Join-Path $packageBundle 'worker.exe'
      $dispatcher=Join-Path $packageBundle 'dispatcher.exe'
      go build -ldflags "-X main.publisherKey=$pub" -o $worker ./next-update/launcher
      Native 'Build the reviewed fixed-entry worker fixture'
      $wd=(Get-FileHash -LiteralPath $worker -Algorithm SHA256).Hash.ToLowerInvariant()
      go build -ldflags "-X main.initialWorkerDigest=$wd" -o $dispatcher ./next-update/dispatcher
      Native 'Build the pinned fixed entry fixture'
      $dd=(Get-FileHash -LiteralPath $dispatcher -Algorithm SHA256).Hash.ToLowerInvariant()
      go build -ldflags "-X main.publisherKey=$pub -X main.fixedEntryDigest=$dd -X main.fixedWorkerDigest=$wd" -o $packagedSetup ./next-update/launcher
      Native 'Build the independently pinned legacy successor managed Setup fixture'
      $env:MAINTENANCE_FIXED_ENTRY_DIGEST=$dd
      $env:MAINTENANCE_FIXED_WORKER_DIGEST=$wd
    } else {
      Copy-Item -LiteralPath $setup -Destination $packagedSetup
    }
    $hash=(Get-FileHash -LiteralPath $packagedSetup).Hash.ToLowerInvariant()
    if ($LocalRecovery -eq 'embedded') {
      python legacy-maintenance/stage.py $checked $maintenance $package $hash
      Native 'Stage historic fixture variant'
      Copy-Item -LiteralPath $recoveryBrowser -Destination (Join-Path $maintenance 'christmas.bin')
      Copy-Item -LiteralPath $stockSetup -Destination (Join-Path $maintenance 'christmas-agent.bin')
    } else {
      $candidateSource='legacy-maintenance/stage_local_recovery.py'
      if ($Census) {$candidateSource='legacy-maintenance/stage_census.py'}
      Write-Output "Actual successor source for the native handoff fixture: $candidateSource"
      python $candidateSource $checked $maintenance $package $hash
      Native 'Stage actual local-only successor without embedding stock files'
      if ($LocalRecovery -eq 'absent') {
        # Disrupt only the exact stock agent in the stopped, disposable runner
        # installation. The separately installed original 1.2.7 agent remains.
        Move-Item -LiteralPath $agent126 -Destination (Join-Path $root 'not-in-local-install-old-agent.fixture')
      }
    }
    $env:MAINTENANCE_RECOVERY_CASE=$LocalRecovery
    $env:MAINTENANCE_STOCK_SETUP=$stockSetup
    $env:MAINTENANCE_STOCK_BROWSER=$recoveryBrowser
    PinnedAsset $stockTag 'Cargo.lock' '569a3853cab6aa0f7f8c96478012dd5a7e090b00d8dc18a0fe51ef65e5b48cdd' (Join-Path $maintenance 'project/Cargo.lock')
    Push-Location (Join-Path $maintenance 'project')
    try {
      cargo build --locked --release --target x86_64-pc-windows-msvc
      Native 'Build exact legacy maintenance browser'
      Copy-Item 'target/x86_64-pc-windows-msvc/release/hwigoat-rust.exe' (Join-Path $maintenance 'prebuilt.exe')
    } finally { Pop-Location }
    # The previous exact stock check proved the original key refuses a test signer.
    # The real maintenance candidate now runs through the reconstructed v1.2.7
    # transaction with its explicit fixture key only, never through stock trust.
    Copy-Item "$PSScriptRoot/legacy-maintenance-runtime_test.go.txt" (Join-Path $legacySources 'legacy_maintenance_runtime_test.go')
    $env:MAINTENANCE_FIXTURE_SOURCE=$maintenance
    $env:MAINTENANCE_FIXTURE_TEMP=$root
    Push-Location $legacySources
    try {
      go test -count=1 -v -run '^TestMaintenanceSuccessorRuntime$' .
      Native 'Install and verify real independently fixture-signed legacy maintenance'
    } finally { Pop-Location }
    python "$PSScriptRoot/verify-legacy-maintenance-native.py" $checked
    Native 'Exercise true installed legacy app UI and separately authenticated Setup'
  }
} finally { $env:LOCALAPPDATA=$previous }
exit 0
