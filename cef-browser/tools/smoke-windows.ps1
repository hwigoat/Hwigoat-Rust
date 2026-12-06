#requires -Version 7.2
[CmdletBinding()]
param(
  [Parameter(Mandatory)][string]$Executable,
  [ValidateRange(5,90)][int]$TimeoutSeconds = 35,
  [switch]$VerifyPip,
  [switch]$VerifyFullscreen
)
Set-StrictMode -Version Latest
$ErrorActionPreference = 'Stop'
if (-not $IsWindows) { throw 'Native fixture smoke requires Windows.' }
$video = (Resolve-Path -LiteralPath $Executable).Path
if ([IO.Path]::GetFileName($video) -ine 'HwigoatRustCef.exe') {
  throw 'Expected the sandboxed HwigoatRustCef.exe bundle.'
}
$python = (Get-Command python.exe -ErrorAction Stop).Source
$scratch = Join-Path ([IO.Path]::GetTempPath()) ('hwigoat-cef-smoke-' + [Guid]::NewGuid().ToString('N'))
$marker = Join-Path $scratch 'render-marker.txt'
$fixture = $null
$app = $null

if ($VerifyPip -and $VerifyFullscreen) { throw "Choose one native input diagnostic per run." }
if ($VerifyPip -or $VerifyFullscreen) {
  Add-Type -TypeDefinition @'
using System;
using System.Collections.Generic;
using System.Text;
using System.Runtime.InteropServices;
public static class Beta2WindowProbe {
  private delegate bool Visitor(IntPtr hwnd, IntPtr context);
  [DllImport("user32.dll")] private static extern bool EnumWindows(Visitor visit, IntPtr context);
  [DllImport("user32.dll")] private static extern bool IsWindowVisible(IntPtr hwnd);
  [DllImport("user32.dll")] private static extern uint GetWindowThreadProcessId(IntPtr hwnd, out uint pid);
  [DllImport("user32.dll", CharSet=CharSet.Unicode)] private static extern int GetWindowText(IntPtr hwnd, StringBuilder value, int count);
  [DllImport("user32.dll")] private static extern bool PostMessage(IntPtr hwnd, uint message, IntPtr w, IntPtr l);
  [StructLayout(LayoutKind.Sequential)] private struct Rect { public int L, T, R, B; }
  [DllImport("user32.dll")] private static extern bool GetWindowRect(IntPtr hwnd, out Rect rect);
  [DllImport("user32.dll")] private static extern IntPtr MonitorFromWindow(IntPtr hwnd, int flags);
  [StructLayout(LayoutKind.Sequential)]
  private struct MonitorInfo { public int Size; public Rect Bounds, Work; public int Flags; }
  [DllImport("user32.dll", CharSet=CharSet.Auto)] private static extern bool GetMonitorInfo(IntPtr monitor, ref MonitorInfo info);
  [DllImport("user32.dll")] private static extern bool ShowWindow(IntPtr handle, int mode);
  [DllImport("user32.dll")] private static extern bool IsZoomed(IntPtr handle);
  public static bool Maximized(long handle) { return IsZoomed(new IntPtr(handle)); }
  public static void Maximize(long handle) { ShowWindow(new IntPtr(handle), 3); }
  public static string Bounds(long handle) {
    Rect rect; if (!GetWindowRect(new IntPtr(handle), out rect)) throw new InvalidOperationException("Cannot read window bounds");
    return rect.L + "," + rect.T + "," + rect.R + "," + rect.B;
  }
  public static bool CoversMonitor(long handle) {
    IntPtr hwnd = new IntPtr(handle);
    Rect rect;
    var mi = new MonitorInfo { Size = Marshal.SizeOf<MonitorInfo>() };
    if (!GetWindowRect(hwnd, out rect) || !GetMonitorInfo(MonitorFromWindow(hwnd, 2), ref mi))
      throw new InvalidOperationException("Cannot read window/monitor bounds");
    var b = mi.Bounds;
    return Math.Abs(b.L-rect.L) <= 2 && Math.Abs(b.T-rect.T) <= 2 &&
           Math.Abs(b.R-rect.R) <= 2 && Math.Abs(b.B-rect.B) <= 2;
  }
  public static string Title(long handle) {
    var value = new StringBuilder(512);
    GetWindowText(new IntPtr(handle), value, value.Capacity);
    return value.ToString();
  }
  public static bool Close(long handle) {
    return PostMessage(new IntPtr(handle), 0x0010, IntPtr.Zero, IntPtr.Zero);
  }
  public static long[] Visible(int id) {
    List<long> matched = new List<long>();
    EnumWindows(delegate(IntPtr hwnd, IntPtr context) {
      uint pid; GetWindowThreadProcessId(hwnd, out pid);
      if (pid == id && IsWindowVisible(hwnd)) matched.Add(hwnd.ToInt64());
      return true;
    }, IntPtr.Zero);
    return matched.ToArray();
  }
}
'@
}

try {
  New-Item -ItemType Directory -Path $scratch | Out-Null
  $serverInfo = [Diagnostics.ProcessStartInfo]::new($python)
  $serverInfo.UseShellExecute = $false
  $serverInfo.RedirectStandardOutput = $true
  $serverInfo.ArgumentList.Add((Join-Path $PSScriptRoot 'fixture.py'))
  $serverInfo.ArgumentList.Add('0') # Windows chooses an unused loopback port.
  $serverInfo.ArgumentList.Add('--render-smoke')
  if ($VerifyFullscreen) { $serverInfo.ArgumentList.Add('--fullscreen-smoke') }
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
  $appInfo.ArgumentList.Add("--cef-smoke-marker=$marker")
  $app = [Diagnostics.Process]::Start($appInfo)
  $clock = [Diagnostics.Stopwatch]::StartNew()
  while ($clock.Elapsed.TotalSeconds -lt $TimeoutSeconds) {
    if ($app.HasExited) { throw "Video engine exited before a frame was decoded (exit $($app.ExitCode))." }
    if ((Test-Path -LiteralPath $marker -PathType Leaf) -and
        ((Get-Content -Raw -LiteralPath $marker) -ceq "integrated-cef-two-tabs`n")) {
      $app.Refresh()
      $sentClose = $false
      if ($VerifyPip) {
        $main = $app.MainWindowHandle.ToInt64()
        if (!$main) { throw 'Native CEF main window not found' }
        $before = @([Beta2WindowProbe]::Visible($app.Id))
        $keyboard = New-Object -ComObject WScript.Shell
        if (!$keyboard.AppActivate($app.Id)) { throw 'Could not focus the native CEF window' }
        Start-Sleep -Milliseconds 250
        $keyboard.SendKeys('^+p')
        $piClock = [Diagnostics.Stopwatch]::StartNew()
        $on = $false
        while ($piClock.Elapsed.TotalSeconds -lt 10 -and !$on) {
          Start-Sleep -Milliseconds 150
          $app.Refresh()
          if ($app.HasExited) { throw 'The CEF process ended while entering PIP' }
          $newWindows = @([Beta2WindowProbe]::Visible($app.Id) | Where-Object { $_ -ne $main -and $_ -notin $before })
          $mainTitle = [Beta2WindowProbe]::Title($main)
          $pipWindows = @($newWindows | Where-Object { [Beta2WindowProbe]::Title($_) -match '^Picture in picture$' })
          $on = $mainTitle -match ' [|] PIP on$' -and $pipWindows.Count -gt 0
        }
        if (!$on) {
          $titles = @([Beta2WindowProbe]::Visible($app.Id) | ForEach-Object { "$_ $([Beta2WindowProbe]::Title($_))" }) -join '; '
          throw "No separate native PIP window was confirmed; main: $main $mainTitle; visible: $titles"
        }
        Write-Output "PASS: CEF confirmed PIP on browser HWND $main and created a second visible native window (HWND $($pipWindows[0]))."
        $sentClose = [Beta2WindowProbe]::Close($main)
      }
      if ($VerifyFullscreen) {
        $main = @([Beta2WindowProbe]::Visible($app.Id) | Where-Object {
          [Beta2WindowProbe]::Title($_) -match '^Hwigoat Rust 1\.3\.0 Beta 2'
        }) | Select-Object -First 1
        if (!$main) { throw 'Native CEF main window not found' }
        $keyboard = New-Object -ComObject WScript.Shell
        if (!$keyboard.AppActivate($app.Id)) { throw 'Could not focus the native CEF window' }
        Start-Sleep -Milliseconds 300
        $normal = [Beta2WindowProbe]::Bounds($main)
        function Wait-NativeState([scriptblock]$Condition, [string]$What) {
          $deadline = [Diagnostics.Stopwatch]::StartNew()
          do {
            if ($app.HasExited) { throw "CEF exited while checking $What" }
            if (& $Condition) { return }
            Start-Sleep -Milliseconds 110
          } while ($deadline.Elapsed.TotalSeconds -lt 8)
          throw "Missing $What; title=$([Beta2WindowProbe]::Title($main)); bounds=$([Beta2WindowProbe]::Bounds($main))"
        }
        function Wait-VideoEntry {
          Wait-NativeState {
            [Beta2WindowProbe]::CoversMonitor($main) -and
              [Beta2WindowProbe]::Title($main).EndsWith('HWIGOAT_FIXTURE_FS_VIDEO:chrome=0:exit=1')
          } 'video DOM fullscreen, native monitor bounds, hidden normal chrome and trusted Exit button'
        }
        $keyboard.SendKeys('v')
        Wait-VideoEntry
        $keyboard.SendKeys('{ESC}')
        Wait-NativeState {
          [Beta2WindowProbe]::Bounds($main) -eq $normal -and
            [Beta2WindowProbe]::Title($main).EndsWith('HWIGOAT_FIXTURE_FS_OFF:chrome=3:exit=0')
        } 'Esc restoring DOM, browser chrome and normal window bounds'
        $keyboard.SendKeys('{F11}')
        Wait-NativeState { [Beta2WindowProbe]::CoversMonitor($main) } 'manual F11 fullscreen'
        $keyboard.SendKeys('v')
        Wait-VideoEntry
        $keyboard.SendKeys('x')
        Wait-NativeState {
          [Beta2WindowProbe]::CoversMonitor($main) -and
            [Beta2WindowProbe]::Title($main).EndsWith('HWIGOAT_FIXTURE_FS_OFF:chrome=0:exit=0')
        } 'player exit preserving manual F11 fullscreen'
        $keyboard.SendKeys('{F11}')
        Wait-NativeState { [Beta2WindowProbe]::Bounds($main) -eq $normal } 'manual F11 window restoration'
        [Beta2WindowProbe]::Maximize($main)
        Wait-NativeState { [Beta2WindowProbe]::Maximized($main) } 'native maximize state'
        $maximized = [Beta2WindowProbe]::Bounds($main)
        $keyboard.SendKeys('{F11}')
        Wait-NativeState { [Beta2WindowProbe]::CoversMonitor($main) } 'manual F11 from maximized'
        $keyboard.SendKeys('{F11}')
        Wait-NativeState {
          [Beta2WindowProbe]::Maximized($main) -and [Beta2WindowProbe]::Bounds($main) -eq $maximized
        } 'F11 restoring maximized state'
        $keyboard.SendKeys('v')
        Wait-VideoEntry
        $keyboard.SendKeys('^{TAB}')
        Wait-NativeState {
          [Beta2WindowProbe]::Maximized($main) -and [Beta2WindowProbe]::Bounds($main) -eq $maximized
        } 'tab switch clearing page-owned fullscreen and restoring placement'
        $keyboard.SendKeys('v')
        Wait-VideoEntry
        $keyboard.SendKeys('^w')
        Wait-NativeState {
          [Beta2WindowProbe]::Maximized($main) -and [Beta2WindowProbe]::Bounds($main) -eq $maximized
        } 'closing fullscreen tab restores placement'

        $sentClose = [Beta2WindowProbe]::Close($main)
        Write-Output 'PASS: local video DOM fullscreen and native bounds; Esc and F11 placement, player exit in F11, tab switch and close.'
      }
      if (!$VerifyPip -and !$VerifyFullscreen) { $sentClose = $app.CloseMainWindow() }
      if (!$sentClose -or -not $app.WaitForExit(10000)) {
        throw 'A video frame decoded, but the browser window did not close cleanly.'
      }
      if ($app.ExitCode -ne 0) { throw "Browser exited with code $($app.ExitCode)." }
      Write-Output 'PASS: sandboxed CEF browser decoded local VP9 in two tabs mounted in the same window body.'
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
