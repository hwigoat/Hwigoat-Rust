"""Windows guarded Servo memory A/B. One executable, profiles fresh, only two JS prefs differ."""
import ctypes as C
from ctypes import wintypes as W
import json,os,re,statistics as S,subprocess,sys,time
from pathlib import Path
from hashlib import sha256
sys.path.insert(0,str(Path(__file__).resolve().parents[2]/"benchmarks"))
from compare import Windows
from windows_engine_ab import process_sample,metrics
from windows_typed_proof import send,user
BRANCH="refs/heads/verify/dec28-servo-memory-opt"
RESULT="HWIGOAT_MEDIA_PROBE RESULT "
PREFIX="HWIGOAT_MEM_REPORT "
def record(**r):print("MEMORY_AB_RESULT "+json.dumps(r,ensure_ascii=True),flush=True)

def trial(win,exe,lane,root,evidence):
 env={k:v for k,v in os.environ.items() if not k.upper().startswith(("GST_","WEBVIEW2_")) and not any(x in k.upper() for x in ("TOKEN","SECRET","PASSWORD","CREDENTIAL","COOKIE","PROXY","API_KEY","AUTHORIZATION"))}
 env.update(APPDATA=str(root),LOCALAPPDATA=str(root),USERPROFILE=str(root),HWIGOAT_TYPED_EVIDENCE=str(evidence))
 empty=root/"empty-plugins";empty.mkdir()
 for k in ("GST_PLUGIN_PATH","GST_PLUGIN_PATH_1_0","GST_PLUGIN_SYSTEM_PATH","GST_PLUGIN_SYSTEM_PATH_1_0"):env[k]=str(empty)
 for k in ("GST_REGISTRY","GST_REGISTRY_1_0"):env[k]=str(root/"gst-registry.bin")
 env.update(GST_REGISTRY_FORK="no",GST_PLUGIN_SCANNER=str(empty/"disabled-scanner.exe"),GST_PLUGIN_SCANNER_1_0=str(empty/"disabled-scanner.exe"))
 args=[str(exe),"--ci-typed-https-proof","--local-search-control","--ci-media-capability-probe"]
 if lane=="compact":args.append("--ci-compact-js-heap")
 with (root/"stdout.log").open("wb") as out,(root/"stderr.log").open("wb") as err:
  app=subprocess.Popen(args,cwd=root,env=env,stdout=out,stderr=err);hwnd=None;samples=[];result=None
  def lines():return (root/"stdout.log").read_text(encoding="utf-8",errors="replace").splitlines()
  try:
   hwnd=win.get_window(app);win.focus(hwnd,app);time.sleep(.8)
   desired="HWIGOAT_MEM_POLICY candidate=true compact=true malloc_threshold_mb=24" if lane=="compact" else "HWIGOAT_MEM_POLICY candidate=false compact=false malloc_threshold_mb=38"
   assert desired in lines(), "Actual selected GC preferences not confirmed"
   assert "HWIGOAT_MEDIA_PROBE FEATURE_GSTREAMER=true" in lines()
   edit=user.GetDlgItem(hwnd,310);assert edit;send(edit,0x00B1,0,-1)
   for ch in "청주 날씨":send(edit,0x0102,ord(ch),1)
   send(edit,0x0100,13,1)
   deadline=time.monotonic()+85
   while time.monotonic()<deadline and app.poll() is None:
    if win.foreground()!=hwnd:raise RuntimeError("foreground lost")
    try:samples.append(process_sample(win,app.pid,"Servo"))
    except RuntimeError:pass
    rows=lines();row=next((x for x in rows if x.startswith(RESULT)),None)
    if row:
     result=json.loads(row[len(RESULT):]);break
    time.sleep(.35)
   if result is None:raise RuntimeError("no structured result")
   resources={}
   for phase in ("scroll","alloc","recover"):
    if not result[phase]:continue
    resource=metrics(samples,result[phase])
    a=[s for s in samples if result[phase]["wall_start_ms"]+400<=s["wall"]<=result[phase]["wall_end_ms"]-200]
    if resource:resource["peak_sampled_mib"]=round(max(sum(v["private"] for v in s["tree"].values()) for s in a)/1048576,2)
    resources[phase]=resource
   limit=time.monotonic()+25
   while time.monotonic()<limit and app.poll() is None:
    rows=lines()
    if any(x.startswith("HWIGOAT_MEM_REPORT_DONE") or x=="HWIGOAT_MEM_REPORT_ERROR" for x in rows):break
    time.sleep(.2)
   rows=lines();raster=any(x.startswith("HWIGOAT_TYPED_SERVO PRESENTED case=synthetic") for x in rows)
   reports=[]
   for row in rows:
    if row.startswith(PREFIX):
     m=re.fullmatch(r"HWIGOAT_MEM_REPORT pid=(\d+) main=(true|false) category=([a-z-]+) bytes=(\d+)",row)
     if m:reports.append({"pid":int(m[1]),"main":m[2]=="true","category":m[3],"bytes":int(m[4])})
   report_complete=any(x.startswith("HWIGOAT_MEM_REPORT_DONE") for x in rows)
   return {"lane":lane,"telemetry":result,"resources":resources,"raster":raster,"report_complete":report_complete,"reports":reports}
  finally:
   if hwnd and app.poll() is None:win.message(hwnd,0x10,0,0)
   try:app.wait(20)
   except subprocess.TimeoutExpired:app.kill();app.wait(10);raise SystemExit("browser close timeout")
   if app.returncode!=0:raise RuntimeError(f"browser close {app.returncode}")

def valid(r):
 t=r["telemetry"]
 if not r["raster"] or t["error"] or t["cards"]!=360:return False
 for p,n,ms in (("scroll",60,8000),("alloc",48,12000),("recover",16,8000)):
  v=t[p];m=r["resources"].get(p)
  if not (v and m and v["steps"]==n and ms-100<=v["elapsed_ms"]<=ms*1.2 and not v["hidden"] and v["raf"]["n"]>=10 and m["samples"]>=5):return False
 return 5700<=t["scroll"]["range"]<=6100 and 5500<=t["alloc"]["range"]<=6000 and 1500<=t["recover"]["range"]<=1650

def comparison(rows):
 equivalent=all(len(g)==3 and all(valid(r) for r in g) for g in rows.values())
 allrows=[r for g in rows.values() for r in g]
 if equivalent:
  equivalent=len({tuple(r["telemetry"]["viewport"]) for r in allrows})==1
  equivalent=equivalent and all(len({r["telemetry"][p]["checksum"] for r in allrows})==1 for p in ("scroll","alloc","recover"))
 summary={}
 for lane,g in rows.items():
  good=[r for r in g if valid(r)]
  row={"trials":len(g),"valid":len(good),"diagnostics_complete":sum(bool(r["report_complete"]) for r in good)}
  if good:
   for p in ("scroll","alloc","recover"):
    row[p]={"private_mib":round(S.median(r["resources"][p]["private_mib"] for r in good),2),
            "peak_sampled_mib":round(S.median(r["resources"][p]["peak_sampled_mib"] for r in good),2),
            "raf_p95":round(S.median(r["telemetry"][p]["raf"]["p95"] for r in good),2),
            "raf_worst":round(max(r["telemetry"][p]["raf"]["max"] for r in good),2),
            "raf_over50":sum(r["telemetry"][p]["raf"]["over50"] for r in good),
            "raf_over100":sum(r["telemetry"][p]["raf"]["over100"] for r in good)}
    cpu=[r["resources"][p]["cpu_cores"] for r in good]
    row[p]["cpu_cores"]=round(S.median(cpu),3) if all(v is not None for v in cpu) else None
  summary[lane]=row
 qualified=False;reason="incomplete or unequal workload"
 if equivalent:
  b,a=summary["default"],summary["compact"]
  # Memory gains without rendering regression are required; do not claim a
  # candidate for random noise, speed regressions or failure to restore input.
  memory_win=(a["alloc"]["private_mib"]<=.95*b["alloc"]["private_mib"] and a["recover"]["private_mib"]<=b["recover"]["private_mib"])
  speed_ok=all(a[p]["raf_p95"]<=1.1*b[p]["raf_p95"] and a[p]["raf_over100"]<=b[p]["raf_over100"] and a[p]["raf_over50"]<=b[p]["raf_over50"]+3 for p in ("scroll","alloc","recover"))
  cpu_ok=all(a[p]["cpu_cores"] is not None and b[p]["cpu_cores"] is not None and a[p]["cpu_cores"]<=1.1*b[p]["cpu_cores"] for p in ("scroll","alloc","recover"))
  qualified=memory_win and speed_ok and cpu_ok
  reason="candidate qualified on this synthetic workload only" if qualified else f"memory_win={memory_win} speed_ok={speed_ok} cpu_ok={cpu_ok}"
 record(gate="comparison",equivalent=equivalent,qualified=qualified,reason=reason,lanes=summary)
 return equivalent

def main(exe,profile,evidence,fixture):
 assert os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("GITHUB_REF")==BRANCH and os.environ.get("HWIGOAT_CI_ACTIVE_GUARD")=="1" and os.environ.get("HWIGOAT_CI_TOTAL_EGRESS_DENY")=="1"
 record(gate="provenance",servo_sha256=sha256(exe.read_bytes()).hexdigest(),fixture_sha256=sha256((fixture/"hwigoat-media-probe.html").read_bytes()).hexdigest(),logical_cpus=os.cpu_count(),policies={"default":"compact=false, threshold=38","compact":"compact=true, threshold=24"})
 win=Windows();rows={"default":[],"compact":[]}
 for n in range(1,4):
  for lane in (rows if n%2 else reversed(rows)):
   root=profile/f"{lane}-{n}";root.mkdir();ed=evidence/f"{lane}-{n}";ed.mkdir()
   try:
    row=trial(win,exe,lane,root,ed);row["valid"]=valid(row);rows[lane].append(row)
    record(gate="trial",repeat=n,**row)
   except Exception as e:record(gate="invalid",lane=lane,repeat=n,reason=f"{type(e).__name__}: {str(e)[:200]}")
   time.sleep(2)
 complete=comparison(rows)
 (evidence/"memory-ab.json").write_text(json.dumps(rows,indent=2),encoding="utf-8")
 assert complete,"Workload equivalence not established"
if __name__=="__main__":main(*[Path(x).resolve(strict=True) for x in sys.argv[1:]])
