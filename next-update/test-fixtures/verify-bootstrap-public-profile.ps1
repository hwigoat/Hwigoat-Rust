param([Parameter(Mandatory)][string]$Candidate,[Parameter(Mandatory)][string]$PublicZip)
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
 $Candidate=(Resolve-Path -LiteralPath $Candidate).Path
 $PublicZip=(Resolve-Path -LiteralPath $PublicZip).Path
 if((Get-FileHash -LiteralPath $PublicZip -Algorithm SHA256).Hash -ine '91f1d3b6abdccf547ae8ea722d735501d7af92c77b4698b75c3826a4666cf493'){throw 'Unexpected exact public 1.3.1c archive'}
 $public=Join-Path $work 'public-archive'
 Expand-Archive -LiteralPath $PublicZip -DestinationPath $public
 $old=Join-Path $public 'hwigoat-rust.exe'
 if((Get-FileHash -LiteralPath $old -Algorithm SHA256).Hash -ine '6f12544097c7757baf7982f1a8f5d3dd02aad4a91750ebe0e67a6d7e6fb1fd8d'){throw 'Public runtime identity mismatch'}
 $inventory=Get-Content -LiteralPath (Join-Path $Candidate 'INTERNAL-BOOTSTRAP-REVIEW.json') -Raw | ConvertFrom-Json
 if($inventory.classification -cne 'INTERNAL COMPATIBLE INITIAL PACKAGE ONLY - NOT FOR DISTRIBUTION' -or $inventory.source_commit -cne '8626a645a1e821bacb2953983efddae1192a1838'){throw 'Wrong candidate evidence'}
 foreach($name in @('Hwigoat-Updater-Setup.exe','bundle/dispatcher.exe','bundle/worker.exe','initial-product/Hwigoat-The-Next-1.3.1d-Windows-x64.zip','initial-product/next-webview2-update.json','initial-product/next-webview2-update.sig')){
  if((Get-FileHash -LiteralPath (Join-Path $Candidate $name) -Algorithm SHA256).Hash -ine $inventory.files_sha256.$name){throw "Candidate bytes changed: $name"}
 }
 $env:LOCALAPPDATA=$local
 $profile=Join-Path $local 'HwigoatTheNext131WebView2'
 [void](New-Item -ItemType Directory -Path $profile)
 $session=Join-Path $profile 'session.json';$sentinel=Join-Path $profile 'test-profile-sentinel.txt'
 $seedUrl='http://127.0.0.1:1/old-public-profile-fixture'
 [IO.File]::WriteAllText($session, ('{"tabs":[{"url":"'+$seedUrl+'","title":"Historical managed-profile fixture"}],"active":0}'))
 [IO.File]::WriteAllText($sentinel,'historical user profile fixture')
 $sentinelHash=(Get-FileHash -LiteralPath $sentinel -Algorithm SHA256).Hash
 Close-NormalBrowser $old $public
 $oldSaved=Get-Content -LiteralPath $session -Raw | ConvertFrom-Json
 if(($oldSaved | ConvertTo-Json -Depth 20 -Compress) -notlike "*$seedUrl*"){throw 'Existing public 1.3.1c did not preserve its fixture URL'}
 $oldSessionHash=(Get-FileHash -LiteralPath $session -Algorithm SHA256).Hash
 Write-Host 'PASS actual immutable public 1.3.1c native launch/close and existing profile tab saved'
 Install-Companion (Join-Path $Candidate 'Hwigoat-Updater-Setup.exe')
 $root=Join-Path $local 'HwigoatTheNextUpdater';$entry=Join-Path $root 'entry\Hwigoat-Next.exe'
 $link=Join-Path $programs 'Hwigoat Updater.lnk'
 Enroll-C $link (Join-Path $Candidate 'initial-product\next-webview2-update.json') 7
 if((Get-FileHash -LiteralPath $session -Algorithm SHA256).Hash -cne $oldSessionHash -or (Get-FileHash -LiteralPath $sentinel -Algorithm SHA256).Hash -cne $sentinelHash){throw 'Companion or readiness enrollment modified existing normal browser profile'}
 $managed=Join-Path $programs 'Hwigoat Browser (managed).lnk'
 $ws=New-Object -ComObject WScript.Shell
 $ml=$ws.CreateShortcut($managed)
 if($ml.TargetPath -ine $entry -or $ml.Arguments -cne '--launch'){throw 'Managed entry wrong'}
 $status=Run-Bounded 'offline initial product status' $entry '--updater-status'
 if($status.ExitCode -ne 0 -or $status.Output -notmatch '관리되는 브라우저: 1.3.1d' -or $status.Output -notmatch '원격 운영 정책 미연결'){throw 'Initial exact product or owner state wrong'}
 Close-NormalBrowser $managed $root
 $newSaved=Get-Content -LiteralPath $session -Raw | ConvertFrom-Json
 if(($newSaved | ConvertTo-Json -Depth 20 -Compress) -notlike "*$seedUrl*" -or (Get-FileHash -LiteralPath $sentinel -Algorithm SHA256).Hash -cne $sentinelHash){throw 'Normal compatible first launch lost actual historical profile URL or sentinel'}
 if((Get-FileHash -LiteralPath $old -Algorithm SHA256).Hash -ine '6f12544097c7757baf7982f1a8f5d3dd02aad4a91750ebe0e67a6d7e6fb1fd8d'){throw 'Existing unmanaged executable changed'}
 Write-Host 'PASS actual old public 1.3.1c -> user consented offline 1.3.1d bootstrap + actual managed icon native normal close; old exe unchanged, previously saved URL and profile sentinel retained; no cookie/history promise, no public OTA.'
}finally{
 $env:LOCALAPPDATA=$oldLocal
 if(Test-Path -LiteralPath $programs){Remove-Item -LiteralPath $programs -Force -Recurse}
}
