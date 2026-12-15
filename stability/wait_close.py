import os,subprocess as sp
def wait_close(exe):
    script="""$ErrorActionPreference='Stop'
    $end=[DateTime]::UtcNow.AddSeconds(45)
    do{
      $p=Get-Process -Name 'Hwigoat Rust' -ErrorAction SilentlyContinue | Where-Object {$_.Path -eq $env:TARGET_EXE} | Select-Object -First 1
      if ($p -and $p.MainWindowHandle -ne [IntPtr]::Zero -and $p.CloseMainWindow()){
        if (!$p.WaitForExit(30000)){exit 1}
        exit 0
      }
      Start-Sleep -Milliseconds 250
    }while([DateTime]::UtcNow -lt $end)
    exit 2"""
    sp.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',script],env=dict(os.environ,TARGET_EXE=str(exe)),check=True,timeout=85)
