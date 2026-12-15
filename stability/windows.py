"""CI-only, clean normal app starts. No debugging port or per-engine flags."""
from pathlib import Path
from contextlib import contextmanager
import os, sys, hashlib, json, queue, tempfile, subprocess as sp, time, zipfile, traceback, statistics as st
from wait_close import wait_close
assert os.environ.get('GITHUB_ACTIONS')=='true' and __debug__ and 'UPDATE_SIGNING_KEY' not in os.environ
sys.path.insert(0,str(Path('cef-browser/tools/public-beta').resolve()))
import gate as g
from video_evidence import annotate
import imageio_ffmpeg as ff
win, video=g.win,g.video
exe='HwigoatRustCef.exe'
base='https://github.com/hwigoat/Hwigoat-Rust/releases/download/'
report=Path('out/trials.jsonl')
failures=[]
def save(**row):
    with report.open('a',encoding='utf8') as f:f.write(json.dumps(row)+'\n')
    if 'samples' not in row:print('RESULT',json.dumps(row),flush=True)
def run(fn,*args):
    try:fn(*args)
    except Exception as e:
        traceback.print_exc()
        failures.append((fn.__name__,str(e)))
def asset(tag,name,sha):
    f=tmp/name
    sp.run(['curl.exe','--proto','=https','--proto-redir','=https','-fsSL','--retry','3','-o',str(f),base+tag+'/'+name],check=True)
    assert g.digest(f)==sha
    return f
def install():
    p=asset('v261211_1.2.6','Hwigoat_Rust_Setup_v261211_1.2.6_x64.exe','e08576a95f278864821f94a48a7a65a3bbafc6797b10b8bee892280a40713e21')
    local=tmp/'christmas'
    seed(local)
    sp.run([str(p)],input=b'\n',env=dict(os.environ,LOCALAPPDATA=str(local)),check=True,timeout=165)
    app=local/'Programs/Hwigoat Rust/Hwigoat Rust.exe'
    wait_close(app)
    assert g.digest(app)=='739e1d9d9d3c9551209b0407773b4d479a82f33da15ef6403cd128b5fae24e53'
    return app
def seed(data):
    p=data/'HwigoatRust/session.json'
    p.parent.mkdir(parents=True)
    p.write_text('{"auto_update":false,"tabs":[{"title":"offline","url":"about:blank"}]}')
def unpack(p):
    with zipfile.ZipFile(p) as z:z.extractall(tmp)
    return tmp/p.stem/exe
@contextmanager
def browser(path,data):
    seed(data)
    app=sp.Popen([str(path)],cwd=path.parent,env=dict(os.environ,LOCALAPPDATA=str(data)))
    try:
        h=win.get_window(app)
        win.focus(h,app)
        time.sleep(2.5)
        yield app,h
        assert win.message(h,0x10,0,0) and app.wait(timeout=30)==0
    finally:
        if app.poll() is None:sp.run(['taskkill.exe','/PID',str(app.pid),'/T','/F'])
def event(q,until):
    while time.monotonic()<until:
        try:return q.get(timeout=.5)
        except queue.Empty:pass
    raise TimeoutError('media callback')
def clickcenter(h):
    r=g.W.RECT()
    assert win.rect(h,g.C.byref(r)) and win.foreground()==h
    assert g.cursor((r.left+r.right)//2,(r.top+r.bottom)//2)
    time.sleep(.2);g.mouse(2,0,0,0,0);time.sleep(.09);g.mouse(4,0,0,0,0)
def page(mode):
    video.PAGE=Path('stability/player.html').read_bytes().replace(b'MODE',mode.encode())
def playback(mode):
    page(mode)
    g.exe=new;g.trace=tmp/(mode+'.log')
    with video.serve(streams[mode],'vp9' if mode=='vp9' else 'h264') as (url,q),g.running(tmp/mode,True) as (g.app,g.h):
        win.navigate(g.h,url)
        deadline=time.monotonic()+32
        r=event(q,deadline)
        save(test=mode,cef=r)
        h=g.h
        if 'error' in r:
            assert mode!='vp9'
            original=r['id']
            g.click('settings');g.click('media')
            g.until(lambda:win.foreground()!=g.h and g.text(win.foreground()).startswith('Hwigoat The Next | WebView2'),'media window',g.app,18)
            h=win.foreground()
            while r['id']==original:r=event(q,deadline)
            print('RUNTIME',g.text(h),flush=True)
        try:
            if mode=='aac':
                assert r.get('ready'),r
                time.sleep(.65)
                clickcenter(h)
            first=before=None
            while True:
                assert 'error' not in r,r
                if r['frames']>0 and not r.get('beat'):
                    assert r['width']==1280 and r['height']==720 and r['rate']==1
                    if not first:first=r
                    if not r['seek'] and r['media']<4:before=r
                    if r['seek'] and r['media']>=14:break
                r=event(q,deadline)
            save(test=mode,compat=h!=g.h,first=first,before=before,after=r)
            assert first['media']<1 and before['media']>2 and r['id']==first['id'] and r['frames']>before['frames']>first['frames'] and r['current']>13
            if mode=='aac':
                assert r['peak']>.001 and r['context']=='running'
                win.show(h,6)
                start=r
                while not (r['hidden'] and r['current']>start['current']+2):r=event(q,deadline)
                save(test='minimized-clock',start=start['current'],end=r)
                win.show(h,9)
        finally:
            if h!=g.h:win.message(h,0x10,0,0);time.sleep(1)
def sample(app,lane):
    total,_,tree=win.private_bytes(app.pid,'webview2' if lane=='1.2.6' else 'cef',True)
    annotate(win,app.pid,tree)
    assert sum(p['private_bytes'] for p in tree)==total
    assert not any(p['image']=='media.exe' for p in tree)
    return dict(time=time.monotonic(),mib=total/1048576,tree=tree)
def summarize(lane,i,phase,rows,start,end):
    roles={p['role'] for s in rows for p in s['tree']}
    mem=[s['mib'] for s in rows]
    common=dict(lane=lane,repeat=i,phase=phase)
    save(**common,samples=rows,start=start,end=end)
    save(**common,n=len(rows),mean=round(st.mean(mem),2),peak=round(max(mem),2),
         roles={role:round(st.mean(sum(p['private_bytes'] for p in s['tree'] if p['role']==role) for s in rows)/1048576,2) for role in sorted(roles)},
         frames=end['total']-start['total'],drops=end['dropped']-start['dropped'])
def trial(lane,path,i):
    page('ram')
    with video.serve(streams['vp9'],'vp9') as (url,q),browser(path,tmp/f'{lane}-{i}') as (app,h):
        print('Normal startup',lane,i,g.text(h),flush=True)
        win.navigate(h,url)
        # Refocus once if the first navigation was not acknowledged. Never
        # reissue a URL or replace samples during confirmed playback.
        try:initial=q.get(timeout=8)
        except queue.Empty:
            print('Navigation not acknowledged. Refocus once.',lane,i,flush=True)
            win.focus(h,app);time.sleep(.5);win.navigate(h,url)
            initial=event(q,time.monotonic()+14)
        rows=[];first=start=end=None
        deadline=time.monotonic()+30
        while True:
            r=initial if first is None else event(q,deadline)
            assert not r.get('error') and (r['width'],r['height'],r['rate'])==(1280,720,1),r
            if not first:first=r
            assert first['id']==r['id'] and first['media']<1
            if r.get('stop'):break
            if 3<=r['media']<=10.9:
                if not start:start=r
                assert not r['paused'] and not r['hidden'] and (not end or r['frames']>end['frames'])
                end=r
                rows.append(sample(app,lane))
        assert len(rows)>=20 and end['current']-start['current']>6 and end['frames']>start['frames']+90
        assert r['paused']
        summarize(lane,i,'playing',rows,start,end)
        time.sleep(2)
        rows=[]
        for j in range(20):
            rows.append(sample(app,lane));time.sleep(.25)
        fin=event(q,deadline)
        while fin['wall']<rows[-1]['time']:fin=event(q,deadline)
        assert fin['paused'] and fin['id']==r['id'] and abs(fin['current']-r['current'])<.1
        summarize(lane,i,'paused',rows,r,fin)
def background():
    page('opus')
    with video.serve(streams['opus'],'vp9') as (url,q),browser(new,tmp/'opus') as (app,h):
        win.navigate(h,url)
        r=event(q,time.monotonic()+15)
        assert r.get('ready'),r
        clickcenter(h)
        for label in ['visible','other-tab','minimized','restored']:
            if label=='other-tab':win.ctrl(h,0x54)
            if label=='minimized':win.show(h,6)
            if label=='restored':
                win.focus(h,app);time.sleep(.5);win.ctrl(h,0x57)
            hide=label in ('minimized','other-tab')
            since=time.monotonic()
            deadline=since+9
            start=None
            while True:
                r=event(q,deadline)
                if not r.get('beat') or r['hidden']!=hide or r['wall']<since+.35:continue
                if start is None:start=r
                if r['current']-start['current']>=1.4:break
            save(test='opus-'+label,start=start,end=r)
            assert not r['paused'] and r['audio']>start['audio'] and r['fresh']>.001 and r['context']=='running'
def youtube(vid):
    video.PAGE=Path('stability/youtube.html').read_bytes().replace(b'M7lc1UVf-VE',vid.encode())
    with video.serve(b'','vp9') as (url,q),browser(new,tmp/vid) as (app,h):
        win.navigate(h,url)
        first=last=None
        deadline=time.monotonic()+28
        try:
            while True:
                last=event(q,deadline)
                if 'error' in last:break
                if last.get('state')==1:
                    if first is None:first=last
                    if last['clock']-first['clock']>=3:break
        except TimeoutError:pass
        save(test='youtube-iframe',video=vid,first=first,last=last)
        assert first and last.get('clock',0)-first['clock']>=3
def pip():
    g.exe=new;g.trace=tmp/'pip.log'
    page('pip')
    with video.serve(streams['vp9'],'vp9') as (url,q),g.running(tmp/'pip',True) as (g.app,g.h):
        win.navigate(g.h,url)
        deadline=time.monotonic()+18
        first=event(q,deadline)
        g.click('pip')
        entered=None
        while not entered:
            r=event(q,deadline)
            if r['pip']:entered=r
        save(test='pip-enter',frame=entered)
        while r['frames']-entered['frames']<20:r=event(q,deadline)
        win.focus(g.h,g.app)
        g.click('pip')
        while r['pip']:r=event(q,deadline)
        assert first['id']==r['id'] and r['frames']>entered['frames']
        save(test='pip-exit',frame=r)
def main():
    global tmp,new,streams
    tmp=Path(tempfile.mkdtemp(dir=os.environ['RUNNER_TEMP']))
    z=next(Path('out').glob('*.zip'))
    new=unpack(z)
    Path('out/path.tmp').write_text(str(new),encoding='utf8')
    assert (new.parent/'SOURCE.txt').read_text(encoding='utf-8-sig').strip()==os.environ['GITHUB_SHA']
    save(source=os.environ['GITHUB_SHA'],zip_sha256=g.digest(z),libcef=g.digest(new.parent/'libcef.dll'))
    streams={k:video.encode(tmp/(k+ext),k) for k,ext in [('vp9','.webm'),('h264','.mp4')]}
    p=tmp/'av.mp4'
    sp.run([ff.get_ffmpeg_exe(),'-v','error','-i',str(tmp/'h264.mp4'),'-f','lavfi','-i','sine=frequency=440:duration=30','-c:v','copy','-c:a','aac','-movflags','+faststart',str(p)],check=True)
    streams['aac']=p.read_bytes()
    p=tmp/'opus.webm'
    sp.run([ff.get_ffmpeg_exe(),'-v','error','-i',str(tmp/'vp9.webm'),'-f','lavfi','-i','sine=frequency=440:duration=30','-c:v','copy','-c:a','libopus',str(p)],check=True)
    streams['opus']=p.read_bytes()
    save(fixtures={k:hashlib.sha256(v).hexdigest() for k,v in streams.items()})
    for mode in ['h264','aac','vp9']:run(playback,mode)
    b=asset('1.3.0b_pb','Hwigoat-The-Next-1.3.0b-pb-Windows-x64.zip','433c37ee557ee275e101c40b8911cdabed84c26696a4125e4af1ef807baa6842')
    old=unpack(b)
    assert (old.parent/'SOURCE.txt').read_text(encoding='utf-8-sig').strip()=='65b39fe8680355ee32c88d5f53a29ea2c9e8dadb'
    save(old_libcef=g.digest(old.parent/'libcef.dll'))
    lanes=[('1.2.6',install()),('1.3.0b',old),('1.3.1',new)]
    for i in range(3):
        for lane,path in lanes[i:]+lanes[:i]:run(trial,lane,path,i)
    run(pip);run(background)
    run(youtube,'M7lc1UVf-VE')
    run(youtube,'aqz-KE-bpKQ')
    assert not failures,failures
if __name__=='__main__':main()
