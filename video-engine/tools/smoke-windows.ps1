#requires -Version 7.2
[CmdletBinding()]
param(
  [Parameter(Mandatory)][string]$Executable,
  [ValidateRange(5,90)][int]$TimeoutSeconds = 35
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if (-not $IsWindows) { throw 'Native fixture smoke requires Windows.' }
$video = (Resolve-Path -LiteralPath $Executable).Path
if ([IO.Path]::GetFileName($video) -ine 'HwigoatVideoEngine.exe') {
  throw 'Expected the sandboxed HwigoatVideoEngine.exe bundle.'
}
$python = (Get-Command python.exe -ErrorAction Stop).Source
$scratch = Join-Path ([IO.Path]::GetTempPath()) ('hwigoat-video-smoke-' + [Guid]::NewGuid().ToString('N'))
$marker = Join-Path $scratch 'render-marker.txt'
$fixture = $null
$app = $null

try {
  New-Item -ItemType Directory -Path $scratch | Out-Null
  $serverInfo = [Diagnostics.ProcessStartInfo]::new($python)
  $serverInfo.UseShellExecute = $false
  $serverInfo.RedirectStandardOutput = $true
  $serverInfo.ArgumentList.Add((Join-Path $PSScriptRoot 'fixture.py'))
  $serverInfo.ArgumentList.Add('0') # Windows chooses an unused loopback port.
  $serverInfo.ArgumentList.Add('--render-smoke')
  $fixture = [Diagnostics.Process]::Start($serverInfo)
  $lineTask = $fixture.StandardOutput.ReadLineAsync()
  if (-not $lineTask.Wait(10000)) { throw 'The loopback fixture failed to start.' }
  $url = $lineTask.Result
  if ($url -cnotmatch '^http://127\.0\.0\.1:[0-9]{1,5}/fixture$') {
    throw 'The fixture did not provide a valid loopback URL.'
  }

  $appInfo = [Diagnostics.ProcessStartInfo]::new($video)
  $appInfo.UseShellExecute = $false
  $appInfo.WorkingDirectory = Split-Path -Parent $video
  $appInfo.ArgumentList.Add('--lab-fixtures')
  $appInfo.ArgumentList.Add("--lab-url=$url")
  $appInfo.ArgumentList.Add("--video-smoke-marker=$marker")
  $app = [Diagnostics.Process]::Start($appInfo)
  $clock = [Diagnostics.Stopwatch]::StartNew()
  while ($clock.Elapsed.TotalSeconds -lt $TimeoutSeconds) {
    if ($app.HasExited) { throw "Video engine exited before a frame was decoded (exit $($app.ExitCode))." }
    if ((Test-Path -LiteralPath $marker -PathType Leaf) -and
        ((Get-Content -Raw -LiteralPath $marker) -ceq "rendered-video-frame`n")) {
      $app.Refresh()
      if (-not $app.CloseMainWindow() -or -not $app.WaitForExit(10000)) {
        throw 'A video frame decoded, but the sidecar window did not close cleanly.'
      }
      if ($app.ExitCode -ne 0) { throw "Sidecar exited with code $($app.ExitCode)." }
      Write-Output 'PASS: sandboxed CEF sidecar decoded and scheduled a local VP9 fixture video frame.'
      return
    }
    Start-Sleep -Milliseconds 200
  }
  throw "No local video frame reported within $TimeoutSeconds seconds."
} finally {
  foreach ($process in @($app, $fixture)) {
    if ($process) {
      if (-not $process.HasExited) {
        try {
          $process.Kill($true) # Only this explicitly started test process and its children.
          $process.WaitForExit(5000) | Out-Null
        } catch [InvalidOperationException] {
          if (-not $process.HasExited) { throw }
        }
      }
      $process.Dispose()
    }
  }
  if (Test-Path -LiteralPath $scratch -PathType Container) {
    Remove-Item -LiteralPath $scratch -Recurse -Force
  }
}
