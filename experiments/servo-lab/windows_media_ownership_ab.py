"""Native same-binary raw frame ownership A/B, exclusively on guarded Windows CI."""
import json, os, re, statistics as S, sys, time
from pathlib import Path
from hashlib import sha256
import windows_engine_ab as ab

BRANCH="refs/heads/verify/dec28-servo-video-opt"
HANDOFF=re.compile(r"HWIGOAT_GST_HANDOFF player=(\d+) wall_ms=(\d+) pts_ns=(\d+) width=(\d+) height=(\d+) convert_us=(\d+) total_us=(\d+)")
SUBMIT=re.compile(r"HWIGOAT_WR_SUBMIT wall_ms=(\d+) width=(\d+) height=(\d+)")

def record(**r):
    print("MEDIA_OWNERSHIP_RESULT "+json.dumps(r,ensure_ascii=True),flush=True)

def counters(log, phase):
    start,end=phase["wall_start_ms"]+100,phase["wall_end_ms"]-100
    seconds=(end-start)/1000
    frames=[tuple(map(int,m.groups())) for m in HANDOFF.finditer(log)]
    frames=[f for f in frames if start<=f[1]<=end and f[3:5]==(2560,1440)]
    submissions=[tuple(map(int,m.groups())) for m in SUBMIT.finditer(log)]
    submissions=[f for f in submissions if start<=f[0]<=end and f[1:]==(2560,1440)]
    pts=sorted({f[2] for f in frames})
    def p95(vals):
        vals=sorted(vals)
        return vals[max(0,(95*len(vals)+99)//100-1)] if vals else None
    gaps=[(b-a)/1e6 for a,b in zip(pts,pts[1:])]
    return {"duration_s":seconds,"handoffs":len(frames),"players":len({f[0] for f in frames}),
        "distinct_pts":len(pts),"pts_fps":len(pts)/seconds if seconds>0 else 0,
        "pts_gap_max_ms":max(gaps) if gaps else None,"pts_gap_p95_ms":p95(gaps),
        "wr_submissions":len(submissions),"wr_submit_fps":len(submissions)/seconds if seconds>0 else 0,
        "convert_p95_us":p95([f[5] for f in frames]),"handoff_p95_us":p95([f[6] for f in frames])}

def valid(row,phase):
    v=row["telemetry"][phase];c=row["native"][phase]
    return bool(row["raster"] and not row["telemetry"]["assayError"] and ab.video_valid(v) and
                c["players"]==1 and 28.5<=c["pts_fps"]<=31.5 and
                28.5<=c["wr_submit_fps"]<=31.5 and
                c["pts_gap_max_ms"] is not None and c["pts_gap_max_ms"]<=70 and
                row["resources"][phase] and row["resources"][phase]["cpu_cores"] is not None)

def main(exe, profile, evidence, fixture):
    assert os.environ.get("GITHUB_ACTIONS")=="true" and os.environ.get("GITHUB_REF")==BRANCH and os.environ.get("HWIGOAT_CI_ACTIVE_GUARD")=="1" and os.environ.get("HWIGOAT_CI_TOTAL_EGRESS_DENY")=="1"
    assets={"/":((fixture/"hwigoat-media-probe.html").read_bytes(),"text/html; charset=utf-8"),"/media/direct.mp4":((fixture/"hwigoat-direct.mp4").read_bytes(),"video/mp4"),"/media/direct.webm":((fixture/"hwigoat-direct.webm").read_bytes(),"video/webm")}
    record(gate="provenance",servo_sha=ab.digest(exe),fixtures={k:sha256(v[0]).hexdigest() for k,v in assets.items()},cpu_count=os.cpu_count(),same_binary=True)
    win=ab.Windows();rows={"retain_mapping":[],"release_mapping":[]}
    for n in range(1,4):
        for lane in (rows if n%2 else reversed(rows)):
            root=profile/f"{lane}-{n}";root.mkdir()
            ed=evidence/f"{lane}-{n}";ed.mkdir()
            os.environ["HWIGOAT_CI_RAW_BACKING_RELEASE"]="1" if lane=="release_mapping" else "0"
            try:
                row=ab.trial(win,"Servo",exe,root,assets,ed)
                log=(root/"stdout.log").read_text(encoding="utf-8",errors="replace")
                expected="true" if lane=="release_mapping" else "false"
                assert "HWIGOAT_MEDIA_RAW_BACKING_RELEASE="+expected in log,"Raw backing arm not confirmed"
                row["native"]={k:counters(log,row["telemetry"][k]) for k in ("h264","vp9")}
                for k in ("h264","vp9"):
                    row["native"][k]["valid_handoff_workload"]=valid(row,k)
                rows[lane].append(row)
                record(gate="trial",lane=lane,repeat=n,**row)
                (ed/"native-telemetry.txt").write_text("\n".join(x for x in log.splitlines() if "HWIGOAT_GST_HANDOFF " in x or "HWIGOAT_WR_SUBMIT " in x),encoding="utf-8")
            except Exception as e:
                record(gate="invalid",lane=lane,repeat=n,reason=f"{type(e).__name__}: {str(e)[:200]}")
            finally:
                os.environ.pop("HWIGOAT_CI_RAW_BACKING_RELEASE",None)
            time.sleep(2)
    for phase in ("h264","vp9"):
        complete=all(len(g)==3 and all(valid(r,phase) for r in g) for g in rows.values())
        out={}
        for lane,g in rows.items():
            rg=[r for r in g if valid(r,phase)]
            d={"trials":len(g),"valid_handoff_trials":len(rg)}
            if rg:
                for k in ("pts_fps","wr_submit_fps","convert_p95_us","handoff_p95_us"):
                    d[k]=round(S.median(r["native"][phase][k] for r in rg),3)
            if complete:
                d["private_mib"]=round(S.median(r["resources"][phase]["private_mib"] for r in rg),3)
                d["cpu_cores"]=round(S.median(r["resources"][phase]["cpu_cores"] for r in rg),3)
                d["raf_p95_ms"]=round(S.median(r["telemetry"][phase]["raf"]["p95"] for r in rg),3)
                d["raf_over50"]=sum(r["telemetry"][phase]["raf"]["over50"] for r in rg)
            out[lane]=d
        equivalent=complete and abs(out["retain_mapping"]["pts_fps"]-out["release_mapping"]["pts_fps"])<=0.6 and abs(out["retain_mapping"]["wr_submit_fps"]-out["release_mapping"]["wr_submit_fps"])<=0.6
        if not equivalent:
            for d in out.values():
                for k in ("private_mib","cpu_cores","raf_p95_ms","raf_over50"):
                    d.pop(k,None)
        record(gate="comparison",phase=phase,equivalent=equivalent,lanes=out,
               note="PTS-tagged appsink/renderer handoffs and WebRender image submission are not physical screen presentation")
    (evidence/"media-ownership-ab.json").write_text(json.dumps(rows,indent=2),encoding="utf-8")
    assert all(len(g)==3 for g in rows.values()),"Incomplete A/B trials"

if __name__=="__main__":main(*[Path(x).resolve(strict=True) for x in sys.argv[1:]])
