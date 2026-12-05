"""Fail-closed publication of a signed and tested 1.2.x RC. Never replace assets."""
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

def gh(*args):
    return subprocess.check_output(["gh", *args], text=True, encoding="utf-8")

def api(endpoint):
    return json.loads(gh("api", endpoint))

def releases(repo):
    return [r for page in json.loads(gh("api", "--paginate", "--slurp",
             f"repos/{repo}/releases?per_page=100")) for r in page]

def sha(p):
    with p.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()

def verify_package(version, dist, expected_key):
    exe = f"Hwigoat_Rust_Setup_v{version}_x64.exe"
    names = [exe, "SHA256.txt", "Cargo.lock", "update.json", "update.sig"]
    for name in names:
        p = dist / name
        if not p.is_file() or p.is_symlink() or p.stat().st_size <= 0:
            raise RuntimeError(f"Missing or invalid asset: {name}")
    public = base64.b64decode(expected_key.strip(), validate=True)
    if (dist / "update-public-key.txt").read_text().strip() != expected_key.strip():
        raise RuntimeError("Build signing-key mismatch")
    data = (dist / "update.json").read_bytes()
    sig = base64.b64decode((dist / "update.sig").read_bytes().strip(), validate=True)
    if len(data) > 8192 or len(sig) != 64:
        raise RuntimeError("Invalid manifest or signature size")
    Ed25519PublicKey.from_public_bytes(public).verify(sig, data)
    payload = json.loads(data)
    digest = sha(dist / exe)
    size = (dist / exe).stat().st_size
    if not 0 < size <= 128 * 1024 * 1024 or payload != {
        "Version": version, "SHA256": digest, "Size": size, "File": exe
    }:
        raise RuntimeError("Signed manifest does not match installer")
    # Windows packaging writes a hash and a filename, not an arbitrary path.
    if (dist / "SHA256.txt").read_text(encoding="ascii").split() != [digest, exe]:
        raise RuntimeError("Installer checksum mismatch")
    return {name: ((dist / name).stat().st_size, "sha256:" + sha(dist / name))
            for name in names}

def assert_tag_target(tag, commit):
    ref = f"refs/tags/{tag}"
    output = subprocess.check_output(
        ["git", "ls-remote", "--tags", "origin", ref, ref + "^{}"],
        text=True, encoding="utf-8")
    refs = {r: h for h, r in (line.split() for line in output.splitlines() if line)}
    if refs and refs.get(ref + "^{}", refs.get(ref)) != commit:
        raise RuntimeError("Tag already points to a different commit")

def release_assets(r, expected, tag, commit):
    if r["tag_name"] != tag or r["target_commitish"] != commit or not r["prerelease"]:
        raise RuntimeError("Draft identity or RC flag mismatch")
    assets = r["assets"]
    if len(assets) != len(expected) or {a["name"] for a in assets} != set(expected):
        raise RuntimeError("Draft asset list mismatch")
    for a in assets:
        if a.get("state") != "uploaded" or (a["size"], a.get("digest")) != expected[a["name"]]:
            raise RuntimeError("Uploaded asset verification failed: " + a["name"])

def main():
    version, commit, root = sys.argv[1:4]
    existing_only = len(sys.argv) == 5 and sys.argv[4] == "--existing-only"
    if not re.fullmatch(r"1\.2\.(0|[1-9][0-9]*)", version):
        raise RuntimeError("Automatic publication is restricted to 1.2.x RCs")
    if not re.fullmatch(r"[0-9a-f]{40}", commit):
        raise RuntimeError("Expected exact source commit")
    repo = os.environ["REPO"]
    tag = "v" + version
    dist = Path(root)
    notes = Path("release-notes") / (tag + ".md")
    if not notes.is_file() or not notes.stat().st_size:
        raise RuntimeError("Release notes missing")
    all_releases = releases(repo)
    matches = [r for r in all_releases if r["tag_name"] == tag]
    if len(matches) > 1:
        raise RuntimeError("Duplicate release identity")
    r = matches[0] if matches else None
    if r and not r["draft"]:
        print("Already published; all existing assets left untouched.")
        return
    # Do not introduce an older RC after a higher version was published.
    v = tuple(map(int, version.split(".")))
    for item in all_releases:
        other = re.fullmatch(r"v([0-9]+)\.([0-9]+)\.([0-9]+)", item["tag_name"])
        if other and not item["draft"] and tuple(map(int, other.groups())) > v:
            raise RuntimeError("A newer release is already public")
    expected = verify_package(version, dist, os.environ["UPDATE_PUBLIC_KEY"])
    assert_tag_target(tag, commit)
    if not r:
        if existing_only:
            raise RuntimeError("Expected verified transition draft not found")
        gh("release", "create", tag, *[str(dist / name) for name in expected],
           "--repo", repo, "--target", commit, "--title", f"Hwigoat Rust {version} | Release Candidate",
           "--draft", "--prerelease", "--latest=false", "--notes-file", str(notes))
        matches = [r for r in releases(repo) if r["tag_name"] == tag]
        if len(matches) != 1:
            raise RuntimeError("Could not uniquely identify created draft")
        r = matches[0]
    # Check the actual uploaded assets (GitHub's SHA-256 digests), not merely
    # the local installer. A conflicting existing draft is never overwritten.
    endpoint = f"repos/{repo}/releases/{r['id']}"
    r = api(endpoint)
    release_assets(r, expected, tag, commit)
    if not r["draft"]:
        print("Already published; no changes made.")
        return
    assert_tag_target(tag, commit)
    published = json.loads(gh("api", "--method", "PATCH", endpoint,
                             "-F", "draft=false", "-F", "prerelease=true",
                             "-f", "make_latest=false"))
    if published.get("draft") or not published.get("prerelease"):
        raise RuntimeError("Publication result not confirmed")
    release_assets(published, expected, tag, commit)
    print("Published verified RC:", published["html_url"])

if __name__ == "__main__":
    main()
