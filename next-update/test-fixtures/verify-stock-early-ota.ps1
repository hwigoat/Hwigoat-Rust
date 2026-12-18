param([Parameter(Mandatory=$true)][ValidateSet('v1.0.3','v1.1.2','v1.2.4','v1.2.6','v261208_1.2.6b','v261211_1.2.6')][string]$Tag)
$ErrorActionPreference='Stop'
$PSNativeCommandUseErrorActionPreference=$false
function Native([string]$Label) {
  if ($LASTEXITCODE -ne 0) { throw "$Label failed with exit code $LASTEXITCODE" }
}

$root=Join-Path $env:RUNNER_TEMP ('early-stock-'+[Guid]::NewGuid().ToString('n'))
New-Item -ItemType Directory -Path $root | Out-Null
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
$setup=Join-Path $root ($inputs[$Tag][0])
PinnedAsset $Tag ($inputs[$Tag][0]) ($inputs[$Tag][1]) $setup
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

Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
using System.Text;
public static class StockRejectDialog {
  private delegate bool EnumProc(IntPtr h,IntPtr p);
  [DllImport("user32.dll")] private static extern bool EnumWindows(EnumProc f,IntPtr p);
  [DllImport("user32.dll")] private static extern bool EnumChildWindows(IntPtr h,EnumProc f,IntPtr p);
  [DllImport("user32.dll")] private static extern bool IsWindowVisible(IntPtr h);
  [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(IntPtr h,out uint p);
  [DllImport("user32.dll",CharSet=CharSet.Unicode)] private static extern int GetWindowText(IntPtr h,StringBuilder s,int n);
  [DllImport("user32.dll",CharSet=CharSet.Unicode)] private static extern int GetClassName(IntPtr h,StringBuilder s,int n);
  [DllImport("user32.dll",CharSet=CharSet.Unicode)] private static extern IntPtr SendMessageTimeout(IntPtr h,uint m,IntPtr w,StringBuilder b,uint flags,uint tm,out IntPtr result);
  [DllImport("user32.dll")] private static extern bool PostMessage(IntPtr h,uint m,IntPtr w,IntPtr l);
  public static bool Dismiss(uint expectedPid,string expectedText) {
    bool closed=false;
    EnumWindows((h,_)=>{
      uint actual; GetWindowThreadProcessId(h,out actual);
      if (actual!=expectedPid || !IsWindowVisible(h)) return true;
      var cls=new StringBuilder(64);
      GetClassName(h,cls,cls.Capacity);
      if (cls.ToString()!="#32770") return true;
      var title=new StringBuilder(600); GetWindowText(h,title,title.Capacity);
      bool match=title.ToString().Contains(expectedText);
      EnumChildWindows(h,(c,p)=>{
        if (match) return false;
        var body=new StringBuilder(600); IntPtr ignored;
        SendMessageTimeout(c,0x000d,(IntPtr)body.Capacity,body,2,120,out ignored);
        match=body.ToString().Contains(expectedText);
        return !match;
      },IntPtr.Zero);
      if (!match) return true;
      closed=PostMessage(h,0x0010,IntPtr.Zero,IntPtr.Zero);
      return false;
    },IntPtr.Zero);
    return closed;
  }
}
'@

function Run-Stock([string]$Exe,[string[]]$ArgsList,[string]$Label,[int]$Ms=120000){
  $arg=@{FilePath=$Exe; PassThru=$true; RedirectStandardInput=$stdin; RedirectStandardOutput=(Join-Path $root "$Label.log"); RedirectStandardError=(Join-Path $root "$Label.err")}
  if ($ArgsList.Count -gt 0){$arg.ArgumentList=$ArgsList}
  $child=Start-Process @arg
  if ($Label -ceq 'authentic-stock-apply') {
    $end=[DateTime]::UtcNow.AddMilliseconds($Ms)
    $pin=Join-Path $pending 'Hwigoat_Rust_Setup_v1.2.7_x64.exe'
    $closed=$false
    while (!$child.WaitForExit(200) -and [DateTime]::UtcNow -lt $end){
      if ($closed){continue}
      $processes=@(Get-CimInstance Win32_Process -Filter "Name='Hwigoat_Rust_Setup_v1.2.7_x64.exe' OR Name='powershell.exe'")
      $pinned=$processes | Where-Object {$_.ExecutablePath -ieq $pin -and $_.ParentProcessId -eq $child.Id} | Select-Object -First 1
      if ($pinned) {
        $allowed=@($pinned)+@($processes | Where-Object {$_.ParentProcessId -eq $pinned.ProcessId -and $_.Name -ieq 'powershell.exe'})
        foreach($app in $allowed){
          if ([StockRejectDialog]::Dismiss([uint32]$app.ProcessId,'기존 휘고트의 서명된 업데이트를 통해서만 적용할 수 있습니다.')) {
            $closed=$true
            Write-Output "STOCK-REFUSAL-DIALOG $Tag expected stock v1.2.7 refusal shown and dismissed"
            break
          }
        }
      }
    }
  }
  if (!$child.WaitForExit($(if($Label -ceq 'authentic-stock-apply'){50}else{$Ms}))) { Get-Content $arg.RedirectStandardOutput,$arg.RedirectStandardError -Tail 50 -ErrorAction SilentlyContinue; throw "$Label timed out" }
  if ($child.ExitCode -ne 0) { Get-Content $arg.RedirectStandardOutput,$arg.RedirectStandardError -Tail 60; throw "$Label failed: $($child.ExitCode)" }
}
$oldLocal=$env:LOCALAPPDATA
$oldRoam=$env:APPDATA
try {
  $env:LOCALAPPDATA=$local
  $env:APPDATA=$roam
  New-Item -ItemType Directory -Path @($profile,$roam) | Out-Null
  Set-Content -LiteralPath $session -Encoding utf8NoBOM -NoNewline -Value '{"auto_update":false,"tabs":[{"url":"http://127.0.0.1:1/cohort","title":"Disposable fixture"}],"bookmarks":[{"url":"https://example.org/stock","title":"Keep stock bookmark"}]}'
  $stdin=Join-Path $root 'empty-input.txt'
  Set-Content -LiteralPath $stdin -Value '' -Encoding ascii
  Run-Stock $setup @() 'install-stock' 190000
  $win=BrowserAt $legacyExe
  $pid0=$win.Id
  CloseNormally $win
  $old=(Get-Content -LiteralPath $receipt -Raw).Trim()
  if ($old -cne $Tag.TrimStart('v')) {throw "Unexpected installer-generated receipt: $old"}
  $agent=Join-Path $legacy "update-agent-$old.exe"
  if ((Get-FileHash -LiteralPath $agent -Algorithm SHA256).Hash.ToLowerInvariant() -cne $inputs[$Tag][1]) {throw 'Stock updater changed during install'}
  $oldHash=(Get-FileHash -LiteralPath $legacyExe).Hash
  # This extra probe only reads exact stock evidence; it neither writes a
  # receipt nor makes the original updater accept a fixture signer.
  if ($Tag -cne 'v261211_1.2.6') {
    Push-Location (Resolve-Path "$PSScriptRoot/../..").Path
    try {
      go run ./next-update/test-fixtures/verify-early-admission.go $old
      Native 'Observe authenticated receipt/agent of known stock'
    } finally { Pop-Location }
  }
  if (Test-Path $pending) {throw 'Stock install had a pending update before the explicit check'}
  # The browser adopted the real upgrade modes in the 1.2.3 build chain.
  $upgradeMode=$Tag -notin @('v1.0.3','v1.1.2')
  $checkArgs=@('--check')
  if ($upgradeMode) {$checkArgs=@('--upgrade-start','127-11')}
  Run-Stock $agent $checkArgs 'authentic-stock-check' 110000
  $status=Get-Content -LiteralPath (Join-Path $legacy 'update-status.txt') -Raw
  Write-Output ("STOCK-DISCOVERY "+$Tag+" "+$status.Trim())
  $expect=@{
    'Hwigoat_Rust_Setup_v1.2.7_x64.exe'='492f8ffe64cba26909d09c8fee03fe861b622d4170c935e137b74ef3f5700e35';
    'update.json'='4c724e4a77cc3ffba58e4e42267acea2fdf2efbe4e63a5bd5869062a8e4169c3';
    'update.sig'='b48a4d0ab11636cf0a862247be318ff94830b9ab2b77db3566cece0290277140';
  }
  foreach($name in $expect.Keys){
    $path=Join-Path $pending $name
    if (!(Test-Path -LiteralPath $path -PathType Leaf) -or (Get-FileHash -LiteralPath $path).Hash.ToLowerInvariant() -cne $expect[$name]) {
      throw "Stock discovery did not stage exact known published v1.2.7.\n$status"
    }
  }
  $applyArgs=@('--apply',"$pid0")
  if ($upgradeMode) {$applyArgs=@('--upgrade-exit',"$pid0",'127-12')}
  Run-Stock $agent $applyArgs 'authentic-stock-apply' 180000
  $after=(Get-Content -LiteralPath $receipt -Raw).Trim()
  $status=Get-Content -LiteralPath (Join-Path $legacy 'update-status.txt') -Raw -ErrorAction SilentlyContinue
  $details=Get-Content -LiteralPath (Join-Path $legacy 'upgrade-last-error.txt') -Raw -ErrorAction SilentlyContinue
  $statusLine=if ($status){$status.Trim()}else{''}
  $detailLine=if ($details){$details.Trim()}else{''}
  if ($after -ceq $old) {
    if ((Get-FileHash -LiteralPath $legacyExe).Hash -cne $oldHash) {throw 'Refusal changed the stock browser'}
    Get-Content -LiteralPath (Join-Path $legacy 'install.log') -Tail 40 -ErrorAction SilentlyContinue
    Write-Output ("STOCK-RETAINED "+$Tag+" "+$statusLine+" "+$detailLine)
  } elseif($after -ceq '1.2.7') {
    $latestAgent=Join-Path $legacy 'update-agent-1.2.7.exe'
    if ((Get-FileHash -LiteralPath $latestAgent).Hash.ToLowerInvariant() -cne $expect['Hwigoat_Rust_Setup_v1.2.7_x64.exe']){throw 'Successor agent is not exact published binary'}
    $wh=Get-Process -Name 'Hwigoat Rust' -ErrorAction SilentlyContinue | Where-Object { $_.Path -and $_.Path -ieq $legacyExe -and $_.MainWindowHandle -ne 0 } | Select-Object -First 1
    if (!$wh){Start-Process -FilePath $legacyExe; $wh=BrowserAt $legacyExe}
    CloseNormally $wh
    Write-Output ("STOCK-APPLIED "+$Tag+" signed v1.2.7 actual launch and close")
  }else{throw "Unexpected transition to $after"}
  if ((Get-Content -LiteralPath $session -Raw) -notmatch 'Keep stock bookmark') {throw 'Existing bookmark lost'}
} finally {
  $env:LOCALAPPDATA=$oldLocal
  $env:APPDATA=$oldRoam
}
exit 0
