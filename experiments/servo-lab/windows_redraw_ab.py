"""Servo renderer pre-paint redraw requeue A/B; same offline workload.
Not an integrated Servo browser or evidence of production IPC/security parity.
"""
import ctypes as C
from ctypes import wintypes as W
from contextlib import contextmanager
from hashlib import sha256
from http.server import BaseHTTPRequestHandler,ThreadingHTTPServer
import json,os,queue,re,statistics as S,subprocess,sys,tempfile,threading,time
from pathlib import Path
from zipfile import ZipFile
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"benchmarks"))
from compare import Windows, Counters, descendants
from windows_typed_proof import send, user
from compare_video import byte_range
BASE_ZIP="363ce6681fadacd68134eb046b4802f374777161212101c4d3a321613e96097b"
BASE_EXE="840d090291332477acd81f32c3ded09eb69922b0d3b8d7fd04ff888494403424"
RESULT="HWIGOAT_MEDIA_PROBE RESULT "
BRANCH="refs/heads/verify/dec28-servo-redraw-dedup"
def digest(p):return sha256(p.read_bytes()).hexdigest()
def record(**r):print("REDRAW_AB_RESULT "+json.dumps(r,ensure_ascii=True),flush=True)
def baseline(root,z):
    assert digest(z)==BASE_ZIP
    with ZipFile(z) as f:
        exe=[f.read(x) for x in f.infolist() if x.filename.lower().split("/")[-1]=="hwigoat-rust.exe"]
    assert len(exe)==1 and sha256(exe[0]).hexdigest()==BASE_EXE
    p=root/"hwigoat-baseline.exe";p.write_bytes(exe[0]);return p
@contextmanager
def serve(assets):
    events=queue.Queue();requested=threading.Event();armed=threading.Event();phases=[]
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*_):pass
        def do_HEAD(self):self.reply(False)
        def do_GET(self):self.reply(True)
        def reply(self,body):
            if self.path=="/start":
                self.send_response(204 if armed.is_set() else 503);self.send_header("Cache-Control","no-store");self.end_headers();return
            if self.path not in assets:self.send_error(404);return
            if self.path=="/" and body:requested.set()
            data,ctype=assets[self.path]
            partial=self.headers.get("Range")
            try:lo,hi=byte_range(partial,len(data))
            except ValueError:self.send_error(416);return
            self.send_response(206 if partial else 200)
            if partial:self.send_header("Content-Range",f"bytes {lo}-{hi}/{len(data)}")
            self.send_header("Content-Type",ctype);self.send_header("Accept-Ranges","bytes");self.send_header("Content-Length",str(hi-lo+1));self.send_header("Cache-Control","no-store");self.end_headers()
            if body:
                try:self.wfile.write(memoryview(data)[lo:hi+1])
                except (BrokenPipeError,ConnectionResetError,ConnectionAbortedError):pass
        def do_POST(self):
            n=int(self.headers.get("Content-Length","0"))
            if self.path=="/phase" and 0<n<=128:
                phases.append(self.rfile.read(n).decode("ascii","replace")[:40]);self.send_response(204);self.end_headers();return
            if self.path!="/sample" or not 0<n<=4096:self.send_error(400);return
            events.put(json.loads(self.rfile.read(n)));self.send_response(204);self.end_headers()
    with ThreadingHTTPServer(("127.0.0.1",0),Handler) as http:
        t=threading.Thread(target=http.serve_forever,daemon=True);t.start()
        try:yield f"http://127.0.0.1:{http.server_port}/",events,requested,armed,phases
        finally:http.shutdown();t.join(3)
def process_sample(win,pid,lane):
    rows=win.rows();result={}
    def sample(p,parent):
        h=win.open(0x1000,False,p)
        if not h:raise RuntimeError("unreadable child")
        try:
            a,b,k,u=(W.FILETIME() for _ in range(4))
            if not win.process_times(h,C.byref(a),C.byref(b),C.byref(k),C.byref(u)):raise RuntimeError("unreadable times")
            def val(x):return (int(x.dwHighDateTime)<<32)|int(x.dwLowDateTime)
            birth=val(a)
            if birth<parent:return birth
            c=Counters();c.size=C.sizeof(c)
            if not win.memory(h,C.byref(c),c.size):raise RuntimeError("unreadable memory")
            result[f"{p}:{birth}"]={"private":int(c.private),"cpu":(val(k)+val(u))/1e7,"image":rows[p][1]}
            return birth
        finally:win.close(h)
    descendants(rows,pid,sample)
    if lane=="WebView2" and not any(x["image"]=="msedgewebview2.exe" for x in result.values()):raise RuntimeError("WebView2 tree not present")
    return {"wall":time.time()*1000,"tree":result}
def metrics(samples,phase):
    a=[s for s in samples if phase["wall_start_ms"]+400<=s["wall"]<=phase["wall_end_ms"]-200]
    if len(a)<5:return None
    cpu=[]
    for p,q in zip(a,a[1:]):
        if set(p["tree"])!=set(q["tree"]):continue
        cpu.append(sum(q["tree"][k]["cpu"]-p["tree"][k]["cpu"] for k in q["tree"])/((q["wall"]-p["wall"])/1000))
    return {"samples":len(a),"private_mib":round(S.median(sum(i["private"] for i in s["tree"].values()) for s in a)/1048576,2),
            "cpu_cores":round(S.mean(cpu),3) if len(cpu)>=3 else None}
def screen_sample(win,hwnd):
    if win.foreground()!=hwnd:return None
    rect=W.RECT()
    if not win.rect(hwnd,C.byref(rect)):return None
    dc=win.dc(None)
    if not dc:return None
    try:
        colors=[int(win.pixel(dc,rect.left+(rect.right-rect.left)*x//100,rect.top+(rect.bottom-rect.top)*y//100)) for x,y in ((25,38),(48,47),(65,58),(34,71),(58,82))]
    finally:win.release_dc(None,dc)
    return [time.time()*1000,colors] if all(c!=0xffffffff for c in colors) else None
def native_summary(samples,phase):
    rows=[(paint,present) for wall,paint,present in samples if phase["wall_start_ms"]<=wall<=phase["wall_end_ms"]]
    if not rows:return None
    import math
    paint,present=([r[k]/1000 for r in rows] for k in (0,1))
    def stat(values):return {"p95_ms":round(sorted(values)[math.ceil(.95*len(values))-1],3),"max_ms":round(max(values),3),"sum_ms":round(sum(values),3),"over50":sum(x>50 for x in values)}
    return {"count":len(rows),"paint":stat(paint),"present":stat(present)}
def trial(win,lane,exe,root,assets,evidence):
    env={k:v for k,v in os.environ.items() if not k.upper().startswith(("GST_","WEBVIEW2_")) and not any(x in k.upper() for x in ("TOKEN","SECRET","PASSWORD","CREDENTIAL","COOKIE","PROXY","API_KEY","AUTHORIZATION"))}
    env.update(APPDATA=str(root),LOCALAPPDATA=str(root),USERPROFILE=str(root),HWIGOAT_TYPED_EVIDENCE=str(evidence))
    empty=root/"empty-plugins";empty.mkdir()
    for name in ("GST_PLUGIN_PATH","GST_PLUGIN_PATH_1_0","GST_PLUGIN_SYSTEM_PATH","GST_PLUGIN_SYSTEM_PATH_1_0"):env[name]=str(empty)
    for name in ("GST_REGISTRY","GST_REGISTRY_1_0"):env[name]=str(root/"gst-registry.bin")
    env.update(GST_REGISTRY_FORK="no",GST_PLUGIN_SCANNER=str(empty/"disabled-scanner.exe"),GST_PLUGIN_SCANNER_1_0=str(empty/"disabled-scanner.exe"))
    with serve(assets) as (url,events,requested,armed,phases), (root/"stdout.log").open("wb") as out,(root/"stderr.log").open("wb") as err:
        servo=lane in ("Servo-base","Servo-dedup")
        if not servo:
            p=root/"HwigoatTheNext131WebView2"/"session.json";p.parent.mkdir()
            p.write_text(json.dumps({"windows":[{"active":0,"tabs":[{"title":"Controlled fixture","url":url}]}],"auto_update":False,"auto_release":False,"future_glass":False}),encoding="utf-8")
        t0=time.monotonic();app=subprocess.Popen([str(exe)]+((["--ci-typed-https-proof","--local-search-control","--ci-media-capability-probe"] + (["--ci-dedup-prepaint-redraw"] if lane=="Servo-dedup" else [])) if servo else []),cwd=root,env=env,stdout=out,stderr=err);hwnd=None
        samples=[];screen=[];result=None
        def lines():return (root/"stdout.log").read_text(encoding="utf-8",errors="replace").splitlines()
        try:
            hwnd=win.get_window(app);win.focus(hwnd,app);launch=(time.monotonic()-t0)*1000
            time.sleep(.8)
            if servo:
                assert "HWIGOAT_MEDIA_PROBE FEATURE_GSTREAMER=true" in lines()
                assert "HWIGOAT_RENDER_OPT coalescing=false" in lines()
                assert f"HWIGOAT_REDRAW_OPT enabled={str(lane=='Servo-dedup').lower()}" in lines()
                assert any(x.startswith("HWIGOAT_MEDIA_PROBE RUNTIME_GSTREAMER=1.22.8.") for x in lines())
                edit=user.GetDlgItem(hwnd,310);assert edit;send(edit,0x00B1,0,-1)
                for ch in "청주 날씨":send(edit,0x0102,ord(ch),1)
                send(edit,0x0100,13,1)
            else:
                # Restore the controlled page directly, matching the proven baseline
                # launch lane. Delay work until native window focus is established.
                if not requested.wait(8):
                    win.navigate(hwnd,url)
                    if not requested.wait(12):raise RuntimeError("baseline page was not requested")
                armed.set()
            deadline=time.monotonic()+85
            while time.monotonic()<deadline and app.poll() is None:
                if win.foreground()!=hwnd:raise RuntimeError("foreground lost")
                try:samples.append(process_sample(win,app.pid,lane))
                except RuntimeError:pass
                snap=screen_sample(win,hwnd)
                if snap is not None:screen.append(snap)
                if servo:
                    row=next((x for x in lines() if x.startswith(RESULT)),None)
                    if row:result=json.loads(row[len(RESULT):]);break
                else:
                    try:result=events.get_nowait();break
                    except queue.Empty:pass
                time.sleep(.5)
            if result is None:raise RuntimeError(f"no structured result; requested={requested.is_set()} phases={phases[-8:]}")
            if servo:
                limit=time.monotonic()+15
                while time.monotonic()<limit and not any(x.startswith("HWIGOAT_TYPED_SERVO PRESENTED case=synthetic") for x in lines()):time.sleep(.2)
                raster=any(x.startswith("HWIGOAT_TYPED_SERVO PRESENTED case=synthetic") for x in lines())
            else:
                raster=win.get_color(hwnd) is not None
            scroll=result["scroll"] or {}
            screen_rows=[tuple(colors) for wall,colors in screen if scroll.get("wall_start_ms",0)<=wall<=scroll.get("wall_end_ms",0)]
            return {"launch_ms":launch,"telemetry":result,"raster":raster,
                    "native_scroll_pixels":{"samples":len(screen_rows),"distinct":len(set(screen_rows))},
                    "resources":{k:metrics(samples,result[k]) if result[k] else None for k in ("scroll","h264","vp9")}}
        finally:
            if hwnd and app.poll() is None:win.message(hwnd,0x10,0,0)
            try:app.wait(20)
            except subprocess.TimeoutExpired:app.kill();app.wait(10);raise SystemExit("browser close timeout")
            if app.returncode!=0:raise RuntimeError(f"browser close {app.returncode}")
def valid_scroll(r):
    v=r["telemetry"]["scroll"]
    return r["raster"] and not r["telemetry"]["assayError"] and v and v["steps"]==60 and v["cards"]==360 and 5700<=v["range"]<=6100 and 7800<=v["elapsed_ms"]<=11000 and not v["hidden"] and v["raf"]["n"]>=10
def video_valid(v):
    return v and v["width"]==2560 and v["height"]==1440 and not v["paused"] and not v["error"] and not v["reject"] and not v["hidden"] and 7800<=v["elapsed_ms"]<=10000 and .85<=v["clock"]/(v["elapsed_ms"]/1000)<=1.15 and v["distinct"]>=20
def full_video(v):
    return video_valid(v) and v["presented"] is not None and 28.5<=v["presented"]/(v["elapsed_ms"]/1000)<=31.5 and v["dropped"]==0 and v["total"] is not None and v["total"]>=v["presented"]-2
def comparison(rows):
    for phase in ("scroll","h264","vp9"):
        valid=all(len(g)==3 and all(valid_scroll(r) if phase=="scroll" else r["raster"] and full_video(r["telemetry"][phase]) for r in g) for g in rows.values())
        if valid and phase=="scroll":
            dims=[r["telemetry"]["scroll"]["viewport"] for g in rows.values() for r in g]
            # Same static 720 px grid, require similar visible content area.
            valid=all(max(d[i] for d in dims)/min(d[i] for d in dims)<=1.12 for i in (0,1))
        result={}
        for engine,g in rows.items():
            values=[r["telemetry"][phase] for r in g if r["telemetry"][phase]]
            good=[r["telemetry"][phase] for r in g if valid_scroll(r)] if phase=="scroll" else [v for v in values if video_valid(v)]
            row={"valid_trials":len(good),"trials":len(g),"mse":[r["telemetry"]["mse"] for r in g]}
            if good and all(v["raf"]["p95"] is not None for v in good):
                row.update(raf_p95=round(S.median(v["raf"]["p95"] for v in good),2),raf_worst=round(max(v["raf"]["max"] for v in good),2),raf_over50=sum(v["raf"]["over50"] for v in good))
            if phase=="scroll" and good:row["ready_ms"]=round(S.median(v["ready_ms"] for v in good),2)
            if phase!="scroll":row.update(full_frame_trials=sum(bool(full_video(v)) for v in values),decoded_and_clock_trials=len(good))
            res=[r["resources"][phase] for r in g]
            if valid and all(res):
                row["private_mib"]=round(S.median(v["private_mib"] for v in res),2)
                if all(v["cpu_cores"] is not None for v in res):row["cpu_cores"]=round(S.median(v["cpu_cores"] for v in res),3)
            result[engine]=row
        record(gate="comparison",phase=phase,equivalent=valid,lanes=result)
def main(exe,profile,evidence,fixture):
    assert os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("GITHUB_REF")==BRANCH and os.environ.get("HWIGOAT_CI_ACTIVE_GUARD")=="1" and os.environ.get("HWIGOAT_CI_TOTAL_EGRESS_DENY")=="1"
    assets={"/":((fixture/"hwigoat-media-probe.html").read_bytes(),"text/html; charset=utf-8"),"/media/direct.mp4":((fixture/"hwigoat-direct.mp4").read_bytes(),"video/mp4"),"/media/direct.webm":((fixture/"hwigoat-direct.webm").read_bytes(),"video/webm")}
    record(gate="provenance",servo=digest(exe),fixture_hashes={k:sha256(v[0]).hexdigest() for k,v in assets.items()},logical_cpus=os.cpu_count(),servo_build="release optimized, lab embedding only")
    win=Windows();rows={"Servo-base":[],"Servo-dedup":[]}
    for n in range(1,4):
        for lane in (rows if n%2 else reversed(rows)):
            root=profile/f"{lane}-{n}";root.mkdir()
            ed=evidence/f"{lane}-{n}";ed.mkdir()
            try:
                row=trial(win,lane,exe,root,assets,ed)
                logs=(root/"stdout.log").read_text(encoding="utf-8",errors="replace").splitlines()
                prof=next(x for x in logs if x.startswith("HWIGOAT_RENDER_PROFILE "))
                fields=dict(x.split("=",1) for x in prof.split()[1:])
                assert fields.pop("mode")=="false"
                row["wake_profile"]={k:int(v) for k,v in fields.items()}
                p=row["wake_profile"]
                assert p["calls"]>0 and p["posted"]>0 and p["drained"]>0 and p["paints"]>0
                assert p["merged"]==0
                redraw=next(x for x in logs if x.startswith("HWIGOAT_REDRAW_PROFILE "))
                fields=dict(x.split("=",1) for x in redraw.split()[1:])
                assert fields.pop("mode")==str(lane=="Servo-dedup").lower()
                row["redraw_profile"]={k:int(v) for k,v in fields.items()}
                q=row["redraw_profile"]
                assert q["notifications"]>0 and q["samples_lost"]==0
                assert lane!="Servo-base" or q["suppressed"]==0
                presents=[tuple(map(int,x.split()[1:])) for x in logs if x.startswith("HWIGOAT_REDRAW_SAMPLE ")]
                assert len(presents)==p["paints"] and len(presents)>0
                row["native_calls"]={k:native_summary(presents,row["telemetry"][k]) if row["telemetry"][k] else None for k in ("scroll","h264","vp9")}
                serr=(root/"stderr.log").read_text(encoding="utf-8",errors="replace")
                assert "Error presenting surface:" not in serr, "Native present failure"
                rows[lane].append(row);record(gate="trial",lane=lane,repeat=n,**row)
            except Exception as e:record(gate="invalid",lane=lane,repeat=n,reason=f"{type(e).__name__}: {str(e)[:200]}")
            time.sleep(2)
    comparison(rows)
    complete=all(len(g)==3 and all(valid_scroll(r) and r["native_scroll_pixels"]["samples"]>=6 and r["native_scroll_pixels"]["distinct"]>=3 and r["native_calls"]["scroll"] and all(video_valid(r["telemetry"][v]) for v in ("h264","vp9")) for r in g) for g in rows.values())
    dims=[r["telemetry"]["scroll"]["viewport"] for g in rows.values() for r in g]
    equivalent=complete and all(max(d[i] for d in dims)/min(d[i] for d in dims)<=1.12 for i in (0,1))
    profiles={lane:{k:round(S.median(r["wake_profile"][k] for r in g),3) for k in ("calls","posted","merged","drained","spins","spin_us","paints","paint_us","present_us")} for lane,g in rows.items() if g}
    redraw={lane:{k:round(S.median(r["redraw_profile"][k] for r in g),3) for k in ("notifications","suppressed")} for lane,g in rows.items() if g}
    verdict="inconclusive"
    if equivalent and all(all(r["resources"]["scroll"] and r["resources"]["scroll"]["cpu_cores"] is not None for r in g) for g in rows.values()):
        base,optimized=(rows[n] for n in ("Servo-base","Servo-dedup"))
        def med(g,metric):return S.median(metric(r) for r in g)
        def frame(r):return r["telemetry"]["scroll"]["raf"]["p95"]
        def cpu(r):return r["resources"]["scroll"]["cpu_cores"]
        p95_ratio=med(optimized,frame)/med(base,frame)
        cpu_ratio=med(optimized,cpu)/med(base,cpu)
        suppression=redraw["Servo-dedup"]["suppressed"]/redraw["Servo-dedup"]["notifications"]
        worst_base=max(r["telemetry"]["scroll"]["raf"]["max"] for r in base)
        worst_opt=max(r["telemetry"]["scroll"]["raf"]["max"] for r in optimized)
        over50_base=sum(r["telemetry"]["scroll"]["raf"]["over50"] for r in base)
        over50_opt=sum(r["telemetry"]["scroll"]["raf"]["over50"] for r in optimized)
        over100_base=sum(r["telemetry"]["scroll"]["raf"]["over100"] for r in base)
        over100_opt=sum(r["telemetry"]["scroll"]["raf"]["over100"] for r in optimized)
        # Separate speedup from correct rendering. Matched direct-video decoded
        # clock and pixels are checked above; no video CPU/RAM parity claim.
        tails_ok=worst_opt<=worst_base*1.05 and over50_opt<=over50_base and over100_opt<=over100_base
        verdict="p95-improved" if suppression>0 and p95_ratio<=.90 and cpu_ratio<=1.05 and tails_ok else "no-proven-p95-improvement"
        record(gate="verdict",equivalent_scroll=True,p95_ratio=p95_ratio,cpu_ratio=cpu_ratio,suppressed_ratio=suppression,tails_ok=tails_ok,worst_base=worst_base,worst_opt=worst_opt,over50_base=over50_base,over50_opt=over50_opt,over100_base=over100_base,over100_opt=over100_opt,verdict=verdict,profiles=profiles,redraw=redraw)
    else:record(gate="verdict",equivalent_scroll=False,verdict=verdict,profiles=profiles,redraw=redraw)
    (evidence/"redraw-ab.json").write_text(json.dumps(rows,indent=2),encoding="utf-8")
    assert equivalent,"One or more invalid or non-equivalent trials"
if __name__=="__main__":main(*[Path(x).resolve(strict=True) for x in sys.argv[1:]])
