"""Reconstruct pinned public clients and run the offline legacy transport matrix."""
import argparse
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import tempfile
import io

REPO = Path(__file__).resolve().parents[1]
TEST = REPO / "legacy-wire" / "wire_test.go"
SNAPSHOT = REPO / "legacy-wire" / "stock-feed.json"
ANCHOR = "ca4eb58ff76f4893758b5427ddc0fd9b3c1438a3"
STOCK = (
    ("125d", "1.2.5d_pb", "bccf5ca1bbabceb379ae1fcf09ee6e1f437b4c34", "261209_1.2.6b", "125d"),
    ("126", "v261211_1.2.6", "a5b3e3dafab168698ae9e55a6ffc8bad7b37c0b0", "261211_1.2.6", "126_delivery"),
    ("126bridge", "261214_1.2.6", "580e2fc12976706493f5f6ca9c7f1b9c270e350c", "261214_1.2.6", None),
    ("127", "v1.2.7", ANCHOR, "1.2.7", None),
)

def git(*args):
    return subprocess.check_output(["git", "-C", str(REPO), *args])

def source(commit, output):
    output.mkdir()
    archive = git("archive", "--format=tar", commit)
    with tarfile.open(fileobj=io.BytesIO(archive)) as tf:
        tf.extractall(output, filter="data")

def ensure_same_stage_chain(history, stage):
    # The older tags lack the opt-in build driver. Their actual source ZIP and
    # every transformation through the target stage must match this driver.
    p = REPO / "opt-in" / "build.py"
    source_text = p.read_text(encoding="utf-8")
    phases = re.search(r"for stage in '([^']+)'.split\(\)", source_text).group(1).split()
    paths = ["hwigoat-source.zip"] + [
        f"ci/prepare_{phase}.py" for phase in phases[:phases.index(stage)+1]
    ]
    for path in paths:
        assert git("rev-parse", f"{history}:{path}") == git("rev-parse", f"{ANCHOR}:{path}"), path

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--generate-only", action="store_true")
    args = parser.parse_args()
    env = {
        "PATH": os.environ["PATH"], "HOME": os.environ.get("HOME", ""),
        "GO111MODULE": "off", "GOPROXY": "off", "GOSUMDB": "off",
        "GOTOOLCHAIN": "local", "CGO_ENABLED": "0",
    }
    for key in ("SYSTEMROOT", "TMP", "TEMP", "USERPROFILE", "LOCALAPPDATA"):
        if key in os.environ:
            env[key] = os.environ[key]
    # No GitHub token, Production/CI secrets or signing inputs inherited.
    with tempfile.TemporaryDirectory(prefix="hwigoat-legacy-wire-") as tmp:
        root = Path(tmp)
        for label, tag, commit, floor, stop in STOCK:
            assert git("rev-parse", f"refs/tags/{tag}^{{}}").decode().strip() == commit, tag
            if stop:
                ensure_same_stage_chain(commit, stop)
            src = root / (label + "-source")
            source(ANCHOR if stop else commit, src)
            work = root / label
            command = [os.sys.executable, "opt-in/build.py", str(work)]
            if stop:
                command.append(stop)
            subprocess.run(command, cwd=src, env=env, check=True)
            assert f'const deploymentID = "{floor}"' in (work / "setup.go").read_text(encoding="utf-8")
            print(f"Reconstructed {tag} ({commit[:7]}), wire floor {floor}", flush=True)
            if args.generate_only:
                continue
            # Satisfy Go's original //go:embed solely in the test output.
            # Not PE bytes and never launched; exercises exact updater functions.
            inert = b"NO EXECUTION: transport test fixture"
            (work / "prebuilt.exe").write_bytes(inert)
            if (work / "return.go").is_file():
                # The rollback helper is linked into the exact package but
                # this protocol-only test must not embed shipping binaries.
                for name in ("christmas.bin", "christmas-agent.bin"):
                    (work / name).write_bytes(inert)
            (work / "legacy_wire_test.go").write_bytes(TEST.read_bytes())
            shutil.copyfile(SNAPSHOT, work / "legacy-stock-feed.json")
            subprocess.run(["go", "test", "-v", "-count=1", "-run", "^TestLegacyWire", "."],
                           cwd=work, env=env, check=True)

if __name__ == "__main__":
    main()
