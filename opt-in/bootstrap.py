"""Provision the offline recovery bytes from a real fresh Christmas installation."""
from pathlib import Path
import os,subprocess as sp,tempfile,shutil,hashlib,time,json,sys,urllib.request
import psutil
assert os.environ['GITHUB_ACTIONS']=='true' and 'UPDATE_SIGNING_KEY' not in os.environ
def sha(p):return hashlib.sha256(p.read_bytes()).hexdigest()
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
if __name__=='__main__':
    exe=Path('stock/Hwigoat_Rust_Setup_v261211_1.2.6_x64.exe').resolve()
    local=Path(tempfile.mkdtemp(dir=os.environ['RUNNER_TEMP'])).resolve()
    pref=local/'HwigoatRust/session.json'
    pref.parent.mkdir()
    pref.write_text('{"auto_update":false,"tabs":[{"title":"offline","url":"about:blank"}]}')
    sp.run([str(exe)],input=b'\n',env=dict(os.environ,LOCALAPPDATA=str(local)),check=True,timeout=165)
    app=local/'Programs/Hwigoat Rust/Hwigoat Rust.exe'
    wait_close(app)
    assert sha(app)=='739e1d9d9d3c9551209b0407773b4d479a82f33da15ef6403cd128b5fae24e53'
    assert sha(exe)=='e08576a95f278864821f94a48a7a65a3bbafc6797b10b8bee892280a40713e21'
    shutil.copyfile(exe,'work/christmas-agent.bin')
    shutil.copyfile(app,'work/christmas.bin')
    print('PASS authenticated Christmas recovery bytes',sha(app))
