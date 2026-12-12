"""Fail closed on missing evidence or unmet 1.3.0 memory targets.
This checker never publishes, modifies the baseline or suppresses a failure.
"""
import json
from pathlib import Path
import statistics
import sys

BASELINE_SHA = "e08576a95f278864821f94a48a7a65a3bbafc6797b10b8bee892280a40713e21"
BASELINE_EXE = "739e1d9d9d3c9551209b0407773b4d479a82f33da15ef6403cd128b5fae24e53"
MIB = 1 << 20
TARGETS = {1: 1.0, 5: 0.9, 20: 0.9}

def evaluate(data):
    if (data.get("baseline_label") != "1.2.6" or
            data.get("baseline_installer_sha256") != BASELINE_SHA or
            data.get("binary_sha256", {}).get("webview2") != BASELINE_EXE):
        raise ValueError("Incorrect or unverified public baseline")
    if data.get("failures"):
        raise ValueError("Incomplete measurement: benchmark reported failed trials")
    results = data["results"]
    if len(results) != 18:
        raise ValueError("Expected 18 matched trials")
    lines = ["| Resident tabs | 1.2.6 Private MiB | CEF Private MiB | Change | Required | Verdict |",
             "| ---: | ---: | ---: | ---: | ---: | :--- |"]
    passed = True
    for count, ratio in TARGETS.items():
        medians = []
        for browser in ("webview2", "cef"):
            rows = [r for r in results if r["browser"] == browser and r["tabs"] == count]
            if sorted(r["trial"] for r in rows) != [1, 2, 3]:
                raise ValueError(f"Missing or duplicate {browser} trials for {count} tabs")
            samples = []
            for row in rows:
                values = row["private_bytes"]
                if len(values) != 6 or any(not isinstance(v, int) or isinstance(v, bool) or v <= 0 for v in values):
                    raise ValueError("Missing or invalid process-tree samples")
                samples.append(statistics.median(values))
            medians.append(statistics.median(samples))
        base, cef = medians
        ok = cef <= base * ratio
        passed &= ok
        lines.append(f"| {count} | {base/MIB:.1f} | {cef/MIB:.1f} | {(cef/base-1)*100:+.1f}% | {(ratio-1)*100:+.0f}% | {'PASS' if ok else 'FAIL'} |")
    return passed, "\n".join(lines)

def main():
    if len(sys.argv) != 2:
        raise SystemExit("usage: check_beta_memory.py samples.json")
    try:
        passed, report = evaluate(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))
        print(report)
        import os
        if os.environ.get("GITHUB_STEP_SUMMARY"):
            with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
                f.write("\n## 1.3.0 memory acceptance (synthetic pages only)\n\n" + report + "\n")
        return 0 if passed else 1
    except (ValueError, KeyError, TypeError, OSError) as exc:
        print(f"INVALID EVIDENCE: {exc}", file=sys.stderr)
        return 1

if __name__ == "__main__":
    raise SystemExit(main())
