"""Run on a clean hosted Windows desktop, directly from the candidate ZIP."""
import ctypes as C
from ctypes import wintypes as W
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import queue
import re
import subprocess as sp
import sys
import tempfile
import time
import zipfile

root=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(root/'benchmarks'))
import compare_video as video
from compare import Windows,bind
from desktop_regression import until

win=Windows()
u=C.WinDLL('user32')
cursor=bind(u,'SetCursorPos',W.BOOL,C.c_int,C.c_int)
mouse=bind(u,'mouse_event',None,W.DWORD,W.DWORD,W.DWORD,W.DWORD,C.c_size_t)
dpi=bind(u,'GetDpiForWindow',W.UINT,W.HWND)
title=bind(u,'GetWindowTextW',C.c_int,W.HWND,W.LPWSTR,C.c_int)
kind=bind(u,'GetClassNameW',C.c_int,W.HWND,W.LPWSTR,C.c_int)
child=bind(u,'GetDlgItem',W.HWND,W.HWND,C.c_int)
owner=bind(u,'GetWindow',W.HWND,W.HWND,W.UINT)
def text(h,fn=title):
    buf=C.create_unicode_buffer(512)
    fn(h,buf,len(buf))
    return buf.value
def digest(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def snapshot(p):
    return {str(f.relative_to(p)):digest(f) if f.is_file() else '/' for f in p.rglob('*')}
def enter():
    win.keys((13,0,0),(13,0,2))
def chord(code):
    win.keys((17,0,0),(16,0,0),(code,0,0),(code,0,2),(16,0,2),(17,0,2))
def log(mark,**detail):
    print(mark,json.dumps(detail,ensure_ascii=True),flush=True)
    results[mark]=detail

@contextmanager
def running(data,probe=False):
    env={k:v for k,v in os.environ.items() if not k.upper().startswith('HWIGOAT_')}
    env['LOCALAPPDATA']=str(data)
    if probe:
        env.update(HWIGOAT_CHROME_DIAGNOSTICS=str(trace),HWIGOAT_PB_UI_PROBE="1")
    app=sp.Popen([str(exe)],cwd=exe.parent,env=env)
    try:
        h=win.get_window(app)
        until(lambda:text(h)=='Hwigoat The Next 1.3.0b | Public Beta','branded chrome did not start',app,40)
        win.focus(h,app)
        time.sleep(.9)
        yield app,h
        assert win.message(h,0x10,0,0) and app.wait(timeout=30)==0,"abnormal shutdown"
    finally:
        if app.poll() is None:
            sp.run(['taskkill.exe','/PID',str(app.pid),'/T','/F'],timeout=15)
            app.wait(timeout=10)
        if probe and trace.exists():
            tail=[s for s in trace.read_text(errors='replace').splitlines() if s.startswith(('PB ','console:','resource: completed','command: rejected','load:'))]
            print('Chrome observations',tail[-36:],flush=True)
            assert 'PB failed 0 0' not in tail
def guard(data):
    protected=['HwigoatRust','HwigoatRust-Cef','HwigoatRust-Cef-Beta3','Programs/Hwigoat Rust','HwigoatRust130CefUpdatePreview']
    sentinels={}
    for name in protected:
        folder=data/name;folder.mkdir(parents=True)
        for item in ['session.json','browser.json','sentinel.txt']:
            (folder/item).write_text('{"untouched":true}',encoding='utf8')
        sentinels[folder]=snapshot(folder)
    return sentinels
def isolation(data,protected):
    for path,old in protected.items():assert old==snapshot(path),'another product folder changed'
    profile=data/'HwigoatRust-Cef-1.3.0-PublicBeta'
    prefs=json.loads((profile/'browser.json').read_text(encoding='utf8'))
    assert prefs['auto_update'] is False and (profile/'site-profile').is_dir()
    assert 'SelectedChild' not in json.dumps(prefs)
    return prefs
def playback(tmp):
    # Real non-chrome web origin. Attempt access through both script globals
    # and the internal URL. A readable response is a failure.
    video.PAGE+=b"""<script>
    (async()=>{
      const leak=!!(window.ipc || window.hwGlass || window.hwigoatChromeSend ||
        window.chrome?.webview?.hostObjects || document.querySelector('#fgFiles'));
      let reachable=false;
      try{
        const payload=encodeURIComponent(JSON.stringify({action:'files_open',id:1,value:''}));
        await fetch('https://hwigoat.localhost/command?message='+payload,{mode:'no-cors',signal:AbortSignal.timeout(6000)});
        reachable=true;
      }catch(e){}
      report({web:true,leak,reachable});
    })();
    </script>"""
    data=tmp/'playback'; untouched=guard(data)
    stream=video.encode(tmp/'test.webm','vp9')
    with video.serve(stream,'vp9') as (url,events), running(data) as (app,h):
        log('startup',name=text(h),default_mode=True)
        win.navigate(h,url)
        first=last=None;blocked=False
        end=time.monotonic()+45
        while time.monotonic()<end and app.poll() is None:
            try:row=events.get(timeout=.5)
            except queue.Empty:continue
            assert not row.get('error'),row
            if row.get('web'):
                assert row['leak'] is False and row['reachable'] is False,row
                blocked=True
            elif row.get('live'):
                assert row['width']==1280 and row['height']==720 and row['rate']==1,row
                if first is None:first=row
                last=row
            if (blocked and first and last['id']==first['id'] and first['frames']>0 and
                last['current']-first['current']>=3 and last['media']-first['media']>=2.8 and
                last['frames']-first['frames']>=45 and last['total']>first['total']):break
        else:raise RuntimeError(f'playback or external origin isolation failed {first} {last} {blocked}')
        log('vp9',source_sha256=hashlib.sha256(stream).hexdigest(),first=first,last=last)
        log('normal_browsing',external_access_blocked=blocked)
    isolation(data,untouched)

def observe(name,after=0,timeout=20):
    def read():
        if not trace.exists():return None
        body=trace.read_text(errors='replace')
        assert not re.search(r'(?m)^PB failed ',body)
        hits=re.findall(r'^PB '+name+r' (-?\d+) (-?\d+)',body[after:],re.M)
        if hits:return [int(v) for v in hits[-1]]
    until(read,'missing observation '+name,app,timeout)
    return read()
def mark():return len(trace.read_text(errors='replace'))
def click(name,after=0):
    x,y=observe(name,after)
    time.sleep(.22)
    x,y=observe(name,after)
    assert win.foreground()==h,('foreground changed',name)
    rect=W.RECT()
    assert win.rect(h,C.byref(rect))
    factor=dpi(h)/96
    x=rect.left+round(x*factor);y=rect.top+round(y*factor)
    assert rect.left<=x<rect.right and rect.top<=y<rect.bottom,(name,x,y)
    print('Click',name,x,y,flush=True)
    start=mark()
    assert cursor(x,y)
    time.sleep(.12)
    mouse(2,0,0,0,0);time.sleep(.06);mouse(4,0,0,0,0)
    return start
def close_settings():
    start=mark()
    win.keys((27,0,0),(27,0,2))
    time.sleep(.5)
    return start
def choose(folder):
    start=click('picker')
    def dialog():
        d=win.foreground()
        if not d or d==h or text(d,kind)!='#32770':return None
        pid=W.DWORD();win.pid(d,C.byref(pid))
        if pid.value==app.pid or owner(d,4)==h:return d
    until(dialog,'native folder picker not shown',app,25)
    d=dialog();time.sleep(.85)
    # A cancelled selection must grant nothing and permit a fresh native pick.
    win.keys((27,0,0),(27,0,2))
    until(lambda: win.foreground()==h and 'PB cancelled' in trace.read_text(errors='replace')[start:],
          'folder cancellation was not acknowledged',app,15)
    assert 'PB selected' not in trace.read_text(errors='replace')[start:]
    start=click('picker')
    until(dialog,'folder picker did not reopen after cancel',app,20)
    d=dialog();time.sleep(.95)
    print('Native dialog open',text(d,kind),flush=True)
    win.ctrl(d,ord('L'));time.sleep(.35)
    win.ctrl(d,ord('A'));time.sleep(.15)
    assert win.foreground()==d
    win.keys(*[(0,ord(c),flag) for c in str(folder) for flag in (4,6)])
    time.sleep(.4);enter();time.sleep(1.3)
    if win.foreground()==d:
        ok=child(d,1)
        if ok:assert win.message(ok,0x00f5,0,0) # BM_CLICK on the picker OK button.
        else:enter()
    until(lambda:win.foreground()==h,'native picker did not return to app',app,16)
    until(lambda:'PB selected' in trace.read_text(errors='replace')[start:],'no accepted folder',app,15)
    click('folder',start)
    observe('child',start)
    log('native_folder',cancel_and_reopen=True,selected_root=True,child=True,junction_excluded=True)
    win.keys((27,0,0),(27,0,2));time.sleep(.6)
if __name__=='__main__':
    assert os.environ.get('GITHUB_ACTIONS')=='true' and __debug__
    archive=Path(sys.argv[1]).resolve(strict=True)
    source='65b39fe8680355ee32c88d5f53a29ea2c9e8dadb'
    assert sp.check_output(['git','rev-parse','HEAD~2'],text=True).strip()==source
    results={'source':source,'zip_sha256':digest(archive),'receiver_sha':os.environ['GITHUB_SHA']}
    assert results['zip_sha256']=='433c37ee557ee275e101c40b8911cdabed84c26696a4125e4af1ef807baa6842'
    with tempfile.TemporaryDirectory(prefix='next-pb-',ignore_cleanup_errors=True) as name:
        tmp=Path(name)
        with zipfile.ZipFile(archive) as z:
            assert z.testzip() is None
            z.extractall(tmp/'extract')
        exe=tmp/'extract'/archive.stem/'HwigoatRustCef.exe'
        assert exe.is_file() and not list(exe.parent.glob('*Update*.exe'))
        assert (exe.parent/'SOURCE.txt').read_text(encoding='utf-8-sig').strip()==results['source']
        assert [x.name for x in exe.parent.rglob('*.exe')]==[exe.name]
        initial=snapshot(exe.parent)
        playback(tmp)
        data=tmp/'theme';protected=guard(data)
        folder=tmp/'Chosen';(folder/'SelectedChild').mkdir(parents=True)
        (folder/'SelectedChild'/'visible.txt').touch();(folder/'sample.txt').touch()
        outside=tmp/'Outside';outside.mkdir();(outside/'outside-secret.txt').touch()
        sp.run(['cmd','/c','mklink','/J',str(folder/'OutsideLink'),str(outside)],check=True)
        trace=tmp/'display.log'
        with running(data,True) as (app,h):
            observe('plain')
            click('settings')
            start=click('on')
            observe('off',start)
            start=close_settings()
            observe('image',start)
            click('glass',start)
            choose(folder)
            chord(ord('N'))
            observe('private')
            until(lambda:'PB private-denied' in trace.read_text(errors='replace'),'private command not rejected',app)
            log('private',hidden=True,rejected=True)
        assert isolation(data,protected).get('cef_future_glass') is True
        trace=tmp/'restart.log'
        with running(data,True) as (app,h):
            observe('glass')
            click('settings')
            start=click('off')
            observe('on',start)
            start=close_settings()
            observe('plain',start)
        assert not isolation(data,protected).get('cef_future_glass')
        log('theme',enabled=True,decoded=True,restarted=True,disabled=True)
        assert snapshot(exe.parent)==initial and digest(archive)==results['zip_sha256']
        log('isolated_install',untouched_profiles=True,package_unchanged=True,clean_exit=True)
        Path(sys.argv[2]).write_text(json.dumps(results,indent=2),encoding='utf8')
