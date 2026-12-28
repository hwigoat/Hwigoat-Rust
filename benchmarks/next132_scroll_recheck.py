"""Exact published 1.3.1d vs WebView2 beta, control workload and tails.
Synthetic 1440p30 silent clips and native scrolling; no account, CDP or release.
Frame callback intervals are not physical display latency. Never score stalled
playback as a memory improvement; retain degraded trials as regressions.
"""
from ctypes import wintypes as W
import ctypes as C
from hashlib import sha256
import json
import os
from pathlib import Path
import queue
import statistics as S
import subprocess
import sys
import tempfile
import time

from compare import Input, Mouse, bind, MIB
from compare_video import CODECS, serve
from next132_ab import MeasuredWindows, average_cpu_cores
from native_ux_parity import baseline, digest, BASE_EXE
from video_evidence import annotate

COMMON = """
const E=(type,data={})=>fetch(location.pathname+'/sample',{method:'POST',body:JSON.stringify({type,...data}),cache:'no-store'}).catch(()=>{});
const stats=a=>{const b=a.slice().sort((a,b)=>a-b); const n=b.length;return {n,
 p50:n?b[Math.ceil(n*.5)-1]:null,p95:n?b[Math.ceil(n*.95)-1]:null,
 max:n?b[n-1]:null,over50:b.filter(x=>x>50).length,over100:b.filter(x=>x>100).length}};
"""
VIDEO = ("""<!doctype html><meta charset=utf-8><title>1440p controlled playback</title>
<style>*{margin:0}body{background:#111}video{width:100vw;height:100vh;object-fit:contain}</style>
<video muted autoplay playsinline preload=auto></video><script>""" + COMMON + """
const v=document.querySelector('video');let begin=null,lastFrame=null,lastRaf=null,first=null,latest=null,
 gaps=[],raf=[],finished=false,hidden=false,started=false;
function snap(){const q=v.getVideoPlaybackQuality();return {current:v.currentTime,total:q.totalVideoFrames,
 dropped:q.droppedVideoFrames,frames:latest?.presentedFrames||0,width:v.videoWidth,height:v.videoHeight,
 paused:v.paused,hidden:document.hidden,rate:v.playbackRate};}
function vf(t,f){latest=f;if(begin!==null&&!finished){if(lastFrame!==null)gaps.push(t-lastFrame);lastFrame=t}
 v.requestVideoFrameCallback(vf);}
function draw(t){if(begin!==null&&!finished){if(lastRaf!==null)raf.push(t-lastRaf);lastRaf=t}requestAnimationFrame(draw);}
v.addEventListener('error',()=>E('error',{code:v.error?.code||0}));
document.document.addEventListener('visibilitychange',()=>{if(document.hidden)hidden=true});
setInterval(()=>{if(finished)return;
 if(begin===null&&v.currentTime>=2&&latest?.presentedFrames>0&&!v.paused){begin=performance.now();first=snap();E('begin',first)}
 if(begin===null)return;
 const dt=performance.now()-begin;
 if(dt>=8000){finished=true;E('done',{first,last:snap(),elapsed_ms:dt,hidden_seen:hidden,frame_gap:stats(gaps),raf_gap:stats(raf)});}
 else E('tick',snap());
},250);
if(!v.requestVideoFrameCallback){E('error',{code:'frame callback unsupported'});}
else {v.requestVideoFrameCallback(vf);requestAnimationFrame(draw);v.src=location.pathname+'/stream';v.play().catch(e=>E('error',{code:e.name}));}
</script>""").encode()
SCROLL = ("""<!doctype html><meta charset=utf-8><title>Controlled native scrolling</title>
<style>html{background:#152430;color:white;font:16px sans-serif}body{margin:0}
header{position:sticky;top:0;padding:18px;background:#293b50;z-index:9}
main{display:grid;grid-template-columns:repeat(3,1fr);gap:12px;padding:12px}
article{height:180px;border:1px solid #6e7d89;border-radius:14px;padding:12px;box-shadow:0 3px 12px #0004;background:linear-gradient(140deg,#274459,#142a3e)}
i{display:block;height:12px;background:#8ac9df;border-radius:4px;width:63%;margin-top:18px}</style>
<header>Hwigoat · synthetic document</header><main></main>
<script>window.addEventListener('error',e=>fetch(location.pathname+'/sample',{method:'POST',body:JSON.stringify({type:'error',code:String(e.message).slice(0,200)})}).catch(()=>{}));</script><script>""" + COMMON + """
const m=document.querySelector('main');
for(let i=0;i<360;i++){let a=document.createElement('article');a.innerHTML='<h2>Document '+i+'</h2><p>Controlled row '+i+'</p><i></i><i></i>';m.append(a);}
let begin=null,last=null,rafIntervals=[],input=[],toRaf=[],wheelCount=0,minY=0,maxY=0,finished=false,hidden=false;
document.addEventListener('visibilitychange',()=>{if(document.hidden)hidden=true});
function frame(t){if(begin!==null&&!finished){if(last!==null)rafIntervals.push(t-last);last=t;
 minY=Math.min(minY,scrollY);maxY=Math.max(maxY,scrollY);}requestAnimationFrame(frame)}
document.addEventListener('pointerdown',e=>{if(e.isTrusted)E('pointer',{x:e.clientX,y:e.clientY});},{capture:true});
document.addEventListener('wheel',e=>{
 if(!e.isTrusted||finished)return;
 if(begin===null){begin=performance.now();minY=maxY=scrollY;E('begin')}
 wheelCount++;let now=performance.now();input.push(Math.max(0,now-e.timeStamp));requestAnimationFrame(()=>toRaf.push(performance.now()-now));
},{passive:true,capture:true});
requestAnimationFrame(frame);
setInterval(()=>{if(begin===null||finished)return;let dt=performance.now()-begin;
 if(dt>=8000){finished=true;E('done',{elapsed_ms:dt,wheelCount,scroll_range:maxY-minY,hidden_seen:hidden,raf_gap:stats(rafIntervals),wheel_dispatch:stats(input),wheel_to_raf:stats(toRaf)});}
 else E('tick',{wheelCount,y:scrollY});
},250);
requestAnimationFrame(()=>requestAnimationFrame(()=>E('ready',{height:document.documentElement.scrollHeight})));
</script>""").encode()


def encode(path,codec):
    import imageio_ffmpeg
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(),"-v","error","-nostdin","-f","lavfi","-i",
        "testsrc2=size=2560x1440:rate=30:duration=24","-an","-pix_fmt","yuv420p","-b:v","6500k","-g","60",
        *CODECS[codec][1],str(path)],check=True,timeout=240)
    return path.read_bytes()


def wheel(win,hwnd,delta):
    assert win.foreground()==hwnd
    rect=W.RECT();assert win.rect(hwnd,C.byref(rect))
    move=bind(C.WinDLL("user32"),"SetCursorPos",W.BOOL,C.c_int,C.c_int)
    assert move((rect.left+rect.right)//2,(rect.top+rect.bottom)//2)
    event=bind(C.WinDLL("user32"),"mouse_event",None,W.DWORD,W.DWORD,W.DWORD,W.DWORD,C.c_size_t)
    event(0x800,0,0,delta&0xffffffff,0)

def focus_page(win,hwnd):
    assert win.foreground()==hwnd
    rect=W.RECT();assert win.rect(hwnd,C.byref(rect))
    u=C.WinDLL("user32")
    assert bind(u,"SetCursorPos",W.BOOL,C.c_int,C.c_int)((rect.left+rect.right)//2,(rect.top+rect.bottom)//2)
    event=bind(u,"mouse_event",None,W.DWORD,W.DWORD,W.DWORD,W.DWORD,C.c_size_t)
    event(2,0,0,0,0);event(4,0,0,0,0)


def trial(win,exe,root,profile_dir,url,events,lane):
    p=root/profile_dir/"session.json";p.parent.mkdir(parents=True)
    p.write_text(json.dumps({"windows":[{"active":0,"tabs":[{"title":"Pending","url":url}]}],"auto_update":False,"auto_release":False,"future_glass":False}),encoding="utf-8")
    env={k:v for k,v in os.environ.items() if not k.upper().startswith(("HWIGOAT_","WEBVIEW2_"))
         and not any(x in k.upper() for x in ("TOKEN","SECRET","PASSWORD","COOKIE","CREDENTIAL","AUTHORIZATION","API_KEY"))}
    env["LOCALAPPDATA"]=str(root)
    app=subprocess.Popen([str(exe)],cwd=exe.parent,env=env); hwnd=None
    samples=[];began=False;sent=0;ready=False;focused=False;done=None;last=0;next_wheel=0;last_event=None;last_click=0
    try:
        hwnd=win.get_window(app);win.focus(hwnd,app)
        deadline=time.monotonic()+35
        while time.monotonic()<deadline and app.poll() is None:
            if win.foreground()!=hwnd: raise RuntimeError("lost foreground")
            now=time.monotonic()
            if lane=="scroll" and ready and not focused and now-last_click>=.75:
                focus_page(win,hwnd);last_click=now
            if lane=="scroll" and focused and sent<60 and now>=next_wheel:
                wheel(win,hwnd,-120);sent+=1;next_wheel=now+.1
            try: e=events.get(timeout=.04)
            except queue.Empty: continue
            last_event=e.get("type")
            if e.get("type")=="pointer":focused=True
            if e.get("type")=="error": raise RuntimeError(f"fixture playback failed: {e.get('code')}")
            if e.get("type")=="ready":
                assert e["height"]>15000;ready=True
            if e.get("type")=="begin": began=True
            if e.get("type")=="done":
                done=e;break
            if began and e.get("type") in ("tick","begin") and now-last>=.9:
                total,n,tree=win.private_bytes(app.pid,"webview2",details=True)
                assert n==len(tree) and sum(x["private_bytes"] for x in tree)==total
                annotate(win,app.pid,tree)
                samples.append({"private_bytes":total,"processes":tree});last=now
        if not done or not 7800<=done["elapsed_ms"]<=10000 or done["hidden_seen"] or len(samples)<5:
            raise RuntimeError(f"incomplete workload ready={ready} focused={focused} began={began} input_sent={sent} last_event={last_event} done={done} samples={len(samples)}")
        result={"telemetry":done,"samples":samples,"private_mib":S.median(x["private_bytes"] for x in samples)/MIB}
        cpu=average_cpu_cores(result);result["cpu_cores"]=sum(cpu.values()) if cpu is not None else None
        if lane=="scroll":
            valid=done["wheelCount"]>=40 and done["scroll_range"]>3000 and done["raf_gap"]["n"]>=10 and done["wheel_to_raf"]["n"]>=30 and done["wheel_dispatch"]["n"]>=40
            result.update(input_sent=sent,workload_valid=valid)
        else:
            a,b=done["first"],done["last"]
            duration=done["elapsed_ms"]/1000
            valid=all((v["width"],v["height"])==(2560,1440) and v["rate"]==1 and not v["hidden"] for v in (a,b))
            valid=valid and done["raf_gap"]["n"]>0 and done["frame_gap"]["n"]>0 and b["total"]>=a["total"] and b["dropped"]>=a["dropped"] and b["frames"]>=a["frames"]
            fps=(b["frames"]-a["frames"])/duration
            drop=b["dropped"]-a["dropped"]
            clock=(b["current"]-a["current"])/duration
            # Retain measured poor performance; only compare resources at equivalent playback.
            result.update(workload_valid=valid,fps=fps,dropped=drop,clock_ratio=clock,
                equivalent_playback=valid and not b["paused"] and 28.5<=fps<=31.5 and .85<=clock<=1.15 and drop==0)
        return result
    finally:
        if hwnd and app.poll() is None: win.message(hwnd,0x10,0,0)
        try: assert app.wait(timeout=25)==0
        except subprocess.TimeoutExpired: raise SystemExit("Browser did not close cleanly; stop to avoid contaminated trials")


def main(candidate,output):
    output.mkdir(parents=True,exist_ok=True)
    def record(**row):
        print("JANK_RESULT "+json.dumps({k:v for k,v in row.items() if k!="samples"},ensure_ascii=True),flush=True)
        with (output/"jank.jsonl").open("a",encoding="utf-8") as f:f.write(json.dumps(row,ensure_ascii=True)+"\n")
    win=MeasuredWindows()
    medians={}
    with tempfile.TemporaryDirectory(prefix="hwigoat-jank-",ignore_cleanup_errors=True) as tmp:
        root=Path(tmp);base=baseline(root);candidate_sha=digest(candidate)
        record(gate="provenance",baseline_sha=BASE_EXE,candidate_sha=candidate_sha,engine="WebView2 both",logical_cpus=os.cpu_count(),resolution="2560x1440 @30 synthetic silent")
        apps=[("1.3.1d",base,"HwigoatTheNext131WebView2"),("1.3.2-beta",candidate,"HwigoatTheNext132PublicBeta")]
        for kind in ("scroll",):
            stream=b"" if kind=="scroll" else encode(root/("fixture-"+kind),kind)
            record(gate="fixture",kind=kind,fixture_sha256=sha256(SCROLL if kind=="scroll" else stream).hexdigest())
            results={name:[] for name,_,_ in apps}
            for n in range(1,4):
                for label,exe,profile in (apps if n%2 else list(reversed(apps))):
                    d=root/f"{kind}-{label}-{n}";d.mkdir()
                    try:
                        with serve(stream,"h264" if kind=="scroll" else kind,page=SCROLL if kind=="scroll" else VIDEO) as (url,events):
                            r=trial(win,exe,d,profile,url,events,kind)
                        record(gate="trial",kind=kind,lane=label,repeat=n,**r)
                        results[label].append(r)
                    except Exception as e: record(gate="invalid-trial",kind=kind,lane=label,repeat=n,reason=f"{type(e).__name__}: {e}")
                    time.sleep(2)
            complete=all(len(g)==3 and all(r["workload_valid"] for r in g) for g in results.values())
            equal=complete and (kind=="scroll" or all(r["equivalent_playback"] for g in results.values() for r in g))
            if complete and kind=="scroll":
                ranges=[S.median(r["telemetry"]["scroll_range"] for r in g) for g in results.values()]
                counts=[S.median(r["telemetry"]["wheelCount"] for r in g) for g in results.values()]
                equal=.90<=ranges[1]/ranges[0]<=1.10 and .90<=counts[1]/counts[0]<=1.10
            outputs={}
            if complete:
                for label,g in results.items():
                    def med(get):return round(S.median(get(r) for r in g),2)
                    o={"raf_p95_ms":med(lambda r:r["telemetry"]["raf_gap"]["p95"]),
                       "raf_worst_ms":round(max(r["telemetry"]["raf_gap"]["max"] for r in g),2),
                       "raf_over50_total":sum(r["telemetry"]["raf_gap"]["over50"] for r in g),
                       "raf_over100_total":sum(r["telemetry"]["raf_gap"]["over100"] for r in g)}
                    if kind=="scroll":
                        o.update(wheel_p95_ms=med(lambda r:r["telemetry"]["wheel_dispatch"]["p95"]),
                                 wheel_to_raf_p95_ms=med(lambda r:r["telemetry"]["wheel_to_raf"]["p95"]),
                                 scroll_range=med(lambda r:r["telemetry"]["scroll_range"]))
                    else:
                        o.update(fps=med(lambda r:r["fps"]),drops_total=sum(r["dropped"] for r in g),
                                 clock_ratio=med(lambda r:r["clock_ratio"]),
                                 video_gap_p95_ms=med(lambda r:r["telemetry"]["frame_gap"]["p95"]))
                    if equal:
                        o["private_mib"]=med(lambda r:r["private_mib"])
                        o["cpu_cores"]=med(lambda r:r["cpu_cores"]) if all(r["cpu_cores"] is not None for r in g) else None
                    outputs[label]=o
            medians[kind]={"complete":complete,"equivalent_workload":equal,"lanes":outputs}
            record(gate="comparison",kind=kind,**medians[kind])
        assert digest(base)==BASE_EXE and digest(candidate)==candidate_sha
    (output/"summary.json").write_text(json.dumps(medians,indent=2),encoding="utf-8")
    assert all(x["complete"] and x["equivalent_workload"] for x in medians.values()),"One or more comparisons invalid or playback degraded"

if __name__=="__main__":main(Path(sys.argv[1]).resolve(strict=True),Path(sys.argv[2]).resolve())
