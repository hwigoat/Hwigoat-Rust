"""Read-only external playback and renderer lifetime check of the pinned package.
No debugging switches, credentials, alternate origins or autoplay overrides.
"""
import os,sys,time,json,queue,zipfile,tempfile,traceback
from pathlib import Path
from PIL import ImageGrab
assert os.environ.get('GITHUB_ACTIONS')=='true' and __debug__ and 'UPDATE_SIGNING_KEY' not in os.environ
sys.path.insert(0,str(Path('cef-browser/tools/public-beta').resolve()))
import gate as g
from video_evidence import annotate
win=g.win
source='236a9e1d7d17bc549c1342216a66b0e17db306b7'
sha='324722f3f3ae870fd65d8926a9c7c9c2daf01d0b61189710cfec4be9af388f73'
z=Path('bundle/Hwigoat-The-Next-1.3.1-pb-Windows-x64.zip')
assert g.digest(z)==sha
tmp=Path(tempfile.mkdtemp(dir=os.environ['RUNNER_TEMP']))
with zipfile.ZipFile(z) as archive:archive.extractall(tmp)
g.exe=tmp/z.stem/'HwigoatRustCef.exe'
assert (g.exe.parent/'SOURCE.txt').read_text(encoding='utf-8-sig').strip()==source
out=Path('evidence');out.mkdir()
def save(name,**data):
    print(name,json.dumps(data),flush=True)
    with (out/'web.jsonl').open('a') as f:f.write(json.dumps(dict(name=name,**data))+'\n')
save('immutable-candidate',source=source,sha256=sha)
def shot(name,h):
    rect=g.W.RECT()
    assert win.foreground()==h and win.rect(h,g.C.byref(rect))
    # Only the visible client of this clean, unsigned, non-logged-in CI profile.
    ImageGrab.grab(bbox=(rect.left+9,rect.top+91,rect.right-10,rect.bottom-10)).save(out/(name+'.png'))
def tree(stage,classify=lambda pid:{}):
    _,_,rows=win.private_bytes(g.app.pid,'cef',True)
    annotate(win,g.app.pid,rows)
    render=[]
    for p in rows:
        if p['role']!='renderer':continue
        handle=win.open(0x1000,False,p['pid'])
        assert handle
        try:
            ct,ex,k,u=[g.W.FILETIME() for i in range(4)]
            assert win.process_times(handle,*map(g.C.byref,[ct,ex,k,u]))
            cpu=sum((v.dwHighDateTime<<32)+v.dwLowDateTime for v in (k,u))/1e4
            render.append(dict(**classify(p['pid']),pid=p['pid'],private_mib=round(p['private_bytes']/1048576,2),cpu_ms=round(cpu,2)))
        finally:win.close(handle)
    save(stage,renderers=render)
def web(ext):
    g.trace=tmp/(ext+'.log')
    src='https://developer.mozilla.org/shared-assets/videos/flower.'+ext
    g.video.PAGE=('''<!doctype html><style>*{margin:0} video{width:100vw;height:100vh}</style>
    <video autoplay playsinline loop muted controls></video><script>
    const v=document.querySelector('video'),id=crypto.randomUUID();
    function report(o){fetch(location.pathname+'/sample',{method:'POST',body:JSON.stringify({id,...o})})}
    v.onerror=()=>report({error:v.error.code,reason:v.error.message});
    function frame(t,f){
     if(f.presentedFrames==1 || f.presentedFrames%6===0)
      report({frames:f.presentedFrames,current:v.currentTime,media:f.mediaTime,width:v.videoWidth,height:v.videoHeight});
     v.requestVideoFrameCallback(frame);
    }
    v.requestVideoFrameCallback(frame);v.src="'''+src+'''";
    v.play().catch(e=>report({error:e.name}));
    </script>''').encode()
    with g.video.serve(b'','vp9') as (url,q),g.running(tmp/ext,True) as (g.app,g.h):
        g.observe('plain')
        tree(ext+'-new-tab')
        win.navigate(g.h,url)
        first=q.get(timeout=24)
        save(ext+'-cef',url=src,first=first)
        h=g.h
        if 'error' in first and ext=='mp4':
            g.click('settings');g.click('media')
            g.until(lambda:win.foreground()!=g.h and g.text(win.foreground()).startswith('Hwigoat The Next | WebView2'),'media window',g.app,18)
            h=win.foreground()
            doc=first['id']
            while first['id']==doc:first=q.get(timeout=20)
        try:
            assert 'error' not in first,first
            tree(ext+'-first-frame')
            deadline=time.monotonic()+18
            while True:
                assert time.monotonic()<deadline
                r=q.get(timeout=6)
                assert r['id']==first['id'] and 'error' not in r,r
                if r['current']>first['current']+1.8 and r['frames']>first['frames']+24:break
            save(ext+'-playing',compat=h!=g.h,first=first,after=r)
            tree(ext+'-active')
            if ext=='webm':
                win.ctrl(g.h,0x54);time.sleep(1.5);tree(ext+'-new-second-tab')
                win.ctrl(g.h,0x57);time.sleep(1.5);tree(ext+'-return')
        finally:
            if h!=g.h:win.message(h,0x10,0,0);time.sleep(1)
def watch():
    g.trace=tmp/'yt.log'
    with g.running(tmp/'youtube',True) as (g.app,g.h):
        win.navigate(g.h,'https://www.youtube.com/watch?v=aqz-KE-bpKQ')
        time.sleep(13)
        shot('watch-13s',g.h)
        time.sleep(4)
        shot('watch-17s',g.h)
        save('watch-visual-inspection-required',automatic_playback_claim=False)
def main():
    errors=[]
    for name,fn in [('webm',lambda:web('webm')),('mp4',lambda:web('mp4')),('watch',watch)]:
        try:fn()
        except Exception as e:
            traceback.print_exc();errors.append((name,str(e)))
    assert not errors,errors
if __name__=='__main__':main()
