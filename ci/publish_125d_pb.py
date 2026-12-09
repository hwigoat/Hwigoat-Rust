"""Publish the authorized 1.2.5d PB and its existing-client update lane."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

root, commit = Path(sys.argv[1]), sys.argv[2]
repo = os.environ["GITHUB_REPOSITORY"]
if (repo.lower() != "hwigoat/hwigoat-rust" or
    os.environ.get("GITHUB_REF") != "refs/heads/release/v1.2.5d-pb-authorized" or
    not re.fullmatch(r"[0-9a-f]{40}", commit)):
    raise SystemExit("Unauthorized repository, release branch, or commit")
key = Ed25519PublicKey.from_public_bytes(base64.b64decode(os.environ["UPDATE_PUBLIC_KEY"], validate=True))
title = "Hwigoat Rust 1.2.5d"
lanes = [
    ("v261209_1.2.6b", "261209_1.2.6b", root, title + " (자동 업데이트 호환용)", "release-notes/v1.2.5d-compat.md"),
    ("1.2.5d_pb", "1.2.5d_pb", root/"canonical", title, "release-notes/v1.2.5d.md"),
]

def run(*args):
    return subprocess.run(args, check=True, text=True, capture_output=True).stdout

def file_hash(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()

def inspect(directory, version):
    installer = f"Hwigoat_Rust_Setup_v{version}_x64.exe"
    assets = {name: directory/name for name in (installer, "update.json", "update.sig", "SHA256.txt", "Cargo.lock")}
    manifest = assets["update.json"].read_bytes()
    key.verify(base64.b64decode(assets["update.sig"].read_bytes(), validate=True), manifest)
    size, sha = assets[installer].stat().st_size, file_hash(assets[installer])
    if not 0 < size <= 128 * 1024 * 1024 or json.loads(manifest) != {
        "Version": version, "SHA256": sha, "Size": size, "File": installer
    }:
        raise SystemExit(f"Invalid signed manifest for {version}")
    if assets["SHA256.txt"].read_text().strip() != f"{sha}  {installer}":
        raise SystemExit(f"Incorrect installer checksum for {version}")
    return assets, sha

def require_absent(tag):
    for route in (f"releases/tags/{tag}", f"git/ref/tags/{tag}"):
        proc = subprocess.run(["gh","api",f"repos/{repo}/{route}","--include"],text=True,capture_output=True)
        lines = proc.stdout.splitlines()
        if not lines or not re.fullmatch(r"HTTP/\S+ 404(?: .*)?",lines[0]):
            raise SystemExit(f"Existing or inaccessible {route}; did not replace it")

bundles = [inspect(directory, version) for _, version, directory, _, _ in lanes]
if bundles[0][1] != bundles[1][1] or file_hash(bundles[0][0]["Cargo.lock"]) != file_hash(bundles[1][0]["Cargo.lock"]):
    raise SystemExit("The two signed lanes must install byte-identical code")
for tag, *_ in lanes:
    require_absent(tag)
for (tag, _, _, label, notes), (assets, _) in zip(lanes,bundles):
    run("gh","release","create",tag,*map(str,assets.values()),"--repo",repo,"--target",commit,
        "--title",label,"--prerelease","--latest=false","--draft","--notes-file",notes)
    draft = json.loads(run("gh","release","view",tag,"--repo",repo,"--json","tagName,targetCommitish,isDraft,isPrerelease,assets"))
    if (draft["tagName"] != tag or draft["targetCommitish"] != commit or not draft["isDraft"] or not draft["isPrerelease"] or
        {a["name"]:a["size"] for a in draft["assets"]} != {n:p.stat().st_size for n,p in assets.items()}):
        raise SystemExit(f"Unexpected draft metadata for {tag}; did not publish")
    print(f"Verified draft: {tag}",flush=True)

# The old installer needs a compatible signed manifest whose version exactly
# matches its installed ledger. This is not the public-facing version label.
for tag, *_ in lanes:
    run("gh","release","edit",tag,"--repo",repo,"--draft=false","--prerelease","--latest=false")
    print(f"Published beta release: {tag}",flush=True)

with tempfile.TemporaryDirectory() as temp:
    got = Path(temp)/"asset"
    for (tag, *_), (assets, _) in zip(lanes,bundles):
        ref = json.loads(run("gh","api",f"repos/{repo}/git/ref/tags/{tag}"))["object"]
        if ref["type"] != "commit" or ref["sha"] != commit:
            raise SystemExit(f"Published Git tag has an unexpected target: {tag}")
        for attempt in range(10):
            try:
                listing = json.loads(run("curl","-fsSL","--max-time","20",
                                          f"https://api.github.com/repos/{repo}/releases/tags/{tag}"))
                if (listing["tag_name"] != tag or listing["draft"] or not listing["prerelease"] or
                    {a["name"]:a["size"] for a in listing["assets"]} != {n:p.stat().st_size for n,p in assets.items()}):
                    raise ValueError("not visible yet")
                break
            except (ValueError, subprocess.CalledProcessError):
                if attempt==9:
                    raise
                time.sleep(5)
        for name, original in assets.items():
            run("curl","-fsSL","--retry","3","--max-time","45",f"https://github.com/{repo}/releases/download/{tag}/{name}","-o",str(got))
            if file_hash(got) != file_hash(original):
                raise SystemExit(f"Public asset byte mismatch: {tag}/{name}")
        print(f"Public signed bytes verified: {tag}",flush=True)
