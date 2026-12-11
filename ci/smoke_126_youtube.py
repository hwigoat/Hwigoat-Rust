"""Public YouTube address checks through the actual normal Windows candidate.
Read-only UI Automation, mouse/keyboard and a new signed-out test profile only.
No CDP, injected JavaScript, login, proxy, CAPTCHA workaround or media flags.
A restricted/missing real-site path is a blocked check, never a synthetic pass.
"""
from __future__ import annotations
import ctypes as C
from ctypes import wintypes as W
import hashlib
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import time
from urllib.parse import urljoin, urlsplit, parse_qs
import uuid

exe=Path(sys.argv[1]).resolve(strict=True)
sys.path.insert(0,str(Path(sys.argv[2]).resolve(strict=True)))
from compare import Windows,bind
out=Path(sys.argv[3]).resolve();out.mkdir(parents=True,exist_ok=True)
w=Windows();u=C.WinDLL('user32');k=C.WinDLL('kernel32')
cursor=bind(u,'SetCursorPos',W.BOOL,C.c_int,C.c_int)
mouse=bind(u,'mouse_event',None,W.DWORD,W.DWORD,W.DWORD,W.DWORD,C.c_size_t)
clip_open=bind(u,'OpenClipboard',W.BOOL,W.HWND);clip_close=bind(u,'CloseClipboard',W.BOOL)
clip_get=bind(u,'GetClipboardData',W.HANDLE,W.UINT)
clip_seq=bind(u,'GetClipboardSequenceNumber',W.DWORD)
lock=bind(k,'GlobalLock',C.c_void_p,W.HANDLE);unlock=bind(k,'GlobalUnlock',W.BOOL,W.HANDLE)
app=None;hwnd=None;steps=[];checks=[];current_stage='startup';last_snapshot=None
ADDRESS='\uc8fc\uc18c\ucc3d'

class Blocked(RuntimeError):pass

def snapshot(label=None):
    global last_snapshot
    raw=sp.check_output(['powershell.exe','-NoProfile','-NonInteractive','-File',str(Path(__file__).with_name('uia_126_snapshot.ps1'))],
        env=dict(os.environ,TEST_HWND=str(hwnd)),timeout=20,creationflags=sp.CREATE_NO_WINDOW)
    data=json.loads(raw.decode('utf-8-sig'));last_snapshot=data
    if label:
        (out/(label+'.json')).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
        from PIL import ImageGrab
        r=W.RECT()
        if w.rect(hwnd,C.byref(r)):ImageGrab.grab(bbox=(r.left,r.top,r.right,r.bottom)).save(out/(label+'.png'))
    return data

def address(data):
    rows=[x for x in data['items'] if x['enabled'] and x['name']==ADDRESS and x['type'] in ('ControlType.Edit','ControlType.ComboBox')]
    if len(rows)!=1:raise AssertionError('Expected one normal browser address field')
    return rows[0]

def restricted(data):
    text='\n'.join(x['name'] for x in data['items']).casefold()
    restrictions=("confirm you're not a bot",'unusual traffic','verify you are human','access denied','sign in to confirm your age',
        '\ub85c\ubd07\uc774 \uc544\ub2d8','\ube44\uc815\uc0c1\uc801\uc778 \ud2b8\ub798\ud53d','\uc561\uc138\uc2a4\uac00 \uac70\ubd80')
    for term in restrictions:
        if term in text:raise Blocked('YouTube access restriction shown: '+term)

def click(item):
    if app.poll() is not None:raise AssertionError('Candidate exited')
    if w.foreground()!=hwnd:raise AssertionError('Candidate lost foreground')
    if not cursor(round(item['x']),round(item['y'])):raise AssertionError('Pointer move failed')
    mouse(2,0,0,0,0);mouse(4,0,0,0,0);time.sleep(.25)

def key(vk):w.keys((vk,0,0),(vk,0,2))

def watch_id(value):
    try:
        u=urlsplit(value)
        if u.scheme!='https' or u.hostname not in ('www.youtube.com','youtube.com','m.youtube.com') or u.path!='/watch':return None
        return parse_qs(u.query).get('v',[None])[0]
    except ValueError:return None

def links(data,exclude=None):
    found=[];seen=set()
    for item in data['items']:
        if item['type']!='ControlType.Hyperlink' or not item['enabled']:continue
        href=urljoin('https://www.youtube.com/',item['value'] or '')
        identity=watch_id(href)
        if identity and identity!=exclude and identity not in seen:
            seen.add(identity);found.append(dict(item,href=href))
    return found

def wait_view(predicate,reason,seconds=45):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        if app.poll() is not None:raise AssertionError('Candidate exited during '+reason)
        data=snapshot();restricted(data)
        try:result=predicate(data)
        except AssertionError:result=None
        if result:return result
        time.sleep(.5)
    raise Blocked(reason)

def copy_selected():
    if not clip_open(None):return None
    try:
        h=clip_get(13)
        if not h:return None
        p=lock(h)
        if not p:return None
        try:return C.wstring_at(p)
        finally:unlock(h)
    finally:clip_close()

def verify_watch(chosen,label):
    global current_stage
    current_stage=label
    identity=watch_id(chosen['href'])
    data=wait_view(lambda d:d if watch_id(address(d)['value'])==identity and not address(d)['focused'] else None,
        'Chosen YouTube watch URL was not visible before address focus')
    data=snapshot(label+'-before-address-click');field=address(data)
    shown=field['value']
    documents=[x['value'] for x in data['items'] if x['type']=='ControlType.Document' and watch_id(x['value'])==identity]
    # Independent evidence: exact native accessibility document URL, or exact
    # full URL of the real link clicked. Never discard query/fragment to pass.
    expected=documents[0] if len(set(documents))==1 else chosen['href']
    if shown!=expected:raise AssertionError('Full pre-click URL differs from the accessible document/link URL')
    if field['focused']:raise AssertionError('Address was focused before the pre-click assertion')
    seq=clip_seq();click(field);w.ctrl(hwnd,0x43)
    until=time.monotonic()+3;copied=None
    while time.monotonic()<until:
        if clip_seq()!=seq:copied=copy_selected()
        if copied is not None:break
        time.sleep(.05)
    if copied!=shown:raise AssertionError('Click/Ctrl+C did not preserve the pre-click full watch URL')
    checks.append(label+': full actual watch URL displayed before focus and copied unchanged')
    steps.append(dict(stage=label,clicked_url=chosen['href'],document_urls=documents,displayed_before_click=shown,copied=copied))
    print('PASS:',checks[-1],flush=True)
    return identity

root=Path(os.environ['RUNNER_TEMP'])/('youtube-126-'+uuid.uuid4().hex)
local=root/'local';(local/'HwigoatRust').mkdir(parents=True)
entry=dict(url='https://www.youtube.com/',title='YouTube')
(local/'HwigoatRust/session.json').write_text(json.dumps(dict(tabs=[entry],active=0,windows=[dict(tabs=[entry],active=0)])),encoding='utf-8')
result=dict(status='unverified',scope='real YouTube home/watch/recommendation address UI only; not codec/PiP/background qualification',
    source_sha=os.environ.get('GITHUB_SHA'),binary_sha256=hashlib.sha256(exe.read_bytes()).hexdigest(),checks=checks,steps=steps)
code=1
try:
    env={k:v for k,v in os.environ.items() if not k.upper().startswith('HWIGOAT_')}
    env['LOCALAPPDATA']=str(local)
    app=sp.Popen([str(exe)],cwd=exe.parent,env=env);hwnd=w.get_window(app);w.focus(hwnd,app)
    current_stage='youtube-home'
    data=wait_view(lambda d:d if 'youtube.com' in address(d)['value'] else None,'YouTube home did not load')
    time.sleep(3);data=snapshot('home');restricted(data)
    # Normal privacy-preserving consent choice only, no login or verification.
    reject=[x for x in data['items'] if x['type']=='ControlType.Button' and x['enabled'] and x['name'] in ('Reject all','\ubaa8\ub450 \uac70\ubd80')]
    if len(reject)==1:
        click(reject[0]);steps.append(dict(stage='consent',choice=reject[0]['name']));time.sleep(2);data=snapshot('home-after-consent')
    candidates=links(data)
    if not candidates:
        search=[x for x in data['items'] if x['type'] in ('ControlType.Edit','ControlType.ComboBox') and x['enabled'] and x['name'] in ('Search','\uac80\uc0c9')]
        if len(search)!=1:raise Blocked('Signed-out YouTube home has neither a watch link nor a unique normal search field')
        click(search[0]);query='Blender Big Buck Bunny official'
        w.keys(*[(0,ord(ch),fl) for ch in query for fl in (4,6)]);key(13)
        steps.append(dict(stage='home-search',query=query))
        candidates=wait_view(lambda d:links(d),'YouTube search exposed no accessible public watch links')
    chosen=candidates[0];click(chosen);first=verify_watch(chosen,'watch')
    current_stage='recommendation'
    # Choose a genuine visible recommendation on the watch page, not a URL typed
    # directly into the bar and not the same video or an account action.
    data=snapshot('watch-recommendations');restricted(data)
    r=W.RECT();w.rect(hwnd,C.byref(r));cut=r.left+(r.right-r.left)*.55
    recommended=[x for x in links(data,first) if x['x']>=cut]
    if not recommended:
        recommended=wait_view(lambda d:[x for x in links(d,first) if x['x']>=cut],
            'Watch page has no usable visible recommendation',30)
    chosen=recommended[0];click(chosen);verify_watch(chosen,'recommendation')
    result['status']='passed';code=0
except Blocked as error:
    result.update(status='blocked',stage=current_stage,error=str(error));code=2
except Exception as error:
    result.update(status='failed',stage=current_stage,error=str(error));code=1
finally:
    if hwnd and app and app.poll() is None:
        try:snapshot('final')
        except Exception as error:result['capture_error']=str(error)
    result['alive_before_close']=app is not None and app.poll() is None
    if app and app.poll() is None:
        if hwnd:w.message(hwnd,0x0010,0,0)
        try:app.wait(timeout=15)
        except sp.TimeoutExpired:
            result.update(status='failed',close_error='Normal close did not complete');code=1
            sp.run(['taskkill.exe','/T','/F','/PID',str(app.pid)],timeout=10,check=False)
    (out/'report.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(result,ensure_ascii=True,indent=2),flush=True)
raise SystemExit(code)
