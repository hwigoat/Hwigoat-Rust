"""Build-time injection and bounded ordinary renderer diagnostic.

Only disposable Windows CI with synthetic loopback media. No user profile,
production binary, browser debugging flags, or stored frame sources. Both
application sources are commit-pinned, then instrumented identically at a
native Loaded event. Results are diagnostic builds, not public EXE A/B.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import statistics
import subprocess
import tempfile
import time

ROOT=Path(__file__).resolve().parents[1]

def prepare(before, after):
    assert os.environ.get("CI")=="true" and os.name=="nt"
    probe=(ROOT/"browser/tests/fixtures/renderer_attribution.rs").read_bytes()
    for tree in [before,after]:
        main=tree/"browser/src/main.rs"
        source=main.read_bytes()
        hook=b"Msg::Loaded(tab,u)=>{"
        assert source.count(hook)==1
        source=source.replace(hook,hook+b"renderer_probe::capture(&app.chrome,&u);")
        source+=b"\nmod renderer_probe;\n"
        main.write_bytes(source)
        (tree/"browser/src/renderer_probe.rs").write_bytes(probe)
    # Reuse the validated frame/sample harness; only add expected fixture
    # allowlist token to the child's isolated environment.
    src=(ROOT/"benchmarks/compare_video.py").read_bytes()
    hook=b'env["LOCALAPPDATA"] = str(directory)'
    assert src.count(hook)==1
    src=src.replace(hook,hook+b'\n    env["HWIGOAT_ATTRIBUTION_FIXTURE"] = url')
    (ROOT/"benchmarks/compare_video_probe.py").write_bytes(src)

def diagnostic(before,after,output):
    from compare import Windows, MIB
    from compare_video_probe import encode, serve, trial
    from next132_playback import BASE,NEXT
    output.mkdir(parents=True,exist_ok=False)
    results=[]
    win=Windows()
    with tempfile.TemporaryDirectory(prefix="renderer-attribution-",ignore_cleanup_errors=True) as tmp:
        root=Path(tmp)
        for codec in ("h264","vp9"):
            data=encode(root/("stream-"+codec),codec)
            pair=[("public-source",before,BASE),("integrated-source",after,NEXT)]
            if codec=="vp9": pair.reverse()
            for lane,exe,profile in pair:
                folder=root/f"{codec}-{lane}";folder.mkdir()
                row=dict(codec=codec,lane=lane,samples=[])
                try:
                    with serve(data,codec) as (url,events):
                        trial(win,exe,folder,url,events,row,profile_dir=profile)
                    assert len(row["samples"])==6
                    payload=json.loads((folder/"renderer-probe.json").read_text("utf-8"))
                    mapping=payload["renderers"]
                    assert len(mapping)==2 and all(x["unknown"]==0 for x in mapping), mapping
                    by={}
                    for x in mapping:
                        role="trusted" if x["trusted"] and not x["content"] else "content" if x["content"] and not x["trusted"] else "unresolved"
                        assert role!="unresolved" and role not in by
                        by[role]=x["pid"]
                    assert set(by)=={"trusted","content"} and by["trusted"]!=by["content"]
                    values={}
                    for role,pid in by.items():
                        entries=[]
                        for sample in row["samples"]:
                            matches=[p for p in sample["processes"] if p["pid"]==pid and p["role"]=="renderer"]
                            assert len(matches)==1
                            entries.append(matches[0])
                        assert len({e["created_filetime_100ns"] for e in entries})==1
                        values[role]=dict(pid=pid,private_mib=statistics.median(e["private_bytes"] for e in entries)/MIB,working_mib=statistics.median(e["working_set"] for e in entries)/MIB)
                    for sample in row["samples"]:
                        assert {p["pid"] for p in sample["processes"] if p["role"]=="renderer"}==set(by.values())
                    rec=dict(codec=codec,lane=lane,source_sha256=hashlib.sha256(exe.read_bytes()).hexdigest(),stream_sha256=hashlib.sha256(data).hexdigest(),fps=row["presented_fps"],new_dropped=row["samples"][-1]["dropped"]-row["samples"][0]["dropped"],renderers=values,frames=mapping,status="attributed")
                except Exception as exc:
                    # Never output raw frame origins or arbitrary exception details.
                    rec=dict(codec=codec,lane=lane,status="unmeasured",error_type=type(exc).__name__)
                    marker=folder/"renderer-probe.json"
                    if marker.exists():
                        try:
                            data0=json.loads(marker.read_text("utf-8"))
                            rec["probe"]=data0
                        except ValueError:
                            rec["probe"]="empty-or-incomplete"
                print("ATTRIBUTION",json.dumps(rec),flush=True)
                results.append(rec)
                time.sleep(2)
    (output/"renderer-map.json").write_text(json.dumps(results,indent=2),encoding="utf-8")
    assert len(results)==4 and all(r["status"]=="attributed" for r in results),"One or more mappings incomplete; no causal conclusions"

if __name__=="__main__":
    p=argparse.ArgumentParser()
    p.add_argument("mode",choices=["prepare","diagnostic"])
    p.add_argument("before",type=Path)
    p.add_argument("after",type=Path)
    p.add_argument("output",type=Path,nargs="?")
    args=p.parse_args()
    if args.mode=="prepare":
        prepare(args.before.resolve(),args.after.resolve())
    else:
        diagnostic(args.before.resolve(strict=True),args.after.resolve(strict=True),args.output)
