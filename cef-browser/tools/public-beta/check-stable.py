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
base.mkdir()
import base64,urllib.request
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
def fetch(url,cap):
    with urllib.request.urlopen(url,timeout=80) as r:
        assert r.geturl().startswith('https://')
        data=r.read(cap+1)
        assert len(data)<=cap
        return data
public='https://github.com/hwigoat/Hwigoat-Rust/releases/download/v261211_1.2.6/'
api='https://api.github.com/repos/hwigoat/Hwigoat-Rust/releases'
versions=json.loads(fetch(api+'?per_page=30',2<<20))
assert any(x['tag_name']=='1.3.0b_pb' and x['prerelease'] and not x['draft'] for x in versions)
assert json.loads(fetch(api+'/latest',2<<20))['tag_name']=='v261211_1.2.6'
assert not any(x['tag_name']==bridge for x in versions)
m=fetch(public+'update.json',8192)
sig=fetch(public+'update.sig',1024)
Ed25519PublicKey.from_public_bytes(base64.b64decode(os.environ['UPDATE_PUBLIC_KEY'],validate=True)).verify(base64.b64decode(sig,validate=True),m)
installer_name='Hwigoat_Rust_Setup_v261211_1.2.6_x64.exe'
binary=fetch(public+installer_name,16<<20)
h=hashlib.sha256(binary).hexdigest()
assert h=='e08576a95f278864821f94a48a7a65a3bbafc6797b10b8bee892280a40713e21'
assert json.loads(m)==dict(Version=stock,File=installer_name,SHA256=h,Size=len(binary))
(base/installer_name).write_bytes(binary)
(base/'release-proof.json').write_bytes(fetch(public+'release-proof.json',1<<20))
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

assert pin=='739e1d9d9d3c9551209b0407773b4d479a82f33da15ef6403cd128b5fae24e53'
local=Path(tempfile.mkdtemp(dir=os.environ['RUNNER_TEMP'])).resolve()
assert not list(local.iterdir())
env=dict(os.environ,LOCALAPPDATA=str(local))
root=local/'HwigoatRustSetup'
browser=local/'Programs/Hwigoat Rust/Hwigoat Rust.exe'
agent=root/('update-agent-'+stock+'.exe')
sp.run([str(installer)],input=b'\n',env=env,check=True,creationflags=sp.CREATE_NO_WINDOW,timeout=155)
w=get(browser)
assert digest(agent)==h and digest(browser)==pin
def discovery():
    f=root/'upgrade-state.json'
    if f.exists() and not processes(agent):
        result=json.loads(f.read_bytes())
        if result['phase'] in ('current','ready','error'):return result
state=until(discovery,'unchanged public stock lookup',180)
print('Public startup result',state['phase'],state['version'])
assert state['phase']=='current' and not state['version']
close(w)
until(lambda:not processes(agent),'stock exit',180)
assert not (root/'pending-update').exists() and not (root/'next-130b').exists()
assert (root/'installed-version.txt').read_text().strip()==stock and digest(browser)==pin
log('Public unmodified Christmas startup and normal exit, no automatic 1.3.0b selection',stable=stock,hash=pin,empty_queue=True)
