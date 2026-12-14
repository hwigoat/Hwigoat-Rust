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

hits=[]
class Fixture(BaseHTTPRequestHandler):
    def log_message(self,*args):pass
    def do_GET(self):
        hits.append((self.path,self.headers.get('User-Agent','')))
        body=b'<!doctype html><title>Migration fixture</title>Reopened'
        self.send_response(200);self.send_header('Content-Type','text/html')
        self.send_header('Cache-Control','no-store');self.send_header('Content-Length',str(len(body)))
        self.end_headers();self.wfile.write(body)
def read(p):
    return p.read_text(encoding='utf-8-sig').strip() if p.is_file() else ''
def launch(cmd,env,timeout=160):
    p=sp.Popen([str(x) for x in cmd],env=env,stdin=sp.PIPE,creationflags=sp.CREATE_NO_WINDOW)
    p.communicate(b'\n',timeout=timeout)
    assert p.returncode==0,(cmd[0],p.returncode)
    return str(p.pid)
def quiet(agent):
    until(lambda:not processes(agent),'previous agent exiting',215)
def validate_prefs(p):
    s=json.loads(p.read_bytes())
    assert s['light'] and s['bookmarks'][0]['url']==items[0]['url'] and s['shortcuts'][0]['url']==items[1]['url']
    assert [e['url'] for e in s['windows'][0]['tabs']]==[e['url'] for e in items] and s['windows'][0]['active']==1,s['windows']
    return s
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
def protocol(code,root):
    assert not (root/'pending-update').exists()
    e=dict(os.environ,LAB_ROOT=str(root),LAB_OFFER=str(offered),LAB_PREVIOUS=code)
    sp.run(['go','test','-count=1','-v','-run','^TestEmptyQueue(Naming)?$','.'],env=e,cwd='parser-'+code,check=True,timeout=145)

def fresh_public_install():
    # No session.json or other seed files. Let the stock installer launch
    # the very first normal browser with its default automatic-update setting.
    local=Path(tempfile.mkdtemp(prefix='pristine-',dir=os.environ['RUNNER_TEMP'])).resolve()
    env=dict(os.environ,LOCALAPPDATA=str(local))
    assert not list(local.iterdir())
    root=local/'HwigoatRustSetup'
    receipt=root/'installed-version.txt'
    agent=root/('update-agent-'+stock+'.exe')
    browser=local/'Programs/Hwigoat Rust/Hwigoat Rust.exe'
    launch([installer],env)
    w=get(browser)
    assert read(receipt)==stock and digest(browser)==pin and digest(agent)==digest(installer)
    quiet(agent)
    state=json.loads((root/'upgrade-state.json').read_bytes())
    assert state['phase']=='ready' and state['version']==bridge,state
    assert digest(root/f'pending-update/Hwigoat_Rust_Setup_v{bridge}_x64.exe')==os.environ['SIGNED_INSTALLER']
    assert not (root/'next-130b').exists()
    close(w);quiet(agent)
    until(lambda:read(receipt)==bridge,'pristine automatic upgrade',100)
    assert digest(Path(str(browser)+'.previous'))==pin and read(root/'next-channel.txt')=='stable'
    assert digest(root/('update-agent-'+bridge+'.exe'))==os.environ['SIGNED_INSTALLER']
    shortcut(env,browser,'')
    w=get(browser)
    control(w[0],'설정 및 기록')
    control(w[0],'브라우저 정보')
    assert control(w[0],'베타로 업데이트',False) and not control(w[0],'확인하고 베타로 재시작',False)
    close(w);quiet(root/('update-agent-'+bridge+'.exe'))
    assert not (root/'next-130b').exists()
    log('pristine stock public discovery, verified download, exit install, shortcut and default OFF',installer=os.environ['SIGNED_INSTALLER'])

def legacy124():
    # Leave the old version in place. Exercise its own signed public discovery
    # independently from the proposed-release transport in TestEmptyQueue.
    local=Path(tempfile.mkdtemp(prefix='original-124-',dir=os.environ['RUNNER_TEMP'])).resolve()
    profile=local/'HwigoatRust/session.json'
    profile.parent.mkdir()
    profile.write_text(json.dumps(dict(auto_update=False,tabs=items,active=1)),encoding='utf8')
    setup=local/'HwigoatRustSetup'
    installed=setup/'installed-version.txt'
    browser=local/'Programs/Hwigoat Rust/Hwigoat Rust.exe'
    source=base/'Hwigoat_Rust_Setup_v1.2.4_x64.exe'
    agent=setup/'update-agent-1.2.4.exe'
    env=dict(os.environ,LOCALAPPDATA=str(local))
    launch([source],env)
    w=get(browser)
    close(w);quiet(agent)
    assert read(installed)=='1.2.4' and digest(agent)==digest(source)
    assert not (setup/'pending-update').exists()
    launch([agent,'--upgrade-start','124-1'],env)
    state=json.loads((setup/'upgrade-state.json').read_bytes())
    assert state['phase']=='ready' and state['version']=='1.2.6',state
    pending=setup/'pending-update/Hwigoat_Rust_Setup_v1.2.6_x64.exe'
    assert digest(pending)=='3027dba86464e7602ebf7a3c7539bd294585908321647689bb14897b8429bb75'
    assert read(installed)=='1.2.4'
    log('public 1.2.4 agent chooses historical v1.2.6, no direct bridge',sha256=digest(pending),applied=False)

def lane(mode,public=False):
    legacy=mode=='125d'
    v='261209_1.2.6b' if legacy else stock
    original=base/'Hwigoat_Rust_Setup_v1.2.5d_pb_x64.exe' if legacy else installer
    local=Path(tempfile.mkdtemp(prefix='return-',dir=os.environ['RUNNER_TEMP'])).resolve()
    trace=local/'trace.log'
    env=dict(os.environ,LOCALAPPDATA=str(local),HWIGOAT_CHROME_DIAGNOSTICS=str(trace),HWIGOAT_PB_UI_PROBE='1')
    setup=local/'HwigoatRustSetup'
    depot=setup/'next-130b'
    active=depot/'installed'
    engine=active/'engine/HwigoatRustCef.exe'
    browser=local/'Programs/Hwigoat Rust/Hwigoat Rust.exe'
    previous=Path(str(browser)+'.previous')
    receipt=setup/'installed-version.txt'
    channel=setup/'next-channel.txt'
    result=setup/'return-result.txt'
    profile=local/'HwigoatRust/session.json'
    profile.parent.mkdir()
    oldAgent=setup/('update-agent-'+v+'.exe')
    stableAgent=setup/('update-agent-'+stock+'.exe')
    agent=setup/('update-agent-'+bridge+'.exe')
    manual=local/'HwigoatRust-Cef-1.3.0-PublicBeta/browser.json'
    manual.parent.mkdir();manual.write_bytes(b'{}')
    marker=profile.parent/'preserved.bin'
    marker.write_bytes(os.urandom(32));untouched=digest(marker)
    profile.write_text(json.dumps(dict(auto_update=public or not legacy,light=True,bookmarks=[items[0]],shortcuts=[items[1]],
        tabs=items,active=1,windows=[dict(tabs=items,active=1)])),encoding='utf8')
    def preserved():
        assert digest(marker)==untouched and manual.read_bytes()==b'{}'
        assert validate_prefs(profile)['auto_update']==(public or not legacy)
    pending=setup/'pending-update'
    parent=launch([original],env)
    w=get(browser)
    old=digest(browser)
    assert read(receipt)==v and (legacy or old==pin) and digest(oldAgent)==digest(original)
    quiet(oldAgent)
    assert not depot.exists()
    log(mode+' pure installed origin',receipt=v,sha256=old,auto_update=public or not legacy)
    if public:
        # Stock startup itself discovers, downloads and stages. Normal
        # close does a fresh lookup and applies. No injected queue or URL.
        state=json.loads((setup/'upgrade-state.json').read_bytes())
        assert state['phase']=='ready' and state['version']==bridge,state
        assert digest(pending/f'Hwigoat_Rust_Setup_v{bridge}_x64.exe')==os.environ['SIGNED_INSTALLER']
        log(mode+' real public discovery from empty profile',sha256=os.environ['SIGNED_INSTALLER'])
        close(w);quiet(oldAgent)
        until(lambda:read(receipt)==bridge,'public auto application',110)
        sp.Popen([str(browser)],env=env)
    else:
        close(w);quiet(oldAgent);preserved()
        before=digest(profile)
        protocol('125d' if legacy else '126_delivery',setup)
        def activate(run):
            launch([oldAgent,'--upgrade-restart',parent,bridge,'126-'+str(run)],env)
            return json.loads((setup/'upgrade-state.json').read_bytes())
        if mode=='selected':
            msg=pending/'update.json'
            msg.write_bytes(msg.read_bytes()+b' ')
            state=activate(1)
            assert read(receipt)==stock and digest(browser)==pin
            close(get(browser));quiet(oldAgent);preserved()
            log('unaltered shipping agent refuses changed signature input')
            # Discard only the deliberately corrupted CI fixture, rediscover.
            if pending.exists():pending.rename(setup/'rejected-fixture')
            protocol('126_delivery',setup)
        state=activate(2)
        if read(receipt)!=bridge:
            print(state,read(setup/'install.log')[-850:])
            raise RuntimeError('bridge not installed')
        assert digest(browser)==digest(Path('work/prebuilt.exe'))
        assert digest(agent)==digest(offered/f'Hwigoat_Rust_Setup_v{bridge}_x64.exe')
    assert read(receipt)==bridge and read(channel)=='stable' and digest(previous)==old and not pending.exists()
    w=get(browser);quiet(agent)
    assert not depot.exists()
    preserved()
    log(mode+' signed compatibility upgrade',delivery=bridge,old=old,beta_download=False)
    def settings():
        control(w[0],'설정 및 기록')
        control(w[0],'브라우저 정보')
        assert control(w[0],'베타로 업데이트',False) and not control(w[0],'확인하고 베타로 재시작',False)
    if mode=='selected':
        settings()
        close(w);quiet(agent)
        assert not depot.exists() and read(receipt)==bridge and digest(previous)==pin
        preserved()
        log('unselected, automatic updates on, normal exit',beta_workdir=False)
        sp.Popen([str(browser)],env=env)
        w=get(browser);quiet(agent)
    settings()
    control(w[0],'베타로 업데이트')
    assert not depot.exists()
    if mode=='selected':
        control(w[0],'전환 취소')
        assert not control(w[0],'확인하고 베타로 재시작',False)
        close(w);quiet(agent);preserved()
        assert not depot.exists() and read(receipt)==bridge and digest(previous)==pin
        log('cancel before consent',auto_update=True,beta_workdir=False)
        sp.Popen([str(browser)],env=env)
        w=get(browser);quiet(agent);settings()
        control(w[0],'베타로 업데이트')
    if not public:
        # Not-yet-public runtime provided only to the isolated test. Exact
        # public download is mandatory on the fresh post-publication runner.
        depot.mkdir()
        shutil.copyfile(Path('runtime/Hwigoat-The-Next-1.3.0b-pb-Windows-x64.zip'),depot/'payload.zip')
        if mode=='corrupt':
            with (depot/'payload.zip').open('r+b') as f:
                f.seek(4096);b=f.read(1);f.seek(4096);f.write(bytes([b[0]^1]))
        if mode=='conflict':
            active.mkdir();(active/'sentinel').write_text('do not overwrite')
    hits.clear()
    control(w[0],'확인하고 베타로 재시작')
    assert w[1].wait(45) in (None,0)
    until(lambda:read(setup/'next-result.txt'),'transaction completion',270)
    txn=read(setup/'next-result.txt')
    print(mode,'transaction',txn,'stage',read(depot/'progress.txt'),'receipt',read(receipt),'selection',read(channel))
    backup=depot/'session-before.json'
    assert backup.is_file() and digest(profile)==digest(backup) and digest(previous)==old
    preserved()
    if mode in ('corrupt','conflict'):
        reason='archive integrity failure' if mode=='corrupt' else 'installation conflict'
        assert txn=='stock restored: '+reason and digest(browser)==pin and read(receipt)==bridge and read(channel)=='stable'
        assert not processes(engine)
        if mode=='conflict':assert read(active/'sentinel')=='do not overwrite'
        w=get(browser);assert digest(profile)==digest(backup)
        close(w);quiet(stableAgent);preserved()
        log(mode+' prior to commit restores shipped browser',sha256=digest(browser),unchanged_profile=True)
        return
    assert txn=='ready' and read(channel)==beta and read(receipt)==bridge and digest(depot/'payload.zip')==newzip
    win=get(engine,title)
    until(lambda:any(path=='/two' for path,ua in hits),'restored active page')
    close(win);quiet(agent)
    migrated=active/'data/HwigoatRust-Cef-1.3.0-PublicBeta/browser.json'
    prefs=validate_prefs(migrated)
    assert prefs['cef_restore_tabs'] and not prefs['auto_update']
    assert digest(profile)==digest(backup)
    log(mode+' exact opt-in runtime and restored active page',zip_sha256=newzip,public=public,tabs=2,bookmarks=1,shortcuts=1)
    # Distinct beta-only bookmark is never allowed to appear on stable.
    prefs['bookmarks'].append(dict(title='Beta only',url=origin+'/beta-only'))
    migrated.write_text(json.dumps(prefs),encoding='utf8')
    def open_beta():
        hits.clear();trace.write_text('')
        shortcut(env,browser,'')
        win=get(engine,title)
        until(lambda:any(p=='/two' for p,ua in hits),'reopen active beta tab')
        return win
    win=open_beta()
    close(win);quiet(agent)
    win=open_beta()
    proc=sp.run([str(agent),'--optin-next','123','123-1'],env=env,input=b'1.3.0b_pb 123-1',timeout=25)
    assert proc.returncode==2 and read(channel)==beta and digest(profile)==digest(backup)
    log(mode+' two normal restarts from actual shortcut and replay rejection')
    def returned(reason):
        def return_state():
            r=read(result)
            if window(agent,'휘고트 전환 안내',True):
                raise RuntimeError(('native return error',r,read(channel),read(receipt),digest(browser),digest(profile)==digest(backup)))
            return r=='returned'
        until(return_state,'automatic return startup',68)
        assert digest(browser)==pin and digest(stableAgent)==digest(installer)
        assert read(channel)=='stable' and read(receipt)==bridge and not processes(engine)
        assert digest(profile)==digest(backup)
        assert 'beta-only' in read(migrated) and 'beta-only' not in read(profile)
        stable=get(browser);quiet(stableAgent)
        close(stable);quiet(stableAgent)
        preserved()
        shortcut(env,browser,'')
        stable=get(browser);quiet(stableAgent)
        assert not processes(engine) and read(channel)=='stable' and digest(browser)==pin
        close(stable);quiet(stableAgent);preserved()
        log(mode+' '+reason,stock_exe_sha256=pin,beta_preserved=True,no_merge=True,no_automatic_reentry=True,stable_floor=read(receipt))
    cef_click(win,trace,'settings')
    cef_click(win,trace,'restore')
    dialog(agent,'휘고트 1.2.6 복귀',7)
    assert read(channel)==beta and win[1].is_running()
    log(mode+' native cancel leaves beta active')
    cef_click(win,trace,'restore')
    dialog(agent,'휘고트 1.2.6 복귀',6)
    returned('settings return and stable relaunch')
    if mode!='selected' or public:return
    shortcut(env,agent,'--choose-again')
    dialog(agent,'휘고트 베타 선택',6)
    until(lambda:read(result)=='selection','return to selector')
    w=get(browser);quiet(agent)
    assert not processes(engine) and read(channel)=='stable'
    settings();control(w[0],'베타로 업데이트')
    control(w[0],'확인하고 베타로 재시작')
    assert w[1].wait(45) in (None,0)
    win=get(engine,title);close(win);quiet(agent)
    assert read(channel)==beta and 'beta-only' in read(migrated)
    log('explicit re-selection preserves beta-only changes')
    # No CEF start is possible now. Use the independent Start Menu link.
    with engine.open('r+b') as f:
        f.seek(512);b=f.read(1);f.seek(512);f.write(bytes([b[0]^1]))
    before_beta=digest(migrated)
    shortcut(env,agent,'--return-stable')
    dialog(agent,'휘고트 1.2.6 복귀',7)
    quiet(agent)
    assert read(channel)==beta and not processes(engine)
    log('start menu cancel with damaged engine')
    create=C.WinDLL('kernel32').CreateFileW
    create.argtypes=[W.LPCWSTR,W.DWORD,W.DWORD,C.c_void_p,W.DWORD,W.DWORD,W.HANDLE];create.restype=W.HANDLE
    prior_launcher=digest(browser)
    lock=create(str(browser),0x80000000,1,None,3,0,None)
    assert lock and lock!=C.c_void_p(-1).value
    try:
        shortcut(env,agent,'--return-stable')
        dialog(agent,'휘고트 1.2.6 복귀',6)
        # The one-button error notice may expose either IDOK or IDCANCEL.
        # Close only the exact informational window with its standard X.
        warning,_=until(lambda:window(agent,'휘고트 전환 안내',True),'file replacement warning',25)
        print('Before closing file lock warning',read(result),read(channel))
        assert read(result)=='blocked' and read(channel)==beta
        assert u.PostMessageW(warning,0x10,0,0)
        until(lambda:not window(agent,'휘고트 전환 안내',True),'file warning dismissed',12)
        quiet(agent)
        print('Return attempt with OS lock',read(result),read(channel))
        assert read(result)=='blocked' and read(channel)==beta and digest(migrated)==before_beta and digest(profile)==digest(backup)
        assert digest(browser)==prior_launcher
        log('OS replacement denied, both profiles and prior choice intact')
    finally:C.WinDLL('kernel32').CloseHandle(W.HANDLE(lock))
    shortcut(env,agent,'--return-stable')
    dialog(agent,'휘고트 1.2.6 복귀',6)
    returned('independent Windows return with broken beta')
    assert digest(migrated)==before_beta

if __name__=='__main__':
    public=os.environ.get('POST_PUBLIC')=='1'
    with ThreadingHTTPServer(('127.0.0.2',0),Fixture) as server:
        threading.Thread(target=server.serve_forever,daemon=True).start()
        origin=f'http://127.0.0.2:{server.server_port}'
        items=[dict(url=origin+'/'+name,title='Migration fixture') for name in ('one','two')]
        try:
            if not public:
                lab=Path(tempfile.mkdtemp(dir=os.environ['RUNNER_TEMP']))
                (lab/'installed-version.txt').write_text('1.2.4')
                protocol('124',lab)
                log('1.2.4 skips date-only bridge in shipped protocol, direct path unsupported')
            if public:fresh_public_install()
            legacy124()
            errors=[]
            for case in (['selected','125d'] if public else ['selected','125d','corrupt','conflict']):
                print('Begin Windows verification',case,flush=True)
                try:lane(case,public)
                except Exception as ex:
                    import traceback
                    traceback.print_exc()
                    errors.append((case,repr(ex)))
                    if public:raise
                    for prev in Path(os.environ['RUNNER_TEMP']).glob('return-*'):
                        if prev.is_dir():
                            aux=prev/'HwigoatRustSetup'/('update-agent-'+bridge+'.exe')
                            msg=window(aux,'휘고트 전환 안내',True)
                            if msg:u.PostMessageW(msg[0],0x10,0,0)
            if errors:raise RuntimeError(errors)
        finally:server.shutdown()
