param([string[]]$Tags=@(),[switch]$FixedEntry,[switch]$ProveManagedUI)
if ($ProveManagedUI -and !$FixedEntry) {throw 'The extra fleet UI lane requires the actual fixed package'}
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
if ($FixedEntry) {
  $worker=Join-Path $fixture 'worker.exe'
  $dispatcher=Join-Path $fixture 'dispatcher.exe'
  go build -ldflags "-X main.publisherKey=$pub" -o $worker ./next-update/launcher
  Native 'Build fixture-only fixed worker'
  $wd=(Get-FileHash -LiteralPath $worker -Algorithm SHA256).Hash.ToLowerInvariant()
  go build -ldflags "-X main.initialWorkerDigest=$wd" -o $dispatcher ./next-update/dispatcher
  Native 'Build fixture-only verified fixed entry'
  $dd=(Get-FileHash -LiteralPath $dispatcher -Algorithm SHA256).Hash.ToLowerInvariant()
  go build -ldflags "-X main.publisherKey=$pub -X main.fixedEntryDigest=$dd -X main.fixedWorkerDigest=$wd" -o $setup ./next-update/launcher
  $env:MAINTENANCE_FIXED_ENTRY_DIGEST=$dd
  $env:MAINTENANCE_FIXED_WORKER_DIGEST=$wd
} else {
  go build -ldflags "-X main.publisherKey=$pub" -o $setup ./next-update/launcher
}
Native 'Build native Setup fixture'
$catalog=@{
  'v1.2.7'=@('1.2.7','Hwigoat_Rust_Setup_v1.2.7_x64.exe','492f8ffe64cba26909d09c8fee03fe861b622d4170c935e137b74ef3f5700e35','4c724e4a77cc3ffba58e4e42267acea2fdf2efbe4e63a5bd5869062a8e4169c3','b48a4d0ab11636cf0a862247be318ff94830b9ab2b77db3566cece0290277140','stable')
  '261214_1.2.6'=@('261214_1.2.6','Hwigoat_Rust_Setup_v261214_1.2.6_x64.exe','58af4d2b055b5e1dcb1d3fa99834f46947afa2f0315d2cd116109f0568aba7db','f1e35d55f59915171436d6d49e65e7b54c4364b34396bb2bd5667efe782afde5','b6713471b9c0e716e18ea2bee2edc618ec8c200771894dcc8d7565489c589fd4','stable')
  'v261211_1.2.6'=@('261211_1.2.6','Hwigoat_Rust_Setup_v261211_1.2.6_x64.exe','e08576a95f278864821f94a48a7a65a3bbafc6797b10b8bee892280a40713e21','0ad0d1bac7e52428bb21b74d37d697ffdaa59a4be61ac4fd4551e47c86a6fb4c','af9ab70488345c052995199b26e88061fdbb9dbf99a94e8fac3c33fdb404827c','stable')
  '1.2.5d_pb'=@('1.2.5d_pb','Hwigoat_Rust_Setup_v1.2.5d_pb_x64.exe','90850329efd3cf8f824c9e92560d9f28d4fcd3316577772caa1634485f1e4893','44b7b94ec4e1d6c14a4865e875072363c0cbfa6440154f1b6b321865de37436a','fab2249fbcec9371d8a01d69cef902e16ce759b3b48ed7295757fd583e782266','prerelease')
  'v261209_1.2.6b'=@('261209_1.2.6b','Hwigoat_Rust_Setup_v261209_1.2.6b_x64.exe','90850329efd3cf8f824c9e92560d9f28d4fcd3316577772caa1634485f1e4893','45d4aee63cbdf51df00778af18530cd3557db47860581ca8f0ae8495f5e26dd6','3db96649952228d92089bdd80dc606af699f06fc4bd6641ad53da9e9b31f27ab','prerelease')
  'v1.2.6'=@('1.2.6','Hwigoat_Rust_Setup_v1.2.6_x64.exe','3027dba86464e7602ebf7a3c7539bd294585908321647689bb14897b8429bb75','fa36013e5274541cac6f139c5425b28d7734f532c9f9b34fa78b932a2e010125','f135775bf115d222bdad1b1af9e77062db11ccf51f8142af312be5d6749da670','prerelease')
  'v1.2.5'=@('1.2.5','Hwigoat_Rust_Setup_v1.2.5_x64.exe','70d31b103f30bf35dbaa8c5c6fd855a4e1fcc652518c8e324e8ef495732e8258','e27e48ca511c772dac9e94ab13afd1192ed04b5b6309f96d95d0016dc17a574a','b3b9c3eec154786193486b4316726fb71605cda52c8a6757deec969704e44afc','prerelease')
  'v261208_1.2.6b'=@('261208_1.2.6b','Hwigoat_Rust_Setup_v261208_1.2.6b_x64.exe','ff3a0a42ead084df1f9b2f547b15a1ef9ac2d953201e1e94a9b878a63de8c4ea','e355fd8a87c88156d71200ba4a774f5a35cd409f4b885d6084c37a3caaeec482','1cf1b29b1557f0e468937c968210123cd13d5e1372ef0e14ddcc1bc35b6f9433','prerelease')
  'v1.2.4'=@('1.2.4','Hwigoat_Rust_Setup_v1.2.4_x64.exe','d2e14f372027a7c06bf37f675aa6c5924ddf478f7e010c0f2d00061192ab4d63','15e143f149a427fb50ea00704b2ab7ca4a044ac677ce7c006fbb67114de1a5ed','7d7d98a96625d56c8b28fc8d694891e60e866fb358ec6797ef37f488d6da5052','prerelease')
  'v1.2.3'=@('1.2.3','Hwigoat_Rust_Setup_v1.2.3_x64.exe','c7e94ad8d74a9a88e7d74d834f07f10f01ddcba273476c72877c4399b7aa7ef3','2b84c35e96f1d7ce184e9d7f2e866f616eaa8c2f66d45610a207af96c6724d69','592c3b466267c75dd00e8c7b3aafc19031f9511cec0e9148862fe53876975ef3','prerelease')
  'v1.2.2'=@('1.2.2','Hwigoat_Rust_Setup_v1.2.2_x64.exe','0d658e142e19a0d0b3532f9aea3a8aaa76ef01ec2d3d99bb7d555ebfe833cc6e','f4eccd7a5e04b80931278c59cd23a2500d94df45e55037ae4bec72b2df0b206a','a01e8127779214ed1789ca19d1c601d10692d7df060e79535f8c33b905bd8446','prerelease')
  'v1.2.1'=@('1.2.1','Hwigoat_Rust_Setup_v1.2.1_x64.exe','e7f08d6e5b3c952c2261ca77d613a18847ab4fbfba62f03e60f613c10c98d3bd','da40bbdc5dd232b56d0a7bcd2fd21349cb7ecb333334ab6efd7edee90ecd27f4','774e9c60f8a0f864df5456a735bb6198d5a912997bb58f90c634fbd617474271','prerelease')
  'v1.2.0'=@('1.2.0','Hwigoat_Rust_Setup_v1.2.0_x64.exe','9ebda6e1c718493ad9f3c59256b44dd7a04e3987ae7f0550978454c4c9f267e3','33c0f0f37d5b31fc0c67d22029c1dc1d20f0ac7a6064b302e59930cf4307a103','677bac2b180f0bc77e25725f0204faff68cf05bc26744433e92919e43bb03820','prerelease')
  'v1.1.2'=@('1.1.2','Hwigoat_Rust_Setup_v1.1.2_x64.exe','7298d41ad8b4d188ad3f656b6a2dcfde879bbfb4261d3f97b2d5630bd317392f','9e34542bb3ad6192c217218b86c16a1e6395fc6b4f5f430d7f15421cbf6ebd1f','1852589eac41b71675a7ff7da7dcef84061d4b0ab7e7f26e53f27c24ab24f59a','prerelease')
  'v1.1.1'=@('1.1.1','Hwigoat_Rust_Setup_v1.1.1_x64.exe','74d6f039b51dfc791badf93255ab5ccc9f6914ff708a5660af4c408385b7439f','4793fb3c2ff97af338bb640775175d4141f79aa6a8d3317274b9a2713491f5bd','d2b29e1be6bf8243afbf93c34d9bfc1f5f9503e36cbbcbffe75f32993ff097dc','prerelease')
  'v1.1.0'=@('1.1.0','Hwigoat_Rust_Setup_v1.1.0_x64.exe','e503e8d7e61ef54ee896ae69f83387cfe079dab01709bf80d0a79bc9549b4170','537f8a809e48a36aa97e66320fb142810c7fe78d30150db847603dd2bc25c983','096ef94a8793f71c9c76de8b3bdc744180d202f3828ef7bf75823c827c0fd1ad','prerelease')
  'v1.0.8'=@('1.0.8','Hwigoat_Rust_Setup_v1.0.8_x64.exe','c200ee3f25b5ef9212efbc30d5969524f8e1626d332baf0947d82d930a25c4fa','760dc4a7dcbc252c0be2be4413365673335de57255e0fb5ce44143b8277e8906','33d0cfa4a57af50f06b226ac7856e0e8a34471c052aafb4bddcc22ac64d7e507','prerelease')
  'v1.0.7'=@('1.0.7','Hwigoat_Rust_Setup_v1.0.7_x64.exe','a14608a5a35cddaca1e377e7cefdb51e9f53350898bc1d4d3f0fad7162c52987','5aabb44cd8556fa2f0ddc66faa300d9b5bdfd571480b889fd526565b83d428b9','cf07f03043acbc0d4a2facdfea3065d7d39f334914b8afe8246836d730608ce4','prerelease')
  'v1.0.6'=@('1.0.6','Hwigoat_Rust_Setup_v1.0.6_x64.exe','0f8a4e89bbb9a2d2245f2fd33c61363181cd7dc53222e6a0f26939e4ed6f2145','f1ad7a7090fb3db7746528e2bc977ae34f59ce039f3a164264a1f4ddc6047579','ad051383b145e49014be4590089adad2b0d44f05a140e47745f7baf0a045c093','prerelease')
  'v1.0.5'=@('1.0.5','Hwigoat_Rust_Setup_v1.0.5_x64.exe','18c804fa29967e891d73e25d168fe9b4c560af41fabce2513f15e61841ab7783','8f513ea9a6885fe31a99bd3a70a00a94df5d28129430dd0b3376dab580267187','559532c5a23288459f3f8a109f93727e30ccf6fc28d0d656a2922360281694e2','prerelease')
  'v1.0.4'=@('1.0.4','Hwigoat_Rust_Setup_v1.0.4_x64.exe','ccdc3aa292778d11dd586c7618101a238869d92d7d428215a9ec461d19755080','682670aa8e40bfb97c273762b348a6118d934d026d978289d44afe0c503ce872','eac62c2f8f8a5676e66837df2ab5de2ff2d7a0d1d99b0bf3d90026805c713563','prerelease')
  'v1.0.3'=@('1.0.3','Hwigoat_Rust_Setup_v1.0.3_x64.exe','8111b5f68efa894758492577f72560bf2a801a1c6d20a8cb0afaa0a149e25255','21fe9436e1cc0450999caaa98280f6a3e5c25e0aa19b35243aa6fe4f192f3f49','1111e6869ee0045902ded068018c388c136729a59053e45344c88843653be098','prerelease')
}
function Exact([string]$T,[string]$N,[string]$SHA,[string]$D){
  curl.exe -fsSL --proto '=https' --proto-redir '=https' --max-time 90 "https://github.com/hwigoat/Hwigoat-Rust/releases/download/$T/$N" -o $D
  if ($LASTEXITCODE -ne 0 -or (Get-FileHash -LiteralPath $D).Hash.ToLowerInvariant() -cne $SHA){throw "Public bytes changed or unavailable: $T/$N"}
}
function WaitBrowser {
  $end=[DateTime]::UtcNow.AddSeconds(80)
  do{
    $w=Get-Process -Name 'Hwigoat Rust' -ErrorAction SilentlyContinue | Where-Object {$_.Path -and $_.Path -ieq $browser -and $_.MainWindowHandle -ne 0} | Select-Object -First 1
    if ($w){return $w}
    Start-Sleep -Milliseconds 300
  }while([DateTime]::UtcNow -lt $end)
  throw 'Native stock window did not open'
}
function CloseUsed($w) {
  if(!$w.CloseMainWindow() -or !$w.WaitForExit(55000)){throw 'Native stock did not close normally'}
}
function InstallStock([string]$T){
  $r=$catalog[$T]
  $setup=Join-Path $root ($r[1])
  Exact $T ($r[1]) ($r[2]) $setup
  $empty=Join-Path $root 'empty.txt'
  Set-Content -LiteralPath $empty -Encoding ascii -Value ''
  $pr=Start-Process -FilePath $setup -RedirectStandardInput $empty -RedirectStandardOutput (Join-Path $root 'stock.log') -RedirectStandardError (Join-Path $root 'stock.err') -PassThru
  if(!$pr.WaitForExit(150000) -or $pr.ExitCode -ne 0){
    Get-Content (Join-Path $root 'stock.log') -Tail 40 -ErrorAction SilentlyContinue
    throw "COHORT_UNKNOWN $T original installer did not complete; not eligible on evidence"
  }
  return (WaitBrowser)
}
$oldLocal=$env:LOCALAPPDATA
$oldRoam=$env:APPDATA
$package=Join-Path $root 'managed-setup-package'
$packageBundle=Join-Path $package 'bundle'
New-Item -ItemType Directory -Path $packageBundle -Force | Out-Null
Copy-Item -LiteralPath $setup -Destination $package
Copy-Item "$fixture/test-bundle-1.3.1d/*" $packageBundle
if ($FixedEntry) {
  Copy-Item -LiteralPath @($worker,$dispatcher) -Destination $packageBundle
}
$hash=(Get-FileHash -LiteralPath $setup).Hash.ToLowerInvariant()
$maint=Join-Path $root 'early-maintenance'
$checked=Join-Path $root 'source-checkout'
git worktree add --detach $checked $oldHash
Native 'Open exact stock generation source'
python legacy-maintenance/stage_census.py $checked $maint $package $hash
Native 'Stage exact independently verified early successor'
Exact 'v261211_1.2.6' 'Cargo.lock' '569a3853cab6aa0f7f8c96478012dd5a7e090b00d8dc18a0fe51ef65e5b48cdd' (Join-Path $maint 'project/Cargo.lock')
Push-Location (Join-Path $maint 'project')
try {
  cargo build --locked --release --target x86_64-pc-windows-msvc
  Native 'Build actual legacy successor browser'
  Copy-Item 'target/x86_64-pc-windows-msvc/release/hwigoat-rust.exe' (Join-Path $maint 'prebuilt.exe')
} finally { Pop-Location }

Copy-Item "$PSScriptRoot/legacy-census-runtime_test.go.txt" (Join-Path $old 'legacy_census_runtime_test.go')
$offer=Join-Path $root 'shared-fixture-offer'
New-Item -ItemType Directory -Path $offer | Out-Null
$env:MAINTENANCE_FIXTURE_SOURCE=$maint
$env:MAINTENANCE_FIXTURE_TEMP=$offer
Push-Location $old
try{
  go test -count=1 -v -run '^TestBuildCensusSuccessorFixture$' .
  Native 'Build one shared ephemeral signed fixture package'
}finally{Pop-Location}
function Try-Cohort([string]$Tag){
if (!$catalog.ContainsKey($Tag)) {throw 'Tag not in the independent public census'}
$e=$catalog[$Tag]
$root=Join-Path $env:RUNNER_TEMP ('census-upgrade-'+[Guid]::NewGuid().ToString('n'))
$drive=[IO.DriveInfo]::new([IO.Path]::GetPathRoot($root))
$free=$drive.AvailableFreeSpace
if($free -lt 1GB) {throw "COHORT_INSUFFICIENT_RUNNER_SPACE $Tag $free"}
$local=Join-Path $root 'local'
$profile=Join-Path $local 'HwigoatRust'
$legacy=Join-Path $local 'HwigoatRustSetup'
$browser=Join-Path $local 'Programs/Hwigoat Rust/Hwigoat Rust.exe'
$receipt=Join-Path $legacy 'installed-version.txt'
$session=Join-Path $profile 'session.json'
$roam=Join-Path $root 'roaming'
New-Item -ItemType Directory -Path @($profile,$roam) -Force | Out-Null
try{
  $env:LOCALAPPDATA=$local
  $env:APPDATA=$roam
  Set-Content -LiteralPath $session -Encoding utf8NoBOM -NoNewline -Value '{"auto_update":false,"tabs":[{"url":"http://127.0.0.1:1/cohort","title":"Disposable fixture"}],"bookmarks":[{"url":"https://example.org/stock","title":"Keep stock bookmark"}]}'
  $delivery='original-installer'
  if ($Tag -in @('v1.2.7','261214_1.2.6')){
    # These published bridge installers require a verified staged delivery,
    # not a direct manual start. Never forge the predecessor or target receipt.
    $prior=InstallStock 'v261211_1.2.6'
    $oldPid=$prior.Id
    CloseUsed $prior
    if((Get-Content -LiteralPath $receipt -Raw).Trim() -cne '261211_1.2.6'){throw 'Wrong original Christmas install'}
    $stockAgentExe=Join-Path $legacy 'update-agent-261211_1.2.6.exe'
    if((Get-FileHash -LiteralPath $stockAgentExe).Hash.ToLowerInvariant() -cne $catalog['v261211_1.2.6'][2]){throw 'Wrong original Christmas updater'}
    $pending=Join-Path $legacy 'pending-update'
    if(Test-Path $pending){throw 'Unexpected original pending'}
    New-Item -ItemType Directory -Path $pending | Out-Null
    Exact $Tag ($e[1]) ($e[2]) (Join-Path $pending ($e[1]))
    Exact $Tag 'update.json' ($e[3]) (Join-Path $pending 'update.json')
    Exact $Tag 'update.sig' ($e[4]) (Join-Path $pending 'update.sig')
    $apply=Start-Process -FilePath $stockAgentExe -ArgumentList @('--upgrade-restart',"$oldPid",($e[0]),'127-99') -PassThru
    if(!$apply.WaitForExit(150000)){throw "COHORT_UNKNOWN $Tag authentic signed delivery did not complete"}
    $w=WaitBrowser
    $stockPid=$w.Id
    CloseUsed $w
    $delivery='stock-christmas-signed-delivery'
  } else {
    $w=InstallStock $Tag
    $stockPid=$w.Id
    CloseUsed $w
  }

  $expected=(Get-Content -LiteralPath $receipt -Raw).Trim()
  if($expected -cne $e[0] -and !($Tag -ceq '1.2.5d_pb' -and $expected -ceq '261209_1.2.6b')){throw 'No authentic expected stock receipt'}
  $agent=Join-Path $legacy "update-agent-$expected.exe"
  if((Get-FileHash -LiteralPath $agent).Hash.ToLowerInvariant() -cne $e[2]){throw 'Original installed updater changed'}
  Write-Output "CENSUS_REAL_START $Tag receipt=$expected delivery=$delivery freeBytes=$free"
  $env:EARLY_REAL_STOCK_ID=$expected
  $env:STOCK_CLOSED_BROWSER_PID="$stockPid"
  Push-Location $old
  try {
    go test -count=1 -v -run '^TestEarlyMaintenanceSuccessorRuntime$' .
    Native 'Exercise verified old source and actual fixture-signed successor'
  } finally { Pop-Location }
  Start-Process -FilePath $browser
  $new=WaitBrowser
  CloseUsed $new
  if ((Get-Content -LiteralPath $session -Raw) -notmatch 'Keep stock bookmark') {throw 'Original bookmark was not preserved after successor launch'}
  Write-Output "CENSUS_FIXTURE_SUCCESS $Tag $expected -> 1.2.8 real browser launch/close, profile preserved"
  if ($ProveManagedUI) {
    # Per-cohort isolation, still using exactly its installer-created icon.
    # Existing recovery-present/absent runs are separate; this fixture does
    # not claim clean recovery pairs for all installs.
    $env:MAINTENANCE_RECOVERY_CASE='unmeasured'
    $env:MAINTENANCE_FLEET_NATIVE='1'
    python "$PSScriptRoot/verify-legacy-maintenance-native.py" $checked
    Native "Exercise real $Tag shortcut through approved fixed managed handoff"
    Write-Output "CENSUS_FIXED_NATIVE_SUCCESS $Tag $expected -> 1.2.8 -> 1.3.1d verified fixed-entry native launch"
  }
} finally {
  $env:LOCALAPPDATA=$oldLocal
  $env:APPDATA=$oldRoam
}
}
if (!$Tags.Count){$Tags=@($catalog.Keys | Sort-Object)}
$failed=@()
foreach($t in $Tags){
  try { Try-Cohort $t }
  catch {
    $failed+= $t
    Write-Output "CENSUS_FIXTURE_UNCOVERED $t $($_.Exception.Message)"
    # Continue only if no fixture browser remains; never force-close to pass.
    if (Get-Process -Name 'Hwigoat Rust' -ErrorAction SilentlyContinue) {
      throw 'One fixture left a native window open; later cohorts cannot share this runner'
    }
  }
}
if($failed.Count){throw ("Uncovered exact migration cases: "+($failed -join ', '))}
exit 0
