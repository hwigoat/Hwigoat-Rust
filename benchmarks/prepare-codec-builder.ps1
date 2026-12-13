# Standard disposable Windows CI only. Never run on a workstation or paid runner.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or
    $env:GITHUB_REF -ne 'refs/heads/verify/v1.3.0-work-integration') { throw 'Wrong CI scope' }
$drive = Get-PSDrive -PSProvider FileSystem | Where-Object { $_.Name -match '^[A-Z]$' } |
    Sort-Object Free -Descending | Select-Object -First 1
$ram = (Get-CimInstance Win32_ComputerSystem).TotalPhysicalMemory
$root = Join-Path $drive.Root "c$env:GITHUB_RUN_ID"
Write-Host "CEF preflight: $root, free=$($drive.Free), RAM=$ram, logical processors=$env:NUMBER_OF_PROCESSORS"
if ($drive.Free -lt 100GB -or $ram -lt 16000000000) { throw 'CEF source build needs 100 GiB minimum on NTFS and 16 GB RAM' }
if (Test-Path $root) { throw 'Refusing to reuse a build directory' }
$vswhere = Join-Path ${env:ProgramFiles(x86)} 'Microsoft Visual Studio/Installer/vswhere.exe'
$vs = & $vswhere -latest -products '*' -version '[17.13,19.0)' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 Microsoft.VisualStudio.Component.VC.ATLMFC -property installationPath
if (!$vs) { throw 'VS 2022/2026 and ATL/MFC unavailable' }
$version = & $vswhere -latest -products '*' -version '[17.13,19.0)' -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 Microsoft.VisualStudio.Component.VC.ATLMFC -property installationVersion
$year = if ($version.StartsWith('18.')) { '2026' } else { '2022' }
Write-Host "Visual Studio $year ($version), $vs"
"GYP_MSVS_VERSION=$year" >> $env:GITHUB_ENV
$kits = Join-Path ${env:ProgramFiles(x86)} 'Windows Kits/10'
$sdk = Join-Path $kits 'Include/10.0.28000.0/um/dcomp.h'
$debug = Join-Path $kits 'Debuggers/x64/dbghelp.dll'
if (!(Test-Path $sdk) -or !(Test-Path $debug)) {
    # Microsoft Windows SDK 10.0.28000.2270 from the Windows SDK downloads catalog.
    $setup = Join-Path $env:RUNNER_TEMP 'winsdksetup.exe'
    Invoke-WebRequest 'https://go.microsoft.com/fwlink/?linkid=2370315' -OutFile $setup
    $auth = Get-AuthenticodeSignature $setup
    if ($auth.Status -ne 'Valid' -or $auth.SignerCertificate.Subject -notmatch '(^|, )O=Microsoft Corporation(,|$)') {
        throw 'Windows SDK bootstrapper signature mismatch'
    }
    Get-FileHash $setup -Algorithm SHA256 | Format-List
    $p = Start-Process -WindowStyle Hidden -FilePath $setup -ArgumentList '/quiet','/norestart','/features','OptionId.DesktopCPPx86','OptionId.DesktopCPPx64','OptionId.DesktopCPParm64','OptionId.UWPCPP','OptionId.WindowsDesktopDebuggers' -PassThru -Wait
    if ($p.ExitCode -ne 0) { throw "Windows SDK setup returned $($p.ExitCode)" }
}
if (!(Test-Path $sdk) -or !(Test-Path $debug)) { throw 'Windows 28000 headers or debug tools missing' }
"CODEC_ROOT=$root" >> $env:GITHUB_ENV
