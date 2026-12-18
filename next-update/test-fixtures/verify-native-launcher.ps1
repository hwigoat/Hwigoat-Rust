$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$repo = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$work = Join-Path $env:RUNNER_TEMP ([Guid]::NewGuid().ToString('n'))
$base = Join-Path $work 'build-c'
$dest = Join-Path $work 'build-d'
$cache = Join-Path $work 'localappdata'
New-Item -ItemType Directory -Path @($work,$base,$dest,$cache) | Out-Null
$runningLauncher = $null
$runningBrowser = $null
$oldLocalAppData = $env:LOCALAPPDATA
function Assert-Native([string]$Label) {
  if ($LASTEXITCODE -ne 0) { throw "$Label failed with exit code $LASTEXITCODE" }
}
# Use only isolated fixture processes and address their own native dialog
# HWNDs. No installed app, other desktop window, or Windows setting is touched.
Add-Type -TypeDefinition @'
using System;
using System.Text;
using System.Runtime.InteropServices;
public static class SetupDialogs {
  private delegate bool Callback(IntPtr hwnd, IntPtr param);
  [DllImport("user32.dll")] private static extern bool EnumWindows(Callback cb, IntPtr param);
  [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(IntPtr hwnd, out uint pid);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] private static extern int GetClassName(IntPtr hwnd, StringBuilder s, int max);
  [DllImport("user32.dll")] private static extern bool IsWindowVisible(IntPtr hwnd);
  [DllImport("user32.dll")] private static extern IntPtr SendMessage(IntPtr hwnd, uint msg, IntPtr w, IntPtr l);
  [DllImport("user32.dll")] private static extern IntPtr GetDlgItem(IntPtr hwnd, int id);
  [DllImport("user32.dll")] private static extern bool PostMessage(IntPtr hwnd, uint msg, IntPtr w, IntPtr l);
  public static IntPtr Find(uint pid) {
    IntPtr result=IntPtr.Zero;
    EnumWindows((h, p) => {
      uint owner;
      GetWindowThreadProcessId(h, out owner);
      if (owner==pid && IsWindowVisible(h)) {
        var cls = new StringBuilder(32);
        if (GetClassName(h, cls, cls.Capacity)>0 && cls.ToString()=="#32770") {
          result=h; return false;
        }
      }
      return true;
    }, IntPtr.Zero);
    return result;
  }
  public static int DefaultButton(IntPtr hwnd) {
    long got=SendMessage(hwnd, 0x400, IntPtr.Zero, IntPtr.Zero).ToInt64();
    return ((got >> 16) & 0xffff)==0x534b ? (int)(got & 0xffff) : -1;
  }
  public static bool Reply(IntPtr hwnd, int id) {
    return PostMessage(hwnd, 0x0111, (IntPtr)id, GetDlgItem(hwnd,id));
  }
}
'@

function Start-SetupDialog([string] $Label,[string] $Arguments) {
  $log = Join-Path $work ([Guid]::NewGuid().ToString('n'))
  Write-Host "Waiting for native dialog: $Label"
  $p = Start-Process -FilePath $helper -ArgumentList $Arguments -PassThru -RedirectStandardOutput "$log.out" -RedirectStandardError "$log.err"
  return [pscustomobject]@{Process=$p;Label=$Label;Log=$log}
}

function Start-PackagedDialog([string] $Label,[string] $Path) {
  $log = Join-Path $work ([Guid]::NewGuid().ToString('n'))
  Write-Host "Waiting for native dialog: $Label"
  if ([IO.Path]::GetExtension($Path) -ieq '.lnk') {
    $proc = Start-Process -FilePath $Path -PassThru
  } else {
    $proc = Start-Process -FilePath $Path -PassThru -RedirectStandardOutput "$log.out" -RedirectStandardError "$log.err"
  }
  return [pscustomobject]@{Process=$proc;Label=$Label;Log=$log}
}

function Complete-SetupDialog($Action, [int] $Choice, [int] $ShowTimeoutSeconds = 18) {
  $Process = $Action.Process
  $watch=[System.Diagnostics.Stopwatch]::StartNew()
  try {
    do {
      Start-Sleep -Milliseconds 100
      $Process.Refresh()
      if ($Process.HasExited) { throw "$($Action.Label): exited $($Process.ExitCode) before opening its native dialog" }
      $dialog = [SetupDialogs]::Find([uint32]$Process.Id)
    } while ($dialog -eq [IntPtr]::Zero -and $watch.Elapsed.TotalSeconds -lt $ShowTimeoutSeconds)
    if ($dialog -eq [IntPtr]::Zero) { throw "$($Action.Label): no native choice within ${ShowTimeoutSeconds}s" }
    if ([SetupDialogs]::DefaultButton($dialog) -ne 7) { throw "$($Action.Label): No was not default" }
    if (![SetupDialogs]::Reply($dialog,$Choice)) { throw "$($Action.Label): could not answer isolated native picker" }
    # Explicit recovery can perform another browser readiness probe (65s).
    if (!$Process.WaitForExit(90000) -or $Process.ExitCode -ne 0) { throw "$($Action.Label): action failed after choice" }
  } finally {
    # Any native probe has already had time to report its own timeout.
    if (!$Process.HasExited) { Stop-Process -Id $Process.Id -Force -ErrorAction SilentlyContinue }
    foreach ($f in @("$($Action.Log).out", "$($Action.Log).err")) {
      if (Test-Path -LiteralPath $f) { Get-Content -LiteralPath $f | Write-Output }
    }
  }
}

function Expect-Version([string]$Version) {
  $actual = @(& $helper --status)
  Assert-Native 'Read verified active version'
  if ($actual.Count -ne 1 -or $actual[0] -cne $Version) { throw "Expected active version $Version, got $actual" }
}
function Expect-LastClose([string]$Tag,[string]$Bundle) {
  $response = (& $helper --apply $Tag $Bundle 2>&1 | Out-String)
  if ($LASTEXITCODE -eq 0 -or $response -notmatch 'activation needs the last browser window to close') {
    throw "Last-close guard was not proven: $response"
  }
  Write-Output 'Live browser prevented activation.'
}

try {
  Push-Location (Join-Path $repo 'browser')
  try {
    cargo test --locked --features next-webview2
    Assert-Native 'Exact 1.3.1d Browser tests'
    cargo build --locked --release --features next-webview2
    Assert-Native 'Exact 1.3.1d Browser build'
    Copy-Item 'target/release/hwigoat-rust.exe' (Join-Path $dest 'hwigoat-rust.exe')
    # A separately generated launcher-compatible predecessor fixture. It is
    # not represented as the published 1.3.1c artifact.
    $raw = Get-Content 'src/main.rs' -Raw
    if (!$raw.Contains('const RELEASE_DISPLAY: &str = "1.3.1d";')) { throw 'Unexpected release display in candidate' }
    $raw.Replace('const RELEASE_DISPLAY: &str = "1.3.1d";','const RELEASE_DISPLAY: &str = "1.3.1c";') | Set-Content 'src/main.rs' -Encoding utf8NoBOM
    foreach ($p in @('Cargo.toml','Cargo.lock')) {
      $raw = Get-Content $p -Raw
      if (!$raw.Contains('version = "1.3.1-d"')) { throw "Unexpected internal version in $p" }
      $raw.Replace('version = "1.3.1-d"','version = "1.3.1-c"') | Set-Content $p -Encoding utf8NoBOM
    }
    cargo build --locked --release --features next-webview2
    Assert-Native 'Launcher-compatible predecessor fixture build'
    Copy-Item 'target/release/hwigoat-rust.exe' (Join-Path $base 'hwigoat-rust.exe')
  } finally { Pop-Location }

  Push-Location $repo
  try {
    $pub = (go run ./next-update/test-fixtures/sign-local.go '1.3.1c' (Join-Path $base 'hwigoat-rust.exe') '1.3.1d' (Join-Path $dest 'hwigoat-rust.exe'))
    Assert-Native 'Sign ephemeral local fixtures'
    if ($pub -notmatch '^[A-Za-z0-9+/]{43}=$') { throw 'Unexpected ephemeral public key format' }
    $helper = Join-Path $work 'hwigoat-next-launcher.exe'
    go build -ldflags "-X main.publisherKey=$pub" -o $helper ./next-update/launcher
    Assert-Native 'Build actual launcher command'
  } finally { Pop-Location }

  $env:LOCALAPPDATA = $cache
  $browserProfile = Join-Path $cache 'HwigoatTheNext131WebView2'
  New-Item -ItemType Directory -Path $browserProfile | Out-Null
  $session = Join-Path $browserProfile 'session.json'
  $sentinel = '{"tabs":[{"url":"http://127.0.0.1:1/isolated","title":"Normal-profile fixture"}],"bookmarks":[{"url":"https://example.com/kept","title":"Preserved bookmark"}],"active":0}'
  Set-Content -LiteralPath $session -Value $sentinel -Encoding utf8NoBOM
  $hashBefore = (Get-FileHash -LiteralPath $session -Algorithm SHA256).Hash
  $bundleC = Join-Path $base 'test-bundle-1.3.1c'
  $bundleD = Join-Path $dest 'test-bundle-1.3.1d'
  # Invalid tag/bundle must fail before any visible confirmation or policy.
  $bad = Start-Process -FilePath $helper -ArgumentList "--setup-ui 1.3.1d `"$bundleC`"" -PassThru
  try {
    if (!$bad.WaitForExit(10000) -or $bad.ExitCode -eq 0) { throw 'Mismatched setup was not immediately rejected' }
  } finally {
    if (!$bad.HasExited) { Stop-Process -Id $bad.Id -Force -ErrorAction SilentlyContinue }
  }
  $setup = Start-SetupDialog '1.3.1c first-run updates policy' "--setup-ui 1.3.1c `"$bundleC`""
  Complete-SetupDialog $setup 7 100
  if (Get-Process -Name 'hwigoat-rust' -ErrorAction SilentlyContinue | Where-Object { $_.Path -and $_.Path.StartsWith((Join-Path $cache 'HwigoatTheNextUpdater'),[StringComparison]::OrdinalIgnoreCase) }) { throw 'Setup left a real browser running' }
  Write-Output 'Authenticated setup opened a native Korean choice, default No, and did not launch the normal browser.'
  Expect-Version '1.3.1c'
  $policy = (& $helper --auto-updates | Out-String).Trim()
  Assert-Native 'Read first-run update policy'
  if ($policy -cne 'Automatic updates: off') { throw "Fresh verify install was not default-off: $policy" }
  $prefs = Start-SetupDialog 'installed update setting' '--update-settings-ui'
  Complete-SetupDialog $prefs 6
  if ((& $helper --auto-updates | Out-String).Trim() -cne 'Automatic updates: required-after-close') { throw 'Explicit policy did not persist' }
  $prefs = Start-SetupDialog 'installed update setting' '--update-settings-ui'
  Complete-SetupDialog $prefs 7
  if ((& $helper --auto-updates | Out-String).Trim() -cne 'Automatic updates: off') { throw 'Automatic updates were not disabled' }
  Write-Output 'Verified default-off and explicit enable/disable; the native browser fixture remains offline.'
  if ((Get-FileHash -LiteralPath $session -Algorithm SHA256).Hash -cne $hashBefore) { throw 'Install readiness changed the normal profile' }

  $runningLauncher = Start-Process -FilePath $helper -ArgumentList '--launch' -PassThru
  $watch = [System.Diagnostics.Stopwatch]::StartNew()
  $slotRoot = Join-Path $cache 'HwigoatTheNextUpdater'
  do {
    Start-Sleep -Milliseconds 250
    $runningLauncher.Refresh()
    if ($runningLauncher.HasExited) { throw 'Normal launcher exited before opening a browser' }
    $runningBrowser = Get-Process -Name 'hwigoat-rust' -ErrorAction SilentlyContinue |
      Where-Object { $_.Path -and $_.Path.StartsWith($slotRoot,[StringComparison]::OrdinalIgnoreCase) -and $_.MainWindowHandle -ne 0 } |
      Select-Object -First 1
  } while (!$runningBrowser -and $watch.Elapsed.TotalSeconds -lt 35)
  if (!$runningBrowser) { throw 'Normal managed browser did not have a native window' }
  Expect-LastClose '1.3.1d' $bundleD

  # Simulate crash of the companion only. The browser itself must still
  # hold its independent share-mode lease while its window is alive.
  Stop-Process -Id $runningLauncher.Id -Force
  if (!$runningLauncher.WaitForExit(5000)) { throw 'Disposable launcher did not exit' }
  $runningBrowser.Refresh()
  if ($runningBrowser.HasExited) { throw 'Normal browser unexpectedly quit with disposable companion' }
  Expect-LastClose '1.3.1d' $bundleD
  if (!$runningBrowser.CloseMainWindow() -or !$runningBrowser.WaitForExit(25000)) { throw 'Normal browser did not close cleanly' }
  Write-Output 'Normal browser independent last-close lease verified after companion termination.'

  $hashAfterClose = (Get-FileHash -LiteralPath $session -Algorithm SHA256).Hash
  $saved = Get-Content $session -Raw
  if ($saved -notmatch 'Preserved bookmark') { throw 'Normal-profile bookmark missing' }
  & $helper --apply 1.3.1d $bundleD
  Assert-Native 'Activate verified 1.3.1d after last close'
  Expect-Version '1.3.1d'
  if ((Get-FileHash -LiteralPath $session -Algorithm SHA256).Hash -cne $hashAfterClose) { throw 'Activation readiness changed the normal profile' }
  $recover = Start-SetupDialog 'installed recovery choice' '--recovery-ui'
  Complete-SetupDialog $recover 7
  Expect-Version '1.3.1d'
  $recover = Start-SetupDialog 'installed recovery choice' '--recovery-ui'
  Complete-SetupDialog $recover 6
  Write-Output 'Native recovery dialog defaulted to No; explicit Yes recovered the prior signed slot.'
  Expect-Version '1.3.1c'
  if ((Get-FileHash -LiteralPath $session -Algorithm SHA256).Hash -cne $hashAfterClose) { throw 'Recovery readiness changed the normal profile' }
  $replay = (& $helper --apply '1.3.1d' $bundleD 2>&1 | Out-String)
  if ($LASTEXITCODE -eq 0 -or $replay -notmatch 'old or replayed') { throw "Recovery permitted bypass of update high-water: $replay" }
  Write-Output 'PASS: launcher-compatible 1.3.1c -> native 1.3.1d -> explicit 1.3.1c recovery; replay blocked; normal profile preserved.'
  # First-install legacy import is genuinely separate from old update state.
  $legacyCache = Join-Path $work 'localappdata-legacy'
  $source = Join-Path $legacyCache 'HwigoatRust'
  $oldSetup = Join-Path $legacyCache 'HwigoatRustSetup'
  New-Item -ItemType Directory -Path @($legacyCache,$source,$oldSetup) | Out-Null
  $oldSession = Join-Path $source 'session.json'
  $oldReceipt = Join-Path $oldSetup 'installed-version.txt'
  $oldData = '{"tabs":[{"url":"http://127.0.0.1:1/migrate","title":"Keep legacy tab"}],"bookmarks":[{"url":"https://example.com/legacy","title":"Keep legacy bookmark"}],"history":[{"url":"https://example.com/private-history","title":"Do not import"}],"auto_update":true}'
  Set-Content -LiteralPath $oldSession -Value $oldData -Encoding utf8NoBOM
  Set-Content -LiteralPath $oldReceipt -Value '1.2.7' -NoNewline -Encoding utf8NoBOM
  $legacyHash = (Get-FileHash -LiteralPath $oldSession).Hash
  $receiptHash = (Get-FileHash -LiteralPath $oldReceipt).Hash
  $env:LOCALAPPDATA = $legacyCache
  $legacyBundle = Join-Path $dest 'test-bundle-1.3.1d'
  $setup = Start-SetupDialog '1.3.1d first-run updates policy' "--setup-ui 1.3.1d `"$legacyBundle`""
  Complete-SetupDialog $setup 7 100
  Expect-Version '1.3.1d'
  $migrated = Join-Path $legacyCache 'HwigoatTheNext131WebView2\session.json'
  $import = Start-SetupDialog 'legacy profile import choice' '--import-legacy-ui'
  Complete-SetupDialog $import 7
  if (Test-Path $migrated) { throw 'Declining import changed the Next profile' }
  $import = Start-SetupDialog 'legacy profile import choice' '--import-legacy-ui'
  Complete-SetupDialog $import 6
  $imported = Get-Content -LiteralPath $migrated -Raw | ConvertFrom-Json
  if ($imported.tabs[0].title -cne 'Keep legacy tab' -or $imported.bookmarks[0].title -cne 'Keep legacy bookmark' -or $imported.history.Count -ne 0 -or $imported.auto_update) { throw 'Imported unexpected legacy metadata or failed to retain selected settings' }
  $nextHash = (Get-FileHash -LiteralPath $migrated).Hash
  $repeat = Start-Process -FilePath $helper -ArgumentList '--import-legacy-ui' -PassThru
  try {
    if (!$repeat.WaitForExit(10000) -or $repeat.ExitCode -eq 0) { throw 'Repeated import was not rejected' }
  } finally {
    if (!$repeat.HasExited) { Stop-Process -Id $repeat.Id -Force -ErrorAction SilentlyContinue }
  }
  if ((Get-FileHash -LiteralPath $migrated).Hash -cne $nextHash -or (Get-FileHash -LiteralPath $oldSession).Hash -cne $legacyHash -or (Get-FileHash -LiteralPath $oldReceipt).Hash -cne $receiptHash) { throw 'Unexpected legacy receipt/profile or existing Next profile mutation' }
  Write-Output 'PASS: authentic launcher entry point signed test 1.3.1d, explicit legacy import default No, allowlisted import, repeat rejection and old receipt/profile unchanged.'

  # Unpack and run the exact Setup ZIP entrypoint under a disposable second profile.
  # Programs uses the disposable GitHub-hosted VM's new, specifically owned folder.
  $apps = Join-Path ([Environment]::GetFolderPath('Programs')) 'Hwigoat Browser (The Next)'
  if (Test-Path -LiteralPath $apps) { throw 'Fixture refuses to reuse existing Programs links' }
  $layout = Join-Path $work 'setup-layout'
  $extracted = Join-Path $work 'setup-extracted'
  New-Item -ItemType Directory -Path $layout | Out-Null
  Copy-Item -LiteralPath $bundleD -Destination (Join-Path $layout 'bundle') -Recurse
  Copy-Item -LiteralPath $helper -Destination (Join-Path $layout 'Hwigoat-Next-Setup.exe')
  $fixtureZip = Join-Path $work 'Hwigoat-Next-1.3.1d-TEST-ONLY-Setup.zip'
  Compress-Archive -Path (Join-Path $layout '*') -DestinationPath $fixtureZip
  Expand-Archive -LiteralPath $fixtureZip -DestinationPath $extracted
  $setupExe = Join-Path $extracted 'Hwigoat-Next-Setup.exe'
  $packageCache = Join-Path $work 'package-user'
  New-Item -ItemType Directory -Path $packageCache | Out-Null
  $env:LOCALAPPDATA = $packageCache
  $testManifest = Join-Path $extracted 'bundle/next-webview2-update.json'
  $originalManifest = [IO.File]::ReadAllBytes($testManifest)
  try {
    [IO.File]::AppendAllText($testManifest,' ')
    $invalidPackage = Start-Process -FilePath $setupExe -ArgumentList '--setup-package' -Wait -PassThru
    if ($invalidPackage.ExitCode -eq 0 -or (Test-Path -LiteralPath $apps)) { throw 'Tampered Setup attempted to create links' }
    [IO.File]::WriteAllBytes($testManifest,$originalManifest)
    $packed = Start-PackagedDialog 'extracted Setup first-run choice' $setupExe
    Complete-SetupDialog $packed 7 100
    $ws = New-Object -ComObject WScript.Shell
    $target = $null
    $mapping = [ordered]@{
      'Hwigoat Browser.lnk'='--launch'
      'Update settings.lnk'='--update-settings-ui'
      'Import previous data.lnk'='--import-legacy-menu'
      'Version recovery.lnk'='--recovery-ui'
    }
    foreach ($link in $mapping.Keys) {
      $linkPath = Join-Path $apps $link
      if (!(Test-Path -LiteralPath $linkPath)) { throw "Missing Programs link $link" }
      $shortcut = $ws.CreateShortcut($linkPath)
      if ($shortcut.Arguments -cne $mapping[$link] -or !$shortcut.TargetPath.StartsWith((Join-Path $packageCache 'HwigoatTheNextUpdater\launcher'),[StringComparison]::OrdinalIgnoreCase)) {
        throw "Invalid installed target for $link"
      }
      if (!(Test-Path -LiteralPath $shortcut.TargetPath)) { throw "Missing durable helper for $link" }
      $target = $shortcut.TargetPath
    }
    $zipSetupHash = (Get-FileHash -LiteralPath $setupExe -Algorithm SHA256).Hash
    if ((Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash -ne $zipSetupHash) { throw 'Durable helper changed from Setup executable' }
    if ((& $target --status | Out-String).Trim() -cne '1.3.1d') { throw 'Installed verified browser is not 1.3.1d' }
    if ((& $target --auto-updates | Out-String).Trim() -cne 'Automatic updates: off') { throw 'Packaged duplicate must remain opt-in' }
    $oldDataDir = Join-Path $packageCache 'HwigoatRust'
    New-Item -ItemType Directory -Path $oldDataDir | Out-Null
    $oldPackProfile = Join-Path $oldDataDir 'session.json'
    Set-Content -LiteralPath $oldPackProfile -Value '{"tabs":[{"url":"http://127.0.0.1:1/packaged","title":"Packaged import fixture"}],"history":[{"url":"https://example.com/not-to-import","title":"Should not import"}]}' -Encoding utf8NoBOM
    $oldPackHash = (Get-FileHash -LiteralPath $oldPackProfile).Hash
    $menuImport = Start-PackagedDialog 'packaged legacy import choice' (Join-Path $apps 'Import previous data.lnk')
    Complete-SetupDialog $menuImport 7
    $packedProfile=Join-Path $packageCache 'HwigoatTheNext131WebView2/session.json'
    if (Test-Path -LiteralPath $packedProfile) { throw 'Canceling packaged import changed the Next profile' }
    $menuImport = Start-PackagedDialog 'packaged legacy import choice' (Join-Path $apps 'Import previous data.lnk')
    Complete-SetupDialog $menuImport 6
    $got = Get-Content -LiteralPath $packedProfile -Raw | ConvertFrom-Json
    if ($got.tabs[0].title -cne 'Packaged import fixture' -or $got.history.Count -ne 0 -or (Get-FileHash -LiteralPath $oldPackProfile).Hash -cne $oldPackHash) {
      throw 'Packaged launch entry did not preserve legacy data safely'
    }
    $again = Start-Process -FilePath $setupExe -Wait -PassThru
    if ($again.ExitCode -ne 0) { throw 'Authenticated repeat repair did not succeed' }
    # Exercise the actual shell shortcut, not just an equivalent CLI invocation.
    Start-Process -FilePath (Join-Path $apps 'Hwigoat Browser.lnk')
    $packedBrowser = $null
    $watch = [System.Diagnostics.Stopwatch]::StartNew()
    try {
      do {
        Start-Sleep -Milliseconds 250
        $packedBrowser = Get-Process -Name 'hwigoat-rust' -ErrorAction SilentlyContinue |
          Where-Object { $_.Path -and $_.Path.StartsWith((Join-Path $packageCache 'HwigoatTheNextUpdater'),[StringComparison]::OrdinalIgnoreCase) -and $_.MainWindowHandle -ne 0 } |
          Select-Object -First 1
      } while (!$packedBrowser -and $watch.Elapsed.TotalSeconds -lt 35)
      if (!$packedBrowser) { throw 'Start Menu shortcut did not launch native browser' }
      if (!$packedBrowser.CloseMainWindow() -or !$packedBrowser.WaitForExit(25000)) {
        throw 'Start Menu launched browser did not close normally'
      }
      $updateChoice = Start-PackagedDialog 'packaged updates settings choice' (Join-Path $apps 'Update settings.lnk')
      Complete-SetupDialog $updateChoice 7
    } finally {
      if ($packedBrowser -and !$packedBrowser.HasExited) { Stop-Process -Id $packedBrowser.Id -Force }
    }
    Write-Output 'PASS: extracted signed-fixture offline Setup, durable verified updater, actual Programs links, clean repeat repair; tampered setup writes no shortcut.'
  } finally {
    if (Test-Path -LiteralPath $apps) { Remove-Item -LiteralPath $apps -Recurse -Force }
    $env:LOCALAPPDATA = $cache
  }
  # Both already published portable instances have no installed helper. This is
  # a deliberate first-time setup, not an update sent back into their binaries.
  function Assert-PortableState([string] $Session, [string] $Tag) {
    $saved = Get-Content -LiteralPath $Session -Raw | ConvertFrom-Json
    if ($saved.tabs[0].url -cne "http://127.0.0.2:1/portable-$Tag" -or 
        $saved.bookmarks[0].title -cne "Portable bookmark $Tag" -or
        $saved.light -ne $true -or $saved.memory_saver -ne $false -or $saved.release_minutes -ne 30) {
      throw "$Tag browser did not preserve synthetic tab, bookmark and ordinary preferences"
    }
  }

  function Close-PortableBrowser($Proc, [string] $Label, [bool] $DirectlyStarted = $true) {
    $watch = [System.Diagnostics.Stopwatch]::StartNew()
    do {
      Start-Sleep -Milliseconds 150
      $Proc.Refresh()
      if ($Proc.HasExited) { throw "$Label exited before native window" }
    } while (!$Proc.MainWindowHandle -and $watch.Elapsed.TotalSeconds -lt 50)
    if (!$Proc.MainWindowHandle -or $Proc.MainWindowTitle -notmatch 'Hwigoat The Next') {
      throw "$Label did not create the expected native window"
    }
    if (!$Proc.CloseMainWindow()) { throw "$Label rejected normal window-close request" }
    if (!$Proc.WaitForExit(35000)) { throw "$Label remained alive after normal close" }
    # Get-Process enumerates the managed (grandchild) browser instead of
    # creating it. Its .ExitCode can be null after disposal; the owning native
    # launcher directly waits for and returns the browser outcome below.
    if ($DirectlyStarted -and $Proc.ExitCode -ne 0) { throw "$Label terminated with exit code $($Proc.ExitCode)" }
  }

  foreach ($oldTag in @('1.3.1b','1.3.1c','1.3.1_pb')) {
    $oldRoot = Join-Path $work "portable-$oldTag"
    $oldCache = Join-Path $oldRoot 'localappdata'
    $profile = Join-Path $oldCache 'HwigoatTheNext131WebView2'
    New-Item -ItemType Directory -Path $profile -Force | Out-Null
    $oldName = "Hwigoat-The-Next-$oldTag-Windows-x64.zip"
    $origin = 'https://github.com/hwigoat/Hwigoat-Rust/releases/download'
    $release = Invoke-RestMethod -Uri "https://api.github.com/repos/hwigoat/Hwigoat-Rust/releases/tags/$oldTag" -TimeoutSec 45
    if ($release.tag_name -cne $oldTag -or $release.draft -or [bool]$release.prerelease -ne ($oldTag -ceq '1.3.1_pb')) {
      throw 'Unexpected published portable identity'
    }
    if ($oldTag -ceq '1.3.1_pb') {
      $matches = @($release.assets | Where-Object { $_.name -cmatch '^Hwigoat-The-Next-1\.3\.1[A-Za-z0-9_-]*-Windows-x64\.zip
    if ($matches.Count -ne 1) { throw "Missing exact released asset $oldName" }
    $asset = $matches[0]
    if ($asset.browser_download_url -cne "$origin/$oldTag/$oldName" -or $asset.digest -cnotmatch '^sha256:[0-9a-f]{64}$') {
      throw 'Exact portable asset did not have a trusted official digest or location'
    }
    $publishedSHA = @{
      '1.3.1b'='a2e0e2d098988733e5e42c40a4a1d03b79fe6d5d11f7f79123b9f9f0b425395a'
      '1.3.1c'='91f1d3b6abdccf547ae8ea722d735501d7af92c77b4698b75c3826a4666cf493'
      '1.3.1_pb'='358b74a639d774b9fa93be3c90d7530f6dc14c869c9e69d6de941a8a1b17c431'
    }
    if ($asset.digest -cne ('sha256:'+$publishedSHA[$oldTag])) { throw "Published $oldTag digest changed" }
    $publicZip = Join-Path $oldRoot $oldName
    curl.exe --fail --silent --show-error --location --proto '=https' --proto-redir '=https' --max-time 120 $asset.browser_download_url --output $publicZip
    Assert-Native 'Download exact published portable archive over HTTPS'
    $actual = 'sha256:' + (Get-FileHash -LiteralPath $publicZip -Algorithm SHA256).Hash.ToLowerInvariant()
    if ((Get-Item -LiteralPath $publicZip).Length -ne $asset.size -or $actual -cne $asset.digest) { throw 'Published ZIP integrity mismatch' }
    $stockDir = Join-Path $oldRoot 'stock-release'
    $zipRead = [IO.Compression.ZipFile]::OpenRead($publicZip)
    try {
      if ($zipRead.Entries.Count -ne 1 -or $zipRead.Entries[0].FullName -cne 'hwigoat-rust.exe') { throw 'Unknown portable release format' }
    } finally { $zipRead.Dispose() }
    Expand-Archive -LiteralPath $publicZip -DestinationPath $stockDir
    $stock = Join-Path $stockDir 'hwigoat-rust.exe'
    $stockHash = (Get-FileHash -LiteralPath $stock -Algorithm SHA256).Hash
    Write-Output "Verified official $oldTag ZIP $actual and stock EXE $stockHash"
    $oldSession = Join-Path $profile 'session.json'
    [ordered]@{
      tabs=@(@{url="http://127.0.0.2:1/portable-$oldTag";title="Portable original $oldTag"})
      bookmarks=@(@{url='https://example.com/kept';title="Portable bookmark $oldTag"})
      light=$true
      memory_saver=$false
      release_minutes=30
      active=0
    } | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $oldSession -Encoding utf8NoBOM
    $marker = Join-Path $profile 'portable-proof-local-sentinel.txt'
    Set-Content -LiteralPath $marker -Value "Existing untouched local data for $oldTag" -Encoding utf8NoBOM
    $markerHash = (Get-FileHash -LiteralPath $marker -Algorithm SHA256).Hash
    $env:LOCALAPPDATA = $oldCache
    $oldProc = $null
    $newProc = $null
    $newLauncher = $null
    try {
      if (Test-Path -LiteralPath $apps) { throw 'Fixture refuses to reuse existing Programs links' }
      $oldProc = Start-Process -FilePath $stock -PassThru
      Close-PortableBrowser $oldProc "Stock $oldTag"
      Assert-PortableState $oldSession $oldTag
      $original = (Get-FileHash -LiteralPath $oldSession -Algorithm SHA256).Hash
      if (Test-Path -LiteralPath (Join-Path $oldCache 'HwigoatTheNextUpdater')) { throw 'Stock was not portable/no-helper' }
      $first = Start-PackagedDialog "Authenticated Setup over exact stock $oldTag" $setupExe
      Complete-SetupDialog $first 7 100
      if ((Get-FileHash -LiteralPath $oldSession -Algorithm SHA256).Hash -cne $original) { throw 'Setup touched the existing portable session' }

      $installedLink = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $apps 'Hwigoat Browser.lnk'))
      $installed = $installedLink.TargetPath
      if ((& $installed --status | Out-String).Trim() -cne '1.3.1d' -or
          (& $installed --auto-updates | Out-String).Trim() -cne 'Automatic updates: off') {
        throw 'First-run install or opt-in choice not preserved'
      }
      $newLauncher = Start-Process -FilePath (Join-Path $apps 'Hwigoat Browser.lnk') -PassThru
      $watch = [System.Diagnostics.Stopwatch]::StartNew()
      do {
        Start-Sleep -Milliseconds 200
        $newProc = Get-Process -Name 'hwigoat-rust' -ErrorAction SilentlyContinue |
          Where-Object { $_.Path -and $_.Path.StartsWith((Join-Path $oldCache 'HwigoatTheNextUpdater'),[StringComparison]::OrdinalIgnoreCase) } |
          Select-Object -First 1
      } while (!$newProc -and $watch.Elapsed.TotalSeconds -lt 45)
      if (!$newProc) { throw 'Installed 1.3.1d shortcut did not launch browser' }
      Close-PortableBrowser $newProc "Managed 1.3.1d from $oldTag" $false
      if (!$newLauncher.WaitForExit(25000) -or $newLauncher.ExitCode -ne 0) { throw 'Managed launcher did not complete' }
      Assert-PortableState $oldSession $oldTag

      # Returning to the original portable EXE is deliberate, after closing
      # Next, and is not an authenticated managed-slot rollback.
      $oldProc = Start-Process -FilePath $stock -PassThru
      Close-PortableBrowser $oldProc "Explicit original $oldTag fallback"
      Assert-PortableState $oldSession $oldTag
      if ((Get-FileHash -LiteralPath $stock -Algorithm SHA256).Hash -cne $stockHash -or
          (Get-FileHash -LiteralPath $marker -Algorithm SHA256).Hash -cne $markerHash -or
          (Get-ChildItem -LiteralPath $stockDir -Force).Count -ne 1) {
        throw 'Original published executable, folder or existing data marker changed'
      }
      Write-Output "PASS exact stock $oldTag ZIP $actual, EXE $stockHash -> authenticated native Setup 1.3.1d (No default; portable session hash unchanged) -> new managed launch and close -> intentional original EXE fallback; synthetic tabs/bookmark/preferences unchanged."
    } finally {
      foreach ($child in @($newProc,$newLauncher,$oldProc)) {
        if ($child -and !$child.HasExited) { Stop-Process -Id $child.Id -Force -ErrorAction SilentlyContinue }
      }
      if (Test-Path -LiteralPath $apps) { Remove-Item -LiteralPath $apps -Recurse -Force }
      $env:LOCALAPPDATA = $cache
    }
  }

} finally {
  if ($runningBrowser -and !$runningBrowser.HasExited) {
    $null = $runningBrowser.CloseMainWindow()
    if (!$runningBrowser.WaitForExit(5000)) { Stop-Process -Id $runningBrowser.Id -Force -ErrorAction SilentlyContinue }
  }
  if ($runningLauncher -and !$runningLauncher.HasExited) { Stop-Process -Id $runningLauncher.Id -Force -ErrorAction SilentlyContinue }
  $env:LOCALAPPDATA = $oldLocalAppData
}

# A deliberately rejected replay leaves LASTEXITCODE=1; all assertions above
# must complete normally before reporting this fixture successful.
exit 0
 })
      if ($matches.Count -eq 1) { $oldName = $matches[0].name }
    } else {
      $matches = @($release.assets | Where-Object { $_.name -ceq $oldName })
    }
    if ($matches.Count -ne 1) { throw "Missing exact released asset $oldName" }
    $asset = $matches[0]
    if ($asset.browser_download_url -cne "$origin/$oldTag/$oldName" -or $asset.digest -cnotmatch '^sha256:[0-9a-f]{64}$') {
      throw 'Exact portable asset did not have a trusted official digest or location'
    }
    if ($oldTag -ceq '1.3.1c' -and $asset.digest -cne 'sha256:91f1d3b6abdccf547ae8ea722d735501d7af92c77b4698b75c3826a4666cf493') {
      throw 'Published 1.3.1c digest changed'
    }
    $publicZip = Join-Path $oldRoot $oldName
    curl.exe --fail --silent --show-error --location --proto '=https' --proto-redir '=https' --max-time 120 $asset.browser_download_url --output $publicZip
    Assert-Native 'Download exact published portable archive over HTTPS'
    $actual = 'sha256:' + (Get-FileHash -LiteralPath $publicZip -Algorithm SHA256).Hash.ToLowerInvariant()
    if ((Get-Item -LiteralPath $publicZip).Length -ne $asset.size -or $actual -cne $asset.digest) { throw 'Published ZIP integrity mismatch' }
    $stockDir = Join-Path $oldRoot 'stock-release'
    $zipRead = [IO.Compression.ZipFile]::OpenRead($publicZip)
    try {
      if ($zipRead.Entries.Count -ne 1 -or $zipRead.Entries[0].FullName -cne 'hwigoat-rust.exe') { throw 'Unknown portable release format' }
    } finally { $zipRead.Dispose() }
    Expand-Archive -LiteralPath $publicZip -DestinationPath $stockDir
    $stock = Join-Path $stockDir 'hwigoat-rust.exe'
    $stockHash = (Get-FileHash -LiteralPath $stock -Algorithm SHA256).Hash
    Write-Output "Verified official $oldTag ZIP $actual and stock EXE $stockHash"
    $oldSession = Join-Path $profile 'session.json'
    [ordered]@{
      tabs=@(@{url="http://127.0.0.2:1/portable-$oldTag";title="Portable original $oldTag"})
      bookmarks=@(@{url='https://example.com/kept';title="Portable bookmark $oldTag"})
      light=$true
      memory_saver=$false
      release_minutes=30
      active=0
    } | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath $oldSession -Encoding utf8NoBOM
    $marker = Join-Path $profile 'portable-proof-local-sentinel.txt'
    Set-Content -LiteralPath $marker -Value "Existing untouched local data for $oldTag" -Encoding utf8NoBOM
    $markerHash = (Get-FileHash -LiteralPath $marker -Algorithm SHA256).Hash
    $env:LOCALAPPDATA = $oldCache
    $oldProc = $null
    $newProc = $null
    $newLauncher = $null
    try {
      if (Test-Path -LiteralPath $apps) { throw 'Fixture refuses to reuse existing Programs links' }
      $oldProc = Start-Process -FilePath $stock -PassThru
      Close-PortableBrowser $oldProc "Stock $oldTag"
      Assert-PortableState $oldSession $oldTag
      $original = (Get-FileHash -LiteralPath $oldSession -Algorithm SHA256).Hash
      if (Test-Path -LiteralPath (Join-Path $oldCache 'HwigoatTheNextUpdater')) { throw 'Stock was not portable/no-helper' }
      $first = Start-PackagedDialog "Authenticated Setup over exact stock $oldTag" $setupExe
      Complete-SetupDialog $first 7 100
      if ((Get-FileHash -LiteralPath $oldSession -Algorithm SHA256).Hash -cne $original) { throw 'Setup touched the existing portable session' }

      $installedLink = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $apps 'Hwigoat Browser.lnk'))
      $installed = $installedLink.TargetPath
      if ((& $installed --status | Out-String).Trim() -cne '1.3.1d' -or
          (& $installed --auto-updates | Out-String).Trim() -cne 'Automatic updates: off') {
        throw 'First-run install or opt-in choice not preserved'
      }
      $newLauncher = Start-Process -FilePath (Join-Path $apps 'Hwigoat Browser.lnk') -PassThru
      $watch = [System.Diagnostics.Stopwatch]::StartNew()
      do {
        Start-Sleep -Milliseconds 200
        $newProc = Get-Process -Name 'hwigoat-rust' -ErrorAction SilentlyContinue |
          Where-Object { $_.Path -and $_.Path.StartsWith((Join-Path $oldCache 'HwigoatTheNextUpdater'),[StringComparison]::OrdinalIgnoreCase) } |
          Select-Object -First 1
      } while (!$newProc -and $watch.Elapsed.TotalSeconds -lt 45)
      if (!$newProc) { throw 'Installed 1.3.1d shortcut did not launch browser' }
      Close-PortableBrowser $newProc "Managed 1.3.1d from $oldTag" $false
      if (!$newLauncher.WaitForExit(25000) -or $newLauncher.ExitCode -ne 0) { throw 'Managed launcher did not complete' }
      Assert-PortableState $oldSession $oldTag

      # Returning to the original portable EXE is deliberate, after closing
      # Next, and is not an authenticated managed-slot rollback.
      $oldProc = Start-Process -FilePath $stock -PassThru
      Close-PortableBrowser $oldProc "Explicit original $oldTag fallback"
      Assert-PortableState $oldSession $oldTag
      if ((Get-FileHash -LiteralPath $stock -Algorithm SHA256).Hash -cne $stockHash -or
          (Get-FileHash -LiteralPath $marker -Algorithm SHA256).Hash -cne $markerHash -or
          (Get-ChildItem -LiteralPath $stockDir -Force).Count -ne 1) {
        throw 'Original published executable, folder or existing data marker changed'
      }
      Write-Output "PASS exact stock $oldTag ZIP $actual, EXE $stockHash -> authenticated native Setup 1.3.1d (No default; portable session hash unchanged) -> new managed launch and close -> intentional original EXE fallback; synthetic tabs/bookmark/preferences unchanged."
    } finally {
      foreach ($child in @($newProc,$newLauncher,$oldProc)) {
        if ($child -and !$child.HasExited) { Stop-Process -Id $child.Id -Force -ErrorAction SilentlyContinue }
      }
      if (Test-Path -LiteralPath $apps) { Remove-Item -LiteralPath $apps -Recurse -Force }
      $env:LOCALAPPDATA = $cache
    }
  }

} finally {
  if ($runningBrowser -and !$runningBrowser.HasExited) {
    $null = $runningBrowser.CloseMainWindow()
    if (!$runningBrowser.WaitForExit(5000)) { Stop-Process -Id $runningBrowser.Id -Force -ErrorAction SilentlyContinue }
  }
  if ($runningLauncher -and !$runningLauncher.HasExited) { Stop-Process -Id $runningLauncher.Id -Force -ErrorAction SilentlyContinue }
  $env:LOCALAPPDATA = $oldLocalAppData
}

# A deliberately rejected replay leaves LASTEXITCODE=1; all assertions above
# must complete normally before reporting this fixture successful.
exit 0
