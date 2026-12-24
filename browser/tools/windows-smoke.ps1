param([Parameter(Mandatory=$true)][string]$Exe, [string]$Version = "1.3.0")
$ErrorActionPreference = "Stop"
$exePath = (Resolve-Path $Exe).Path
$jobs = @(@{Name='compat';Native=$false},@{Name='native';Native=$true})
$logs = Join-Path $PWD 'smoke-logs'
New-Item -ItemType Directory -Force -Path $logs | Out-Null
foreach ($job in $jobs) {
  $unique = [Guid]::NewGuid().ToString('n')
  $root = Join-Path $env:RUNNER_TEMP "hwigoat-130-$unique"
  New-Item -ItemType Directory -Path $root | Out-Null
  $marker = Join-Path $root 'browser.ok'
  $env:HWIGOAT_SMOKE_FILE = $marker
  if ($job.Native) { $env:HWIGOAT_NATIVE_SHELL = '1' }
  else { Remove-Item Env:HWIGOAT_NATIVE_SHELL -ErrorAction SilentlyContinue }
  $proc = $null
  try {
    $proc = Start-Process -FilePath $exePath -PassThru
    if (!$proc.WaitForExit(95000)) { throw "Browser smoke timeout: $($job.Name)." }
    $proc.Refresh()
    if ($proc.ExitCode -ne 0) { throw "Browser smoke exit code $($proc.ExitCode): $($job.Name)." }
    $expected = "UI IPC and content DOM verified`nversion=$Version`n"
    if (!(Test-Path $marker) -or ((Get-Content $marker -Raw) -ne $expected)) {
      throw "Missing or unexpected output: $($job.Name)."
    }
    $trace = Join-Path $root 'browser.log'
    if ($env:HWIGOAT_SMOKE_REPORT) {
      $receipt = Join-Path $root 'browser.report.json'
      if (!(Test-Path -LiteralPath $receipt)) { throw 'Synthetic approved report fixture was not captured' }
      Copy-Item -LiteralPath $receipt -Destination (Join-Path $logs "$($job.Name).report.json")
    }
    if ($job.Native -and !(Select-String -Path $trace -SimpleMatch 'Native controls and populated tab strip verified' -Quiet)){
      throw 'Native toolbar was not proven.'
    }
  } finally {
    if ($proc -and !$proc.HasExited) { Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue }
    $trace = Join-Path $root 'browser.log'
    if (Test-Path $trace) {
      Copy-Item $trace (Join-Path $logs "$($job.Name).log")
      Get-Content $trace
    }
  }
}
Remove-Item Env:HWIGOAT_SMOKE_FILE, Env:HWIGOAT_NATIVE_SHELL -ErrorAction SilentlyContinue
