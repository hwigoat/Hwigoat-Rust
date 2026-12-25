param([Parameter(Mandatory)][string]$ReviewedProductPublicFile,[Parameter(Mandatory)][string]$ReviewedProductBundle,[Parameter(Mandatory)][string]$CandidateOutput,[string]$UnsignedCandidateOutput)
$ErrorActionPreference='Stop'
$PSNativeCommandUseErrorActionPreference=$false
if ($env:GITHUB_ACTIONS -cne 'true' -or $env:RUNNER_OS -cne 'Windows') {throw 'Disposable hosted Windows fixture only'}
$work=Join-Path $env:RUNNER_TEMP ('standalone-updater-test-'+[Guid]::NewGuid().ToString('n'))
if(Test-Path -LiteralPath $CandidateOutput){throw 'Bootstrap candidate output occupied'}
$package=$CandidateOutput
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
try {
 if($ReviewedProductPublicFile){
  if(!$UnsignedCandidateOutput -and !$ReviewedProductBundle){throw 'Public-key verification requires explicit internal candidate output or reviewed signed bundle'}
  $product=(Get-Content -LiteralPath $ReviewedProductPublicFile -Raw).Trim()
  if($product -cnotmatch '^[A-Za-z0-9+/]{43}=$'){throw 'Invalid reviewed public product key'}
  $rawKey=[Convert]::FromBase64String($product)
  $keyHash=[Convert]::ToHexString([Security.Cryptography.SHA256]::HashData($rawKey)).ToLowerInvariant()
  if($keyHash -cne '3e91ad3eb28e20a9328cd6ec6ef3b784dbdf0d20647e88452c16c7954cdd073e'){throw 'Public anchor mismatch'}
 } else {
 $input=Resolve-Path 'fixture-inputs/hwigoat-rust.exe'
 if ((Get-FileHash -LiteralPath $input -Algorithm SHA256).Hash -ine '840d090291332477acd81f32c3ded09eb69922b0d3b8d7fd04ff888494403424'){throw 'Wrong isolated compatible test runtime'}
 Copy-Item -LiteralPath $input -Destination (Join-Path $work 'hwigoat-rust.exe')
 $runtime=Join-Path $work 'hwigoat-rust.exe'
 $product=go run ./next-update/test-fixtures/sign-local.go '1.3.1c' $runtime '1.3.1d' $runtime
 Native 'Generate disposable product fixture key'
 if($product -cnotmatch '^[A-Za-z0-9+/]{43}=$'){throw 'Invalid fixture product key'}
 }
 $bundle=Join-Path $package 'bundle'
 [void](New-Item -ItemType Directory -Path $bundle)
 $worker=Join-Path $bundle 'worker.exe'
 $dispatcher=Join-Path $bundle 'dispatcher.exe'
 $setup=Join-Path $package 'Hwigoat-Updater-Setup.exe'
 go build -ldflags "-X main.publisherKey=$product" -o $worker ./next-update/launcher
 Native 'Build deliberately unprovisioned worker pinned only to fixture product identity'
 $wd=(Get-FileHash -LiteralPath $worker -Algorithm SHA256).Hash.ToLowerInvariant()
 go build -ldflags "-X main.initialWorkerDigest=$wd" -o $dispatcher ./next-update/dispatcher
 Native 'Build fixture dispatcher'
 $dd=(Get-FileHash -LiteralPath $dispatcher -Algorithm SHA256).Hash.ToLowerInvariant()
 go build -ldflags "-X main.entryDigest=$dd -X main.workerDigest=$wd" -o $setup ./next-update/updater_setup
 Native 'Build actual standalone updater setup'
 $env:LOCALAPPDATA=$local
 $legacy=Join-Path $local 'HwigoatRustSetup'
 [void](New-Item -ItemType Directory -Path $legacy)
 $sentinel=Join-Path $legacy 'installed-version.txt'
 [IO.File]::WriteAllText($sentinel,'legacy-not-managed')
 $legacyHash=(Get-FileHash -LiteralPath $sentinel -Algorithm SHA256).Hash
 $root=Join-Path $local 'HwigoatTheNextUpdater'
 # Native user declines: no install and no shortcut.
 $p=Start-Process -FilePath $setup -PassThru
 $h=Wait-Dialog $p
 if([SetupDialogs]::DefaultButton($h) -ne 7 -or ![SetupDialogs]::Reply($h,7) -or !$p.WaitForExit(10000) -or $p.ExitCode -ne 0){throw 'Standalone decline did not complete normally'}
 if((Test-Path -LiteralPath $root) -or (Test-Path -LiteralPath $programs)){throw 'Decline unexpectedly installed anything'}
 # Native user explicitly agrees, then acknowledges result modal.
 $p=Start-Process -FilePath $setup -PassThru -RedirectStandardOutput (Join-Path $work 'setup.out') -RedirectStandardError (Join-Path $work 'setup.err')
 $h=Wait-Dialog $p
 if([SetupDialogs]::DefaultButton($h) -ne 7 -or ![SetupDialogs]::Reply($h,6)){throw 'Standalone installer consent failed'}
 Write-Host 'Standalone explicit Yes selected'
 $watch=[Diagnostics.Stopwatch]::StartNew()
 do{
  Start-Sleep -Milliseconds 100
  $p.Refresh()
  if($p.HasExited){break}
  $ok=[SetupDialogs]::Find([uint32]$p.Id)
  if($ok -ne [IntPtr]::Zero -and [SetupDialogs]::DefaultButton($ok) -eq 1){break}
 }while($watch.Elapsed.TotalSeconds -lt 30)
 if(!$p.HasExited){
   if($ok -eq [IntPtr]::Zero -or [SetupDialogs]::DefaultButton($ok) -ne 1){throw 'Standalone result dialog missing'}
   $visible=[SetupDialogs]::DialogText($ok)
   Write-Host "Observed standalone result dialog: $visible"
   if($visible -notmatch '업데이터를 설치했습니다'){throw "Unexpected installer result: $visible"}
   if(![SetupDialogs]::CloseInformation($ok)){throw 'Could not close actual success information dialog'}
   if(!$p.WaitForExit(15000)){throw 'Standalone process did not terminate after actual result button acknowledgement'}
 }
 Get-Content -LiteralPath (Join-Path $work 'setup.out'),(Join-Path $work 'setup.err') | Write-Host
 if($p.ExitCode -ne 0){throw "Standalone install failed: exit=$($p.ExitCode)"}
 Write-Host 'Standalone result acknowledged and install exited normally'
 $entry=Join-Path $root 'entry\Hwigoat-Next.exe'
 $installedWorker=Join-Path $root "launcher\$wd\Hwigoat-Next.exe"
 if((Get-FileHash -LiteralPath $entry -Algorithm SHA256).Hash -ine $dd -or (Get-FileHash -LiteralPath $installedWorker -Algorithm SHA256).Hash -ine $wd){throw 'Installed companion pins differ'}
 $link=Join-Path $programs 'Hwigoat Updater.lnk'
 $ws=New-Object -ComObject WScript.Shell
 $l=$ws.CreateShortcut($link)
 if($l.TargetPath -ine $entry -or $l.Arguments -cne '--updater-status-ui'){throw 'Wrong standalone updater status entry'}
 $status=Run-Bounded 'unmanaged companion status' $entry '--updater-status'
 if($status.ExitCode -ne 0 -or $status.Output -notmatch '관리되는 브라우저 없음' -or $status.Output -notmatch '원격 운영 정책 미연결'){throw 'Companion falsely asserted enrollment/connection'}
 $p=Start-Process -FilePath $link -PassThru
 $h=Wait-Dialog $p 20 -Children
 $visible=[SetupDialogs]::DialogText($h)
 if($visible -notmatch '관리되는 브라우저 없음'){throw "Unexpected actual shortcut status: $visible"}
 if([SetupDialogs]::DefaultButton($h) -ne 7 -or ![SetupDialogs]::Reply($h,7) -or !$p.WaitForExit(15000) -or $p.ExitCode -ne 0){throw 'Real standalone updater status shortcut failed'}
 if((Get-FileHash -LiteralPath $sentinel -Algorithm SHA256).Hash -cne $legacyHash){throw 'Standalone install touched legacy data'}
 # Exact repair rejects an occupied modified worker; never overwrites it.
 $orig=[IO.File]::ReadAllBytes($installedWorker)
 try{
  [IO.File]::AppendAllText($installedWorker,'tampered')
  $refused=Run-Bounded 'refuse foreign occupied companion' $setup '--install-updater-only'
  if($refused.ExitCode -eq 0 -or (Get-FileHash -LiteralPath $installedWorker -Algorithm SHA256).Hash -ieq $wd){throw 'Tampered occupied worker was replaced'}
 }finally{[IO.File]::WriteAllBytes($installedWorker,$orig)}
 $repair=Run-Bounded 'exact standalone repair' $setup '--install-updater-only'
 if($repair.ExitCode -ne 0){throw 'Exact standalone repair failed'}
 if($ReviewedProductPublicFile -and !$ReviewedProductBundle){
  # Exact real-public-key candidate exits before any fixture-signed app enrollment.
  if(Test-Path -LiteralPath $UnsignedCandidateOutput){throw 'Candidate output already occupied'}
  [void](New-Item -ItemType Directory -Path $UnsignedCandidateOutput)
  Copy-Item -LiteralPath $setup -Destination (Join-Path $UnsignedCandidateOutput 'Hwigoat-Updater-Setup.exe')
  Copy-Item -LiteralPath $bundle -Destination $UnsignedCandidateOutput -Recurse
  $inv=@{}
  foreach($p in @('Hwigoat-Updater-Setup.exe','bundle/dispatcher.exe','bundle/worker.exe')){$inv[$p]=(Get-FileHash -LiteralPath (Join-Path $UnsignedCandidateOutput $p) -Algorithm SHA256).Hash.ToLowerInvariant()}
  [IO.File]::WriteAllText((Join-Path $UnsignedCandidateOutput 'INTERNAL-UNSIGNED-REVIEW.json'),(@{source_commit=$env:GITHUB_SHA;run_id=$env:GITHUB_RUN_ID;product_public_sha256=$keyHash;owner_policy='not provisioned';authenticode='NOT SIGNED - NOT FOR DISTRIBUTION';executable_sha256=$inv}|ConvertTo-Json -Depth 6))
  Write-Host 'PASS exact audited production-public-key candidate native setup, pinned status shortcut, tamper refusal, repair, unmanaged data unchanged. Unsigned internal review only.'
  return
 }
 # Separate explicit compatible-app enrollment; never performed by standalone Setup.
 $dBundle=Join-Path $package 'initial-product'
 if($ReviewedProductBundle){
  if(!$ReviewedProductPublicFile){throw 'Reviewed signed bundle requires independently audited public product key'}
  [void](New-Item -ItemType Directory -Path $dBundle)
  foreach($name in @('next-webview2-update.json','next-webview2-update.sig','Hwigoat-The-Next-1.3.1d-Windows-x64.zip')){
   Copy-Item -LiteralPath (Join-Path $ReviewedProductBundle $name) -Destination $dBundle
  }
  if((Get-FileHash -LiteralPath (Join-Path $dBundle 'next-webview2-update.json') -Algorithm SHA256).Hash -ine 'b91f36ea7ab6cd869c2790e05e8b92e12f5a9923a0603f745ba391f7732335e5'){throw 'Exact reviewed product manifest mismatch'}
  Write-Host 'Testing only immutable previously product-signed compatible browser bytes, copied into disposable fixture; no re-signing or public deployment'
 }
 $sigPath=Join-Path $dBundle 'next-webview2-update.sig'
 $originalSig=[IO.File]::ReadAllBytes($sigPath)
 try{
  [IO.File]::WriteAllText($sigPath,('A'*86+'=='))
  $rejected=Run-Bounded 'reject unauthenticated first package' $installedWorker "--install 1.3.1d `"$dBundle`"" 100
  if($rejected.ExitCode -eq 0){throw 'Unsigned or forged product install accepted'}
 }finally{[IO.File]::WriteAllBytes($sigPath,$originalSig)}
 # Actual Start Menu updater chooses an authenticated local package, not a CLI bypass.
 $ui=Start-Process -FilePath $link -PassThru
 $h=Wait-ExpectedDialog $ui '직접 보유한 서명된 호환 제품'
 if([SetupDialogs]::DefaultButton($h) -ne 7 -or ![SetupDialogs]::Reply($h,6)){throw 'Explicit product enrollment choice failed'}
 $h=Wait-ExpectedDialog $ui '서명된 휘고트 브라우저 배포 목록 선택' 25 -Title
 if(![SetupDialogs]::PickManifest($h,(Join-Path $dBundle 'next-webview2-update.json'))){throw 'Actual native manifest picker failed'}
 $h=Wait-ExpectedDialog $ui '요청 버전: 1.3.1d'
 if([SetupDialogs]::DefaultButton($h) -ne 7 -or ![SetupDialogs]::Reply($h,6)){throw 'Requested package confirmation failed'}
 $h=Wait-ExpectedDialog $ui '필수 업데이트를 자동으로 설치할까요' 100
 if([SetupDialogs]::DefaultButton($h) -ne 7 -or ![SetupDialogs]::Reply($h,7)){throw 'Automatic setting consent failed'}
 $h=Wait-ExpectedDialog $ui '서명된 제품 설치 확인 완료'
 if(![SetupDialogs]::CloseInformation($h) -or !$ui.WaitForExit(15000) -or $ui.ExitCode -ne 0){throw 'Actual signed enrollment UI did not complete'}
 Write-Host 'PASS actual Start Menu updater picker, verified product enrollment and explicit automatic setting'
 $status=Run-Bounded 'enrolled companion status' $entry '--updater-status'
 if($status.ExitCode -ne 0 -or $status.Output -notmatch '관리되는 브라우저: 1.3.1d' -or $status.Output -notmatch '원격 운영 정책 미연결'){throw 'Ownerless status incorrectly reported connection'}
 try{
  [IO.File]::WriteAllText($sigPath,('A'*86+'=='))
  $rejected=Run-Bounded 'reject forged product update' $installedWorker "--apply 1.3.1d `"$dBundle`"" 100
  if($rejected.ExitCode -eq 0){throw 'Unsigned or forged product update accepted'}
 }finally{[IO.File]::WriteAllBytes($sigPath,$originalSig)}
 # Actual managed updater GUI performs a fixed signed-feed check. Never
 # approve an unexpected real live offer in a fixture run.
 $ui=Start-Process -FilePath $link -PassThru
 $h=Wait-ExpectedDialog $ui '서명된 공식 제품 업데이트가 있는지 확인'
 if([SetupDialogs]::DefaultButton($h) -ne 7 -or ![SetupDialogs]::Reply($h,6)){throw 'Signed official feed check choice failed'}
 $h=Wait-ExpectedDialog $ui '서명된 공식 업데이트를 확인할 수 없습니다|현재 적용할 수 있는 검증된 새 업데이트가 없습니다|검증된 공식 업데이트:' 65
 $body=[SetupDialogs]::DialogText($h)
 Write-Host "Managed updater official feed response: $body"
 if($body -match '검증된 공식 업데이트:'){
  if(![SetupDialogs]::Reply($h,7)){throw 'Could not decline live offer'}
 }elseif(![SetupDialogs]::CloseInformation($h)){throw 'Could not close feed status'}
 if(!$ui.WaitForExit(15000) -or $ui.ExitCode -ne 0){throw 'Signed official feed check did not complete'}
 $status=Run-Bounded 'no unintended change after official check' $entry '--updater-status'
 if($status.ExitCode -ne 0 -or $status.Output -notmatch '관리되는 브라우저: 1.3.1d'){throw 'Official check changed managed version'}
 Write-Host 'PASS actual installed updater fixed signed official check without unintended upgrade'
 # An occupied policy receipt cannot be interpreted as missing owner enrollment.
 $receipt=Join-Path $root 'next-app-maintenance-receipt-v1'
 try {
  [IO.File]::WriteAllText($receipt,'old-enrollment-receipt')
  $blocked=Run-Bounded 'previous enrollment cannot launch without owner authority' $entry '--launch'
  if($blocked.ExitCode -eq 0){throw 'Ownerless launcher ignored prior enrollment marker'}
  $status=Run-Bounded 'prior owner enrollment requires recovery' $entry '--updater-status'
  if($status.ExitCode -ne 0 -or $status.Output -notmatch '기존 운영 정책 권한 복구 필요'){throw 'Existing enrollment status concealed missing authority'}
 }finally{
  # Only this synthetic fixture writes the marker. No production rollback or removal.
  Remove-Item -LiteralPath $receipt -Force
 }
 $managedLink=Join-Path $programs 'Hwigoat Browser (managed).lnk'
 $ml=$ws.CreateShortcut($managedLink)
 if($ml.TargetPath -ine $entry -or $ml.Arguments -cne '--launch'){throw 'Wrong managed browser entry'}
 $launch=Start-Process -FilePath $managedLink -PassThru
 $browser=$null
 try {
  $watch=[Diagnostics.Stopwatch]::StartNew()
  do{
   Start-Sleep -Milliseconds 250
   $browser=Get-Process -Name 'hwigoat-rust' -ErrorAction SilentlyContinue | Where-Object {$_.Path -and $_.Path.StartsWith($root,[StringComparison]::OrdinalIgnoreCase) -and $_.MainWindowHandle -ne 0} | Select-Object -First 1
  }while(!$browser -and $watch.Elapsed.TotalSeconds -lt 35)
  if(!$browser){throw 'Ownerless standard launcher failed to launch authenticated enrolled app'}
  if(!$browser.CloseMainWindow() -or !$browser.WaitForExit(25000) -or !$launch.WaitForExit(15000) -or $launch.ExitCode -ne 0){throw 'Enrolled app did not close normally'}
 }finally{if($browser -and !$browser.HasExited){Stop-Process -Id $browser.Id -Force}}
 if((Get-FileHash -LiteralPath $sentinel -Algorithm SHA256).Hash -cne $legacyHash){throw 'Compatible fixture changed unmanaged legacy data'}
 # Separate existing compatible root: authenticate managed app before
 # installing the independent companion, then retain active state and profile.
 Remove-Item -LiteralPath $programs -Force -Recurse
 $priorLocal=Join-Path $work 'prior-compatible-local'
 [void](New-Item -ItemType Directory -Path $priorLocal)
 $env:LOCALAPPDATA=$priorLocal
 $existing=Run-Bounded 'pre-existing compatible signed product installation' $worker "--install 1.3.1d `"$dBundle`"" 100
 if($existing.ExitCode -ne 0){throw 'Pre-existing compatible product installation failed'}
 $priorRoot=Join-Path $priorLocal 'HwigoatTheNextUpdater'
 $priorStatus=Run-Bounded 'pre-existing verified active slot' $worker '--status'
 if($priorStatus.ExitCode -ne 0 -or $priorStatus.Output -cne '1.3.1d'){throw 'No prior compatible managed slot'}
 $profile=Join-Path $priorLocal 'HwigoatTheNext131WebView2'
 [void](New-Item -ItemType Directory -Path $profile -Force)
 $priorSentinel=Join-Path $profile 'fixture-user-data.txt'
 [IO.File]::WriteAllText($priorSentinel,'retain-existing-user-data')
 $priorHash=(Get-FileHash -LiteralPath $priorSentinel -Algorithm SHA256).Hash
 $p=Start-Process -FilePath $setup -PassThru
 $h=Wait-Dialog $p
 if([SetupDialogs]::DefaultButton($h) -ne 7 -or ![SetupDialogs]::Reply($h,6)){throw 'Existing eligible companion setup consent failed'}
 $watch=[Diagnostics.Stopwatch]::StartNew()
 do {
  Start-Sleep -Milliseconds 100
  $h=[SetupDialogs]::Find([uint32]$p.Id)
  if($h -ne [IntPtr]::Zero -and [SetupDialogs]::DialogText($h) -match '업데이터를 설치했습니다'){break}
 }while($watch.Elapsed.TotalSeconds -lt 25)
 if($h -eq [IntPtr]::Zero -or [SetupDialogs]::DialogText($h) -notmatch '업데이터를 설치했습니다' -or ![SetupDialogs]::CloseInformation($h) -or !$p.WaitForExit(15000) -or $p.ExitCode -ne 0){throw 'Existing eligible companion setup did not complete'}
 $existingEntry=Join-Path $priorRoot 'entry\Hwigoat-Next.exe'
 $existingStatus=Run-Bounded 'existing compatible active slot through fixed companion entry' $existingEntry '--updater-status'
 if($existingStatus.ExitCode -ne 0 -or $existingStatus.Output -notmatch '관리되는 브라우저: 1.3.1d' -or (Get-FileHash -LiteralPath $priorSentinel -Algorithm SHA256).Hash -cne $priorHash){throw 'Existing compatible profile or active version changed'}
 $existingBrowserLaunch=Start-Process -FilePath $existingEntry -ArgumentList '--launch' -PassThru
 $browser=$null
 try{
  $watch=[Diagnostics.Stopwatch]::StartNew()
  do{
   Start-Sleep -Milliseconds 250
   $browser=Get-Process -Name 'hwigoat-rust' -ErrorAction SilentlyContinue | Where-Object {$_.Path -and $_.Path.StartsWith($priorRoot,[StringComparison]::OrdinalIgnoreCase) -and $_.MainWindowHandle -ne 0} | Select-Object -First 1
  }while(!$browser -and $watch.Elapsed.TotalSeconds -lt 35)
  if(!$browser -or !$browser.CloseMainWindow() -or !$browser.WaitForExit(25000) -or !$existingBrowserLaunch.WaitForExit(15000) -or $existingBrowserLaunch.ExitCode -ne 0){throw 'Previously installed compatible product failed to launch/close through new fixed entry'}
 }finally{if($browser -and !$browser.HasExited){Stop-Process -Id $browser.Id -Force}}
 if((Get-FileHash -LiteralPath $priorSentinel -Algorithm SHA256).Hash -cne $priorHash){throw 'Existing user data changed'}
 Write-Host 'PASS existing compatible signed app adopted by explicitly installed companion; retained active version/profile sentinel and native normal launch/close'
 if($ReviewedProductBundle){Write-Host 'PASS actual original-product-key standalone GUI enrollment and prior compatible app migration with exact previously signed product package, isolated hosted runner only; no browser release.'}
 Write-Host 'PASS unprovisioned standalone consent/entry/repair, legacy unchanged, authenticated first app enrollment, forged install/update refused, old owner receipt blocks launch, genuinely unprovisioned app launches/closes normally. Fixture only.'
 $inv=@{}
 foreach($p in @('Hwigoat-Updater-Setup.exe','bundle/dispatcher.exe','bundle/worker.exe','initial-product/Hwigoat-The-Next-1.3.1d-Windows-x64.zip','initial-product/next-webview2-update.json','initial-product/next-webview2-update.sig')){
  $inv[$p]=(Get-FileHash -LiteralPath (Join-Path $package $p) -Algorithm SHA256).Hash.ToLowerInvariant()
 }
 if($inv['initial-product/next-webview2-update.json'] -cne 'b91f36ea7ab6cd869c2790e05e8b92e12f5a9923a0603f745ba391f7732335e5' -or $inv['initial-product/next-webview2-update.sig'] -cne '71fa0ce4c45b56c4baa8f449742f633fb4bae447a36faf2dc4ac7ca45b71f622' -or $inv['initial-product/Hwigoat-The-Next-1.3.1d-Windows-x64.zip'] -cne '363ce6681fadacd68134eb046b4802f374777161212101c4d3a321613e96097b'){throw 'Bootstrap product bytes changed'}
 [IO.File]::WriteAllText((Join-Path $package 'INTERNAL-BOOTSTRAP-REVIEW.json'),(@{source_commit=$env:GITHUB_SHA;run_id=$env:GITHUB_RUN_ID;classification='INTERNAL COMPATIBLE INITIAL PACKAGE ONLY - NOT FOR DISTRIBUTION';product_public_sha256=$keyHash;owner_policy='not provisioned';authenticode='NOT SIGNED';files_sha256=$inv}|ConvertTo-Json -Depth 6))
 @'
 # Hwigoat standalone updater - compatible initial bundle (internal Windows verification only, NOT FOR DISTRIBUTION)
 This is an isolated candidate containing the original-product-signed compatible 1.3.1d initial product files. No new signature, Windows publisher signature, production feed, public release, or owner linkage is provided.
 1. Keep all files together. Run Hwigoat-Updater-Setup.exe, read the scope, and choose Yes only if you want the independent per-user companion.
 2. Open Hwigoat Updater from Start Menu, choose local signed compatible product; select initial-product/next-webview2-update.json. Confirm 1.3.1d and choose automatic update permission independently.
 3. Open Hwigoat Browser (managed) from Start Menu. The existing old unmanaged browser is not overwritten. Owner policy is not provisioned. Future official updates are unavailable until an actual compatible signed official feed is authorized and published.
 This package is not for public distribution, and no one should bypass Windows warning or security checks for it.
'@ | Set-Content -LiteralPath (Join-Path $package 'README-INTERNAL.txt') -Encoding utf8
 Write-Host 'PASS self-contained original-product-signed initial package and exact companion bytes native enrollment; future public OTA deliberately absent'
}finally{
 $env:LOCALAPPDATA=$oldLocal
 if(Test-Path -LiteralPath $programs){Remove-Item -LiteralPath $programs -Force -Recurse}
 # Only disposable runner owns these temp files. WebView2 may release
 # renderer profile locks asynchronously; the hosted VM reclaims them.
}
