"""Six-arm native same-binary media lifetime x snapshot COW assay.

Only synthetic local media on guarded disposable Windows CI. No physical display
or streaming equivalence is claimed from PTS or image submission counts.
"""
import json, os, re, statistics as S, sys, time
from pathlib import Path
from hashlib import sha256
import windows_engine_ab as ab

BRANCH="refs/heads/verify/dec28-servo-video-timing"
MODES=("retain_eager","immediate_eager","defer_eager","retain_cow","immediate_cow","defer_cow")
ORDER=(0,1,5,2,4,3)
REPEATS=6
HANDOFF=re.compile(r"HWIGOAT_GST_HANDOFF player=(\d+) wall_ms=(\d+) pts_ns=(\d+) width=(\d+) height=(\d+) convert_us=(\d+) total_us=(\d+) detached=(true|false) release_us=(\d+)")
SUBMIT=re.compile(r"HWIGOAT_WR_SUBMIT wall_ms=(\d+) width=(\d+) height=(\d+)")

def record(**r):
    print("MEDIA_TIMING_RESULT "+json.dumps(r,ensure_ascii=True),flush=True)

def counters(log, phase):
    start,end=phase["wall_start_ms"]+100,phase["wall_end_ms"]-100
    seconds=(end-start)/1000
    frames=[tuple(map(int,m.groups()[:7]))+(m.group(8)=="true",int(m.group(9))) for m in HANDOFF.finditer(log)]
    frames=[f for f in frames if start<=f[1]<=end and f[3:5]==(2560,1440)]
    submissions=[tuple(map(int,m.groups())) for m in SUBMIT.finditer(log)]
    submissions=[f for f in submissions if start<=f[0]<=end and f[1:]==(2560,1440)]
    pts=sorted({f[2] for f in frames})
    def pct(vals,p=95):
        vals=sorted(vals)
        return vals[max(0,(p*len(vals)+99)//100-1)] if vals else None
    gaps=[(b-a)/1e6 for a,b in zip(pts,pts[1:])]
    handoff_wall=sorted(f[1] for f in frames)
    wr_wall=sorted(f[0] for f in submissions)
    hg=[b-a for a,b in zip(handoff_wall,handoff_wall[1:])]
    wg=[b-a for a,b in zip(wr_wall,wr_wall[1:])]
    return {"duration_s":seconds,"handoffs":len(frames),"players":len({f[0] for f in frames}),
        "distinct_pts":len(pts),"pts_fps":len(pts)/seconds if seconds>0 else 0,
        "pts_gap_max_ms":max(gaps) if gaps else None,"pts_gap_p95_ms":pct(gaps),
        "wr_submissions":len(submissions),"wr_submit_fps":len(submissions)/seconds if seconds>0 else 0,
        "detached":sum(f[7] for f in frames),"release_p95_us":pct([f[8] for f in frames]),
        "convert_p95_us":pct([f[5] for f in frames]),"handoff_p95_us":pct([f[6] for f in frames]),
        "handoff_wall_p95_ms":pct(hg),"handoff_wall_p99_ms":pct(hg,99),"handoff_wall_over50":sum(x>50 for x in hg),
        "wr_wall_p95_ms":pct(wg),"wr_wall_p99_ms":pct(wg,99),"wr_wall_over50":sum(x>50 for x in wg)}

def valid(row,phase):
    v=row["telemetry"][phase];c=row["native"][phase]
    expect=c["handoffs"] if row["mode"]%3==2 else 0
    return bool(row["raster"] and not row["telemetry"]["assayError"] and ab.video_valid(v) and
                v["raf"]["p95"] is not None and v["raf"]["p99"] is not None and
                c["players"]==1 and c["detached"]==expect and 28.5<=c["pts_fps"]<=31.5 and
                28.5<=c["wr_submit_fps"]<=31.5 and
                c["pts_gap_max_ms"] is not None and c["pts_gap_max_ms"]<=70 and
                row["resources"][phase] and row["resources"][phase]["cpu_cores"] is not None)

def lane_summary(g,phase):
    rg=[r for r in g if valid(r,phase)]
    d={"trials":len(g),"valid_handoff_trials":len(rg)}
    if rg:
        for k in ("pts_fps","wr_submit_fps","convert_p95_us","handoff_p95_us","release_p95_us","handoff_wall_p95_ms","handoff_wall_p99_ms","wr_wall_p95_ms","wr_wall_p99_ms"):
            d[k]=round(S.median(r["native"][phase][k] for r in rg),3)
        for k in ("handoff_wall_over50","wr_wall_over50"):
            d[k]=sum(r["native"][phase][k] for r in rg)
    if len(g)==len(rg)==REPEATS:
        d["private_mib"]=round(S.median(r["resources"][phase]["private_mib"] for r in rg),3)
        d["cpu_cores"]=round(S.median(r["resources"][phase]["cpu_cores"] for r in rg),3)
        d["raf_p95_ms"]=round(S.median(r["telemetry"][phase]["raf"]["p95"] for r in rg),3)
        d["raf_p99_ms"]=round(S.median(r["telemetry"][phase]["raf"]["p99"] for r in rg),3)
        d["raf_over50"]=sum(r["telemetry"][phase]["raf"]["over50"] for r in rg)
    return d

def main(exe, profile, evidence, fixture):
    assert os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("GITHUB_REF")==BRANCH and os.environ.get("HWIGOAT_CI_ACTIVE_GUARD")=="1" and os.environ.get("HWIGOAT_CI_TOTAL_EGRESS_DENY")=="1"
    assets={"/":((fixture/"hwigoat-media-probe.html").read_bytes(),"text/html; charset=utf-8"),"/media/direct.mp4":((fixture/"hwigoat-direct.mp4").read_bytes(),"video/mp4"),"/media/direct.webm":((fixture/"hwigoat-direct.webm").read_bytes(),"video/webm")}
    record(gate="provenance",servo_sha=ab.digest(exe),fixtures={k:sha256(v[0]).hexdigest() for k,v in assets.items()},cpu_count=os.cpu_count(),same_binary=True,repeats=REPEATS,order=list(ORDER))
    win=ab.Windows();rows={name:[] for name in MODES}
    for n in range(REPEATS):
        for mode in ((i+n)%len(MODES) for i in ORDER):
            lane=MODES[mode]
            root=profile/f"{lane}-{n+1}";root.mkdir()
            ed=evidence/f"{lane}-{n+1}";ed.mkdir()
            os.environ["HWIGOAT_CI_RAW_BACKING_RELEASE"]=str(mode)
            try:
                row=ab.trial(win,"Servo",exe,root,assets,ed)
                log=(root/"stdout.log").read_text(encoding="utf-8",errors="replace")
                marker=f"HWIGOAT_MEDIA_RAW_BACKING_MODE={mode} immediate="+("true" if mode%3==1 else "false")
                cow="HWIGOAT_COW_VIDEO_SNAPSHOT="+("true" if mode>=3 else "false")
                assert marker in log and cow in log,"Raw backing or COW arm not confirmed"
                row["mode"]=mode;row["repeat"]=n+1
                row["native"]={k:counters(log,row["telemetry"][k]) for k in ("h264","vp9")}
                for k in ("h264","vp9"):
                    row["native"][k]["valid_handoff_workload"]=valid(row,k)
                rows[lane].append(row)
                record(gate="trial",lane=lane,**row)
                (ed/"native-telemetry.txt").write_text("\n".join(x for x in log.splitlines() if "HWIGOAT_GST_HANDOFF " in x or "HWIGOAT_WR_SUBMIT " in x or "HWIGOAT_MEDIA_RAW_BACKING_MODE=" in x or "HWIGOAT_COW_VIDEO_SNAPSHOT=" in x),encoding="utf-8")
            except Exception as e:
                record(gate="invalid",lane=lane,repeat=n+1,reason=f"{type(e).__name__}: {str(e)[:200]}")
            finally:
                os.environ.pop("HWIGOAT_CI_RAW_BACKING_RELEASE",None)
            time.sleep(2)
    choices={lane:[] for lane in MODES[1:]}
    for phase in ("h264","vp9"):
        out={lane:lane_summary(g,phase) for lane,g in rows.items()}
        baseline=out[MODES[0]]
        equivalent={}
        for lane,d in out.items():
            eq=(baseline["valid_handoff_trials"]==d["valid_handoff_trials"]==REPEATS and
                abs(d["pts_fps"]-baseline["pts_fps"])<=0.6 and abs(d["wr_submit_fps"]-baseline["wr_submit_fps"])<=0.6)
            equivalent[lane]=eq
            if not eq:
                for k in ("private_mib","cpu_cores","raf_p95_ms","raf_p99_ms","raf_over50"):
                    d.pop(k,None)
            elif lane!=MODES[0]:
                # Predeclared modest margin. No claim of statistical significance:
                # this is a reproducible acceptance screen, not a physical FPS test.
                nr=(d["raf_p95_ms"]<=baseline["raf_p95_ms"]*1.05 and
                    d["raf_p99_ms"]<=baseline["raf_p99_ms"]*1.05 and
                    d["raf_over50"]<=baseline["raf_over50"]+2 and
                    d["wr_wall_p99_ms"]<=baseline["wr_wall_p99_ms"]+2 and
                    d["wr_wall_over50"]<=baseline["wr_wall_over50"]+2)
                ram_pct=100*(d["private_mib"]/baseline["private_mib"]-1)
                cpu_pct=100*(d["cpu_cores"]/baseline["cpu_cores"]-1) if baseline["cpu_cores"]>0 else None
                d.update(raf_and_handoff_nonregression_screen=nr,ram_change_pct=round(ram_pct,2),
                    cpu_change_pct=round(cpu_pct,2) if cpu_pct is not None else None)
                choices[lane].append(nr and ram_pct<=-5 and cpu_pct is not None and cpu_pct<=5)
        record(gate="comparison",phase=phase,equivalent=equivalent,lanes=out,
               note="Distinct PTS and WR image submission are not physical screen presentation")
    record(gate="joint_screen",eligible=[lane for lane,tests in choices.items() if len(tests)==2 and all(tests)],
           note="5% RAM savings each codec, no >5% CPU increase and predeclared RAF/handoff nonregression screen; no significance claim")
    (evidence/"media-timing-ab.json").write_text(json.dumps(rows,indent=2),encoding="utf-8")
    assert all(len(g)==REPEATS for g in rows.values()),"Incomplete A/B trials"

if __name__=="__main__":main(*[Path(x).resolve(strict=True) for x in sys.argv[1:]])
