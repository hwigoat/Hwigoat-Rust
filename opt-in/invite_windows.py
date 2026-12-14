"""Signed, ephemeral invitation candidate. No upload or release mutation."""
import base64
import windows as ui
from windows import (os, sp, Path, time, tempfile, threading, json, shutil, u, W,
                     ThreadingHTTPServer, get, close, until, control, quiet, launch,
                     window, shortcut, dialog, cef_click, digest, read, log, processes)
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from PIL import ImageGrab

assert not any(k in os.environ for k in ('UPDATE_SIGNING_KEY','LAB_OFFER','HWIGOAT_SMOKE_FILE'))
published='58af4d2b055b5e1dcb1d3fa99834f46947afa2f0315d2cd116109f0568aba7db'
candidate='1.2.7'   # test transaction only, product UI stays 1.2.6
identity='Hwigoat_Rust_Setup_v'+candidate+'_x64.exe'
public_key=Ed25519PublicKey.from_public_bytes(base64.b64decode(os.environ['UPDATE_PUBLIC_KEY'],validate=True))
def verified(folder,version):
    data=(folder/'update.json').read_bytes()
    sig=(folder/'update.sig').read_bytes()
    public_key.verify(base64.b64decode(sig,validate=True),data)
    name=f'Hwigoat_Rust_Setup_v{version}_x64.exe'
    h=digest(folder/name)
    assert json.loads(data)==dict(Version=version,SHA256=h,Size=(folder/name).stat().st_size,File=name)
    return h

# A real, muted video with moving frames. A local page can report playback,
# but has no access to the trusted chrome and cannot accept the offer.
release_video=threading.Event()
playing=threading.Event()
paused=threading.Event()
class Fixture(ui.Fixture):
    def do_GET(self):
        if self.path=='/playing':
            playing.set()
            release_video.wait(65)
        if self.path=='/paused':paused.set()
        if self.path!='/movie':return super().do_GET()
        b=b"""<!doctype html><title>Muted movie</title>
        <textarea autofocus style="display:block;width:300px;height:120px"></textarea><video muted autoplay playsinline></video>
        <script>
        const field=document.querySelector('textarea');
        field.oninput=()=>fetch('/input-'+field.value.length);
        field.onblur=()=>fetch('/focus-out');
        const c=document.createElement('canvas'),v=document.querySelector('video');
        const draw=()=>{c.getContext('2d').fillStyle='hsl('+(Date.now()%360)+' 50% 50%)';
          c.getContext('2d').fillRect(0,0,300,150)};
        setInterval(draw,80);draw();v.muted=true;v.srcObject=c.captureStream(12);
        v.play().then(()=>v.requestVideoFrameCallback(async()=>{
          await fetch('/playing');v.pause();fetch('/paused');
        }));
        </script>"""
        self.send_response(200);self.send_header('Content-Type','text/html')
        self.send_header('Content-Length',str(len(b)));self.end_headers();self.wfile.write(b)

def key(h,k):
    assert u.GetForegroundWindow()==h
    u.keybd_event(k,0,0,0);time.sleep(.12);u.keybd_event(k,0,2,0);time.sleep(.65)

def capture_invitation(h):
    # Capture only this synthetic Windows profile's application-owned flyout.
    code=r"""
$ErrorActionPreference='Stop'
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$root=[System.Windows.Automation.AutomationElement]::FromHandle([IntPtr]::new([long]$env:WIN_ID))
$c=[System.Windows.Automation.PropertyCondition]::new([System.Windows.Automation.AutomationElement]::NameProperty,$env:HEADING)
$label=$root.FindFirst([System.Windows.Automation.TreeScope]::Descendants,$c)
if(!$label -or $label.Current.IsOffscreen){throw 'Missing visible headline'}
"""
    heading='새로워진 휘고트 더 넥스트를 이용해보세요'
    sp.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',code],
      env=dict(os.environ,WIN_ID=str(h),HEADING=heading),timeout=20,check=True,creationflags=sp.CREATE_NO_WINDOW)
    point=W.POINT(0,0)
    r=W.RECT()
    assert u.GetForegroundWindow()==h and u.GetClientRect(W.HWND(h),ui.C.byref(r))
    assert u.ClientToScreen(W.HWND(h),ui.C.byref(point))
    scale=u.GetDpiForWindow(h)/96
    # This profile includes a shortcut, so its bar is 88+30 logical pixels.
    right=point.x+r.right-round(12*scale)
    top=point.y+round(126*scale)
    box=(right-round(440*scale),top,right,top+round(248*scale))
    button=control(h,'베타 체험하기',False)
    assert button and box[0]<button['x']<box[2] and box[1]<button['y']<box[3]
    img=ImageGrab.grab(bbox=box)
    assert u.GetForegroundWindow()==h and max(hi-lo for lo,hi in img.getextrema())>50
    img.save('invitation-windows.png')
    log('Windows native accessible headline, actual popup crop',width=img.width,height=img.height)

def verify():
    local=Path(tempfile.mkdtemp(prefix='invite-',dir=os.environ['RUNNER_TEMP'])).resolve()
    trace=local/'trace.log'
    env=dict(os.environ,LOCALAPPDATA=str(local),HWIGOAT_CHROME_DIAGNOSTICS=str(trace),HWIGOAT_PB_UI_PROBE='1')
    setup=local/'HwigoatRustSetup'
    pending=setup/'pending-update'
    depot=setup/'next-130b'
    engine=depot/'installed/engine/HwigoatRustCef.exe'
    browser=local/'Programs/Hwigoat Rust/Hwigoat Rust.exe'
    receipt=setup/'installed-version.txt'
    channel=setup/'next-channel.txt'
    profile=local/'HwigoatRust/session.json'
    seen=profile.parent/'next-invite-1.3.0b_pb.seen'
    initial=setup/f'update-agent-{ui.stock}.exe'
    released=setup/f'update-agent-{ui.bridge}.exe'
    agent=setup/f'update-agent-{candidate}.exe'
    result=setup/'return-result.txt'
    binary=digest(Path('work/prebuilt.exe'))

    def seed(scene=None):
        profile.parent.mkdir()
        tabs=[dict(x) for x in ui.items]
        if scene=='movie':tabs[1]['url']=origin+'/'+scene
        profile.write_text(json.dumps(dict(auto_update=scene!='close',light=True,bookmarks=[tabs[0]],shortcuts=[tabs[1]],
            tabs=tabs,active=1,windows=[dict(tabs=tabs,active=1)])),encoding='utf8')
    def untouched():
        assert read(receipt)==candidate and read(channel)=='stable' and digest(browser)==binary
        assert not depot.exists() and not processes(engine) and not (setup/'next-result.txt').exists()
    def visible(w):
        h=w[0]
        until(lambda:seen.exists(),'profile marker after ready, ordinary foreground tab',30)
        until(lambda:control(h,'베타 체험하기',False),'invitation on visible chrome',18)
        assert control(h,'나중에',False) and control(h,'베타 안내 닫기',False)
        assert not control(h,'확인하고 베타로 재시작',False)
        assert u.GetForegroundWindow()==h
        untouched()
    def absent(w):
        time.sleep(2.6)
        assert not control(w[0],'베타 체험하기',False) and not control(w[0],'베타 안내 닫기',False)
    def start():
        shortcut(env,browser,'')
        w=get(browser);quiet(agent)
        return w
    def finish(w):
        close(w);quiet(agent)
    def settings(w):
        control(w[0],'설정 및 기록')
        control(w[0],'브라우저 정보')
        control(w[0],'베타로 업데이트')
        assert control(w[0],'확인하고 베타로 재시작',False)
        control(w[0],'전환 취소')
        assert not control(w[0],'확인하고 베타로 재시작',False)
    def fresh(name):
        assert seen.exists() and not processes(browser)
        dest=local/('saved-'+name)
        def archive():
            try:profile.parent.rename(dest);return True
            except PermissionError:return False
        until(archive,'previous profile fully closed',20)
        assert (dest/seen.name).exists()
        seed(name)
        assert not seen.exists()
        return start()

    # Stock discovers only the real, already-published bridge.
    seed()
    assert not setup.exists()
    launch([ui.installer],env)
    w=get(browser);quiet(initial)
    assert read(receipt)==ui.stock and digest(browser)==ui.pin
    assert verified(pending,ui.bridge)==published
    assert digest(pending/'update.sig')=='b6713471b9c0e716e18ea2bee2edc618ec8c200771894dcc8d7565489c589fd4'
    close(w);quiet(initial)
    until(lambda:read(receipt)==ui.bridge,'public bridge installation',100)
    assert digest(released)==published and not pending.exists() and not seen.exists()
    w=start();quiet(released)
    assert not seen.exists() and read(channel)=='stable' and not depot.exists()
    parent=w[1].pid
    close(w);quiet(released)
    log('Public 261214 selector installed and opened through Start, empty queue',agent=published)
    # Unpublished candidate: stage signed bytes explicitly. This cannot prove
    # discovery of a tag. The unchanged shipping agent still enforces all gates.
    assert not pending.exists()
    pending.mkdir()
    for name in (identity,'update.json','update.sig'):shutil.copyfile(ui.offered/name,pending/name)
    h=verified(pending,candidate)
    launch([released,'--upgrade-restart',parent,candidate,'126-1'],env)
    print('Candidate installation',read(receipt),read(setup/'upgrade-state.json')[:350])
    assert read(receipt)==candidate and digest(agent)==h and digest(browser)==binary
    assert not pending.exists()
    w=get(browser);quiet(agent)
    visible(w)
    capture_invitation(w[0])
    log('First regular launch after staged signed candidate, CTA visible, beta OFF',exe=binary,installer=h)

    control(w[0],'나중에');absent(w);untouched()
    settings(w);untouched();finish(w)
    w=start();absent(w);untouched()
    # Real second instance uses the existing locked profile and opens a window.
    first=w[0]
    shortcut(env,browser,'')
    until(lambda:window(browser) and window(browser)[0]!=first,'second regular window',24)
    extra=get(browser)
    assert extra[0]!=first and extra[1].pid==w[1].pid
    absent(extra);absent(w)
    assert u.PostMessageW(extra[0],0x10,0,0)
    until(lambda:not u.IsWindow(extra[0]),'close extra window')
    finish(w);untouched()
    log('Later, settings re-selection and cancel, restart, two windows, no repeat or beta download')

    for case in ('close','escape','try-cancel','movie'):
        print('Begin',case)
        ui.hits.clear()
        w=fresh(case)
        if case=='movie':
            assert playing.wait(25)
            absent(w);assert not seen.exists()
            key(w[0],0x7a)
            until(lambda:not control(w[0],'설정 및 기록',False),'F11 hides chrome',10)
            release_video.set();assert paused.wait(15)
            absent(w);assert not seen.exists()
            key(w[0],0x7a)
            log('Muted video first frame and F11 defer without consuming notice')
            # Real pointer focus + keystroke before and after the notice. The
            # local page reports only input length, never the characters.
            point=W.POINT(0,0)
            assert u.ClientToScreen(W.HWND(w[0]),ui.C.byref(point))
            scale=u.GetDpiForWindow(w[0])/96
            assert u.SetCursorPos(point.x+round(85*scale),point.y+round(166*scale))
            time.sleep(.12);u.mouse_event(2,0,0,0,0);time.sleep(.1);u.mouse_event(4,0,0,0,0)
            key(w[0],0x41)
            until(lambda:any(p=='/input-1' for p,_ in ui.hits),'text field takes first key',10)
            assert not seen.exists()
            ui.hits.clear()
        visible(w)
        if case=='movie':
            key(w[0],0x42)
            until(lambda:any(p=='/input-2' for p,_ in ui.hits),'same field takes second key',10)
            assert not any(path=='/focus-out' for path,_ in ui.hits),ui.hits
            log('Focused search field retained keyboard input across display')
        if case=='close':control(w[0],'베타 안내 닫기')
        elif case=='escape':key(w[0],0x1b)
        elif case=='try-cancel':
            control(w[0],'베타 체험하기')
            assert control(w[0],'확인하고 베타로 재시작',False)
            untouched()
            control(w[0],'전환 취소')
            assert not control(w[0],'확인하고 베타로 재시작',False)
        else:control(w[0],'나중에')
        absent(w);untouched();finish(w)
        if case!='movie':
            w=start();absent(w);untouched();finish(w)
        auto=json.loads(profile.read_bytes())['auto_update']
        assert auto==(case!='close')
        log(case+' stable, no beta payload, no repeat',marker=seen.name,auto_update=auto)

    w=fresh('confirm')
    visible(w)
    control(w[0],'베타 체험하기')
    assert control(w[0],'전환 취소',False)
    untouched()
    ui.hits.clear()
    control(w[0],'확인하고 베타로 재시작')
    assert w[1].wait(45) in (0,None)
    until(lambda:read(setup/'next-result.txt'),'transaction',270)
    assert read(setup/'next-result.txt')=='ready',read(setup/'next-result.txt')
    assert read(channel)==ui.beta and digest(depot/'payload.zip')==ui.newzip
    win=get(engine,ui.title)
    until(lambda:any(path=='/two' for path,ua in ui.hits),'restored active page')
    backup=depot/'session-before.json'
    assert digest(profile)==digest(backup) and seen.exists()
    log('Explicit final consent only, public ZIP verified and beta running',sha256=ui.newzip)
    cef_click(win,trace,'settings')
    cef_click(win,trace,'restore')
    dialog(agent,'휘고트 1.2.6 복귀',6)
    until(lambda:read(result)=='returned','native restore',90)
    assert digest(browser)==ui.pin and read(channel)=='stable' and digest(profile)==digest(backup)
    stable=get(browser);quiet(initial);absent(stable)
    close(stable);quiet(initial)
    assert seen.exists() and not processes(engine)
    log('Beta settings return to exact stock, intact profile and no automatic entry',sha256=ui.pin)
    shortcut(env,agent,'--choose-again')
    dialog(agent,'휘고트 베타 선택',6)
    until(lambda:read(result)=='selection','return to selector')
    w=get(browser);quiet(agent);absent(w)
    assert digest(browser)==binary and seen.exists() and not processes(engine)
    settings(w);finish(w)
    w=start();absent(w);finish(w)
    assert not processes(engine) and read(channel)=='stable'
    log('Inviting build restored, reopened twice, no popup, settings still available')

with ThreadingHTTPServer(('127.0.0.2',0),Fixture) as server:
    threading.Thread(target=server.serve_forever,daemon=True).start()
    origin=f'http://127.0.0.2:{server.server_port}'
    ui.items=[dict(url=origin+'/'+n,title='Migration fixture') for n in ('one','two')]
    try:verify()
    finally:release_video.set();server.shutdown()
