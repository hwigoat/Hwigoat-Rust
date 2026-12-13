"""Build the complete, matching H.264-enabled CEF SDK on an approved Windows CI runner.

An explicit CI commit opts into the build. The build output is local to the
runner. A receipt records the input revision and output digest for review.
"""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import urllib.request

REV = "89004482e7003e635a6178275ac8c294c1512103"
TOOL_SHA256 = "94d3ddd1e0d35482132f45dc101a593c9371b6eb2d8ff4af6cfe2734d2e48c6a"
SOURCE = f"https://raw.githubusercontent.com/chromiumembedded/cef/{REV}/tools/automate/automate-git.py"
GN = "is_official_build=true proprietary_codecs=true ffmpeg_branding=Chrome symbol_level=0"
ARCHIVE = "cef_binary_158.0.7+g8900448+chromium-158.0.8127.108_windows64_minimal.tar.bz2"


def command(root):
    return [sys.executable, str(root / "automate-git.py"), f"--download-dir={root / 'work'}",
            "--branch=8127", f"--checkout={REV}", "--x64-build", "--no-debug-build",
            "--minimal-distrib-only", "--no-chromium-history", "--with-pgo-profiles"]


def check_args(source):
    for name, value in (("target_cpu", '"x64"'), ("is_official_build", "true"),
                        ("proprietary_codecs", "true"), ("ffmpeg_branding", '"Chrome"')):
        matches = re.findall(rf"(?m)^[ \t]*{name}[ \t]*=[ \t]*([^#\n]+)", source)
        if [x.strip() for x in matches] != [value]:
            raise ValueError(f"Wrong Release GN setting: {name}")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("output", type=Path, help="fresh empty path on a dedicated CI volume")
    ap.add_argument("--build", action="store_true", help="run on the verification CI runner")
    args = ap.parse_args()
    root = args.output.resolve()
    if not args.build:
        print(GN, subprocess.list2cmdline(command(root)), sep="\n")
        return
    if sys.platform != "win32" or os.environ.get("GITHUB_ACTIONS") != "true":
        ap.error("Windows Actions only")
    if root.exists() or not root.parent.is_dir() or " " in str(root):
        ap.error("requires a fresh, short path without spaces")
    free = shutil.disk_usage(root.parent).free
    if free < 100 * (1 << 30):
        ap.error("insufficient space for a Chromium checkout")
    root.mkdir()
    # The CEF builder recommends 200 GB. For a smaller hosted data volume,
    # compress the new CI tree only and build just the release configuration.
    if free < 200 * (1 << 30):
        print("Below CEF recommended space. Using NTFS compression on fresh build directory.")
        subprocess.run(["compact.exe", "/C", str(root)], check=True)
    with urllib.request.urlopen(SOURCE, timeout=60) as response:
        data = response.read(1024 * 1024)
    if hashlib.sha256(data).hexdigest() != TOOL_SHA256:
        raise SystemExit("unverified CEF automation script")
    (root / "automate-git.py").write_bytes(data)
    env = dict(os.environ, GN_DEFINES=GN, CEF_ARCHIVE_FORMAT="tar.bz2")
    if env.get("GYP_MSVS_VERSION") not in ("2022", "2026"):
        ap.error("missing Windows toolchain selection")
    subprocess.run(command(root), cwd=root, env=env, check=True)
    src = root / "work/chromium/src"
    revision = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=root / "work/cef",
                                       text=True).strip()
    if revision != REV:
        raise SystemExit("unexpected CEF revision")
    settings = (src / "out/Release_GN_x64/args.gn").read_text(encoding="utf-8")
    check_args(settings)
    sdk = src / "cef/binary_distrib" / ARCHIVE
    with sdk.open("rb") as f:
        digest = hashlib.file_digest(f, "sha256").hexdigest()
    receipt = dict(cef_revision=REV, sdk=sdk.name, sha256=digest, gn_args=settings,
                   run=os.environ["GITHUB_RUN_ID"], verified_playback=False)
    (root / "build-receipt.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    print(sdk, digest)


if __name__ == "__main__":
    main()
