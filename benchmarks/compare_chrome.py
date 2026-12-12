"""Same-binary HTML/native CEF A/B plus the pinned 1.2.6 baseline.
Only normal loopback pages; no tab release, security switch or publication.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import statistics as S
import subprocess
import sys

from compare import Fixture, Windows, MIB, run_trial, sha

BASELINE_EXE = "739e1d9d9d3c9551209b0407773b4d479a82f33da15ef6403cd128b5fae24e53"
LANES = ("webview2", "cef-html", "cef-native")
COUNTS = (1, 5, 20)
TARGET = {1: 1.0, 5: 0.9, 20: 0.9}


def summarize(rows):
    lines = [
        "# 1.3.0 native chrome memory experiment",
        "",
        "Same CEF executable, Rust DLL and Chromium runtime for both CEF modes. Exact published 1.2.6 executable; fresh profiles; alternating lane order; live document identities checked without tab reclaim.",
        "Six Private Bytes samples per trial, total application process tree. Median of three trial medians. Synthetic pages only; native UI feature parity and release approval are separate.",
        "",
        "| Tabs | Complete trials (1.2.6 / HTML / native) | 1.2.6 MiB | HTML MiB | Native MiB | Native vs HTML | Native vs 1.2.6 | Target |",
        "| ---: | :--- | ---: | ---: | ---: | ---: | ---: | :--- |",
    ]
    complete = True
    target_met = True
    for count in COUNTS:
        sets = [[r for r in rows if r["browser"] == lane and r["tabs"] == count] for lane in LANES]
        valid = all(sorted(r["trial"] for r in group) == [1, 2, 3] for group in sets)
        if not valid:
            lines.append(f"| {count} | {' / '.join(str(len(g)) for g in sets)} | — | — | — | — | — | INCOMPLETE |")
            complete = target_met = False
            continue
        for lane, group in zip(LANES, sets):
            for row in group:
                values = row["private_bytes"]
                if len(values) != 6 or any(type(v) is not int or v <= 0 for v in values):
                    raise ValueError("Invalid memory sample")
                if lane.startswith("cef-"):
                    if row.get("chrome_mode_verified") != lane[4:]:
                        raise ValueError("Wrong CEF UI path")
                    evidence = row["process_tree_samples"]
                    counts = row["process_counts"]
                    if len(evidence) != 6 or len(counts) != 6:
                        raise ValueError("Incomplete process evidence")
                    for total, n, sample in zip(values, counts, evidence):
                        if n != len(sample) or len({p["pid"] for p in sample}) != n or sum(p["private_bytes"] for p in sample) != total:
                            raise ValueError("Process tree does not reconcile to total")
        a, b, c = [S.median(S.median(r["private_bytes"]) for r in group)/MIB for group in sets]
        ok = c <= a * TARGET[count]
        target_met &= ok
        lines.append(f"| {count} | 3 / 3 / 3 | {a:.1f} | {b:.1f} | {c:.1f} | {(c/b-1)*100:+.1f}% | {(c/a-1)*100:+.1f}% | {'PASS' if ok else 'FAIL'} |")
    lines += ["", "## Startup and warm switching (milliseconds)", "",
              "| Lane | Startup median (1 tab) | Warm switch median (5 tabs) | Warm switch median (20 tabs) |",
              "| :--- | ---: | ---: | ---: |"]
    for lane in LANES:
        startup = [r["first_paint_ms"] for r in rows if r["browser"] == lane and r["tabs"] == 1]
        vals = [f"{S.median(startup):.0f}" if len(startup) == 3 else "not measured"]
        for count in (5, 20):
            group = [r for r in rows if r["browser"] == lane and r["tabs"] == count]
            pixels = [v for r in group for v in r["warm_pixels_ms"]]
            vals.append(f"{S.median(pixels):.0f}" if len(group) == 3 and len(pixels) == 3*count else "not measured")
        lines.append(f"| {lane} | {' | '.join(vals)} |")
    return complete, target_met, "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--rc", type=Path, required=True)
    parser.add_argument("--cef", type=Path, required=True)
    parser.add_argument("--scratch", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if os.name != "nt":
        parser.error("Windows desktop required")
    rc, cef = (p.resolve(strict=True) for p in (args.rc, args.cef))
    if sha(rc) != BASELINE_EXE:
        raise RuntimeError("Public 1.2.6 executable is not the pinned release")
    files = [cef, cef.parent/"HwigoatRustCef.dll", cef.parent/"libcef.dll"]
    hashes = {p.name: sha(p) for p in files}
    args.scratch.mkdir(parents=True, exist_ok=False)
    args.out.mkdir(parents=True, exist_ok=False)
    rows, errors = [], []
    with Fixture() as fixture:
        win = Windows()
        for count in COUNTS:
            for repeat in range(1, 4):
                offset = (repeat-1 + COUNTS.index(count)) % len(LANES)
                for lane in LANES[offset:] + LANES[:offset]:
                    try:
                        if lane == "webview2":
                            row = run_trial(win, fixture, rc, lane, repeat, count, args.scratch.resolve())
                        else:
                            row = run_trial(win, fixture, cef, "cef", repeat, count, args.scratch.resolve(), chrome_mode=lane[4:])
                        rows.append(row)
                        print(f"PASS {lane} {count} tabs #{repeat}: {S.median(row['private_bytes'])/MIB:.1f} MiB", flush=True)
                    except (OSError, RuntimeError, subprocess.SubprocessError) as exc:
                        errors.append(f"{lane} {count} tabs #{repeat}: {exc}")
                        print("UNMEASURED " + errors[-1], flush=True)
    if hashes != {p.name: sha(p) for p in files} or sha(rc) != BASELINE_EXE:
        errors.append("Browser binaries changed during comparison")
    for image in args.scratch.glob("*-desktop.png"):
        (args.out/image.name).write_bytes(image.read_bytes())
    complete, target_met, report = summarize(rows)
    if errors:
        report += "\n## Failed or invalid trials\n\n" + "\n".join("- "+e for e in errors) + "\n"
    (args.out/"samples.json").write_text(json.dumps({
        "results": rows, "failures": errors, "baseline_executable_sha256": BASELINE_EXE,
        "cef_binary_sha256": hashes, "source_commit": os.environ.get("GITHUB_SHA"),
        "complete": complete and not errors, "target_met": target_met and complete and not errors,
    }, indent=2), encoding="utf-8")
    (args.out/"report.md").write_text(report, encoding="utf-8")
    print(report, flush=True)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(report)
    return 0 if complete and target_met and not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
