"""Windows-only, ordinary-mode local VP9 video comparison. No product feature flags; initial URL only.
Requires Python 3.12, ffprobe, interactive desktop, disposable test account.
Run --mode smoke first; repeat requires a matching successful smoke report.
CEF bundle is copied into a disposable installed-engine layout (not launcher).
"""
import argparse
import csv
import json
import os
from pathlib import Path
import platform
import re
import shutil
import statistics
import subprocess
import threading
import uuid
import ctypes as C
from ctypes import wintypes as W
from compare import bind
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from compare import Windows, MIB, sha, Counters, descendants

PAGE = b"""<!doctype html><meta charset=utf-8><title>Local video RAM</title>
<style>body{margin:0;background:#111}video{width:100vw;height:100vh;object-fit:contain}</style>
<video muted playsinline preload="auto" src="video.webm"></video>
<script>
const v=document.querySelector('video');let frames=0,started=false,busy=false;
const doc=crypto.randomUUID();
const signal=(kind)=>fetch('event',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({kind,doc})}).catch(()=>{});
addEventListener('load',()=>signal('loaded'));
v.addEventListener('loadedmetadata',()=>signal('metadata'));
v.addEventListener('playing',()=>signal('play'));
v.addEventListener('error',()=>signal('error'));
if(v.readyState>=1)signal('metadata');
if(v.requestVideoFrameCallback){const tick=()=>{frames++;v.requestVideoFrameCallback(tick)};v.requestVideoFrameCallback(tick)}
setInterval(async()=>{if(busy)return;busy=true;try{
const q=v.getVideoPlaybackQuality?.();
const r=await fetch('probe',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify({
 doc,t:v.currentTime,frames,decoded:q?.totalVideoFrames??0,dropped:q?.droppedVideoFrames??0,
 w:v.videoWidth,h:v.videoHeight,ready:v.readyState,paused:v.paused,ended:v.ended,
 visible:document.visibilityState==='visible',error:v.error?.code??0,error_message:v.error?.message??'',can_h264:v.canPlayType('video/mp4; codecs="avc1.640028"'),can_vp9:v.canPlayType('video/webm; codecs="vp9"')})});
if((await r.text())==='play'&&!started){started=true;await v.play();}
}catch(e){}finally{busy=false}},250);
</script>"""

class Fixture:
    def __init__(self, video):
        self.video=video
        self.lock=threading.Lock()
        self.events=[]
        self.loads=0
        self.token=uuid.uuid4().hex
        self.counts=dict(GET=0,loaded=0,metadata=0,play=0,error=0,probe=0)
        self.media_requests=[]
        self.documents=set()
        self.loaded_documents=set()
        self.play=False
        fixture=self
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args): pass
            def reply(self,body,kind='text/plain'):
                self.send_response(200)
                self.send_header('Content-Type',kind)
                self.send_header('Cache-Control','no-store')
                self.send_header('Content-Length',str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            def do_POST(self):
                if self.path not in (f'/page/{fixture.token}/probe',f'/page/{fixture.token}/event'): return self.send_error(404)
                n=int(self.headers.get('Content-Length','0'))
                if not 0<n<4096: return self.send_error(400)
                event=json.loads(self.rfile.read(n))
                with fixture.lock:
                    fixture.documents.add(event['doc'])
                    if self.path.endswith('/event'):
                        kind=event['kind']
                        if kind not in ('loaded','metadata','play','error'):return self.send_error(400)
                        fixture.counts[kind]+=1
                        if kind=='loaded':fixture.loaded_documents.add(event['doc'])
                    else:
                        fixture.counts['probe']+=1
                        fixture.events.append((time.monotonic(),event))
                    play=fixture.play
                self.reply(b'play' if play else b'wait')
            def do_GET(self):
                if self.path==f'/page/{fixture.token}/index.html':
                    with fixture.lock:
                        fixture.loads+=1
                        fixture.counts['GET']+=1
                    return self.reply(PAGE,'text/html')
                if self.path!=f'/page/{fixture.token}/video.webm': return self.send_error(404)
                size=fixture.video.stat().st_size
                start,end=0,size-1
                header=self.headers.get('Range')
                if header:
                    m=re.fullmatch(r'bytes=(\d+)-(\d*)',header)
                    if not m: return self.send_error(416)
                    start=int(m[1]);end=min(end,int(m[2])) if m[2] else end
                    if not 0<=start<=end: return self.send_error(416)
                with fixture.lock:
                    if len(fixture.media_requests)<128:fixture.media_requests.append(dict(range=header,status=206 if header else 200,start=start,end=end,size=size,mime='video/webm'))
                self.send_response(206 if header else 200)
                self.send_header('Content-Type','video/webm')
                self.send_header('Accept-Ranges','bytes')
                self.send_header('Content-Length',str(end-start+1))
                if header:self.send_header('Content-Range',f'bytes {start}-{end}/{size}')
                self.end_headers()
                try:
                    with fixture.video.open('rb') as f:
                        f.seek(start);left=end-start+1
                        while left:
                            b=f.read(min(left,65536))
                            if not b:break
                            self.wfile.write(b);left-=len(b)
                except (BrokenPipeError,ConnectionResetError):pass
        self.server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True)
    def __enter__(self):
        self.thread.start();return self
    def __exit__(self,*args):
        self.server.shutdown();self.server.server_close();self.thread.join()
    @property
    def url(self):return f'http://127.0.0.1:{self.server.server_port}/page/{self.token}/index.html'
    def diagnostic(self,app):
        with self.lock:
            return dict(media_requests=list(self.media_requests),counts=dict(self.counts),documents=len(self.documents),loaded_documents=len(self.loaded_documents),last=self.events[-1][1] if self.events else None,alive=app.poll() is None,exit_code=app.poll())
    def latest(self):
        with self.lock:
            if self.loads!=1 or len(self.documents)!=1 or len(self.loaded_documents)!=1 or self.counts['loaded']!=1 or not self.events:raise RuntimeError('Expected exactly one loaded video document')
            stamp,e=self.events[-1]
        if time.monotonic()-stamp>2 or e['error'] or not e['visible'] or (e['w'],e['h'])!=(1920,1080) or e['ready']<2:
            raise RuntimeError('Missing fresh visible 1080p decoded-video evidence')
        return e

def sample(win,app,hwnd,fixture,name,phase,seconds):
    rows=[];start=time.monotonic()
    for i in range(seconds):
        if win.foreground()!=hwnd:raise RuntimeError('Foreground lost')
        e=fixture.latest()
        if phase=='idle' and (not e['paused'] or e['t']>0.1):raise RuntimeError('Idle is not paused at start')
        if phase=='play' and (e['paused'] or e['ended']):raise RuntimeError('Playback stopped')
        if phase=='play' and rows and (e['t']<=rows[-1]['time'] or e['frames']<=rows[-1]['frames']):
            raise RuntimeError('Playback time or presented frames stalled')
        if name=='chrome':
            inventory=win.rows()
            if app.pid not in inventory:raise RuntimeError('Chrome root exited')
            tree=descendants(inventory,app.pid)
            if not any(pid!=app.pid and inventory[pid][1]=='chrome.exe' for pid in tree):raise RuntimeError('No Chrome engine descendants')
            total=0
            for pid in tree:
                handle=win.open(0x1000,False,pid)
                if not handle:raise RuntimeError('Cannot read Chrome descendant')
                try:
                    counters=Counters();counters.size=C.sizeof(Counters)
                    if not win.memory(handle,C.byref(counters),counters.size):raise RuntimeError('Cannot read Chrome private bytes')
                    total+=counters.private
                finally:win.close(handle)
            count=len(tree)
            if total<=0:raise RuntimeError('Invalid Chrome private bytes')
        else:total,count=win.private_bytes(app.pid,name)
        rows.append(dict(phase=phase,elapsed=time.monotonic()-start,private_mib=total/MIB,
                         processes=count,time=e['t'],frames=e['frames'],decoded=e['decoded'],dropped=e['dropped']))
        time.sleep(max(0,start+i+1-time.monotonic()))
    if phase=='play':
        end=fixture.latest()
        if end['t']-rows[0]['time']<seconds*0.8 or end['frames']-rows[0]['frames']<seconds*5:
            raise RuntimeError('Insufficient sustained frame/time progression')
    return rows

def chrome_desktop(app,root,stage):
    # Disposable runner only. Capture before closing the browser; no user profile.
    out=Path(os.environ['BENCH_DESKTOP_DIAGNOSTICS'])
    out.mkdir(parents=True,exist_ok=True)
    prefix=out/(root.name+'-'+stage)
    ps=r"""
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Windows.Forms,System.Drawing,UIAutomationClient,UIAutomationTypes
$bounds=[System.Windows.Forms.SystemInformation]::VirtualScreen
$bmp=New-Object System.Drawing.Bitmap($bounds.Width,$bounds.Height)
$g=[System.Drawing.Graphics]::FromImage($bmp)
try { $g.CopyFromScreen($bounds.Location,[System.Drawing.Point]::Empty,$bounds.Size); $bmp.Save($env:BENCH_CAPTURE+'.png',[System.Drawing.Imaging.ImageFormat]::Png) } finally { $g.Dispose();$bmp.Dispose() }
$root=[System.Windows.Automation.AutomationElement]::RootElement
$windows=$root.FindAll([System.Windows.Automation.TreeScope]::Children,[System.Windows.Automation.Condition]::TrueCondition)
$items=@()
foreach($w in $windows) {
  if($w.Current.ProcessId -ne [int]$env:BENCH_CAPTURE_PID){continue}
  $controls=@()
  foreach($c in $w.FindAll([System.Windows.Automation.TreeScope]::Descendants,[System.Windows.Automation.Condition]::TrueCondition)){
    if($controls.Count -ge 200){break}
    try{$controls+=@{type=$c.Current.ControlType.ProgrammaticName;name=$c.Current.Name;focused=$c.Current.HasKeyboardFocus;enabled=$c.Current.IsEnabled}}catch{}
  }
  $items+=@{title=$w.Current.Name;class=$w.Current.ClassName;controls=$controls}
}
$f=[System.Windows.Automation.AutomationElement]::FocusedElement
@{windows=$items;focus=@{pid=$f.Current.ProcessId;type=$f.Current.ControlType.ProgrammaticName;name=$f.Current.Name}} | ConvertTo-Json -Depth 8 | Set-Content ($env:BENCH_CAPTURE+'.json') -Encoding utf8
"""
    env=dict(os.environ,BENCH_CAPTURE=str(prefix),BENCH_CAPTURE_PID=str(app.pid))
    try:
        subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',ps],env=env,check=True,timeout=30)
        return json.loads(prefix.with_suffix('.json').read_text(encoding='utf-8-sig'))
    except Exception as e:
        print('Chrome desktop diagnostic failed:',type(e).__name__,flush=True)
        return None

def chrome_stay_signed_out(app):
    # Only the exact ordinary first-run choice, in this disposable Chrome process.
    ps=r"""
$ErrorActionPreference='Stop'
Add-Type -AssemblyName UIAutomationClient,UIAutomationTypes
$r=[System.Windows.Automation.AutomationElement]::RootElement
$matches=@()
foreach($w in $r.FindAll([System.Windows.Automation.TreeScope]::Children,[System.Windows.Automation.Condition]::TrueCondition)){
 if($w.Current.ProcessId -ne [int]$env:BENCH_CAPTURE_PID){continue}
 $all=$w.FindAll([System.Windows.Automation.TreeScope]::Descendants,[System.Windows.Automation.Condition]::TrueCondition)
 $signin=@($all | Where-Object {$_.Current.Name -ceq 'Sign in to Chrome'})
 if($w.Current.Name -cne 'Sign in to Chrome' -and $signin.Count -eq 0){continue}
 $matches+=@($all | Where-Object {$_.Current.Name -ceq 'Stay signed out' -and $_.Current.ControlType -eq [System.Windows.Automation.ControlType]::Button -and $_.Current.IsEnabled -and -not $_.Current.IsOffscreen})
}
if($matches.Count -ne 1){throw 'Exact visible Stay signed out button on sign-in screen not uniquely confirmed'}
$pattern=$matches[0].GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern)
$pattern.Invoke()
Write-Output 'Invoked exact Stay signed out button'
"""
    subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',ps],env=dict(os.environ,BENCH_CAPTURE_PID=str(app.pid)),check=True,timeout=30)

def trial(win,video,exe,name,root,idle,settle,play):
    root.mkdir()
    local=root/'local';local.mkdir()
    if name=='cef':
        target=local/'Programs/Hwigoat Rust/cef-engines/1.3.0'
        shutil.copytree(exe.parent,target)
        exe=target/exe.name
    env=dict(os.environ)
    for key in list(env):
        if key.upper().startswith(('HWIGOAT_','WEBVIEW2_','CEF_','CHROME_','CHROMIUM_')):
            del env[key]
    env.update(LOCALAPPDATA=str(local))
    # No product feature preferences or switches are injected; initial URL only.
    with Fixture(video) as fixture, (root/'browser.log').open('w',encoding='utf-8') as log:
        cmd=[str(exe)]
        if name=='cef':
            cmd.append('--url='+fixture.url)
        elif name=='chrome':
            cmd.extend(['--user-data-dir='+str(local/'ChromeProfile'),'about:blank'])
        else:
            profile=local/'HwigoatRust'/'session.json'
            profile.parent.mkdir(parents=True)
            profile.write_text(json.dumps(dict(tabs=[dict(title='Local video RAM',url=fixture.url)],active=0)),encoding='utf-8')
        app=subprocess.Popen(cmd,cwd=exe.parent,env=env,stdout=log,stderr=log)
        hwnd=None
        try:
            hwnd=win.get_window(app);win.focus(hwnd,app)
            if name=='chrome':
                get_title=bind(C.WinDLL('user32'),'GetWindowTextW',C.c_int,W.HWND,W.LPWSTR,C.c_int)
                def title():
                    buf=C.create_unicode_buffer(512);get_title(hwnd,buf,len(buf));return buf.value
                deadline=time.monotonic()+45
                last='';stable=0
                while time.monotonic()<deadline:
                    current=title()
                    if current and current==last and win.foreground()==hwnd:stable+=1
                    else:stable=0
                    last=current
                    if stable>=5:break
                    if app.poll() is not None:raise RuntimeError('Chrome exited during first launch')
                    time.sleep(1)
                else:raise RuntimeError('Chrome first window not stable; title='+last)
                print('Chrome initial window title:',last,flush=True)
                diagnostic=chrome_desktop(app,root,'initial')
                if diagnostic is None:raise RuntimeError('Chrome initial desktop diagnostic unavailable')
                # Do not repeat blind Ctrl+L. Navigate only when an actual enabled address edit is exposed.
                edits=[c for w in diagnostic['windows'] for c in w['controls'] if c['type']=='ControlType.Edit' and c['enabled'] and 'address' in c['name'].lower()]
                tabs=[c for w in diagnostic['windows'] for c in w['controls'] if c['type']=='ControlType.TabItem']
                if len(diagnostic['windows'])!=1 or len(edits)!=1 or len(tabs)!=1:
                    chrome_stay_signed_out(app)
                    deadline=time.monotonic()+45
                    while True:
                        time.sleep(2)
                        hwnd=win.get_window(app);win.focus(hwnd,app)
                        diagnostic=chrome_desktop(app,root,'after-signout')
                        if diagnostic is not None:
                            edits=[c for w in diagnostic['windows'] for c in w['controls'] if c['type']=='ControlType.Edit' and c['enabled'] and 'address' in c['name'].lower()]
                            tabs=[c for w in diagnostic['windows'] for c in w['controls'] if c['type']=='ControlType.TabItem']
                            if len(diagnostic['windows'])==1 and len(edits)==1 and len(tabs)==1:break
                        if time.monotonic()>deadline or app.poll() is not None:raise RuntimeError('Normal single-tab Chrome not confirmed after Stay signed out; inspect remaining ordinary UI')
                win.navigate(hwnd,fixture.url)
                time.sleep(2)
                print('Chrome after address navigation title:',title(),flush=True)
            # Match the proven initial-navigation path; no early Ctrl+L race.
            deadline=time.monotonic()+45
            while True:
                try:fixture.latest();break
                except RuntimeError:
                    if time.monotonic()>deadline or app.poll() is not None:raise
                    time.sleep(.25)
            if name=='cef':
                if not (local/'HwigoatRust-Cef').is_dir() or (local/'HwigoatRust-Cef-Beta3').exists():
                    raise RuntimeError('Installed profile not confirmed')
            time.sleep(3)
            rows=sample(win,app,hwnd,fixture,name,'idle',idle)
            with fixture.lock:fixture.play=True
            deadline=time.monotonic()+20
            while True:
                e=fixture.latest()
                if not e['paused'] and e['t']>0 and e['frames']>0:break
                if time.monotonic()>deadline:raise RuntimeError('No actual video playback')
                time.sleep(.25)
            time.sleep(settle)
            rows+=sample(win,app,hwnd,fixture,name,'play',play)
            return rows
        except Exception as e:
            if name=='chrome':chrome_desktop(app,root,'failure')
            raise RuntimeError(str(e)+'; fixture='+json.dumps(fixture.diagnostic(app))) from None
        finally:
            if app.poll() is None:
                if hwnd:win.message(hwnd,0x0010,0,0)
                try:app.wait(timeout=10)
                except subprocess.TimeoutExpired:
                    subprocess.run(['taskkill.exe','/T','/F','/PID',str(app.pid)],check=True,timeout=15)
                    app.wait(timeout=10)
            time.sleep(2)

def main():
    p=argparse.ArgumentParser(description=__doc__)
    for arg in ('chrome','video','scratch','out'):
        p.add_argument('--'+arg,type=Path,required=True)
    for arg in ('baseline','cef'):
        p.add_argument('--'+arg,type=Path)
    p.add_argument('--chrome-only',action='store_true')
    for arg in ('baseline-sha','cef-sha','video-sha256'):
        p.add_argument('--'+arg,required=True)
    p.add_argument('--chrome-version',required=True)
    p.add_argument('--mode',choices=['smoke','repeat'],required=True)
    p.add_argument('--smoke-report',type=Path)
    p.add_argument('--repeats',type=int,default=5)
    a=p.parse_args()
    if os.name!='nt':p.error('Interactive Windows required')
    if not all(re.fullmatch('[0-9a-fA-F]{40}',x) for x in (a.baseline_sha,a.cef_sha)):p.error('Full source SHAs required')
    if not 1<=a.repeats<=20:p.error('Repeats must be 1..20')
    names={k:getattr(a,k).resolve(strict=True) for k in (('chrome','video') if a.chrome_only else ('baseline','cef','chrome','video'))}
    if not a.chrome_only and names['cef'].name.lower()!='hwigoatrustcef.exe':p.error('CEF engine executable required')
    if sha(names['video'])!=a.video_sha256.lower():p.error('Video hash mismatch')
    probe=json.loads(subprocess.check_output(['ffprobe','-v','error','-show_streams','-show_format','-of','json',str(names['video'])]))
    streams=[s for s in probe['streams'] if s['codec_type']=='video']
    if len(streams)!=1 or (streams[0]['codec_name'],streams[0]['width'],streams[0]['height'])!=('vp9',1920,1080):p.error('Exactly one VP9 1080p stream required')
    if float(probe['format']['duration'])<180:p.error('Video must be at least 180 seconds')
    identity=dict(chrome_version=a.chrome_version,baseline_sha=a.baseline_sha,cef_sha=a.cef_sha,hashes={k:sha(v) for k,v in names.items()},
                  windows=platform.platform(),machine=platform.node(),tabs=1,mode_description='ordinary defaults, muted local video, fresh isolated profiles, initial URL only via baseline session and CEF --url, staged installed CEF engine, not launcher')
    if a.chrome_only and a.mode!='smoke':p.error('Chrome-only is smoke only')
    if a.mode=='repeat':
        if not a.smoke_report:p.error('Successful matching smoke report required')
        old=json.loads(a.smoke_report.read_text(encoding='utf-8'))
        if old['identity']!=identity or old['mode']!='smoke' or not old['complete']:p.error('Smoke report mismatch or failure')
    a.scratch=a.scratch.resolve();a.out=a.out.resolve()
    a.scratch.mkdir(parents=True,exist_ok=False);a.out.mkdir(parents=True,exist_ok=False)
    win=Windows();results=[];failures=[]
    n=1 if a.mode=='smoke' else a.repeats
    for i in range(n):
        order=('chrome',) if a.chrome_only else ('baseline','cef','chrome')
        for name in order[i%len(order):]+order[:i%len(order)]:
            try:
                rows=trial(win,names['video'],names[name],'webview2' if name=='baseline' else name,a.scratch/f'{name}-{i+1}',*( (5,3,5) if a.mode=='smoke' else (30,30,120)))
                results.extend(dict(browser=name,repeat=i+1,**r) for r in rows)
            except Exception as e:
                failures.append(dict(browser=name,repeat=i+1,error=str(e)))
    complete=not failures and bool(results)
    summary={}
    if complete and a.mode=='repeat':
        for name in ('baseline','cef','chrome'):
            summary[name]={}
            for phase in ('idle','play'):
                vals=[r['private_mib'] for r in results if r['browser']==name and r['phase']==phase]
                summary[name][phase]=dict(mean_mib=statistics.mean(vals),peak_mib=max(vals))
            summary[name]['playback']=[dict(repeat=i,frames=rr[-1]['frames']-rr[0]['frames'],dropped=rr[-1]['dropped']-rr[0]['dropped'],seconds=rr[-1]['time']-rr[0]['time']) for i in range(1,n+1) if (rr:=[r for r in results if r['browser']==name and r['phase']=='play' and r['repeat']==i])]
            summary[name]['play_minus_idle_mib']=summary[name]['play']['mean_mib']-summary[name]['idle']['mean_mib']
        summary['cef_minus_baseline']={phase:{k:summary['cef'][phase][k]-summary['baseline'][phase][k] for k in ('mean_mib','peak_mib')} for phase in ('idle','play')}
        summary['chrome_minus_baseline']={phase:{k:summary['chrome'][phase][k]-summary['baseline'][phase][k] for k in ('mean_mib','peak_mib')} for phase in ('idle','play')}
        summary['cef_minus_chrome']={phase:{k:summary['cef'][phase][k]-summary['chrome'][phase][k] for k in ('mean_mib','peak_mib')} for phase in ('idle','play')}
    # Smoke and incomplete comparisons are never reported as benchmark results.
    report=dict(identity=identity,mode=a.mode,complete=complete,repeats=n,failures=failures,summary=summary,video_probe=probe)
    (a.out/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
    with (a.out/'samples.csv').open('w',newline='',encoding='utf-8') as f:
        fields=['browser','repeat','phase','elapsed','private_mib','processes','time','frames','decoded','dropped']
        writer=csv.DictWriter(f,fieldnames=fields);writer.writeheader()
        if a.mode=='repeat' and complete:writer.writerows(results)
    print(json.dumps(report,indent=2))
    return 0 if complete else 1

if __name__=='__main__':
    raise SystemExit(main())
