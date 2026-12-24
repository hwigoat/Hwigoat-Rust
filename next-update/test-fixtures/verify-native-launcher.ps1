param([switch]$FixedEntry)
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
  [DllImport("user32.dll")] private static extern IntPtr SendMessageTimeout(IntPtr hwnd, uint msg, IntPtr w, IntPtr l, uint flags, uint timeout, out IntPtr result);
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
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] private static extern int GetWindowText(IntPtr hwnd, StringBuilder title, int max);
  public static IntPtr FindCEF(uint pid) {
    IntPtr result=IntPtr.Zero;
    EnumWindows((h,p) => {
      uint owner;
      GetWindowThreadProcessId(h,out owner);
      if (owner==pid && IsWindowVisible(h)) {
        var cls=new StringBuilder(64);
        var title=new StringBuilder(512);
        if (GetClassName(h,cls,cls.Capacity)>0 && GetWindowText(h,title,title.Capacity)>0 &&
            cls.ToString().StartsWith("Chrome_WidgetWin",StringComparison.Ordinal) &&
            title.ToString().IndexOf("Hwigoat",StringComparison.OrdinalIgnoreCase)>=0) {
          result=h; return false;
        }
      }
      return true;
    },IntPtr.Zero);
    return result;
  }
  public static bool CloseCEF(IntPtr hwnd, uint pid) {
    uint owner;
    return GetWindowThreadProcessId(hwnd,out owner)!=0 && owner==pid && PostMessage(hwnd,0x0010,IntPtr.Zero,IntPtr.Zero);
  }
  public static int DefaultButton(IntPtr hwnd) {
    IntPtr reply;
    if (SendMessageTimeout(hwnd, 0x400, IntPtr.Zero, IntPtr.Zero, 0x0002, 3000, out reply)==IntPtr.Zero) return -1;
    long got=reply.ToInt64();
    return ((got >> 16) & 0xffff)==0x534b ? (int)(got & 0xffff) : -1;
  }
  public static bool Reply(IntPtr hwnd, int id) {
    return PostMessage(hwnd, 0x0111, (IntPtr)id, GetDlgItem(hwnd,id));
  }
}
'@

function Start-BoundedFixture([string]$Executable,[string]$Arguments,[string]$Label) {
  Write-Host "Starting bounded fixture: $Label"
  $log = Join-Path $work ([Guid]::NewGuid().ToString('n'))
  $opts=@{FilePath=$Executable;PassThru=$true;RedirectStandardError="$log.err";RedirectStandardOutput="$log.out"}
  if ($Arguments) { $opts.ArgumentList=$Arguments }
  $child = Start-Process @opts
  try {
    if (!$child.WaitForExit(90000)) {
      throw "$Label did not terminate within 90 seconds"
    }
  } finally {
    if (!$child.HasExited) { Stop-Process -Id $child.Id -Force -ErrorAction SilentlyContinue }
    foreach ($f in @("$log.out","$log.err")) { if (Test-Path -LiteralPath $f) { Get-Content -LiteralPath $f | Write-Host } }
  }
  return $child
}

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
      if ($FixedEntry -and $dialog -eq [IntPtr]::Zero) {
        foreach ($child in @(Get-CimInstance Win32_Process -Filter "ParentProcessId=$($Process.Id)")) {
          $dialog = [SetupDialogs]::Find([uint32]$child.ProcessId)
          if ($dialog -ne [IntPtr]::Zero) { break }
        }
      }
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
    if ($FixedEntry) {
      $workerDigest = (Get-FileHash -LiteralPath $helper -Algorithm SHA256).Hash.ToLowerInvariant()
      $fixedEntryFixture = Join-Path $work 'dispatcher.exe'
      go build -ldflags "-X main.initialWorkerDigest=$workerDigest" -o $fixedEntryFixture ./next-update/dispatcher
      Assert-Native 'Build separately pinned offline dispatcher'
      $entryDigest = (Get-FileHash -LiteralPath $fixedEntryFixture -Algorithm SHA256).Hash.ToLowerInvariant()
      $fixedSetup = Join-Path $work 'Hwigoat-Next-Fixed-Setup.exe'
      go build -ldflags "-X main.publisherKey=$pub -X main.fixedEntryDigest=$entryDigest -X main.fixedWorkerDigest=$workerDigest" -o $fixedSetup ./next-update/launcher
      Assert-Native 'Build fixed-entry Setup with exact embedded pins'
    }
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
  $setupSource = $helper
  if ($FixedEntry) {
    $setupSource = $fixedSetup
    Copy-Item -LiteralPath $fixedEntryFixture -Destination (Join-Path $layout 'bundle/dispatcher.exe')
    Copy-Item -LiteralPath $helper -Destination (Join-Path $layout 'bundle/worker.exe')
  }
  Copy-Item -LiteralPath $setupSource -Destination (Join-Path $layout 'Hwigoat-Next-Setup.exe')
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
    $invalidPackage = Start-BoundedFixture $setupExe '--setup-package' 'invalidPackage'
    if ($invalidPackage.ExitCode -eq 0 -or (Test-Path -LiteralPath $apps)) { throw 'Tampered Setup attempted to create links' }
    [IO.File]::WriteAllBytes($testManifest,$originalManifest)
    if ($FixedEntry) {
      $badWorker = Join-Path $extracted 'bundle/worker.exe'
      $workerBytes = [IO.File]::ReadAllBytes($badWorker)
      [IO.File]::AppendAllText($badWorker,'tampered')
      $refused = Start-BoundedFixture $setupExe '--setup-package' 'refused'
      if ($refused.ExitCode -eq 0 -or (Test-Path -LiteralPath $apps)) { throw 'Foreign packaged worker wrote shortcuts' }
      [IO.File]::WriteAllBytes($badWorker,$workerBytes)
    }
    $packed = Start-PackagedDialog 'extracted Setup first-run choice' $setupExe
    Complete-SetupDialog $packed 7 100
    $ws = New-Object -ComObject WScript.Shell
    $target = $null
    $mapping = [ordered]@{
      'Hwigoat Browser.lnk'='--launch'
      'Update settings.lnk'='--update-settings-ui'
      'Public beta settings.lnk'='--beta-settings-ui'
      'Import previous data.lnk'='--import-legacy-menu'
      'Version recovery.lnk'='--recovery-ui'
      'Import CEF beta data.lnk'='--import-cef-standalone-menu'
      'Import installed CEF beta data.lnk'='--import-cef-installed-menu'
    }
    foreach ($link in $mapping.Keys) {
      $linkPath = Join-Path $apps $link
      if (!(Test-Path -LiteralPath $linkPath)) { throw "Missing Programs link $link" }
      $shortcut = $ws.CreateShortcut($linkPath)
      $correctTarget = $shortcut.TargetPath.StartsWith((Join-Path $packageCache 'HwigoatTheNextUpdater\launcher'),[StringComparison]::OrdinalIgnoreCase)
      if ($FixedEntry) {
        $correctTarget = $shortcut.TargetPath -ieq (Join-Path $packageCache 'HwigoatTheNextUpdater\entry\Hwigoat-Next.exe')
      }
      if ($shortcut.Arguments -cne $mapping[$link] -or !$correctTarget) {
        throw "Invalid installed target for ${link}: target='$($shortcut.TargetPath)' expected fixed root='$packageCache'; arguments='$($shortcut.Arguments)' expected='$($mapping[$link])'"
      }
      if (!(Test-Path -LiteralPath $shortcut.TargetPath)) { throw "Missing durable helper for $link" }
      $target = $shortcut.TargetPath
    }
    $workerPath = $target
    $expectedEntry = (Get-FileHash -LiteralPath $setupExe -Algorithm SHA256).Hash
    if ($FixedEntry) {
      $expectedEntry = $entryDigest
      $workerPath = Join-Path $packageCache "HwigoatTheNextUpdater\launcher\$workerDigest\Hwigoat-Next.exe"
      if ((Get-FileHash -LiteralPath $workerPath -Algorithm SHA256).Hash -ine $workerDigest) { throw 'Installed worker bytes changed' }
    }
    if ((Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash -ine $expectedEntry) { throw 'Installed entry changed' }
    if ((& $target --status | Out-String).Trim() -cne '1.3.1d') { throw 'Installed verified browser is not 1.3.1d' }
    if ((& $workerPath --auto-updates | Out-String).Trim() -cne 'Automatic updates: off') { throw 'Packaged duplicate must remain opt-in' }
    if ($FixedEntry) {
      $invalidArgs = Start-BoundedFixture $target '--apply-official 1.3.1e' 'invalidArgs'
      if ($invalidArgs.ExitCode -eq 0) { throw 'Fixed entry accepted a servicing action' }
      $policyPath = Join-Path $packageCache 'HwigoatTheNextUpdater/next-automatic-policy-v1'
      & $workerPath --auto-updates required-after-close
      Assert-Native 'Choose updates in disposable profile'
      $policyHash = (Get-FileHash -LiteralPath $policyPath -Algorithm SHA256).Hash
      $reinstall = Start-BoundedFixture $setupExe '' 'reinstall'
      if ($reinstall.ExitCode -ne 0 -or (Get-FileHash -LiteralPath $policyPath -Algorithm SHA256).Hash -cne $policyHash) {
        throw 'Exact same fixed Setup replaced a prior update choice'
      }
      & $workerPath --auto-updates off
      Assert-Native 'Keep real native launch fixture offline'
      $bytes = [IO.File]::ReadAllBytes($workerPath)
      try {
        [IO.File]::AppendAllText($workerPath,'tampered')
        $invalidWorker = Start-BoundedFixture $target '--status' 'invalidWorker'
        if ($invalidWorker.ExitCode -eq 0) { throw 'Fixed entry executed modified installed worker' }
        # Use the exact same package validation path without its blocking error-report dialog.
        $refusedRepair = Start-BoundedFixture $setupExe '--setup-package' 'refusedRepair'
        if ($refusedRepair.ExitCode -eq 0 -or (Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash -ine $entryDigest) {
          throw 'Setup replaced an occupied worker or the fixed entry'
        }
      } finally {
        [IO.File]::WriteAllBytes($workerPath,$bytes)
      }
      if ((& $target --status | Out-String).Trim() -cne '1.3.1d') { throw 'Restored exact fixture worker did not start' }
    }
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
    $again = Start-BoundedFixture $setupExe '' 'again'
    if ($again.ExitCode -ne 0) { throw 'Authenticated repeat repair did not succeed' }
    $betaStore=Join-Path $packageCache 'HwigoatTheNextBetaUpdater'
    $betaChoice=Join-Path $betaStore 'beta-consent-v1.json'
    $betaLink=Join-Path $apps 'Public beta settings.lnk'
    $stableLedger=Join-Path $packageCache 'HwigoatTheNextUpdater/next-active-v1.json'
    $stablePolicy=Join-Path $packageCache 'HwigoatTheNextUpdater/next-automatic-policy-v1'
    $stableLedgerHash=(Get-FileHash -LiteralPath $stableLedger).Hash
    $stablePolicyHash=(Get-FileHash -LiteralPath $stablePolicy).Hash
    if (Test-Path -LiteralPath $betaChoice) { throw 'Setup silently created beta consent' }
    $beta=Start-PackagedDialog 'separate native public beta settings opt-in' $betaLink
    Complete-SetupDialog $beta 6
    $storedBeta=Get-Content -LiteralPath $betaChoice -Raw | ConvertFrom-Json
    if (!$storedBeta.enabled) { throw 'Native Yes did not persist beta choice' }
    $betaHash=(Get-FileHash -LiteralPath $betaChoice).Hash
    $freshLog=Join-Path $work 'beta-settings-repeat-setup.log'
    $fresh=Start-Process -FilePath $setupExe -ArgumentList '--setup-package' -PassThru -RedirectStandardError $freshLog
    if (!$fresh.WaitForExit(45000)) {
      Stop-Process -Id $fresh.Id -Force -ErrorAction SilentlyContinue
      throw 'Repeat Setup stayed open while checking beta consent persistence'
    }
    if ($fresh.ExitCode -ne 0 -or (Get-FileHash -LiteralPath $betaChoice).Hash -cne $betaHash) {
      Get-Content -LiteralPath $freshLog
      throw 'Repeat Setup modified the existing beta choice or exited unsuccessfully'
    }
    if ((Get-FileHash -LiteralPath $stableLedger).Hash -cne $stableLedgerHash -or
        (Get-FileHash -LiteralPath $stablePolicy).Hash -cne $stablePolicyHash) {
      throw 'Beta choice changed the stable policy or active ledger'
    }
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
      $beta=Start-PackagedDialog 'separate native public beta choice revoke' $betaLink
      Complete-SetupDialog $beta 7
      if ((Get-Content -LiteralPath $betaChoice -Raw | ConvertFrom-Json).enabled) { throw 'Native No did not revoke beta choice' }
      if ((Get-FileHash -LiteralPath $stableLedger).Hash -cne $stableLedgerHash) { throw 'Beta revoke changed active stable version' }
      Write-Output 'PASS: real Start menu beta setting default No; Yes persisted across Setup, normal icon remained stable, No revoked separately.'
    } finally {
      if ($packedBrowser -and !$packedBrowser.HasExited) { Stop-Process -Id $packedBrowser.Id -Force }
    }
    Write-Output 'PASS: extracted signed-fixture offline Setup, durable verified updater, actual Programs links, clean repeat repair; tampered setup writes no shortcut.'
  } finally {
    if (Test-Path -LiteralPath $apps) { Remove-Item -LiteralPath $apps -Recurse -Force }
    $env:LOCALAPPDATA = $cache
  }
  if ($FixedEntry) {
    Write-Output 'PASS: fixed native Programs entry, digest-pinned installed worker, preserved opt-in on repeat, tamper refusal.'
    return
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
    $oldName = if ($oldTag -ceq "1.3.1_pb") { "Hwigoat-The-Next-1.3.1-pb-Windows-x64.zip" } else { "Hwigoat-The-Next-$oldTag-Windows-x64.zip" }
    $origin = 'https://github.com/hwigoat/Hwigoat-Rust/releases/download'
    $release = Invoke-RestMethod -Uri "https://api.github.com/repos/hwigoat/Hwigoat-Rust/releases/tags/$oldTag" -TimeoutSec 45
    if ($release.tag_name -cne $oldTag -or $release.draft -or [bool]$release.prerelease -ne ($oldTag -ceq '1.3.1_pb')) { throw 'Unexpected published portable identity' }
    $matches = @($release.assets | Where-Object { $_.name -ceq $oldName })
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

  # Exact standalone CEF public-beta ZIPs: consent-gated metadata into a
  # fresh Next profile only. CEF binaries and profiles remain independent.
  $cefStockCases = @(
    @{tag='1.3.0_pb'; zip='Hwigoat-The-Next-1.3.0-pb-Windows-x64.zip'; sha='8c5c274518194979cf8d772f8396811a798b29ea9c1bb052ce57eb27ec767a39'},
    @{tag='1.3.0b_pb'; zip='Hwigoat-The-Next-1.3.0b-pb-Windows-x64.zip'; sha='433c37ee557ee275e101c40b8911cdabed84c26696a4125e4af1ef807baa6842'}
  )
  foreach ($cohort in $cefStockCases) {
    $tag=$cohort.tag
    $root=Join-Path $work $tag
    $area=Join-Path $root 'localappdata'
    $origProfile=Join-Path $area 'HwigoatRust-Cef-1.3.0-PublicBeta'
    New-Item -ItemType Directory -Path $origProfile -Force | Out-Null
    $public=Join-Path $root $cohort.zip
    curl.exe --fail --silent --show-error --location --proto '=https' --proto-redir '=https' --max-time 180 "https://github.com/hwigoat/Hwigoat-Rust/releases/download/$tag/$($cohort.zip)" --output $public
    Assert-Native "Official standalone CEF archive $tag"
    if ((Get-FileHash -LiteralPath $public -Algorithm SHA256).Hash.ToLowerInvariant() -cne $cohort.sha) { throw "Changed official ZIP $tag" }
    $cefFolder=Join-Path $root 'exact-archive'
    Expand-Archive -LiteralPath $public -DestinationPath $cefFolder
    $exe=Join-Path (Join-Path $cefFolder ([IO.Path]::GetFileNameWithoutExtension($cohort.zip))) 'HwigoatRustCef.exe'
    if (!(Test-Path -LiteralPath $exe)) { throw "Published CEF path not found: $tag" }
    $exeHash=(Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash
    $original=Join-Path $origProfile 'browser.json'
    $url = "http://127.0.0.2:1/CEF-$tag"
    $entry = @{url=$url;title="CEF tab $tag"}
    @{
      cef_restore_tabs=$true; light=$true; memory_saver=$false; release_minutes=30
      windows=@(@{tabs=@($entry);active=0}); tabs=@($entry);active=0
      bookmarks=@(@{url='https://example.com/keep';title="CEF bookmark $tag"})
      history=@(@{url='https://example.com/private-history';title='Not for import'})
    } | ConvertTo-Json -Depth 6 | Set-Content -LiteralPath $original -Encoding utf8NoBOM
    $env:LOCALAPPDATA=$area
    $p=$null
    try {
      if (Test-Path -LiteralPath $apps) { throw 'Refusing to reuse existing Programs links' }
      $p=Start-Process -FilePath $exe -WorkingDirectory ([IO.Path]::GetDirectoryName($exe)) -PassThru
      $watch=[Diagnostics.Stopwatch]::StartNew()
      do {
        Start-Sleep -Milliseconds 150
        $p.Refresh()
        if ($p.HasExited) { throw "$tag exited before showing the stock CEF window: $($p.ExitCode)" }
        $cefWindow=[SetupDialogs]::FindCEF([uint32]$p.Id)
      } while ($cefWindow -eq [IntPtr]::Zero -and $watch.Elapsed.TotalSeconds -lt 70)
      if ($cefWindow -eq [IntPtr]::Zero) { throw "$tag stock CEF window not found; first window was '$($p.MainWindowTitle)'" }
      if (![SetupDialogs]::CloseCEF($cefWindow,[uint32]$p.Id) -or !$p.WaitForExit(35000) -or $p.ExitCode -ne 0) { throw "$tag stock CEF normal close failed" }
      $before=(Get-FileHash -LiteralPath $original -Algorithm SHA256).Hash
      $newRoot=Join-Path $area 'HwigoatTheNext131WebView2'
      $newSession=Join-Path $newRoot 'session.json'
      $setup=Start-PackagedDialog "Setup next to stock CEF $tag" $setupExe
      Complete-SetupDialog $setup 7 100
      $link=Join-Path $apps 'Import CEF beta data.lnk'
      $ceflink=(New-Object -ComObject WScript.Shell).CreateShortcut($link)
      if ($ceflink.Arguments -cne '--import-cef-standalone-menu') { throw 'Wrong CEF import entry' }
      $imp=Start-PackagedDialog "CEF $tag import opt-out" $link
      Complete-SetupDialog $imp 7
      if (Test-Path -LiteralPath $newRoot) { throw 'Declining CEF import created a Next profile' }

      $imp=Start-PackagedDialog "CEF $tag explicit import" $link
      Complete-SetupDialog $imp 6
      $new=Get-Content -LiteralPath $newSession -Raw | ConvertFrom-Json
      if ($new.tabs[0].url -cne $url -or $new.bookmarks[0].title -cne "CEF bookmark $tag" -or
          $new.history.Count -ne 0 -or $new.auto_update -or $new.light -ne $true -or $new.memory_saver -ne $false) {
        throw "CEF profile migration lost supported data or imported excluded data for $tag"
      }
      $snapshot=(Get-FileHash -LiteralPath $newSession).Hash
      $again = Start-BoundedFixture $ceflink.TargetPath '--import-cef-standalone-ui' 'again'
      if ($again.ExitCode -eq 0 -or (Get-FileHash -LiteralPath $newSession).Hash -cne $snapshot -or
          (Get-FileHash -LiteralPath $original).Hash -cne $before -or (Get-FileHash -LiteralPath $exe).Hash -cne $exeHash) {
        throw "Existing Next or standalone CEF profile changed on repeat for $tag"
      }
      Write-Output "PASS exact standalone CEF $tag ZIP $($cohort.sha): native original launch/close; explicit Setup menu No/Yes; safe tabs/bookmark/settings only and untouched originals, no repeat overwrite."
    } finally {
      if ($p -and !$p.HasExited) { Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue }
      if (Test-Path -LiteralPath $apps) { Remove-Item -LiteralPath $apps -Recurse -Force }
      $env:LOCALAPPDATA=$cache
    }
  }

  # Reconstruct the exact v1.2.7 opt-in tree from publicly signed inputs.
  # Use its actual signed installer as the archived bridge agent and boot
  # actual 0b CEF bytes with the same private LOCALAPPDATA placement; do not
  # run production install/return operations or imply a real user migration.
  $nest=Join-Path $work 'reconstructed-installed-0b'
  $local=Join-Path $nest 'localappdata'
  $legacy=Join-Path $local 'HwigoatRustSetup'
  $trans=Join-Path $legacy 'next-130b'
  $installedCef=Join-Path $trans 'installed'
  $data=Join-Path $installedCef 'data'
  $existing=Join-Path $data 'HwigoatRust-Cef-1.3.0-PublicBeta'
  New-Item -ItemType Directory -Path @($local,$legacy) -Force | Out-Null
  $env:LOCALAPPDATA=$local
  $stockCef=$null
  try {
    if (Test-Path -LiteralPath $apps) { throw 'Refusing to reuse existing Programs links' }
    $first=Start-PackagedDialog 'Setup before an independent installed CEF migration' $setupExe
    Complete-SetupDialog $first 7 100
    $link=Join-Path $apps 'Import installed CEF beta data.lnk'
    $lnk=(New-Object -ComObject WScript.Shell).CreateShortcut($link)
    if ($lnk.Arguments -cne '--import-cef-installed-menu') { throw 'Missing distinct installed CEF action' }
    $helperInstalled=$lnk.TargetPath
    $target=Join-Path $local 'HwigoatTheNext131WebView2'
    $bad = Start-BoundedFixture $helperInstalled '--import-cef-installed-ui' 'bad'
    if ($bad.ExitCode -eq 0 -or (Test-Path -LiteralPath $target)) { throw 'Missing installed profile did not fail closed' }
    $wrong=Join-Path $local 'HwigoatRust-Cef-1.3.0-PublicBeta'
    New-Item -ItemType Directory -Path $wrong | Out-Null
    '{"tabs":[{"url":"https://example.com/not-the-installed-profile","title":"Unsupported path"}]}' |
      Set-Content -LiteralPath (Join-Path $wrong 'browser.json') -Encoding utf8NoBOM
    $bad = Start-BoundedFixture $helperInstalled '--import-cef-installed-ui' 'bad'
    if ($bad.ExitCode -eq 0 -or (Test-Path -LiteralPath $target)) { throw 'Standalone source was accepted by nested-only route' }

    New-Item -ItemType Directory -Path $existing -Force | Out-Null
    Copy-Item -LiteralPath $public -Destination (Join-Path $trans 'payload.zip')
    $engine=Join-Path $installedCef 'engine'
    Copy-Item -LiteralPath ([IO.Path]::GetDirectoryName($exe)) -Destination $engine -Recurse
    $stockExe=Join-Path $engine 'HwigoatRustCef.exe'
    $stable=Join-Path $local 'HwigoatRust'
    New-Item -ItemType Directory -Path $stable | Out-Null
    $stableData=Join-Path $stable 'session.json'
    '{"tabs":[{"url":"https://example.com/unchanged","title":"Separate stable session"}]}' |
      Set-Content -LiteralPath $stableData -Encoding utf8NoBOM
    foreach ($x in @(
      @{name='Hwigoat_Rust_Setup_v1.2.7_x64.exe'; save='update-agent-1.2.7.exe'},
      @{name='update.json'; save='bridge.json'},
      @{name='update.sig'; save='bridge.sig'}
    )) {
      $to=Join-Path $legacy $x.save
      curl.exe --fail --silent --show-error --location --proto '=https' --proto-redir '=https' --max-time 100 "https://github.com/hwigoat/Hwigoat-Rust/releases/download/v1.2.7/$($x.name)" --output $to
      Assert-Native 'Official signed v1.2.7 receipt and installer'
    }
    $receipt=Join-Path $legacy 'installed-version.txt'
    $mode=Join-Path $legacy 'next-channel.txt'
    Set-Content -LiteralPath $receipt -Value '1.2.7' -NoNewline -Encoding utf8NoBOM
    Set-Content -LiteralPath $mode -Value '1.3.0b_pb' -NoNewline -Encoding utf8NoBOM
    $cef=Join-Path $existing 'browser.json'
    $url='http://127.0.0.2:1/installed-cef'
    $tab=@{url=$url;title='Installed CEF tab'}
    @{
      cef_restore_tabs=$true; light=$true; memory_saver=$false; release_minutes=30
      windows=@(@{tabs=@($tab);active=0}); tabs=@($tab);active=0
      bookmarks=@(@{url='https://example.com/bookmark';title='Installed CEF bookmark'})
      history=@(@{url='https://example.com/private-history';title='Do not import'})
    } | ConvertTo-Json -Depth 7 | Set-Content -LiteralPath $cef -Encoding utf8NoBOM

    $env:LOCALAPPDATA=$data
    $stockCef=Start-Process -FilePath $stockExe -WorkingDirectory $engine -PassThru
    $watch=[Diagnostics.Stopwatch]::StartNew()
    do {
      Start-Sleep -Milliseconds 150
      $stockCef.Refresh()
      if ($stockCef.HasExited) { throw 'Exact nested CEF exited before showing its native window' }
      $hwnd=[SetupDialogs]::FindCEF([uint32]$stockCef.Id)
    } while ($hwnd -eq [IntPtr]::Zero -and $watch.Elapsed.TotalSeconds -lt 70)
    if ($hwnd -eq [IntPtr]::Zero -or ![SetupDialogs]::CloseCEF($hwnd,[uint32]$stockCef.Id) -or
        !$stockCef.WaitForExit(35000) -or $stockCef.ExitCode -ne 0) { throw 'Nested CEF failed native normal close' }
    $env:LOCALAPPDATA=$local
    $fixed=@($cef,$stockExe,$stableData,$receipt,$mode,(Join-Path $legacy 'bridge.json'),(Join-Path $legacy 'bridge.sig'),(Join-Path $trans 'payload.zip'))
    $before=@{}
    foreach ($path in $fixed) { $before[$path]=(Get-FileHash -LiteralPath $path).Hash }
    $choice=Start-PackagedDialog 'Installed CEF decline' $link
    Complete-SetupDialog $choice 7
    if (Test-Path -LiteralPath $target) { throw 'Installed CEF decline created Next profile' }

    $choice=Start-PackagedDialog 'Installed CEF accept' $link
    Complete-SetupDialog $choice 6
    $result=Join-Path $target 'session.json'
    $snapshot=(Get-FileHash -LiteralPath $result).Hash
    $next=Get-Content -LiteralPath $result -Raw | ConvertFrom-Json
    if ($next.tabs[0].url -cne $url -or $next.bookmarks[0].title -cne 'Installed CEF bookmark' -or
        $next.history.Count -ne 0 -or $next.auto_update -ne $false -or $next.light -ne $true -or $next.memory_saver -ne $false) {
      throw 'Unsupported data was imported or selected installed CEF data was lost'
    }
    $repeat = Start-BoundedFixture $helperInstalled '--import-cef-installed-ui' 'repeat'
    if ($repeat.ExitCode -eq 0 -or (Get-FileHash -LiteralPath $result).Hash -cne $snapshot) { throw 'Installed CEF import mutated existing Next profile' }
    foreach ($path in $fixed) { if ((Get-FileHash -LiteralPath $path).Hash -cne $before[$path]) { throw "Installed CEF or stable artifacts changed: $path" } }
    Write-Output 'PASS exact stock 0b natively launched inside reconstructed v1.2.7-managed tree; genuine signed bridge inputs and exact retained CEF archive verified; nested-only, No/Yes and no overwrite; stable and CEF source hashes unchanged.'
  } finally {
    if ($stockCef -and !$stockCef.HasExited) { Stop-Process -Id $stockCef.Id -Force -ErrorAction SilentlyContinue }
    if (Test-Path -LiteralPath $apps) { Remove-Item -LiteralPath $apps -Recurse -Force }
    $env:LOCALAPPDATA=$cache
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
