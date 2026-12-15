"""Retain startup samples as a separate population. Compare later intervals
without forcing an extension, renderer or graphics process to exit."""
from webproof import tmp,source,z,sha,save
import windows as lab
from windows import win,video,ff,sp,time,queue,Path
import os,hashlib,psutil,platform

lab.tmp=tmp
lab.report=Path('evidence/trials.jsonl')
def measure(app,lane):
    r=lab.sample(app,lane)
    for p in r['tree']:
        if p['role']!='renderer':continue
        try:
            if '--extension-process' in psutil.Process(p['pid']).cmdline():
                p['role']='extension-renderer'
        except (psutil.AccessDenied,psutil.NoSuchProcess):
            p['role']='unclassified-renderer'
    return r

def bench(lane,path,i,stream):
    video.PAGE=Path('stability/player.html').read_bytes().replace(b'MODE',b'ram').replace(b'media>=11',b'media>=49')
    assert b'media>=49' in video.PAGE
    data=tmp/f'soak-{i}-{lane}'
    with video.serve(stream,'vp9') as (url,q), lab.browser(path,data) as (app,h):
        print('Fresh start',i,lane,lab.g.text(h),flush=True)
        win.navigate(h,url)
        try:first=q.get(timeout=10)
        except queue.Empty:
            print('Initial address input not acknowledged',flush=True)
            win.focus(h,app);time.sleep(.5);win.navigate(h,url)
            first=lab.event(q,time.monotonic()+18)
        assert first['media']<1 and first['frames']>0
        deadline=time.monotonic()+75
        windows={'startup':(3,10.9,[],[]),'playing':(41,48.9,[],[])}
        r=first
        while True:
            assert r['id']==first['id'] and not r.get('error') and (r['width'],r['height'],r['rate'])==(1280,720,1)
            if r.get('stop'):break
            assert not r['paused'] and not r['hidden']
            for phase,(lo,hi,rows,events) in windows.items():
                if lo<=r['media']<=hi:
                    assert not events or events[-1]['frames']<r['frames']
                    assert abs(r['media']-r['current'])<.25 and time.monotonic()-r['wall']<.5
                    rows.append(measure(app,lane));events.append(r)
            r=lab.event(q,deadline)
        assert r['paused'] and r['current']>=48.7
        assert r['wall']-first['wall']>47
        lab.save(lane=lane,repeat=i,phase='whole',total=r['total']-first['total'],dropped=r['dropped']-first['dropped'],seconds=r['current']-first['current'])
        for phase,(_,_,rows,events) in windows.items():
            assert len(rows)>=20 and events[-1]['current']-events[0]['current']>6 and events[-1]['frames']>events[0]['frames']+90
            lab.summarize(lane,i,phase,rows,events[0],events[-1])
        time.sleep(2)
        rows=[]
        for j in range(20):
            rows.append(measure(app,lane));time.sleep(.25)
        fin=lab.event(q,deadline)
        while fin['wall']<rows[-1]['time']:fin=lab.event(q,deadline)
        assert fin['paused'] and fin['id']==r['id'] and abs(fin['current']-r['current'])<.1
        lab.summarize(lane,i,'paused',rows,r,fin)

new=lab.g.exe
b=lab.asset('1.3.0b_pb','Hwigoat-The-Next-1.3.0b-pb-Windows-x64.zip','433c37ee557ee275e101c40b8911cdabed84c26696a4125e4af1ef807baa6842')
old=lab.unpack(b)
assert (old.parent/'SOURCE.txt').read_text(encoding='utf-8-sig').strip()=='65b39fe8680355ee32c88d5f53a29ea2c9e8dadb'
assert lab.g.digest(new.parent/'libcef.dll')==lab.g.digest(old.parent/'libcef.dll')
path=tmp/'vp9-long.webm'
sp.run([ff.get_ffmpeg_exe(),'-v','error','-nostdin','-f','lavfi','-i','testsrc2=size=1280x720:rate=30:duration=60','-an',
        '-pix_fmt','yuv420p','-b:v','2500k','-g','60',*video.CODECS['vp9'][1],str(path)],check=True,timeout=180)
stream=path.read_bytes()
lab.save(source=source,zip_sha256=sha,system=platform.platform(),vcpu=os.cpu_count(),physical_mib=psutil.virtual_memory().total//1048576,
         vp9_sha256=hashlib.sha256(stream).hexdigest())
lanes=[('1.2.6',lab.install()),('1.3.0b',old),('1.3.1',new)]
for i in range(3):
    for lane,app in lanes[i:]+lanes[:i]:lab.run(bench,lane,app,i,stream)
assert not lab.failures,lab.failures
