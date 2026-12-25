"""Release gate: exact package ordinary WebView2 playback, same-run 1.3.1c A/B.

Only generated silent 720p30 patterns. No browser flags, remote media, user
profiles or production update use. Pin downloaded 1.3.1c to its known digest.
No quantitative comparison unless each codec/lane has all six valid frames
and three separate trials. Role labels use existing in-tree annotator.
"""
import ctypes as C
from ctypes import wintypes as W
from hashlib import sha256
import json
import os
from pathlib import Path
import statistics as S
import sys
import tempfile
import time

from compare import Windows, MIB
from compare_video import encode, serve, trial
from next132_playback import BASE, NEXT, baseline, record
from video_evidence import profile


def filetime(ft):
    return (ft.dwHighDateTime << 32) | ft.dwLowDateTime


class MeasuredWindows(Windows):
    def private_bytes(self, root, name, details=False):
        total, count, tree = super().private_bytes(root, name, details=True)
        for p in tree:
            handle = self.open(0x1000, False, p["pid"])
            if not handle:
                continue
            try:
                born, ended, kernel, user = (W.FILETIME() for _ in range(4))
                if (self.process_times(handle, C.byref(born), C.byref(ended),
                                       C.byref(kernel), C.byref(user))
                        and filetime(born) == p["created_filetime_100ns"]):
                    p.update(cpu_100ns=filetime(kernel) + filetime(user),
                             cpu_wall=time.perf_counter())
            finally:
                self.close(handle)
        return (total, count, tree) if details else (total, count)


def average_cpu_cores(row):
    # Process creation/exit within a window makes CPU delta incomplete.
    keys = lambda s: {(p["pid"], p["created_filetime_100ns"]):p for p in s["processes"]}
    first, last = keys(row["samples"][0]), keys(row["samples"][-1])
    if any(set(keys(s)) != set(first) for s in row["samples"]):
        return None
    result = {}
    for ident, p in first.items():
        q = last[ident]
        if "cpu_100ns" not in p or "cpu_100ns" not in q:
            return None
        dt = q["cpu_wall"] - p["cpu_wall"]
        if dt <= 0 or q["cpu_100ns"] < p["cpu_100ns"]:
            return None
        roles = p["role"]
        if roles != q["role"]:
            return None
        value = (q["cpu_100ns"] - p["cpu_100ns"]) / 1e7 / dt
        result[roles] = result.get(roles, 0) + value
    return result


def run(exe, output):
    output.mkdir(parents=True, exist_ok=True)
    evidence = output / "ab.jsonl"
    assert not evidence.exists()
    win = MeasuredWindows()
    cand_digest = sha256(exe.read_bytes()).hexdigest()
    summary = {}
    with tempfile.TemporaryDirectory(prefix="hwigoat-ab-", ignore_cleanup_errors=True) as tmp:
        root = Path(tmp)
        base = baseline(root)
        base_digest = sha256(base.read_bytes()).hexdigest()
        record(evidence, gate="sources", baseline_sha256=base_digest, candidate_sha256=cand_digest,
               logical_cpus=os.cpu_count(), resolution="1280x720", fps=30, muted=True)
        for codec in ("vp9", "h264"):
            stream = encode(root / ("stream-" + codec), codec)
            digest = sha256(stream).hexdigest()
            lanes = {"1.3.1c": [], "1.3.2-beta": []}
            errors = []
            for n in range(1,4):
                pair = [("1.3.1c",base,BASE),("1.3.2-beta",exe,NEXT)]
                if (n + (codec=="h264")) % 2 == 0:
                    pair.reverse()
                for lane,path,profile_dir in pair:
                    row = dict(codec=codec,lane=lane,repeat=n,samples=[],stream_sha256=digest)
                    directory = root / f"{codec}-{lane}-{n}"
                    directory.mkdir()
                    try:
                        with serve(stream,codec) as (url, events):
                            trial(win,path,directory,url,events,row,profile_dir=profile_dir)
                        row["cpu_cores"] = average_cpu_cores(row)
                        lanes[lane].append(row)
                        record(evidence,gate="trial",private_mib=S.median(s["private_bytes"] for s in row["samples"])/MIB,
                               working_set_mib=S.median(sum(p["working_set"] for p in s["processes"]) for s in row["samples"])/MIB,
                               **row)
                    except Exception as exc:
                        errors.append(f"{lane} #{n}: {type(exc).__name__}: {exc}")
                        record(evidence,gate="invalid-trial",reason=errors[-1],**row)
                    time.sleep(2)
            if errors or not all(len(group)==3 for group in lanes.values()):
                record(evidence,gate="codec-unmeasured",codec=codec,errors=errors)
                continue
            medians = {}
            for lane, group in lanes.items():
                private = S.median(S.median(s["private_bytes"] for s in row["samples"]) for row in group)/MIB
                working = S.median(S.median(sum(p["working_set"] for p in s["processes"])
                                         for s in row["samples"]) for row in group)/MIB
                cpu_available = all(r["cpu_cores"] is not None for r in group)
                cpu = S.median(sum(r["cpu_cores"].values()) for r in group) if cpu_available else None
                cpu_roles = {role:S.median(r["cpu_cores"].get(role,0) for r in group)
                             for role in sorted({role for r in group for role in r["cpu_cores"]})} if cpu_available else None
                medians[lane] = dict(private_mib=private, working_set_mib=working, private_roles_mib=profile(group),
                                     cpu_core_equivalents=cpu, cpu_roles_core_equivalents=cpu_roles,
                                     fps=[r["presented_fps"] for r in group],
                                     trial_private_mib=[S.median(s["private_bytes"] for s in row["samples"])/MIB for row in group])
            old, new = (medians[k]["private_mib"] for k in ("1.3.1c","1.3.2-beta"))
            summary[codec] = dict(lanes=medians, private_pct_change=(new/old-1)*100,stream_sha256=digest)
            record(evidence,gate="codec-valid",codec=codec,**summary[codec])
        assert sha256(base.read_bytes()).hexdigest() == base_digest
        assert sha256(exe.read_bytes()).hexdigest() == cand_digest
        (output/"summary.json").write_text(json.dumps(summary,indent=2),encoding="utf-8")
        assert len(summary)==2, "One or more codec comparisons incomplete"


if __name__ == "__main__":
    run(Path(sys.argv[1]).resolve(strict=True), Path(sys.argv[2]))
