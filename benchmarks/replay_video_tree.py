"""Replay every sample, retaining every live descendant regardless of role or size."""
import argparse
import json
from pathlib import Path
import statistics

from compare import MIB, descendants
from compare_video import summarize, validate


def replay(doc):
    for row in doc["trials"]:
        for i, sample in enumerate(row["samples"]):
            processes = sample["processes"]
            by_pid = {p["pid"]: p for p in processes}
            if len(by_pid) != len(processes) or sum(p["private_bytes"] for p in processes) != sample["private_bytes"]:
                raise ValueError("raw counters do not reconcile")

            def creation(pid, parent_start):
                start = by_pid[pid]["created_filetime_100ns"]
                if start < parent_start:
                    print(f"STALE child={pid} parent={by_pid[pid]['parent']} older_by_100ns={parent_start-start}")
                return start

            tree = {pid: (p["parent"], p["image"]) for pid, p in by_pid.items()}
            if set(tree) != descendants(tree, row["pid"], lambda *_: 1):
                raise ValueError("unrelated component in original raw snapshot")
            keep = descendants(tree, row["pid"], creation)
            if len(keep) != len(processes):
                live = [p for p in processes if p["pid"] in keep]
                before = sample["private_bytes"]
                sample["processes"] = live
                sample["private_bytes"] = sum(p["private_bytes"] for p in live)
                print(f"REPLAY {row['lane']} {row['codec']} #{row['repeat']} sample {i+1}: "
                      f"{len(processes)}->{len(live)} processes, "
                      f"{before/MIB:.2f}->{sample['private_bytes']/MIB:.2f} MiB")
        if "error" not in row:
            validate(row)

    lanes = list(dict.fromkeys(t["lane"] for t in doc["trials"]))
    for codec, digest in doc["streams"].items():
        for lane, value in summarize(doc["trials"], codec, digest, lanes).items():
            trials = [statistics.median(s["private_bytes"] / MIB for s in t["samples"])
                      for t in doc["trials"] if t["lane"] == lane and t["codec"] == codec]
            print(f"REPLAY {lane} {codec}: {value:.2f} MiB from {[round(v,2) for v in trials]}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("samples", type=Path)
    replay(json.loads(parser.parse_args().samples.read_text(encoding="utf-8")))
