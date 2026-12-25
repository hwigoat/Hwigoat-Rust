param([Parameter(Mandatory)][string]$ReviewedProductPublicFile,[Parameter(Mandatory)][string]$ReviewedProductBundle,[Parameter(Mandatory)][string]$CandidateOutput)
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
 $h=Wait-ExpectedDialog $ui '요청 버전: 1.3.1c'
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

function Start-Bootstrap($setup){
 $p=Start-Process -FilePath $setup -PassThru
 $h=Wait-Dialog $p
 if([SetupDialogs]::DialogText($h) -notmatch '초기 브라우저 설치는 다음 단계에서 별도로 확인' -or [SetupDialogs]::DefaultButton($h) -ne 7 -or ![SetupDialogs]::Reply($h,6)){throw 'First companion setup confirmation failed'}
 return $p
}
function Wait-SetupFailure($p,[string]$label){
 $watch=[Diagnostics.Stopwatch]::StartNew()
 do{
  Start-Sleep -Milliseconds 150
  $p.Refresh()
  if($p.HasExited){throw "$label exited before expected error acknowledgement: $($p.ExitCode)"}
  $h=[SetupDialogs]::Find([uint32]$p.Id)
  if($h -ne [IntPtr]::Zero -and [SetupDialogs]::DialogText($h) -match '설치하지 못했습니다'){break}
 }while($watch.Elapsed.TotalSeconds -lt 40)
 if($h -eq [IntPtr]::Zero -or [SetupDialogs]::DialogText($h) -notmatch '설치하지 못했습니다' -or ![SetupDialogs]::CloseInformation($h) -or !$p.WaitForExit(15000) -or $p.ExitCode -eq 0){throw "$label did not report failure"}
}
try{
 if(Test-Path -LiteralPath $CandidateOutput){throw 'Candidate output already exists'}
 $package=$CandidateOutput
 $bundle=Join-Path $package 'bundle'
 $initial=Join-Path $package 'initial-product'
 [void](New-Item -ItemType Directory -Path @($bundle,$initial))
 foreach($name in @('next-webview2-update.json','next-webview2-update.sig','Hwigoat-The-Next-1.3.1d-Windows-x64.zip')){
  Copy-Item -LiteralPath (Join-Path $ReviewedProductBundle $name) -Destination $initial
 }
 $manifest=Join-Path $initial 'next-webview2-update.json'
 $manifestHash='b91f36ea7ab6cd869c2790e05e8b92e12f5a9923a0603f745ba391f7732335e5'
 if((Get-FileHash -LiteralPath $manifest -Algorithm SHA256).Hash -ine $manifestHash){throw 'Exact original product manifest mismatch'}
 $product=(Get-Content -LiteralPath $ReviewedProductPublicFile -Raw).Trim()
 if($product -cnotmatch '^[A-Za-z0-9+/]{43}=$'){throw 'Product key malformed'}
 $worker=Join-Path $bundle 'worker.exe';$dispatcher=Join-Path $bundle 'dispatcher.exe';$setup=Join-Path $package 'Hwigoat-Updater-Setup.exe'
 go build -ldflags "-X main.publisherKey=$product -X main.initialProductTag=1.3.1d -X main.initialManifestDigest=$manifestHash" -o $worker ./next-update/launcher
 Native 'Build original-product-pinned initial product worker'
 $wd=(Get-FileHash -LiteralPath $worker -Algorithm SHA256).Hash.ToLowerInvariant()
 go build -ldflags "-X main.initialWorkerDigest=$wd" -o $dispatcher ./next-update/dispatcher
 Native 'Build fixed dispatcher'
 $dd=(Get-FileHash -LiteralPath $dispatcher -Algorithm SHA256).Hash.ToLowerInvariant()
 go build -ldflags "-X main.entryDigest=$dd -X main.workerDigest=$wd -X main.initialProductTag=1.3.1d" -o $setup ./next-update/updater_setup
 Native 'Build exact initial product Setup'
 $env:LOCALAPPDATA=$local
 $profile=Join-Path $local 'HwigoatTheNext131WebView2'
 [void](New-Item -ItemType Directory -Path $profile)
 $sentinel=Join-Path $profile 'user-fixture.txt';[IO.File]::WriteAllText($sentinel,'retained profile')
 $session=Join-Path $profile 'session.json';[IO.File]::WriteAllText($session,'{"tabs":[{"url":"http://127.0.0.1:1/initial-consent-fixture","title":"Existing fixture"}],"active":0}')
 $sentinelHash=(Get-FileHash -LiteralPath $sentinel -Algorithm SHA256).Hash
 $sessionHash=(Get-FileHash -LiteralPath $session -Algorithm SHA256).Hash
 $root=Join-Path $local 'HwigoatTheNextUpdater';$entry=Join-Path $root 'entry\Hwigoat-Next.exe'
 $installedWorker=Join-Path $root "launcher\$wd\Hwigoat-Next.exe"
 $p=Start-Process -FilePath $setup -PassThru
 $h=Wait-Dialog $p
 if([SetupDialogs]::DefaultButton($h) -ne 7 -or ![SetupDialogs]::Reply($h,7) -or !$p.WaitForExit(15000) -or $p.ExitCode -ne 0 -or (Test-Path -LiteralPath $root)){throw 'First setup decline created managed state'}
 $p=Start-Bootstrap $setup
 $h=Wait-ExpectedDialog $p '포함된 서명된 초기 브라우저 1.3.1d'
 if([SetupDialogs]::DefaultButton($h) -ne 7 -or ![SetupDialogs]::Reply($h,7)){throw 'Initial browser default decline failed'}
 $h=Wait-ExpectedDialog $p '업데이터만 설치했습니다'
 if(![SetupDialogs]::CloseInformation($h) -or !$p.WaitForExit(15000) -or $p.ExitCode -ne 0){throw 'Updater-only setup did not finish'}
 $status=Run-Bounded 'declined initial product' $entry '--updater-status'
 if($status.ExitCode -ne 0 -or $status.Output -notmatch '관리되는 브라우저 없음'){throw 'Initial product declined but browser was managed'}
 $rejected=Run-Bounded 'fixed entry disallows initial install command' $entry "--bootstrap-initial-ui 1.3.1d `"$initial`""
 if($rejected.ExitCode -eq 0){throw 'Dispatcher accepted new arbitrary install action'}
 $foreign=Join-Path $work 'foreign-product';Copy-Item -LiteralPath $initial -Destination $foreign -Recurse
 $rejected=Run-Bounded 'worker refuses alternate initial folder' $installedWorker "--bootstrap-initial-ui 1.3.1d `"$foreign`""
 if($rejected.ExitCode -eq 0){throw 'Arbitrary foreign package path accepted'}
 $original=[IO.File]::ReadAllBytes($manifest)
 try{
  [IO.File]::AppendAllText($manifest,' ')
  $p=Start-Bootstrap $setup
  $watch=[Diagnostics.Stopwatch]::StartNew()
  do{
   Start-Sleep -Milliseconds 150
   $p.Refresh()
   if($p.HasExited){throw "Tampered Setup exited before expected error acknowledgement: $($p.ExitCode)"}
   $h=[SetupDialogs]::Find([uint32]$p.Id)
   if($h -ne [IntPtr]::Zero -and [SetupDialogs]::DialogText($h) -match '설치하지 못했습니다'){break}
  }while($watch.Elapsed.TotalSeconds -lt 40)
  if($h -eq [IntPtr]::Zero -or [SetupDialogs]::DialogText($h) -notmatch '설치하지 못했습니다' -or ![SetupDialogs]::CloseInformation($h) -or !$p.WaitForExit(15000) -or $p.ExitCode -eq 0){throw 'Tampered initial pin not rejected by actual Setup'}
 }finally{[IO.File]::WriteAllBytes($manifest,$original)}
 $status=Run-Bounded 'tampered initial product' $entry '--updater-status'
 if($status.ExitCode -ne 0 -or $status.Output -notmatch '관리되는 브라우저 없음' -or (Get-FileHash -LiteralPath $session -Algorithm SHA256).Hash -cne $sessionHash){throw 'Tampered bundle changed prior state'}
 $p=Start-Bootstrap $setup
 $h=Wait-ExpectedDialog $p '포함된 서명된 초기 브라우저 1.3.1d'
 if([SetupDialogs]::DefaultButton($h) -ne 7 -or ![SetupDialogs]::Reply($h,6)){throw 'Explicit initial product install consent failed'}
 $h=Wait-ExpectedDialog $p '필수 업데이트를 자동으로 설치할까요' 100
 if([SetupDialogs]::DefaultButton($h) -ne 7){throw 'First-run default No missing'}
 # Interrupt only the exact fixture child after the verified active pointer
 # committed but before the first automatic-choice decision. A real power
 # failure is NOT simulated on the OS; this isolated process is disposed.
 $children=@(Get-CimInstance Win32_Process -Filter "ParentProcessId=$($p.Id)" | Where-Object {$_.ExecutablePath -and $_.ExecutablePath -ieq $installedWorker})
 if($children.Count -ne 1 -or [SetupDialogs]::Find([uint32]$children[0].ProcessId) -ne $h -or (Get-FileHash -LiteralPath $installedWorker -Algorithm SHA256).Hash -ine $wd){throw 'Cannot prove ownership of exact disposable fixture child'}
 Stop-Process -Id $children[0].ProcessId -Force
 Wait-SetupFailure $p 'Interrupted fixture child'
 $policyRecord=Join-Path $root 'next-automatic-policy-v1'
 if(Test-Path -LiteralPath $policyRecord){throw 'Interruption wrote a consent choice'}
 $status=Run-Bounded 'interrupted committed initial slot' $entry '--updater-status'
 if($status.ExitCode -ne 0 -or $status.Output -notmatch '관리되는 브라우저: 1.3.1d' -or $status.Output -notmatch '자동 업데이트 설정: off'){throw 'Interrupted committed slot was lost or implicitly opted in'}
 if((Get-FileHash -LiteralPath $session -Algorithm SHA256).Hash -cne $sessionHash){throw 'Interruption altered existing normal profile'}
 $p=Start-Bootstrap $setup
 $h=Wait-ExpectedDialog $p '필수 업데이트를 자동으로 설치할까요' 100
 if([SetupDialogs]::DefaultButton($h) -ne 7 -or ![SetupDialogs]::Reply($h,7)){throw 'Recovered independent auto consent failed'}
 $h=Wait-ExpectedDialog $p '미완료 업데이트 선택을 마쳤습니다'
 if(![SetupDialogs]::CloseInformation($h) -or !$p.WaitForExit(15000) -or $p.ExitCode -ne 0){throw 'Interrupted setup did not resume on valid active slot'}
 if(!(Test-Path -LiteralPath $policyRecord) -or (Get-Content -LiteralPath $policyRecord -Raw).Trim() -cne 'off'){throw 'Recovered explicit choice was not durable'}
 Write-Host 'PASS interrupted first-run choice resumed exactly on verified active product; no implicit consent or reinstallation'
 $status=Run-Bounded 'authentic initial installed status' $entry '--updater-status'
 if($status.ExitCode -ne 0 -or $status.Output -notmatch '관리되는 브라우저: 1.3.1d' -or $status.Output -notmatch '자동 업데이트 설정: off' -or $status.Output -notmatch '원격 운영 정책 미연결'){throw 'Expected authentic installed inactive-auto initial browser'}
 if((Get-FileHash -LiteralPath $session -Algorithm SHA256).Hash -cne $sessionHash -or (Get-FileHash -LiteralPath $sentinel -Algorithm SHA256).Hash -cne $sentinelHash){throw 'Initial setup altered existing profile'}
 $choice=Run-Bounded 'explicit opt-in for repeat-setup preservation fixture' $installedWorker '--auto-updates required-after-close'
 if($choice.ExitCode -ne 0){throw 'Test could not set opted-in policy'}
 $p=Start-Bootstrap $setup
 $h=Wait-ExpectedDialog $p '이미 관리 중인 브라우저 1.3.1d'
 if(![SetupDialogs]::CloseInformation($h) -or !$p.WaitForExit(15000) -or $p.ExitCode -ne 0){throw 'Repeat setup did not preserve managed product'}
 $status=Run-Bounded 'repeat preserved policy' $entry '--updater-status'
 if($status.ExitCode -ne 0 -or $status.Output -notmatch 'required-after-close'){throw 'Repeat setup lost existing auto consent'}
 $priorPolicy=[IO.File]::ReadAllBytes($policyRecord)
 try{
  [IO.File]::WriteAllText($policyRecord,'CORRUPTED-FIXTURE-POLICY')
  $badHash=(Get-FileHash -LiteralPath $policyRecord -Algorithm SHA256).Hash
  $p=Start-Bootstrap $setup
  Wait-SetupFailure $p 'Invalid local policy receipt'
  if((Get-FileHash -LiteralPath $policyRecord -Algorithm SHA256).Hash -cne $badHash){throw 'Corrupt local policy was reset instead of preserved'}
 }finally{[IO.File]::WriteAllBytes($policyRecord,$priorPolicy)}
 $receipt=Join-Path $root 'next-app-maintenance-receipt-v1'
 try{
  [IO.File]::WriteAllText($receipt,'STALE-FIXTURE-OWNER-RECEIPT')
  $oldReceiptHash=(Get-FileHash -LiteralPath $receipt -Algorithm SHA256).Hash
  $p=Start-Bootstrap $setup
  Wait-SetupFailure $p 'Stale owner enrollment receipt'
  if((Get-FileHash -LiteralPath $receipt -Algorithm SHA256).Hash -cne $oldReceiptHash -or (Get-Content -LiteralPath $policyRecord -Raw).Trim() -cne 'required-after-close'){throw 'Stale enrollment or existing consent changed'}
 }finally{Remove-Item -LiteralPath $receipt -Force}
 Write-Host 'PASS malformed policy and stale owner enrollment blocked; records and prior policy preserved'
 $choice=Run-Bounded 'disable automatic update before native launch' $installedWorker '--auto-updates off'
 if($choice.ExitCode -ne 0){throw 'Fixture disable failed'}
 $managed=Join-Path $programs 'Hwigoat Browser (managed).lnk'
 Close-NormalBrowser $managed $root
 if((Get-FileHash -LiteralPath $sentinel -Algorithm SHA256).Hash -cne $sentinelHash){throw 'Managed launch lost existing sentinel'}
 $inv=@{}
 foreach($name in @('Hwigoat-Updater-Setup.exe','bundle/dispatcher.exe','bundle/worker.exe','initial-product/next-webview2-update.json','initial-product/next-webview2-update.sig','initial-product/Hwigoat-The-Next-1.3.1d-Windows-x64.zip')){
  $inv[$name]=(Get-FileHash -LiteralPath (Join-Path $package $name) -Algorithm SHA256).Hash.ToLowerInvariant()
 }
 if($inv['initial-product/next-webview2-update.json'] -cne $manifestHash -or $inv['initial-product/next-webview2-update.sig'] -cne '71fa0ce4c45b56c4baa8f449742f633fb4bae447a36faf2dc4ac7ca45b71f622' -or $inv['initial-product/Hwigoat-The-Next-1.3.1d-Windows-x64.zip'] -cne '363ce6681fadacd68134eb046b4802f374777161212101c4d3a321613e96097b'){throw 'Original product bytes changed'}
 [IO.File]::WriteAllText((Join-Path $package 'INTERNAL-BOOTSTRAP-REVIEW.json'),(@{source_commit=$env:GITHUB_SHA;run_id=$env:GITHUB_RUN_ID;classification='INTERNAL CONSENT INTERRUPTION REPAIR NOT FOR DISTRIBUTION';owner_policy='not provisioned';authenticode='NOT SIGNED';files_sha256=$inv}|ConvertTo-Json -Depth 6))
 Write-Host 'PASS interrupted setup repair: first decline, initial decline, foreign path and dispatcher refusal, tampered manifest refusal, exact original signed initial browser install, independent auto consent, repeat preserved opt-in, existing profile untouched before launch, normal managed launch/close. No new signing or public rollout.'
}finally{
 $env:LOCALAPPDATA=$oldLocal
 if(Test-Path -LiteralPath $programs){Remove-Item -LiteralPath $programs -Force -Recurse}
}
