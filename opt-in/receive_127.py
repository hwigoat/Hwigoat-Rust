"""Public Windows acceptance. No queue writing, staging API, forced updater or feed override."""
import base64,hashlib,json,os,sys,time,urllib.request
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

assert __debug__ and os.environ['GITHUB_ACTIONS']=='true'
assert not any(k in os.environ for k in ('UPDATE_SIGNING_KEY','GH_TOKEN','GITHUB_TOKEN','LAB_OFFER','LAB_ROOT',
                                         'HWIGOAT_SMOKE_FILE','HWIGOAT_AUTOMATIC','HWIGOAT_LAUNCH_MARK'))
assert not Path('bridge').exists() and not Path('runtime').exists() and not Path('work').exists()
mode=sys.argv[1]
repo='hwigoat/Hwigoat-Rust'
target='v1.2.7'
version='1.2.7'
old='261214_1.2.6'
xmas='v261211_1.2.6'
legacy='1.2.5d_pb'
pins=json.loads(Path('opt-in/release-127.json').read_bytes())
prior=json.loads(Path('opt-in/origins-127.json').read_bytes())
key=Ed25519PublicKey.from_public_bytes(base64.b64decode(os.environ['UPDATE_PUBLIC_KEY'],validate=True))

def check_manifest(folder,v,hashes):
    b=(folder/'update.json').read_bytes()
    sig=(folder/'update.sig').read_bytes()
    key.verify(base64.b64decode(sig,validate=True),b)
    name='Hwigoat_Rust_Setup_v'+v+'_x64.exe'
    for f in [name,'update.json','update.sig']:
        with (folder/f).open('rb') as stream:
            assert hashlib.file_digest(stream,'sha256').hexdigest()==hashes[f],f
    assert json.loads(b)==dict(Version=v,Size=(folder/name).stat().st_size,SHA256=hashes[name],File=name)
    return hashes[name]

def fetch_original(tag,folder,extra=()):
    name='Hwigoat_Rust_Setup_v'+tag.removeprefix('v')+'_x64.exe'
    folder.mkdir()
    for n in (name,'update.json','update.sig',*extra):
        with urllib.request.urlopen('https://github.com/'+repo+'/releases/download/'+tag+'/'+n,timeout=120) as r:
            assert r.geturl().startswith('https://')
            data=r.read(128<<20)
        assert hashlib.sha256(data).hexdigest()==prior[tag]['assets'][n]
        (folder/n).write_bytes(data)
    check_manifest(folder,tag.removeprefix('v'),prior[tag]['assets'])
    return folder/name

if mode in ('prime','christmas','legacy'):
    fetch_original(xmas,Path('stock'),['release-proof.json'])
import windows as ui
from windows import (read,log,digest,until,processes,get,close,quiet,control,launch,shortcut,dialog,cef_click,u)
assert ui.pin=='739e1d9d9d3c9551209b0407773b4d479a82f33da15ef6403cd128b5fae24e53'
local=Path(os.environ['RUNNER_TEMP']).resolve()/'official-auto-127'
root=local/'HwigoatRustSetup'
pending=root/'pending-update'
receipt=root/'installed-version.txt'
channel=root/'next-channel.txt'
browser=local/'Programs/Hwigoat Rust/Hwigoat Rust.exe'
profile=local/'HwigoatRust/session.json'
seen=profile.parent/'next-invite-1.3.0b_pb.seen'
depot=root/'next-130b'
engine=depot/'installed/engine/HwigoatRustCef.exe'
beta_profile=depot/'installed/data/HwigoatRust-Cef-1.3.0-PublicBeta/browser.json'
trace=local/'cef-ui.log'
result=root/'return-result.txt'
agent=root/'update-agent-1.2.7.exe'
original=root/'update-agent-261211_1.2.6.exe'
origin_agent=root/'update-agent-261214_1.2.6.exe'
origin_setup='Hwigoat_Rust_Setup_v261214_1.2.6_x64.exe'
exe='Hwigoat_Rust_Setup_v1.2.7_x64.exe'
env=dict(os.environ,LOCALAPPDATA=str(local))
if mode=='receive':
    # Read-only CEF hit coordinates. All actions are actual desktop clicks.
    env.update(HWIGOAT_CHROME_DIAGNOSTICS=str(trace),HWIGOAT_PB_UI_PROBE='1')

def clean():
    assert not pending.exists() and not seen.exists() and not depot.exists()
    assert not processes(browser) and not processes(engine)
def start(a):
    shortcut(env,browser,'')
    w=get(browser)
    quiet(a)
    return w
def end(w,a):
    close(w)
    quiet(a)
def ready(w,a,v,hashes):
    quiet(a)
    status=json.loads((root/'upgrade-state.json').read_bytes())
    print('Public startup',status,flush=True)
    assert status['phase']=='ready' and status['version']==v and status['request'].startswith(str(w[1].pid)+'-')
    h=check_manifest(pending,v,hashes)
    assert not depot.exists() and not seen.exists()
    log('Public app startup, matching PID and verified Ed25519 download',version=v,setup=h,
        manifest=hashes['update.json'],signature=hashes['update.sig'])
def install_by_close(w,a,v,hashes):
    previous=digest(browser)
    ready(w,a,v,hashes)
    end(w,a)
    until(lambda:read(receipt)==v,'public normal close install '+v,130)
    quiet(a)
    assert digest(Path(str(browser)+'.previous'))==previous
    assert read(channel)=='stable' and not pending.exists() and not seen.exists()
    assert digest(root/('update-agent-'+v+'.exe'))==hashes['Hwigoat_Rust_Setup_v'+v+'_x64.exe']
    assert digest(root/'bridge.json')==hashes['update.json'] and digest(root/'bridge.sig')==hashes['update.sig']
    assert not depot.exists()
    log('Normal close applied authenticated update',version=v,installed_exe=digest(browser))
def original_start():
    local.mkdir()
    clean()
    assert not list(local.iterdir())
    path=ui.installer
    a=original
    if mode=='legacy':
        path=fetch_original(legacy,Path('legacy')).resolve()
        a=root/'update-agent-261209_1.2.6b.exe'
    launch([path],env)
    w=get(browser)
    assert digest(a)==digest(path)
    assert read(receipt)==('261209_1.2.6b' if mode=='legacy' else ui.stock)
    if mode!='legacy':assert digest(browser)==ui.pin
    log('Empty local app data, original installer started normally',origin=read(receipt),installer=digest(path))
    return w,a
def no_invite(w):
    time.sleep(3)
    assert not control(w[0],'베타 체험하기',False) and not control(w[0],'베타 안내 닫기',False)
    assert read(channel)=='stable' and not processes(engine)
def no_beta():
    assert read(channel)=='stable' and read(receipt)==version and digest(browser)==pins['installed']
    assert not depot.exists() and not processes(engine) and not (root/'next-result.txt').exists()
def offered():
    assert digest(browser)==pins['installed'] and digest(agent)==pins['files'][exe]
    clean()
    w=start(agent)
    until(lambda:seen.exists(),'first normal popup',55)
    until(lambda:control(w[0],'베타 체험하기',False),'visible trial CTA',20)
    assert control(w[0],'베타 안내 닫기',False) and control(w[0],'나중에',False)
    assert not control(w[0],'확인하고 베타로 재시작',False)
    no_beta()
    log('Public 1.2.7 first invitation visible with no beta directory',origin=mode)
    control(w[0],'나중에')
    no_invite(w);no_beta()
    end(w,agent)
    w=start(agent)
    no_invite(w);no_beta()
    assert seen.is_file() and not pending.exists()
    log('Later persists across a normal Start Menu relaunch, still stable',origin=mode)
    return w
def enter(w,first):
    control(w[0],'설정 및 기록')
    control(w[0],'브라우저 정보')
    control(w[0],'베타로 업데이트')
    assert control(w[0],'확인하고 베타로 재시작',False)
    if first:
        no_beta()
        control(w[0],'전환 취소')
        assert not control(w[0],'확인하고 베타로 재시작',False)
        no_beta()
        control(w[0],'베타로 업데이트')
        no_beta()
        log('Settings cancel leaves no beta payload and no installation')
    control(w[0],'확인하고 베타로 재시작')
    assert w[1].wait(50) in (0,None)
    until(lambda:read(channel)==ui.beta and read(root/'next-result.txt')=='ready','beta commitment',280)
    win=get(engine,ui.title)
    assert digest(depot/'payload.zip')==ui.newzip and read(receipt)==version
    assert digest(profile)==digest(depot/'session-before.json') and seen.exists()
    log('Explicit opt-in started authenticated public beta',first=first,zip_sha256=ui.newzip)
    return win
def returned(how):
    until(lambda:read(result)=='returned','return '+how,95)
    assert not processes(engine) and read(receipt)==version and read(channel)=='stable'
    assert digest(browser)==ui.pin and digest(original)==digest(ui.installer)
    assert digest(profile)==digest(depot/'session-before.json') and seen.exists()
    assert beta_profile.is_file()
    stable=get(browser);quiet(original);no_invite(stable)
    end(stable,original)
    stable=start(original);no_invite(stable)
    assert read(receipt)==version and not pending.exists() and digest(browser)==ui.pin and seen.exists()
    end(stable,original)
    log('Exact 1.2.6 and original profile restored, no automatic re-entry or repeat',route=how,sha256=ui.pin)
def exercise(w):
    win=enter(w,True)
    cef_click(win,trace,'settings')
    cef_click(win,trace,'restore')
    dialog(agent,'휘고트 1.2.6 복귀',6)
    returned('beta settings')
    shortcut(env,agent,'--choose-again')
    dialog(agent,'휘고트 베타 선택',6)
    until(lambda:read(result)=='selection','explicit restore of selector')
    w=get(browser);quiet(agent);no_invite(w)
    assert digest(browser)==pins['installed'] and seen.is_file()
    win=enter(w,False)
    end(win,agent)
    assert not processes(engine) and read(channel)==ui.beta
    before=digest(beta_profile)
    shortcut(env,agent,'--return-stable')
    dialog(agent,'휘고트 1.2.6 복귀',7)
    quiet(agent)
    assert read(channel)==ui.beta and not processes(engine) and digest(beta_profile)==before
    shortcut(env,agent,'--return-stable')
    dialog(agent,'휘고트 1.2.6 복귀',6)
    returned('independent Windows Start Menu, beta UI closed')
    assert digest(beta_profile)==before
    log('Emergency cancel and confirm, separate beta data preserved',sha256=before)

if mode=='prime':
    w,a=original_start()
    install_by_close(w,a,old,prior[old]['assets'])
    clean()
    w=start(origin_agent)
    assert read(receipt)==old and not pending.exists() and not seen.exists() and not depot.exists()
    end(w,origin_agent)
    clean()
    assert read(receipt)==old and digest(origin_agent)==prior[old]['assets'][origin_setup]
    assert json.loads(profile.read_bytes())['auto_update']
    log('Installed public 261214_1.2.6 ready before publication, empty queue',agent=digest(origin_agent))
elif mode=='receive':
    clean()
    assert read(receipt)==old and digest(origin_agent)==prior[old]['assets'][origin_setup]
    assert digest(root/'bridge.json')==prior[old]['assets']['update.json'] and digest(root/'bridge.sig')==prior[old]['assets']['update.sig']
    log('After publication, 261214_1.2.6 origin confirmed before shortcut launch',empty_queue=True,auto_update=True)
    install_by_close(start(origin_agent),origin_agent,version,pins['files'])
    exercise(offered())
elif mode in ('christmas','legacy'):
    w,a=original_start()
    install_by_close(w,a,version,pins['files'])
    w=offered()
    end(w,agent)
    log('Separate direct receipt through first invite and Later only',origin=mode)
else:raise ValueError(mode)
