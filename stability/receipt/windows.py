"""Exercise only real installed executables on a disposable hosted desktop."""
import ctypes as C
from ctypes import wintypes as W
import re,hashlib, json, os, shutil, subprocess as sp, tempfile, threading, time
from pathlib import Path
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import psutil
assert __debug__ and os.environ.get('GITHUB_ACTIONS')=='true' and 'UPDATE_SIGNING_KEY' not in os.environ
u=C.WinDLL('user32')
u.SetProcessDPIAware()
u.GetForegroundWindow.restype=W.HWND
u.SetForegroundWindow.argtypes=[W.HWND]
u.GetWindowThreadProcessId.argtypes=[W.HWND,C.POINTER(W.DWORD)]
u.ShowWindow.argtypes=[W.HWND,C.c_int]
u.IsWindowVisible.argtypes=[W.HWND]
u.PostMessageW.argtypes=[W.HWND,W.UINT,W.WPARAM,W.LPARAM]
u.GetWindowTextW.argtypes=[W.HWND,W.LPWSTR,C.c_int]
enum=C.WINFUNCTYPE(W.BOOL,W.HWND,W.LPARAM)
stock='261211_1.2.6'
bridge='261214_1.2.6'
base=Path('stock').resolve()
offered=Path('bridge').resolve()
installer=base/f'Hwigoat_Rust_Setup_v{stock}_x64.exe'
proof=json.loads((base/'release-proof.json').read_bytes())
pin=proof['candidate_exe_sha256'].lower()
newzip='433c37ee557ee275e101c40b8911cdabed84c26696a4125e4af1ef807baa6842'
def digest(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def log(event,**d):
    print('PASS',event,json.dumps(d),flush=True)
    with open(os.environ['GITHUB_STEP_SUMMARY'],'a',encoding='utf8') as f:
        print('- **'+event+'** `'+json.dumps(d)+'`',file=f)
def until(fn,label,sec=45):
    end=time.monotonic()+sec
    while time.monotonic()<end:
        result=fn()
        if result:return result
        time.sleep(.22)
    raise RuntimeError('Timeout: '+label)
def processes(p):
    return [proc for proc in psutil.process_iter(['exe','name']) if
        (proc.info['name'] or '').lower()==p.name.lower() and proc.info['exe'] and Path(proc.info['exe']).resolve()==p.resolve()]
u.GetClassNameW.argtypes=[W.HWND,W.LPWSTR,C.c_int]
def window(p,title=None,dialog_only=False):
    pids={proc.pid:proc for proc in processes(p)}
    found=[]
    @enum
    def visit(h,_):
        n=W.DWORD()
        u.GetWindowThreadProcessId(h,C.byref(n))
        if n.value in pids and u.IsWindowVisible(h):
            b=C.create_unicode_buffer(400)
            if dialog_only:
                u.GetClassNameW(h,b,len(b))
                if b.value!='#32770':return True
            u.GetWindowTextW(h,b,len(b))
            if b.value and (title is None or b.value==title):found.append((h,pids[n.value]))
        return True
    u.EnumWindows(visit,0)
    return found[0] if found else None
def get(p,title=None):
    h,proc=until(lambda:window(p,title),'window '+p.name,70)
    u.ShowWindow(h,3)
    u.SetForegroundWindow(h)
    if u.GetForegroundWindow()!=h:
        sp.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',f'(New-Object -ComObject WScript.Shell).AppActivate({proc.pid})'],creationflags=sp.CREATE_NO_WINDOW,timeout=15)
    until(lambda:u.GetForegroundWindow()==h,'foreground')
    time.sleep(1)
    return h,proc
def close(win):
    h,p=win
    assert u.PostMessageW(h,0x10,0,0)
    assert p.wait(45) in (0,None)
    time.sleep(.8)
def control(h,name,click=True):
    # Only observe the native accessibility tree and send real pointer input.
    code=r"""
$ErrorActionPreference='Stop'
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$r=[System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]::new([long]$env:WIN_ID))
$c=[System.Windows.Automation.PropertyCondition]::new([System.Windows.Automation.AutomationElement]::NameProperty,$env:CONTROL)
$end=[DateTime]::UtcNow.AddSeconds(8)
do {
 $items=@($r.FindAll([System.Windows.Automation.TreeScope]::Descendants,$c) | Where-Object {
  $_.Current.ControlType.ProgrammaticName -in @('ControlType.Button','ControlType.CheckBox') -and
  $_.Current.IsEnabled -and -not $_.Current.IsOffscreen -and $_.Current.BoundingRectangle.Width -gt 0
 })
 if ($items.Count -eq 1) {
  $b=$items[0].Current.BoundingRectangle
  @{x=$b.X+$b.Width/2;y=$b.Y+$b.Height/2} | ConvertTo-Json -Compress
  exit 0
 }
 if ($env:LOOK_ONLY -eq 'yes'){break}
 Start-Sleep -Milliseconds 300
}while ([DateTime]::UtcNow -lt $end)
'null'
"""
    raw=sp.check_output(['powershell.exe','-NoProfile','-NonInteractive','-Command',code],
        env=dict(os.environ,WIN_ID=str(h),CONTROL=name,LOOK_ONLY='no' if click else 'yes'),timeout=25,creationflags=sp.CREATE_NO_WINDOW)
    pt=json.loads(raw)
    if not click:return pt
    assert pt and u.GetForegroundWindow()==h,(ascii(name),pt)
    print('Native click',ascii(name),pt)
    assert u.SetCursorPos(round(pt['x']),round(pt['y']))
    time.sleep(.15);u.mouse_event(2,0,0,0,0);time.sleep(.08);u.mouse_event(4,0,0,0,0);time.sleep(.55)

def read(p):
    return p.read_text(encoding='utf-8-sig').strip() if p.is_file() else ''
def launch(cmd,env,timeout=160):
    p=sp.Popen([str(x) for x in cmd],env=env,stdin=sp.PIPE,creationflags=sp.CREATE_NO_WINDOW)
    p.communicate(b'\n',timeout=timeout)
    assert p.returncode==0,(cmd[0],p.returncode)
    return str(p.pid)
def quiet(agent):
    until(lambda:not processes(agent),'previous agent exiting',215)
beta='1.3.0b_pb'
title='Hwigoat The Next 1.3.0b | Public Beta'
u.GetDlgItem.argtypes=[W.HWND,C.c_int]
u.GetDlgItem.restype=W.HWND
u.GetDpiForWindow.argtypes=[W.HWND]
u.GetWindowRect.argtypes=[W.HWND,C.POINTER(W.RECT)]
u.IsWindowEnabled.argtypes=[W.HWND]
u.IsWindow.argtypes=[W.HWND]
u.WindowFromPoint.argtypes=[W.POINT]
u.WindowFromPoint.restype=W.HWND
u.SendMessageTimeoutW.argtypes=[W.HWND,W.UINT,W.WPARAM,W.LPARAM,W.UINT,W.UINT,C.POINTER(C.c_size_t)]
def dialog(agent,text,button):
    h,proc=until(lambda:window(agent,text,True),'native dialog '+ascii(text),55)
    if button==1:
        # Informational MB_OK only. Its control ID varies across Windows
        # builds. Require exactly one visible button and close this dialog.
        children=[]
        @enum
        def button_child(w,_):
            b=C.create_unicode_buffer(80)
            u.GetClassNameW(w,b,len(b))
            if b.value=='Button' and u.IsWindowVisible(w) and u.IsWindowEnabled(w):children.append(w)
            return True
        u.EnumChildWindows.argtypes=[W.HWND,enum,W.LPARAM]
        def single():
            children.clear()
            u.EnumChildWindows(h,button_child,0)
            return len(children)==1
        until(single,'single informational button',10)
        assert window(agent,text,True)==(h,proc) and u.PostMessageW(h,0x10,0,0)
        until(lambda:window(agent,text,True)!=(h,proc),'information dialog closed',10)
        print('Closed single-button dialog',ascii(text))
        return
    def target():
        b=u.GetDlgItem(h,button)
        return b if b and u.IsWindowEnabled(b) and u.IsWindowVisible(b) else 0
    b=until(target,'enabled native dialog button')
    time.sleep(.35)
    # BM_CLICK can be lost while a new message box is activating. Prefer the
    # actual pointer and only address this precise, visible Win32 button.
    if u.GetForegroundWindow()!=h:u.SetForegroundWindow(h)
    time.sleep(.22)
    r=W.RECT()
    assert u.GetWindowRect(b,C.byref(r))
    x=(r.left+r.right)//2;y=(r.top+r.bottom)//2
    if u.GetForegroundWindow()==h and u.WindowFromPoint(W.POINT(x,y))==b:
        assert u.SetCursorPos(x,y)
        time.sleep(.14)
        assert u.WindowFromPoint(W.POINT(x,y))==b
        u.mouse_event(2,0,0,0,0);time.sleep(.08);u.mouse_event(4,0,0,0,0)
        print('Native dialog click',ascii(text),button,x,y)
        time.sleep(.65)
    if window(agent,text,True)==(h,proc) and target()==b:
        # Native BN_CLICKED notification, with a bounded send to the exact
        # process and HWND. Never edit a result file or an app state in tests.
        value=C.c_size_t()
        print('Win32 dialog command',ascii(text),button)
        assert u.SendMessageTimeoutW(h,0x111,button,b,2,5000,C.byref(value))
    if window(agent,text) and not window(agent,text,True):
        print('Only a non-dialog window still matches the shortcut title')
    until(lambda:window(agent,text,True)!=(h,proc) or target()!=b,'dialog dismiss '+ascii(text),10)
def shortcut(env,agent,mode):
    # Resolve and check the actual newly installed Windows Start Menu link.
    ps=r"""
$ErrorActionPreference='Stop'
$f=Join-Path ([Environment]::GetFolderPath('Programs')) ($env:LABEL+'.lnk')
if(!(Test-Path $f)){throw 'missing shortcut'}
$folder=(New-Object -ComObject Shell.Application).NameSpace((Split-Path $f))
$l=$folder.ParseName((Split-Path $f -Leaf)).GetLink
if($l.Path -ne $env:AGENT -or [string]$l.Arguments -cne [string]$env:MODE){throw 'wrong shortcut target'}
Start-Process -FilePath $f
"""
    label={'--choose-again':'휘고트 베타 선택','--return-stable':'휘고트 1.2.6 복귀','':'Hwigoat Rust'}[mode]
    sp.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',ps],
        env=dict(env,LABEL=label,AGENT=str(agent),MODE=mode),timeout=20,check=True,creationflags=sp.CREATE_NO_WINDOW)
def cef_click(win,trace,name):
    h,_=win
    def point():
        pts=re.findall('^PB '+name+r' (\d+) (\d+)',read(trace),re.M)
        if pts:return [int(q) for q in pts[-1]]
    try:until(point,'CEF hit target '+name,16)
    except Exception:
        print([s for s in read(trace).splitlines() if s.startswith('PB ')][-14:]);raise
    time.sleep(.5)
    x,y=point()
    rect=W.RECT()
    assert u.GetWindowRect(h,C.byref(rect))
    scale=u.GetDpiForWindow(h)/96
    x=rect.left+round(x*scale);y=rect.top+round(y*scale)
    assert rect.left<=x<rect.right and rect.top<=y<rect.bottom
    if u.GetForegroundWindow()!=h:
        u.SetForegroundWindow(h)
    until(lambda:u.GetForegroundWindow()==h,'CEF foreground')
    assert u.SetCursorPos(x,y)
    time.sleep(.15);u.mouse_event(2,0,0,0,0);time.sleep(.08);u.mouse_event(4,0,0,0,0)
    print('CEF click',name,x,y)
