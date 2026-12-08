"""Publish only the exact rehearsed 1.2.5C signed assets."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

root, commit = Path(sys.argv[1]), sys.argv[2]
repo = os.environ["GITHUB_REPOSITORY"]
if repo.lower() != "hwigoat/hwigoat-rust" or not re.fullmatch(r"[0-9a-f]{40}", commit):
    raise SystemExit("Unexpected repository or source commit")

version = "261208_1.2.6b"
tag = "v" + version
name = f"Hwigoat_Rust_Setup_v{version}_x64.exe"
assets = [name, "update.json", "update.sig", "SHA256.txt", "Cargo.lock"]
paths = {x: root/x for x in assets}
def run(*args):
    return subprocess.run(args, check=True, text=True, capture_output=True).stdout

meta = paths["update.json"].read_bytes()
signature = base64.b64decode(paths["update.sig"].read_bytes(), validate=True)
key = Ed25519PublicKey.from_public_bytes(base64.b64decode(os.environ["UPDATE_PUBLIC_KEY"], validate=True))
key.verify(signature, meta)
data = paths[name].read_bytes()
sha = hashlib.sha256(data).hexdigest()
if json.loads(meta) != {"Version": version, "SHA256": sha, "Size": len(data), "File": name}:
    raise SystemExit("Signed package differs from publication input")
if paths["SHA256.txt"].read_text().strip() != f"{sha}  {name}":
    raise SystemExit("Checksum mismatch")
if not 0 < len(data) <= 128 * 1024 * 1024:
    raise SystemExit("Invalid package size")

# Preserve existing live releases and any user-owned tag or draft. The
# REST lookups only permit a definitive 404 for both resources.
for route in (f"releases/tags/{tag}",f"git/ref/tags/{tag}"):
    r = subprocess.run(["gh","api",f"repos/{repo}/{route}","--include"], text=True, capture_output=True)
    lines = r.stdout.splitlines()
    if not lines or not re.fullmatch(r"HTTP/\S+ 404(?: .*)?", lines[0]):
        raise SystemExit(f"Could not establish that {route} is absent; nothing published")
run("gh", "release", "create", tag, *map(str,paths.values()),
    "--repo",repo,"--target",commit,"--title","Hwigoat Rust 1.2.5C",
    "--prerelease","--draft","--notes-file","release-notes/v1.2.5C.md")
release = json.loads(run("gh","release","view",tag,"--repo",repo,"--json","name,tagName,isDraft,isPrerelease,assets"))
if (not release["isDraft"] or not release["isPrerelease"] or release["tagName"]!=tag or
    {asset["name"]: asset["size"] for asset in release["assets"]} !=
    {asset: paths[asset].stat().st_size for asset in assets}):
    raise SystemExit("Draft asset inventory differs; refusing publication")
run("gh", "release", "edit", tag, "--repo",repo,"--draft=false","--prerelease")
print(f"Public release created: {tag}, title Hwigoat Rust 1.2.5C")
