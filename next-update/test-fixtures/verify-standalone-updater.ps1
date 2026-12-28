param([Parameter(Mandatory)][string]$SuccessorRuntime)
$ErrorActionPreference='Stop'
$PSNativeCommandUseErrorActionPreference=$false
if ($env:GITHUB_ACTIONS -cne 'true' -or $env:RUNNER_OS -cne 'Windows') {throw 'Disposable hosted Windows fixture only'}
$work=Join-Path $env:RUNNER_TEMP ('standalone-updater-test-'+[Guid]::NewGuid().ToString('n'))
$package=Join-Path $work 'package'
$local=Join-Path $work 'localappdata'
[void](New-Item -ItemType Directory -Path @($package,$local))
$oldLocal=$env:LOCALAPPDATA
$programs=Join-Path ([Environment]::GetFolderPath('Programs')) 'Hwigoat Updater'
if(Test-Path -LiteralPath $programs){throw 'Refuse existing updater Programs fixture link'}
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
  [DllImport("user32.dll")] private static extern bool EnumChildWindows(IntPtr h, Callback cb, IntPtr p);
  public static string DialogText(IntPtr hwnd) {
    var text=new StringBuilder();
    EnumChildWindows(hwnd,(h,p)=>{var s=new StringBuilder(4096); if(GetWindowText(h,s,s.Capacity)>0)text.AppendLine(s.ToString()); return true;},IntPtr.Zero);
    return text.ToString();
  }
  [DllImport("user32.dll",CharSet=CharSet.Unicode)] private static extern IntPtr FindWindowEx(IntPtr parent,IntPtr after,string cls,string title);
  [DllImport("user32.dll",CharSet=CharSet.Unicode,EntryPoint="SendMessageW")] private static extern IntPtr SetWindowTextMessage(IntPtr hwnd,uint msg,IntPtr w,string text);
  public static bool PickManifest(IntPtr hwnd,string path){
    IntPtr field=GetDlgItem(hwnd,1148);
    if(field==IntPtr.Zero)return false;
    var cls=new StringBuilder(64);GetClassName(field,cls,cls.Capacity);
    if(cls.ToString()!="Edit"){
      IntPtr edit=IntPtr.Zero;
      EnumChildWindows(field,(h,p)=>{var c=new StringBuilder(64);GetClassName(h,c,c.Capacity);if(c.ToString()=="Edit"&&IsWindowVisible(h)){edit=h;return false;}return true;},IntPtr.Zero);
      if(edit==IntPtr.Zero)return false;field=edit;
    }
    if(SetWindowTextMessage(field,0x000c,IntPtr.Zero,path)==IntPtr.Zero)return false;
    return PostMessage(hwnd,0x0111,(IntPtr)1,GetDlgItem(hwnd,1));
  }
  public static string Title(IntPtr hwnd){var s=new StringBuilder(512);GetWindowText(hwnd,s,s.Capacity);return s.ToString();}
  public static bool CloseInformation(IntPtr hwnd){return PostMessage(hwnd,0x0010,IntPtr.Zero,IntPtr.Zero);}
  public static bool ClickActualButton(IntPtr hwnd,int id){
    IntPtr button=GetDlgItem(hwnd,id);
    return button!=IntPtr.Zero && PostMessage(button,0x00F5,IntPtr.Zero,IntPtr.Zero);
  }
}
'@


function Native([string]$label){if($LASTEXITCODE){throw "$label failed: $LASTEXITCODE"}}
function Wait-Dialog($proc,[int]$seconds=20,[switch]$Children) {
 $watch=[Diagnostics.Stopwatch]::StartNew()
 do {
  $proc.Refresh()
  if($proc.HasExited){throw "Exited before dialog: $($proc.ExitCode)"}
  $dialog=[SetupDialogs]::Find([uint32]$proc.Id)
  if($Children -and $dialog -eq [IntPtr]::Zero) {
   foreach($child in @(Get-CimInstance Win32_Process -Filter "ParentProcessId=$($proc.Id)")) {
    $dialog=[SetupDialogs]::Find([uint32]$child.ProcessId)
    if($dialog -ne [IntPtr]::Zero){break}
   }
  }
  if($dialog -ne [IntPtr]::Zero){return $dialog}
  Start-Sleep -Milliseconds 100
 }while($watch.Elapsed.TotalSeconds -lt $seconds)
 throw 'Native dialog missing'
}
function Wait-ExpectedDialog($proc,[string]$pattern,[int]$seconds=30,[switch]$Title) {
 $watch=[Diagnostics.Stopwatch]::StartNew()
 do {
  $proc.Refresh()
  if($proc.HasExited){throw "Exited before expected dialog: $pattern / $($proc.ExitCode)"}
  foreach($child in @(Get-CimInstance Win32_Process -Filter "ParentProcessId=$($proc.Id)")){
   $h=[SetupDialogs]::Find([uint32]$child.ProcessId)
   if($h -ne [IntPtr]::Zero){
    $value=if($Title){[SetupDialogs]::Title($h)}else{[SetupDialogs]::DialogText($h)}
    if($value -match $pattern){return $h}
   }
  }
  Start-Sleep -Milliseconds 200
 }while($watch.Elapsed.TotalSeconds -lt $seconds)
 throw "Expected native updater dialog missing: $pattern"
}
function Run-Bounded([string]$label,[string]$path,[string]$argumentsText,[int]$max=35) {
 Write-Host "Start $label"
 $log=Join-Path $work ([Guid]::NewGuid().ToString('n'))
 $p=Start-Process -FilePath $path -ArgumentList $argumentsText -PassThru -RedirectStandardOutput "$log.out" -RedirectStandardError "$log.err"
 try{
  if(!$p.WaitForExit($max*1000)){throw "$label timed out"}
  $out=(Get-Content -LiteralPath "$log.out" -Raw)
  $err=(Get-Content -LiteralPath "$log.err" -Raw)
  if($out){Write-Host $out};if($err){Write-Host $err}
  return [pscustomobject]@{ExitCode=$p.ExitCode;Output=("$out").Trim()}
 }finally{if(!$p.HasExited){Stop-Process -Id $p.Id -Force}}
}

function Install-Companion([string]$setup){
 $p=Start-Process -FilePath $setup -PassThru
 $h=Wait-Dialog $p
 if([SetupDialogs]::DefaultButton($h) -ne 7 -or ![SetupDialogs]::Reply($h,6)){throw 'Companion setup choice failed'}
 $watch=[Diagnostics.Stopwatch]::StartNew()
 do{
  Start-Sleep -Milliseconds 100
  $h=[SetupDialogs]::Find([uint32]$p.Id)
  if($h -ne [IntPtr]::Zero -and [SetupDialogs]::DialogText($h) -match '업데이터를 설치했습니다'){break}
 }while($watch.Elapsed.TotalSeconds -lt 30)
 if($h -eq [IntPtr]::Zero -or [SetupDialogs]::DialogText($h) -notmatch '업데이터를 설치했습니다' -or ![SetupDialogs]::CloseInformation($h) -or !$p.WaitForExit(15000) -or $p.ExitCode -ne 0){throw 'Actual companion setup did not complete'}
}
function Enroll-C($link,$manifest,[int]$autoChoice){
 $ui=Start-Process -FilePath $link -PassThru
 $h=Wait-ExpectedDialog $ui '직접 보유한 서명된 호환 제품'
 if([SetupDialogs]::DefaultButton($h) -ne 7 -or ![SetupDialogs]::Reply($h,6)){throw 'Explicit product enrollment choice failed'}
 $h=Wait-ExpectedDialog $ui '서명된 휘고트 브라우저 배포 목록 선택' 25 -Title
 if(![SetupDialogs]::PickManifest($h,$manifest)){throw 'Actual picker failed'}
 $h=Wait-ExpectedDialog $ui '요청 버전: 1.3.1d'
 if([SetupDialogs]::DefaultButton($h) -ne 7 -or ![SetupDialogs]::Reply($h,6)){throw 'Requested predecessor confirmation failed'}
 $h=Wait-ExpectedDialog $ui '필수 업데이트를 자동으로 설치할까요' 100
 if([SetupDialogs]::DefaultButton($h) -ne 7 -or ![SetupDialogs]::Reply($h,$autoChoice)){throw 'Automatic setting choice failed'}
 $h=Wait-ExpectedDialog $ui '서명된 제품 설치 확인 완료'
 if(![SetupDialogs]::CloseInformation($h) -or !$ui.WaitForExit(15000) -or $ui.ExitCode -ne 0){throw 'Enrollment UI failed'}
}
function Close-NormalBrowser($entry,$root,[int]$timeout=100){
 $p=Start-Process -FilePath $entry -PassThru
 $browser=$null
 try{
  $watch=[Diagnostics.Stopwatch]::StartNew()
  do{
   Start-Sleep -Milliseconds 250
   $browser=Get-Process -Name 'hwigoat-rust' -ErrorAction SilentlyContinue | Where-Object {$_.Path -and $_.Path.StartsWith($root,[StringComparison]::OrdinalIgnoreCase) -and $_.MainWindowHandle -ne 0} | Select-Object -First 1
  }while(!$browser -and $watch.Elapsed.TotalSeconds -lt 35)
  if(!$browser){throw 'Actual normal browser did not launch'}
  Start-Sleep -Seconds 3
  $browser.Refresh()
  Write-Host "Normal browser PID=$($browser.Id) window=$($browser.MainWindowHandle) title=$($browser.MainWindowTitle)"
  if(!$browser.CloseMainWindow()){throw 'Normal browser close request rejected'}
  if(!$browser.WaitForExit(15000)){
   $browser.Refresh()
   Write-Host "Browser still closing PID=$($browser.Id) title=$($browser.MainWindowTitle); repeating ordinary close only"
   if(!$browser.CloseMainWindow() -or !$browser.WaitForExit(45000)){throw 'Native browser refused normal close'}
  }
  if(!$p.WaitForExit($timeout*1000)){throw 'Fixed updater last-close did not finish'}
  if($p.ExitCode -ne 0){throw "Fixed updater last-close exit $($p.ExitCode)"}
 }finally{if($browser -and !$browser.HasExited){Stop-Process -Id $browser.Id -Force}}
}
try{
 $older=Join-Path $work 'old.exe'
 $initial=Resolve-Path 'fixture-inputs/hwigoat-rust.exe'
 if((Get-FileHash -LiteralPath $initial -Algorithm SHA256).Hash -ine '840d090291332477acd81f32c3ded09eb69922b0d3b8d7fd04ff888494403424'){throw 'Unexpected exact 1.3.1d bootstrap runtime'}
 Copy-Item -LiteralPath $initial -Destination $older
 $newer=Join-Path $work 'new.exe';Copy-Item -LiteralPath $SuccessorRuntime -Destination $newer
 $env:HWIGOAT_STANDALONE_FIXTURE_ROOT=Join-Path $work 'fixed-signed-feed'
 $product=go run ./next-update/test-fixtures/sign-local.go '1.3.1d' $older '1.3.1e' $newer
 Native 'Ephemeral product signed predecessor/newer and channel control fixture'
 if($product -cnotmatch '^[A-Za-z0-9+/]{43}=$'){throw 'Invalid fixture key'}
 $bundle=Join-Path $package 'bundle';[void](New-Item -ItemType Directory -Path $bundle)
 $worker=Join-Path $bundle 'worker.exe';$dispatcher=Join-Path $bundle 'dispatcher.exe';$setup=Join-Path $package 'Hwigoat-Updater-Setup.exe'
 go build -tags standalone_update_fixture -ldflags "-X main.publisherKey=$product" -o $worker ./next-update/launcher
 Native 'Build fixture-only pinned worker (fixed transport)'
 $wd=(Get-FileHash -LiteralPath $worker -Algorithm SHA256).Hash.ToLowerInvariant()
 go build -ldflags "-X main.initialWorkerDigest=$wd" -o $dispatcher ./next-update/dispatcher
 Native 'Build native fixed dispatcher'
 $dd=(Get-FileHash -LiteralPath $dispatcher -Algorithm SHA256).Hash.ToLowerInvariant()
 go build -ldflags "-X main.entryDigest=$dd -X main.workerDigest=$wd" -o $setup ./next-update/updater_setup
 Native 'Build actual pinned companion Setup'
 foreach($mode in @('explicit-ui','automatic-last-close')){
  if(Test-Path -LiteralPath $programs){Remove-Item -LiteralPath $programs -Recurse -Force}
  $env:LOCALAPPDATA=Join-Path $work $mode
  [void](New-Item -ItemType Directory -Path $env:LOCALAPPDATA)
  Install-Companion $setup
  $root=Join-Path $env:LOCALAPPDATA 'HwigoatTheNextUpdater'
  $entry=Join-Path $root 'entry\Hwigoat-Next.exe'
  $installedWorker=Join-Path $root "launcher\$wd\Hwigoat-Next.exe"
  $link=Join-Path $programs 'Hwigoat Updater.lnk'
  $auto=if($mode -eq 'explicit-ui'){7}else{6}
  Enroll-C $link (Join-Path $work 'test-bundle-1.3.1d\next-webview2-update.json') $auto
  $managedLink=Join-Path $programs 'Hwigoat Browser (managed).lnk'
  $ws=New-Object -ComObject WScript.Shell
  $ml=$ws.CreateShortcut($managedLink)
  if($ml.TargetPath -ine $entry -or $ml.Arguments -cne '--launch'){throw 'Managed launch shortcut does not point to exact fixed entry'}
  $linkHash=(Get-FileHash -LiteralPath $managedLink -Algorithm SHA256).Hash
  $profile=Join-Path $env:LOCALAPPDATA 'HwigoatTheNext131WebView2';[void](New-Item -ItemType Directory -Path $profile -Force)
  $sentinel=Join-Path $profile 'user-data-fixture.txt';[IO.File]::WriteAllText($sentinel,'preserved profile fixture')
  [IO.File]::WriteAllText((Join-Path $profile 'session.json'),'{"tabs":[{"url":"http://127.0.0.1:1/isolated","title":"Local fixture"}],"active":0}')
  $profileHash=(Get-FileHash -LiteralPath $sentinel -Algorithm SHA256).Hash
  $before=Run-Bounded 'verified predecessor status' $entry '--updater-status'
  if($before.ExitCode -ne 0 -or $before.Output -notmatch '관리되는 브라우저: 1.3.1d'){throw 'Expected authenticated predecessor'}
  # Prove tampered future assets refused, retaining initial browser and profile.
  if($mode -eq 'explicit-ui'){
   $badSig=Join-Path $env:HWIGOAT_STANDALONE_FIXTURE_ROOT 'next-webview2-update.sig'
   $origSig=[IO.File]::ReadAllBytes($badSig)
   try{
    $bad=[byte[]]$origSig.Clone();$bad[0]=if($bad[0] -eq 65){66}else{65}
    [IO.File]::WriteAllBytes($badSig,$bad)
    $rejected=Run-Bounded 'reject altered signed fixture offer' $installedWorker '--apply-official 1.3.1e' 70
    if($rejected.ExitCode -eq 0){throw 'Altered fixture offer was accepted'}
   }finally{[IO.File]::WriteAllBytes($badSig,$origSig)}
   $badArchive=Join-Path $env:HWIGOAT_STANDALONE_FIXTURE_ROOT 'Hwigoat-The-Next-1.3.1e-Windows-x64.zip'
   $origArchive=[IO.File]::ReadAllBytes($badArchive)
   try{
    $bad=[byte[]]$origArchive.Clone();$bad[0]=$bad[0] -bxor 1
    [IO.File]::WriteAllBytes($badArchive,$bad)
    $rejected=Run-Bounded 'reject altered signed fixture payload' $installedWorker '--apply-official 1.3.1e' 70
    if($rejected.ExitCode -eq 0){throw 'Altered fixture payload was accepted'}
   }finally{[IO.File]::WriteAllBytes($badArchive,$origArchive)}
   $still=Run-Bounded 'bootstrap retained after invalid offer' $entry '--updater-status'
   if($still.ExitCode -ne 0 -or $still.Output -notmatch '관리되는 브라우저: 1.3.1d' -or (Get-FileHash -LiteralPath $sentinel -Algorithm SHA256).Hash -cne $profileHash){throw 'Invalid offer changed bootstrapped state'}
   Write-Host 'PASS altered successor signature and archive refused; bootstrap and profile retained'
   $ui=Start-Process -FilePath $link -PassThru
   $h=Wait-ExpectedDialog $ui '서명된 공식 제품 업데이트가 있는지 확인'
   if([SetupDialogs]::DefaultButton($h) -ne 7 -or ![SetupDialogs]::Reply($h,6)){throw 'Update check consent failed'}
   $h=Wait-ExpectedDialog $ui '검증된 공식 업데이트: 1.3.1e' 65
   if([SetupDialogs]::DefaultButton($h) -ne 7 -or ![SetupDialogs]::Reply($h,6)){throw 'Exact version update consent failed'}
   $h=Wait-ExpectedDialog $ui '공식 제품 업데이트 설치 완료' 120
   if(![SetupDialogs]::CloseInformation($h) -or !$ui.WaitForExit(15000) -or $ui.ExitCode -ne 0){throw 'Actual official update completion failed'}
  }else{
   if($before.Output -notmatch 'required-after-close'){throw 'Explicit automatic opt-in not persisted'}
   Close-NormalBrowser $managedLink $root 120
  }
  $after=Run-Bounded 'verified newer active status' $entry '--updater-status'
  if($after.ExitCode -ne 0 -or $after.Output -notmatch '관리되는 브라우저: 1.3.1e'){throw "Expected real newer signed active version in $mode"}
  if($mode -eq 'automatic-last-close' -and $after.Output -notmatch 'required-after-close'){throw 'Automatic opt-in lost'}
  if((Get-FileHash -LiteralPath $entry -Algorithm SHA256).Hash -ine $dd -or (Get-FileHash -LiteralPath $installedWorker -Algorithm SHA256).Hash -ine $wd -or (Get-FileHash -LiteralPath $managedLink -Algorithm SHA256).Hash -cne $linkHash -or (Get-FileHash -LiteralPath $sentinel -Algorithm SHA256).Hash -cne $profileHash){throw 'Updater pins or profile changed'}
  Close-NormalBrowser $managedLink $root 120
  if((Get-FileHash -LiteralPath $sentinel -Algorithm SHA256).Hash -cne $profileHash){throw 'Profile changed after later normal launch'}
  Write-Host "PASS $mode 1.3.1d fixture to signed 1.3.1e fixture via fixed installed updater entry, exact same worker/dispatcher and user profile, normal newer launch/close"
  $ledgerPath=Join-Path $root 'next-active-v1.json'
  $applied=Get-Content -LiteralPath $ledgerPath -Raw | ConvertFrom-Json
  $priorPath=Join-Path $root $applied.previous.dir
  if($applied.previous.version -ne '1.3.1d' -or (Test-Path (Join-Path $priorPath 'hwigoat-rust.exe')) -or (Test-Path (Join-Path $priorPath 'verified.zip'))){throw 'Prior payload was not retired after committed update'}
  if(!(Test-Path (Join-Path $priorPath 'next-webview2-update.json')) -or !(Test-Path (Join-Path $priorPath 'next-webview2-update.sig'))){throw 'Recovery receipt missing'}
  # Simulate unavailable prior ZIP (isolated fixture only), no state loss.
  $available=Join-Path $env:HWIGOAT_STANDALONE_FIXTURE_ROOT 'previous/Hwigoat-The-Next-1.3.1d-Windows-x64.zip'
  $tempUnavailable=$available+'.unavailable'
  Move-Item -LiteralPath $available -Destination $tempUnavailable
  try{
    $failed=Run-Bounded 'missing prior package recovery denied' $installedWorker '--recover 1.3.1d' 70
    if($failed.ExitCode -eq 0){throw 'Unavailable recovery unexpectedly succeeded'}
    $check=Get-Content -LiteralPath $ledgerPath -Raw | ConvertFrom-Json
    if($check.active.dir -ne $applied.active.dir -or $check.floor -ne '1.3.1e'){throw 'Failed recovery changed active ledger'}
  }finally{Move-Item -LiteralPath $tempUnavailable -Destination $available}
  # Actual fixed entry native recovery confirmation; first decline then accept.
  $ui=Start-Process -FilePath $entry -ArgumentList '--recovery-ui' -PassThru
  $h=Wait-ExpectedDialog $ui '1.3.1d'
  if([SetupDialogs]::DefaultButton($h) -ne 7 -or ![SetupDialogs]::Reply($h,7) -or !$ui.WaitForExit(15000) -or $ui.ExitCode -ne 0){throw 'Native recovery decline failed'}
  $check=Get-Content -LiteralPath $ledgerPath -Raw | ConvertFrom-Json
  if($check.active.dir -ne $applied.active.dir){throw 'Decline changed active slot'}
  $ui=Start-Process -FilePath $entry -ArgumentList '--recovery-ui' -PassThru
  $h=Wait-ExpectedDialog $ui '1.3.1d'
  if([SetupDialogs]::DefaultButton($h) -ne 7 -or ![SetupDialogs]::Reply($h,6) -or !$ui.WaitForExit(120000) -or $ui.ExitCode -ne 0){throw 'Native online recovery did not complete'}
  $restored=Get-Content -LiteralPath $ledgerPath -Raw | ConvertFrom-Json
  if($restored.active.version -ne '1.3.1d' -or $restored.active.dir -eq $applied.previous.dir -or $restored.floor -ne '1.3.1e'){throw 'Recovery was not a fresh slot at unchanged high-water'}
  $restoredExe=Join-Path (Join-Path $root $restored.active.dir) 'hwigoat-rust.exe'
  if((Get-FileHash -LiteralPath $restoredExe -Algorithm SHA256).Hash -ine '840d090291332477acd81f32c3ded09eb69922b0d3b8d7fd04ff888494403424'){throw 'Restored executable did not match exact original'}
  $inactive=Join-Path $root $applied.active.dir
  if((Test-Path (Join-Path $inactive 'hwigoat-rust.exe')) -or (Test-Path (Join-Path $inactive 'verified.zip'))){throw 'Inactive newer payload was not retired after rollback'}
  Close-NormalBrowser $managedLink $root 120
  $final=Get-Content -LiteralPath $ledgerPath -Raw | ConvertFrom-Json
  if($final.active.version -ne '1.3.1d' -or $final.floor -ne '1.3.1e' -or (Get-FileHash -LiteralPath $sentinel -Algorithm SHA256).Hash -cne $profileHash){throw 'Recovered browser replayed newer release or modified profile'}
  Write-Host "PASS $mode genuine native retirement, offline failure, default-No decline, exact redownload rollback, post-rollback launch and profile preservation"

 }
}finally{
 $env:LOCALAPPDATA=$oldLocal
 Remove-Item Env:HWIGOAT_STANDALONE_FIXTURE_ROOT -ErrorAction SilentlyContinue
 if(Test-Path -LiteralPath $programs){Remove-Item -LiteralPath $programs -Force -Recurse}
}
