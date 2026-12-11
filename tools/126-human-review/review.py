"""Attended evidence collection only. No auto navigation, clicks, login, or release approval."""
from __future__ import annotations
import argparse
import ctypes as C
from ctypes import wintypes as W
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess as sp
import sys
import tempfile
import time
from urllib.parse import parse_qs, urljoin, urlsplit
import uuid

SOURCE = '9b1d623145c6a38d9092e41e2301e6a3195523fd'
ADDRESS = '\uc8fc\uc18c\ucc3d'
HOSTS = ('www.youtube.com','youtube.com','m.youtube.com')

class Blocked(RuntimeError):
    pass

def sha(path):
    with Path(path).open('rb') as f:
        return hashlib.file_digest(f,'sha256').hexdigest()

def watch_id(value):
    try:
        u=urlsplit(value); ids=parse_qs(u.query).get('v',[])
        if u.scheme=='https' and u.hostname in HOSTS and u.path=='/watch' and len(ids)==1 and ids[0]:
            return ids[0]
    except (TypeError,ValueError):
        pass
    return None

def inspect(data, *, unfocused=True):
    items=data['items']
    text=('\n'.join(x['name'] for x in items)).casefold().replace('\u2019',"'").replace('\u2018',"'")
    for phrase in ("confirm you're not a bot",'unusual traffic','verify you are human','access denied',
                   'sign in to confirm your age','\ub85c\ubd07\uc774 \uc544\ub2d8','\ube44\uc815\uc0c1\uc801\uc778 \ud2b8\ub798\ud53d','\uc561\uc138\uc2a4\uac00 \uac70\ubd80'):
        if phrase in text:
            raise Blocked('Access restriction displayed: '+phrase)
    fields=[x for x in items if x['name']==ADDRESS and x['enabled'] and x['type'] in ('ControlType.Edit','ControlType.ComboBox')]
    if len(fields)!=1:
        raise ValueError('One visible normal address field is required')
    field=fields[0]
    tabs=[x for x in items if x['type']=='ControlType.TabItem' and x['y']<field['y']]
    if len(tabs)!=1 or tabs[0]['selected'] is not True:
        raise ValueError('Exactly one selected ordinary tab is required')
    if unfocused and (field['focused'] or (data.get('focus') or {}).get('name')==ADDRESS):
        raise ValueError('Address is focused: return to the page, do not edit or select it before capture')
    if urlsplit(field['value']).hostname not in HOSTS:
        raise ValueError('Expected the signed-out YouTube page, not an account or external page')
    return field

def pre_click(data):
    field=inspect(data)
    value=field['value']; identity=watch_id(value)
    if not identity:
        raise ValueError('A complete HTTPS watch URL with a video ID is required')
    docs={x['value'] for x in data['items'] if x['type']=='ControlType.Document' and watch_id(x['value'])==identity}
    if docs!={value}:
        raise ValueError('Full address must exactly equal the independently exposed document URL; no inferred fallback')
    return dict(displayed_before_click=value,document_url=next(iter(docs)),video_id=identity)

def recommendation(data,x,y,first_id):
    current=pre_click(data)
    if current['video_id']!=first_id:
        raise ValueError('Hover a recommendation while still on the first watch page')
    matches=set()
    for item in data['items']:
        if item['type']!='ControlType.Hyperlink' or not item['enabled']:
            continue
        href=urljoin('https://www.youtube.com/',item['value'] or '')
        identity=watch_id(href)
        if identity and identity!=first_id and abs(x-item['x'])<=item['width']/2 and abs(y-item['y'])<=item['height']/2:
            matches.add(href)
    if len(matches)!=1:
        raise ValueError('Hover the actual visible recommendation title/link; one exact accessible watch target is required')
    return next(iter(matches))

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--manifest',type=Path,required=True)
    args=p.parse_args()
    if os.name!='nt' or not sys.stdin.isatty() or os.environ.get('GITHUB_ACTIONS')=='true':
        p.error('Attended normal Windows only; never run this site review in cloud automation')
    manifest_path=args.manifest.resolve(strict=True)
    manifest=json.loads(manifest_path.read_text(encoding='utf-8'))
    if manifest['source_sha']!=SOURCE:
        p.error('Not the exact requested source candidate')
    original=Path(manifest['executable']).resolve(strict=True)
    if sha(original)!=manifest['binary_sha256']:
        p.error('Candidate executable hash differs from build provenance')
    source=Path(manifest['source_root']).resolve(strict=True)
    if sp.check_output(['git','rev-parse','HEAD'],cwd=source,text=True).strip()!=SOURCE or sp.check_output(['git','status','--porcelain'],cwd=source,text=True).strip():
        p.error('Pinned source checkout changed')
    print('Human-only review of Hwigoat 1.2.6; no release approval will be generated.')
    print('Use no account. Do not bypass any access restriction. Close the test browser normally when done.')
    print('Hotkeys while TEST BROWSER stays foreground:')
    print('  Ctrl+Shift+F5: record signed-out home before opening a video')
    print('  Ctrl+Shift+F6: record watch URL BEFORE touching address field (first, then second video)')
    print('  Click address ONCE, Ctrl+C, then Ctrl+Shift+F7: record exact clipboard match')
    print('  Return to first page, hover a RECOMMENDATION title; Ctrl+Shift+F8: record target')
    print('  Click that recommendation YOURSELF; repeat F6 then address click/Ctrl+C/F7')
    print('  Ctrl+Shift+F10: report blocked/stop. No automatic retry.')
    if input('Type START to open a new isolated, signed-out test profile: ').strip()!='START':
        return 1
    root=Path(tempfile.mkdtemp(prefix='hg126-human-'))
    local=root/'local';roaming=root/'roaming';temp=root/'temp';binary=root/'bin'
    for directory in (local,roaming,temp,binary):directory.mkdir()
    exe=binary/original.name;shutil.copy2(original,exe)
    if sha(exe)!=manifest['binary_sha256']:raise RuntimeError('Staged candidate hash mismatch')
    profile=local/'HwigoatRust';profile.mkdir()
    entry=dict(url='https://www.youtube.com/',title='YouTube')
    (profile/'session.json').write_text(json.dumps(dict(tabs=[entry],active=0,windows=[dict(tabs=[entry],active=0)])),encoding='utf-8')
    env={k:v for k,v in os.environ.items() if not k.upper().startswith(('HWIGOAT_','WEBVIEW2_','CHROME_','CHROMIUM_','CEF_'))}
    env.update(LOCALAPPDATA=str(local),APPDATA=str(roaming),TEMP=str(temp),TMP=str(temp))
    if (local/'HwigoatRustSetup').exists():raise RuntimeError('Unexpected updater in the fresh profile')
    out=manifest_path.parent/('human-evidence-'+uuid.uuid4().hex[:8]);out.mkdir()
    result=dict(status='incomplete',release_approved=False,source_sha=SOURCE,binary_sha256=sha(exe),
                original_run=48694610283,scope='attended real recommendation URL before focus and clipboard; not a streaming/PiP qualification',
                steps=[],block_reason=None,isolated_profile=str(local),build_manifest=manifest,
                note='Not a release-proof.json or an input to the production signing gate')
    (out/'build-manifest.json').write_bytes(manifest_path.read_bytes())
    u=C.WinDLL('user32',use_last_error=True);k=C.WinDLL('kernel32',use_last_error=True)
    def bind(lib,name,ret,*args):
        f=getattr(lib,name);f.restype=ret;f.argtypes=args;return f
    set_dpi=bind(u,'SetProcessDpiAwarenessContext',W.BOOL,C.c_void_p)
    if not set_dpi(C.c_void_p(-4)) and C.get_last_error()!=5:
        raise RuntimeError('Helper DPI awareness could not be configured')
    callback=C.WINFUNCTYPE(W.BOOL,W.HWND,W.LPARAM)
    enum=bind(u,'EnumWindows',W.BOOL,callback,W.LPARAM)
    pidof=bind(u,'GetWindowThreadProcessId',W.DWORD,W.HWND,C.POINTER(W.DWORD))
    visible=bind(u,'IsWindowVisible',W.BOOL,W.HWND)
    owner=bind(u,'GetWindow',W.HWND,W.HWND,W.UINT)
    foreground=bind(u,'GetForegroundWindow',W.HWND)
    rect=bind(u,'GetWindowRect',W.BOOL,W.HWND,C.POINTER(W.RECT))
    register=bind(u,'RegisterHotKey',W.BOOL,W.HWND,C.c_int,W.UINT,W.UINT)
    unregister=bind(u,'UnregisterHotKey',W.BOOL,W.HWND,C.c_int)
    peek=bind(u,'PeekMessageW',W.BOOL,C.POINTER(W.MSG),W.HWND,W.UINT,W.UINT,W.UINT)
    cursor=bind(u,'GetCursorPos',W.BOOL,C.POINTER(W.POINT))
    clip_seq=bind(u,'GetClipboardSequenceNumber',W.DWORD)
    clip_open=bind(u,'OpenClipboard',W.BOOL,W.HWND);clip_close=bind(u,'CloseClipboard',W.BOOL)
    clip_get=bind(u,'GetClipboardData',W.HANDLE,W.UINT)
    lock=bind(k,'GlobalLock',C.c_void_p,W.HANDLE);unlock=bind(k,'GlobalUnlock',W.BOOL,W.HANDLE)
    app=None;hwnd=None;registered=[];home=False;first=None;second=None;target=None;pending=None;copied_first=False
    def save():
        (out/'manual-report.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    def snapshot(label):
        if foreground()!=hwnd or app.poll() is not None:
            raise ValueError('Keep the exact test browser in the foreground')
        from PIL import ImageGrab
        r=W.RECT()
        if not rect(hwnd,C.byref(r)):raise ValueError('Cannot read test browser rectangle')
        # Capture only the candidate window, before focusing anything.
        ImageGrab.grab(bbox=(r.left,r.top,r.right,r.bottom)).save(out/(label+'.png'))
        raw=sp.check_output([sys.executable,str(source/'ci/uia_126_snapshot.py'),str(hwnd)],timeout=20,creationflags=sp.CREATE_NO_WINDOW)
        data=json.loads(raw.decode('utf-8-sig'))
        (out/(label+'.json')).write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        if foreground()!=hwnd:raise ValueError('Foreground changed during capture')
        return data
    def copied():
        if not clip_open(None):raise ValueError('Clipboard temporarily unavailable; retry the evidence hotkey only')
        try:
            handle=clip_get(13)
            if not handle:raise ValueError('No Unicode clipboard value')
            ptr=lock(handle)
            if not ptr:raise ValueError('Clipboard could not be read')
            try:return C.wstring_at(ptr)
            finally:unlock(handle)
        finally:clip_close()
    try:
        # Reserve all shortcuts before opening any website.
        for number,vk in ((5,0x74),(6,0x75),(7,0x76),(8,0x77),(10,0x79)):
            if not register(None,number,0x4006,vk):raise RuntimeError(f'Hotkey Ctrl+Shift+F{number} is in use')
            registered.append(number)
        app=sp.Popen([str(exe)],cwd=binary,env=env)
        deadline=time.monotonic()+45
        while time.monotonic()<deadline and app.poll() is None:
            windows=[]
            @callback
            def visit(h,_):
                pid=W.DWORD();pidof(h,C.byref(pid))
                if pid.value==app.pid and visible(h) and not owner(h,4):windows.append(h)
                return True
            enum(visit,0)
            if len(windows)==1:hwnd=windows[0];break
            time.sleep(.1)
        if hwnd is None:raise RuntimeError('A unique normal candidate window did not appear')
        print('Evidence directory:',out,flush=True);save()
        stop=False
        while app.poll() is None and not stop:
            msg=W.MSG()
            if not peek(C.byref(msg),None,0,0,1):time.sleep(.1);continue
            if msg.message!=0x0312:continue
            number=msg.wParam
            try:
                if number==10:
                    result.update(status='blocked',block_reason='Stopped by the human reviewer')
                    if foreground()==hwnd:snapshot('human-stop')
                    stop=True
                elif number==5:
                    data=snapshot('home-before-navigation');field=inspect(data)
                    if urlsplit(field['value']).path not in ('','/'):raise ValueError('Record YouTube home first')
                    home=True;result['steps'].append(dict(stage='signed-out-home',displayed_url=field['value']))
                    print('HOME RECORDED. Open a video normally, then F6 before touching the address.',flush=True)
                elif number==6:
                    if not home:raise ValueError('First record the home with Ctrl+Shift+F5')
                    if pending:raise ValueError('Complete the pending address click/Ctrl+C/F7 before another capture')
                    if first and (not copied_first or not target):raise ValueError('Copy the first URL and record a hovered recommendation using F8 first')
                    label='first' if first is None else 'second'
                    data=snapshot(label+'-before-address-click');observed=pre_click(data)
                    if label=='second' and (observed['video_id']==first['video_id'] or observed['video_id']!=watch_id(target)):
                        raise ValueError('Second watch page does not match the recorded recommendation target')
                    pending=dict(label=label,sequence=int(clip_seq()),**observed)
                    if label=='first':first=observed
                    else:second=observed
                    result['steps'].append(dict(stage=label+'-before-address-click',**observed))
                    print(label.upper()+': pre-click URL recorded. Click address once, Ctrl+C, then Ctrl+Shift+F7.',flush=True)
                elif number==7:
                    if not pending:raise ValueError('F6 pre-click evidence is required first')
                    if foreground()!=hwnd:raise ValueError('Test browser must remain foreground')
                    if int(clip_seq())==pending['sequence']:raise ValueError('No new clipboard copy since the pre-click capture')
                    current=snapshot(pending['label']+'-after-copy')
                    field=inspect(current,unfocused=False)
                    documents={x['value'] for x in current['items'] if x['type']=='ControlType.Document' and watch_id(x['value'])==pending['video_id']}
                    if field['value']!=pending['displayed_before_click'] or documents!={pending['document_url']}:
                        raise ValueError('Active document/address changed after the pre-click evidence')
                    value=copied()
                    if value!=pending['displayed_before_click']:
                        raise ValueError('Clipboard mismatch; raw unrelated clipboard contents were not saved')
                    result['steps'].append(dict(stage=pending['label']+'-clipboard',copied=value))
                    if pending['label']=='first':
                        copied_first=True
                        print('FIRST COPY MATCHED. Return to page, hover a recommendation title, press Ctrl+Shift+F8.',flush=True)
                    else:
                        result.update(status='evidence_collected_pending_review',recommendation_transition_observed=True)
                        print('SECOND COPY MATCHED. Evidence collected; release is still NOT approved. Close test window normally.',flush=True)
                        stop=True
                    pending=None
                elif number==8:
                    if not copied_first or second:raise ValueError('Record the first pre-click and copy pair before the recommendation')
                    point=W.POINT()
                    if not cursor(C.byref(point)):raise ValueError('Cannot read pointer location')
                    data=snapshot('recommendation-before-human-click')
                    target=recommendation(data,point.x,point.y,first['video_id'])
                    result['steps'].append(dict(stage='recommendation-target',href=target,action='human clicks this visible link; helper sends no input'))
                    print('TARGET RECORDED. Click that recommendation yourself; then F6 before touching the address.',flush=True)
            except Blocked as error:
                result.update(status='blocked',block_reason=str(error));stop=True
                print('BLOCKED. Stop this session; do not log in or bypass the restriction.',flush=True)
            except (ValueError,sp.SubprocessError) as error:
                result['last_evidence_error']=str(error)
                print('NOT VERIFIED:',str(error),flush=True)
            save()
        if app.poll() is not None and result['status']=='incomplete':result['last_evidence_error']='Test browser closed before all evidence was collected'
        if sha(exe)!=manifest['binary_sha256']:raise RuntimeError('Executable changed during review')
    except Exception as error:
        result.update(status='failed',error=str(error))
        print('FAILED:',str(error),flush=True)
    finally:
        for number in registered:unregister(None,number)
        result['candidate_alive']=app is not None and app.poll() is None
        result['evidence_hashes']={x.name:sha(x) for x in out.iterdir() if x.is_file() and x.name!='manual-report.json'}
        save()
        print('Saved:',out/'manual-report.json',flush=True)
        print('No installation, updater, login, site injection, release, or automatic retry was performed.',flush=True)
        if app and app.poll() is None:
            print('Close ONLY the disposable test browser normally. Existing browsers were not touched.',flush=True)
    return 0 if result['status']=='evidence_collected_pending_review' else 2

if __name__=='__main__':
    raise SystemExit(main())
