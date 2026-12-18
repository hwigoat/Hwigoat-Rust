param([Parameter(Mandatory=$true)][ValidateSet('v1.0.3','v1.2.4','v261208_1.2.6b')][string]$Tag)
$ErrorActionPreference='Stop'
$PSNativeCommandUseErrorActionPreference=$false
function Native([string]$Label) { if($LASTEXITCODE -ne 0){ throw "$Label failed ($LASTEXITCODE)" } }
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
function PinnedAsset([string]$Tag,[string]$Name,[string]$SHA,[string]$Dest) {
  curl.exe -fsSL --proto '=https' --proto-redir '=https' --max-time 90 "https://github.com/hwigoat/Hwigoat-Rust/releases/download/$Tag/$Name" -o $Dest
  Native 'Read immutable original asset'
  if ((Get-FileHash -LiteralPath $Dest -Algorithm SHA256).Hash.ToLowerInvariant() -cne $SHA) {throw "Unexpected stock asset $Name"}
}

$inputs=@{
  'v1.0.3'=@('Hwigoat_Rust_Setup_v1.0.3_x64.exe','8111b5f68efa894758492577f72560bf2a801a1c6d20a8cb0afaa0a149e25255')
  'v1.1.2'=@('Hwigoat_Rust_Setup_v1.1.2_x64.exe','7298d41ad8b4d188ad3f656b6a2dcfde879bbfb4261d3f97b2d5630bd317392f')
  'v1.2.4'=@('Hwigoat_Rust_Setup_v1.2.4_x64.exe','d2e14f372027a7c06bf37f675aa6c5924ddf478f7e010c0f2d00061192ab4d63')
  'v1.2.6'=@('Hwigoat_Rust_Setup_v1.2.6_x64.exe','3027dba86464e7602ebf7a3c7539bd294585908321647689bb14897b8429bb75')
  'v261208_1.2.6b'=@('Hwigoat_Rust_Setup_v261208_1.2.6b_x64.exe','ff3a0a42ead084df1f9b2f547b15a1ef9ac2d953201e1e94a9b878a63de8c4ea')
  'v261211_1.2.6'=@('Hwigoat_Rust_Setup_v261211_1.2.6_x64.exe','e08576a95f278864821f94a48a7a65a3bbafc6797b10b8bee892280a40713e21')
}
$local=Join-Path $root 'local'
$roam=Join-Path $root 'roaming'
$legacy=Join-Path $local 'HwigoatRustSetup'
$legacyExe=Join-Path $local 'Programs/Hwigoat Rust/Hwigoat Rust.exe'
$receipt=Join-Path $legacy 'installed-version.txt'
$pending=Join-Path $legacy 'pending-update'
$profile=Join-Path $local 'HwigoatRust'
$session=Join-Path $profile 'session.json'
$setupStock=Join-Path $root ($inputs[$Tag][0])
PinnedAsset $Tag ($inputs[$Tag][0]) ($inputs[$Tag][1]) $setupStock
function BrowserAt([string]$Path) {
  $end=[DateTime]::UtcNow.AddSeconds(75)
  do {
    $p=Get-Process -Name 'Hwigoat Rust' -ErrorAction SilentlyContinue | Where-Object { $_.Path -and $_.Path -ieq $Path -and $_.MainWindowHandle -ne 0 } | Select-Object -First 1
    if ($p) {return $p}
    Start-Sleep -Milliseconds 300
  } while ([DateTime]::UtcNow -lt $end)
  throw 'Expected original browser window did not appear'
}
function CloseNormally($p) {
  if (!$p.CloseMainWindow() -or !$p.WaitForExit(45000)) {throw 'The exact disposable browser did not close normally'}
}


$oldLocal=$env:LOCALAPPDATA
$oldRoam=$env:APPDATA
$package=Join-Path $root 'managed-setup-package'
$packageBundle=Join-Path $package 'bundle'
New-Item -ItemType Directory -Path $packageBundle -Force | Out-Null
Copy-Item -LiteralPath $setup -Destination $package
Copy-Item "$fixture/test-bundle-1.3.1d/*" $packageBundle
$hash=(Get-FileHash -LiteralPath $setup).Hash.ToLowerInvariant()
$maint=Join-Path $root 'early-maintenance'
$checked=Join-Path $root 'source-checkout'
git worktree add --detach $checked $oldHash
Native 'Open exact stock generation source'
python legacy-maintenance/stage_early.py $checked $maint $package $hash
Native 'Stage exact independently verified early successor'
PinnedAsset 'v261211_1.2.6' 'Cargo.lock' '569a3853cab6aa0f7f8c96478012dd5a7e090b00d8dc18a0fe51ef65e5b48cdd' (Join-Path $maint 'project/Cargo.lock')
Push-Location (Join-Path $maint 'project')
try {
  cargo build --locked --release --target x86_64-pc-windows-msvc
  Native 'Build actual legacy successor browser'
  Copy-Item 'target/x86_64-pc-windows-msvc/release/hwigoat-rust.exe' (Join-Path $maint 'prebuilt.exe')
} finally { Pop-Location }
try {
  $env:LOCALAPPDATA=$local
  $env:APPDATA=$roam
  New-Item -ItemType Directory -Path @($profile,$roam) | Out-Null
  Set-Content -LiteralPath $session -Encoding utf8NoBOM -NoNewline -Value '{"auto_update":false,"tabs":[{"url":"http://127.0.0.1:1/cohort","title":"Disposable fixture"}],"bookmarks":[{"url":"https://example.org/stock","title":"Keep stock bookmark"}]}'
  $stdin=Join-Path $root 'stock-input.txt'
  Set-Content -LiteralPath $stdin -Value '' -Encoding ascii
  $job=Start-Process -FilePath $setupStock -RedirectStandardInput $stdin -RedirectStandardOutput (Join-Path $root 'early-stock.log') -RedirectStandardError (Join-Path $root 'early-stock.err') -PassThru
  if (!$job.WaitForExit(130000) -or $job.ExitCode -ne 0) {
    Get-Content (Join-Path $root 'early-stock.log') -Tail 50
    throw 'Actual early stock setup failed'
  }
  $win=BrowserAt $legacyExe
  CloseNormally $win
  $expected=(Get-Content -LiteralPath $receipt -Raw).Trim()
  if ($expected -cne $Tag.TrimStart('v')){throw 'Original installer receipt differs from the exact release ID'}
  if (Test-Path -LiteralPath $pending){throw 'Unexpected stock pending state'}
  Write-Output "EXACT_EARLY_STOCK $Tag $expected"
  Copy-Item "$PSScriptRoot/legacy-early-runtime_test.go.txt" (Join-Path $old 'early_runtime_test.go')
  $env:EARLY_REAL_STOCK_ID=$expected
  $env:MAINTENANCE_FIXTURE_SOURCE=$maint
  $env:MAINTENANCE_FIXTURE_TEMP=$root
  Push-Location $old
  try {
    go test -count=1 -v -run '^TestEarlyMaintenanceSuccessorRuntime$' .
    Native 'Exact source-equivalent transaction / independently signed actual successor'
  } finally { Pop-Location }
  Start-Process -FilePath $legacyExe
  $latest=BrowserAt $legacyExe
  CloseNormally $latest
  if ((Get-Content -LiteralPath $session -Raw) -notmatch 'Keep stock bookmark') {throw 'Original bookmark was not preserved after successor launch'}
  Write-Output 'ACTUAL EARLY SUCCESSOR browser launched and closed, old profile preserved; Next not automatically started'
} finally {
  $env:LOCALAPPDATA=$oldLocal
  $env:APPDATA=$oldRoam
}
exit 0
