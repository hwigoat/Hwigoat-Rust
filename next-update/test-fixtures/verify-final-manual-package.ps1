param([Parameter(Mandatory)][string]$Zip)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
if ($env:GITHUB_ACTIONS -cne 'true' -or $env:RUNNER_OS -cne 'Windows') { throw 'This test may only run in a disposable hosted Windows VM' }
$Zip=(Resolve-Path -LiteralPath $Zip).Path
$FixedEntry=$true
$work=Join-Path $env:RUNNER_TEMP ([Guid]::NewGuid().ToString('n'))
$cache=Join-Path $work 'localappdata'
[void](New-Item -ItemType Directory -Path $cache)
$oldLocalAppData=$env:LOCALAPPDATA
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


function Run-ExactCommand([string]$Label,[string]$Path,[string]$Arguments='',[int]$TimeoutSec=30) {
  Write-Host "Starting bounded command: $Label"
  $log=Join-Path $work ([Guid]::NewGuid().ToString('n'))
  $parameters=@{FilePath=$Path;PassThru=$true;RedirectStandardOutput="$log.out";RedirectStandardError="$log.err"}
  if ($Arguments) {$parameters.ArgumentList=$Arguments}
  $p=Start-Process @parameters
  try {
    if (!$p.WaitForExit($TimeoutSec*1000)) {
      throw "Timed out waiting for the exact process: $Label"
    }
    $out=if(Test-Path -LiteralPath "$log.out"){[IO.File]::ReadAllText("$log.out").Trim()}else{''}
    $err=if(Test-Path -LiteralPath "$log.err"){[IO.File]::ReadAllText("$log.err").Trim()}else{''}
    Write-Host "Completed command: $Label, exit=$($p.ExitCode)"
    if($out){Write-Host $out}
    if($err){Write-Host $err}
    return [pscustomobject]@{ExitCode=$p.ExitCode;Output=$out}
  } finally {
    if (!$p.HasExited) { Stop-Process -Id $p.Id -Force -ErrorAction SilentlyContinue }
  }
}
function Exact-CliOutput([string]$Label,[string]$Path,[string]$Arguments) {
    $r=Run-ExactCommand $Label $Path $Arguments
    if($r.ExitCode -ne 0){throw "$Label failed with exit=$($r.ExitCode)"}
    return $r.Output
}

try {
  # Unpack and run the exact Setup ZIP entrypoint under a disposable second profile.
  # Programs uses the disposable GitHub-hosted VM's new, specifically owned folder.
  $apps = Join-Path ([Environment]::GetFolderPath('Programs')) 'Hwigoat Browser (The Next)'
  if (Test-Path -LiteralPath $apps) { throw 'Fixture refuses to reuse existing Programs links' }
  $extracted=Join-Path $work 'setup-extracted'
  Expand-Archive -LiteralPath $Zip -DestinationPath $extracted
  $entryDigest=(Get-FileHash -LiteralPath (Join-Path $extracted 'bundle/dispatcher.exe') -Algorithm SHA256).Hash.ToLowerInvariant()
  $workerDigest=(Get-FileHash -LiteralPath (Join-Path $extracted 'bundle/worker.exe') -Algorithm SHA256).Hash.ToLowerInvariant()
  $setupExe = Join-Path $extracted 'Hwigoat-Next-Setup.exe'
  $packageCache = Join-Path $work 'package-user'
  New-Item -ItemType Directory -Path $packageCache | Out-Null
  $env:LOCALAPPDATA = $packageCache
  $testManifest = Join-Path $extracted 'bundle/next-webview2-update.json'
  $originalManifest = [IO.File]::ReadAllBytes($testManifest)
  try {
    [IO.File]::AppendAllText($testManifest,' ')
    $invalidPackage = Run-ExactCommand 'reject tampered package' $setupExe '--setup-package' 45
    if ($invalidPackage.ExitCode -eq 0 -or (Test-Path -LiteralPath $apps)) { throw 'Tampered Setup attempted to create links' }
    [IO.File]::WriteAllBytes($testManifest,$originalManifest)
    if ($FixedEntry) {
      $badWorker = Join-Path $extracted 'bundle/worker.exe'
      $workerBytes = [IO.File]::ReadAllBytes($badWorker)
      [IO.File]::AppendAllText($badWorker,'tampered')
      $refused = Run-ExactCommand 'reject tampered package' $setupExe '--setup-package' 45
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
        throw "Invalid installed target for $link"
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
    if ((Exact-CliOutput 'installed fixed entry status' $target '--status') -cne '1.3.1d') { throw 'Installed verified browser is not 1.3.1d' }
    if ((Exact-CliOutput 'read durable update choice' $workerPath '--auto-updates') -cne 'Automatic updates: off') { throw 'Packaged duplicate must remain opt-in' }
    if ($FixedEntry) {
      $invalidArgs = Run-ExactCommand 'reject servicing through fixed entry' $target '--apply-official 1.3.1e'
      if ($invalidArgs.ExitCode -eq 0) { throw 'Fixed entry accepted a servicing action' }
      $policyPath = Join-Path $packageCache 'HwigoatTheNextUpdater/next-automatic-policy-v1'
      $policyChange=Run-ExactCommand 'enable update choice' $workerPath '--auto-updates required-after-close'
      if ($policyChange.ExitCode -ne 0 -or ((Exact-CliOutput 'read durable update choice' $workerPath '--auto-updates') -cne 'Automatic updates: required-after-close')) {throw 'Explicit policy choice must persist before repair'}
      $policyHash = (Get-FileHash -LiteralPath $policyPath -Algorithm SHA256).Hash
      $reinstall = Run-ExactCommand 'exact Setup repeat repair' $setupExe '' 75
      if ($reinstall.ExitCode -ne 0) {
        throw "Exact same fixed Setup repair exit=$($reinstall.ExitCode)"
      }
      if ((Get-FileHash -LiteralPath $policyPath -Algorithm SHA256).Hash -cne $policyHash -or
          ((Exact-CliOutput 'read durable update choice' $workerPath '--auto-updates') -cne 'Automatic updates: required-after-close')) {
        throw 'Exact same fixed Setup replaced a prior update choice'
      }
      $off=Run-ExactCommand 'disable updates before browser launch fixture' $workerPath '--auto-updates off'
      if ($off.ExitCode -ne 0 -or ((Exact-CliOutput 'read durable update choice' $workerPath '--auto-updates') -cne 'Automatic updates: off')) {throw 'Could not keep real native launch fixture offline'}
      $bytes = [IO.File]::ReadAllBytes($workerPath)
      try {
        [IO.File]::AppendAllText($workerPath,'tampered')
        $invalidWorker = Run-ExactCommand 'reject tampered installed worker' $target '--status'
        if ($invalidWorker.ExitCode -eq 0) { throw 'Fixed entry executed modified installed worker' }
        # The default double-click path reports expected install rejection in a modal.
        # Explicit --setup-package exercises the same authenticated installer without
        # blocking this negative test on the user-facing error acknowledgement.
        $refusedRepair = Run-ExactCommand 'refuse occupied modified worker on repair' $setupExe '--setup-package' 60
        if ($refusedRepair.ExitCode -eq 0 -or (Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash -ine $entryDigest) {
          throw 'Setup replaced an occupied worker or the fixed entry'
        }
      } finally {
        [IO.File]::WriteAllBytes($workerPath,$bytes)
      }
      if ((Exact-CliOutput 'installed fixed entry status' $target '--status') -cne '1.3.1d') { throw 'Restored exact packaged worker did not start' }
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
    $again = Run-ExactCommand 'repeat Setup without policy prompt' $setupExe '' 60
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
    Write-Output 'PASS: extracted product-manifest-signed offline Setup, durable verified updater, actual Programs links, clean repeat repair; tampered setup writes no shortcut.'
  } finally {
    if (Test-Path -LiteralPath $apps) { Remove-Item -LiteralPath $apps -Recurse -Force }
    $env:LOCALAPPDATA = $cache
  }
  if ($FixedEntry) {
    Write-Output 'PASS: fixed native Programs entry, digest-pinned installed worker, preserved opt-in on repeat, tamper refusal.'
    return
  }

} finally {
  $env:LOCALAPPDATA=$oldLocalAppData
  # Native WebView2 helper processes may hold profile log handles briefly after
  # the exact browser has exited. Permit normal release in the disposable CI
  # directory only; never terminate unrelated processes or suppress failure.
  $cleanupDeadline = [Diagnostics.Stopwatch]::StartNew()
  while (Test-Path -LiteralPath $work) {
    try {
      Remove-Item -LiteralPath $work -Recurse -Force -ErrorAction Stop
    } catch {
      if ($cleanupDeadline.Elapsed.TotalSeconds -ge 60) { throw }
      Write-Host 'Waiting for isolated WebView2 profile handles to release'
      Start-Sleep -Seconds 2
    }
  }
  Write-Host 'PASS: isolated fixture directory removed after native shutdown.'
}
