"""Exercise only real installed executables on a disposable hosted desktop."""
import ctypes as C
from ctypes import wintypes as W
import hashlib, json, os, shutil, subprocess as sp, tempfile, threading, time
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
newzip='8c5c274518194979cf8d772f8396811a798b29ea9c1bb052ce57eb27ec767a39'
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
def window(p,title=None):
    pids={proc.pid:proc for proc in processes(p)}
    found=[]
    @enum
    def visit(h,_):
        n=W.DWORD()
        u.GetWindowThreadProcessId(h,C.byref(n))
        if n.value in pids and u.IsWindowVisible(h):
            b=C.create_unicode_buffer(400)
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
def lane(mode,good=None):
    local=Path(tempfile.mkdtemp(prefix='optin-',dir=os.environ['RUNNER_TEMP'])).resolve()
    env=dict(os.environ,LOCALAPPDATA=str(local))
    setup=local/'HwigoatRustSetup'
    depot=setup/'next-130'
    active=depot/'installed'
    engine=active/'engine/HwigoatRustCef.exe'
    browser=local/'Programs/Hwigoat Rust/Hwigoat Rust.exe'
    previous=Path(str(browser)+'.previous')
    receipt=setup/'installed-version.txt'
    profile=local/'HwigoatRust/session.json'
    profile.parent.mkdir()
    stable_agent=setup/('update-agent-'+stock+'.exe')
    choice_agent=setup/('update-agent-'+bridge+'.exe')
    manual=local/'HwigoatRust-Cef-1.3.0-PublicBeta/browser.json'
    manual.parent.mkdir();manual.write_bytes(b'{}')
    marker=profile.parent/'preserved.bin'
    marker.write_bytes(os.urandom(32));untouched=digest(marker)
    profile.write_text(json.dumps(dict(auto_update=True,light=True,bookmarks=[items[0]],shortcuts=[items[1]],
        tabs=items,active=1,windows=[dict(tabs=items,active=1)])),encoding='utf8')
    def preserved():
        assert digest(marker)==untouched and manual.read_bytes()==b'{}'
        assert validate_prefs(profile)['auto_update']
    parent=launch([installer],env)
    win=get(browser);time.sleep(1)
    assert read(receipt)==stock and digest(browser)==pin and digest(stable_agent)==digest(installer)
    close(win);quiet(stable_agent)
    preserved()
    assert not depot.exists()
    before=digest(profile)
    log(mode+' stock startup and ordinary exit',receipt=stock,sha256=pin,auto_update=True)
    pending=setup/'pending-update';pending.mkdir()
    for name in ['update.json','update.sig',f'Hwigoat_Rust_Setup_v{bridge}_x64.exe']:
        shutil.copyfile(offered/name,pending/name)
    def activate(run):
        launch([stable_agent,'--upgrade-restart',parent,bridge,'126-'+str(run)],env)
        return json.loads((setup/'upgrade-state.json').read_bytes())
    if mode=='selected':
        msg=pending/'update.json'
        msg.write_bytes(msg.read_bytes()+b' ')
        state=activate(1)
        assert state['phase']=='error' and read(receipt)==stock and digest(browser)==pin,state
        close(get(browser));quiet(stable_agent)
        preserved()
        log('unaltered shipping agent rejects modified signature input')
        shutil.copyfile(offered/msg.name,msg)
    state=activate(2)
    assert read(receipt)==bridge and digest(previous)==pin and not pending.exists(),state
    assert digest(browser)==digest(Path('work/prebuilt.exe')) and digest(choice_agent)==digest(offered/f'Hwigoat_Rust_Setup_v{bridge}_x64.exe')
    w=get(browser)
    quiet(choice_agent)
    assert not depot.exists()
    preserved()
    log(mode+' signed bridge accepted by shipped agent',delivery=bridge,previous=pin,profile_bytes_unchanged=before==digest(profile))
    def settings():
        control(w[0],'설정 및 기록')
        control(w[0],'브라우저 정보')
        assert control(w[0],'베타로 업데이트',False) and not control(w[0],'확인하고 베타로 재시작',False)
    if mode=='selected':
        # Real unselected startup, normal automatic exit and a fresh start.
        settings()
        close(w);quiet(choice_agent)
        assert not depot.exists() and read(receipt)==bridge and digest(previous)==pin
        preserved()
        log('default OFF including normal exit',auto_update=True,beta_workdir=False)
        sp.Popen([str(browser)],env=env)
        w=get(browser);quiet(choice_agent)
    settings()
    control(w[0],'베타로 업데이트')
    assert not depot.exists()
    if mode=='selected':
        control(w[0],'전환 취소')
        assert not control(w[0],'확인하고 베타로 재시작',False)
        close(w);quiet(choice_agent)
        preserved()
        assert not depot.exists() and read(receipt)==bridge and digest(previous)==pin
        log('cancel including normal exit',auto_update=True,beta_workdir=False)
        sp.Popen([str(browser)],env=env)
        w=get(browser);quiet(choice_agent);settings()
        control(w[0],'베타로 업데이트')
    else:
        # Fault fixture in the test runner only. No injection hooks in product.
        depot.mkdir()
        shutil.copyfile(good,depot/'payload.zip')
        if mode=='corrupt':
            with (depot/'payload.zip').open('r+b') as f:
                f.seek(4096);b=f.read(1);f.seek(4096);f.write(bytes([b[0]^1]))
        else:
            active.mkdir();(active/'sentinel').write_text('do not overwrite')
    hits.clear()
    control(w[0],'확인하고 베타로 재시작')
    assert w[1].wait(45) in (None,0)
    until(lambda:read(setup/'next-result.txt'),'transaction completion',270)
    result=read(setup/'next-result.txt')
    print(mode,'transaction',result,'stage',read(depot/'progress.txt'),'receipt',read(receipt))
    quiet(choice_agent)
    backup=depot/'session-before.json'
    assert backup.is_file() and digest(profile)==digest(backup) and digest(previous)==pin
    preserved()
    if mode!='selected':
        reason='archive integrity failure' if mode=='corrupt' else 'installation conflict'
        assert result=='stock restored: '+reason and digest(browser)==pin and read(receipt)==stock
        assert not processes(engine)
        if mode=='conflict':
            assert read(depot/'progress.txt')=='verified' and read(active/'sentinel')=='do not overwrite'
        w=get(browser)
        assert digest(profile)==digest(backup)
        close(w);quiet(stable_agent);preserved()
        log(mode+' restored exact shipping binary and unmodified profile',reason=reason,sha256=digest(browser),
            profile_before=digest(backup),profile_after=digest(profile),restarted=True)
        return
    assert result=='ready' and read(receipt)=='1.3.0' and digest(depot/'payload.zip')==newzip
    title='Hwigoat The Next 1.3.0 | Public Beta'
    win=get(engine,title)
    until(lambda:any(path=='/two' for path,ua in hits),'restored active page')
    close(win)
    migrated=active/'data/HwigoatRust-Cef-1.3.0-PublicBeta/browser.json'
    prefs=validate_prefs(migrated)
    assert prefs['cef_restore_tabs'] and not prefs['auto_update']
    assert digest(profile)==digest(backup)
    log('signed opt-in runtime and real restored tab',zip_sha256=newzip,tabs=2,active=1,bookmarks=1,shortcuts=1,
        light=True,source_profile_unchanged=True,manual_profile_unchanged=True)
    hits.clear()
    app=sp.Popen([str(browser)],env=env)
    win=get(engine,title)
    until(lambda:any(path=='/two' for path,ua in hits),'shortcut reopens restored active page')
    close(win);assert app.wait(timeout=20)==0
    # Signed bridge replay must not move the committed floor or start a new engine.
    proc=sp.run([str(choice_agent),'--optin-next','123','123-1'],env=env,input=b'1.3.0_pb 123-1',timeout=25)
    assert proc.returncode==2 and read(receipt)=='1.3.0' and digest(profile)==digest(backup)
    log('original shortcut target relaunch and replay refusal',receipt=read(receipt),replay_exit=proc.returncode)
    return depot/'payload.zip'

with ThreadingHTTPServer(('127.0.0.2',0),Fixture) as server:
    threading.Thread(target=server.serve_forever,daemon=True).start()
    items=[dict(url=f'http://127.0.0.2:{server.server_port}/'+name,title='Migration fixture') for name in ('one','two')]
    good=lane('selected')
    lane('corrupt',good)
    lane('conflict',good)
    server.shutdown()
