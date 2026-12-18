"""Capture official release inventory. Do not run packages or publish anything."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import tempfile
import urllib.request as url
import zipfile

repo = "hwigoat/Hwigoat-Rust"
api = f"https://api.github.com/repos/{repo}/releases?per_page=100"
origin = f"https://github.com/{repo}/releases/download/"
allowed = {"github.com", "api.github.com", "release-assets.githubusercontent.com",
           "objects.githubusercontent.com", "github-releases.githubusercontent.com"}
from urllib.parse import urlsplit

class RestrictedRedirect(url.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        uri = urlsplit(newurl)
        if uri.scheme != "https" or uri.hostname not in allowed or uri.username or uri.password or uri.port not in (None, 443):
            raise ValueError("unapproved release redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)

opener = url.build_opener(RestrictedRedirect)
def fetch(uri):
    return opener.open(url.Request(uri, headers={"User-Agent":"Hwigoat-Release-ReadOnly-Audit"}), timeout=120)

import base64
import subprocess

with fetch(api) as fp:
    raw = fp.read((4<<20)+1)
assert len(raw) <= 4<<20
releases = json.loads(raw)
key_cache = set()
records = []
for rel in releases:
    tag = rel["tag_name"]
    assert re.fullmatch(r"[A-Za-z0-9_.-]{1,80}",tag)
    assets = {a["name"]:a for a in rel["assets"]}
    exes = [name for name in assets if name.lower().endswith(".exe")]
    if not exes:
        continue
    if len(exes) != 1:
        raise RuntimeError(f"expected one installer for {tag}")
    exe_path = exes[0]
    def exact(name, cap):
        a = assets[name]
        assert re.fullmatch(r"[A-Za-z0-9_.-]{1,160}",name)
        assert a["browser_download_url"] == f"{origin}{tag}/{name}"
        assert 0 < a["size"] <= cap
        with fetch(a["browser_download_url"]) as fp:
            b = fp.read(a["size"]+1)
        assert len(b) == a["size"]
        if a["digest"]:
            assert a["digest"] == "sha256:"+hashlib.sha256(b).hexdigest()
        return b
    m = exact("update.json",8192)
    sig = base64.b64decode(exact("update.sig",1024).strip(),validate=True)
    exe = exact(exe_path,128<<20)
    meta = json.loads(m)
    assert len(sig)==64 and exe[:2]==b"MZ"
    assert meta["File"] == exe_path and meta["Size"] == len(exe) and meta["SHA256"] == hashlib.sha256(exe).hexdigest()
    # Go/Windows inputs embed only a PUBLIC Ed25519 trust anchor. Never extract,
    # access, or log secrets. Trial verification identifies the one key that
    # actually authenticates that official release, rather than trusting arbitrary
    # Base64 strings. Neither installer nor downloaded content is executed.
    cached = [k for k in key_cache if base64.b64encode(k) in exe]
    possible = set()
    with tempfile.TemporaryDirectory() as t:
        root = Path(t)
        (root/"message").write_bytes(m)
        (root/"signature").write_bytes(sig)
        def verifies(k):
            p = root/"public.der"
            p.write_bytes(bytes.fromhex("302a300506032b6570032100")+k)
            return subprocess.run(["openssl","pkeyutl","-verify","-pubin","-keyform","DER","-inkey",str(p),
                                   "-rawin","-in",str(root/"message"),"-sigfile",str(root/"signature")],
                stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=8).returncode == 0
        good = {k for k in cached if verifies(k)}
        if not good:
            for candidate in set(re.findall(rb"[A-Za-z0-9+/]{43}=",exe)):
                try:
                    key = base64.b64decode(candidate,validate=True)
                except ValueError:
                    continue
                if len(key)==32 and base64.b64encode(key)==candidate:
                    possible.add(key)
            assert len(possible) <= 5000, "key candidate set not bounded"
            good = {k for k in possible if verifies(k)}
    if len(good)!=1:
        raise RuntimeError(f"could not uniquely prove embedded key for {tag}: {len(good)}")
    k = good.pop()
    key_cache.add(k)
    fingerprint=hashlib.sha256(k).hexdigest()
    row=[tag, rel["prerelease"], meta["Version"], fingerprint]
    records.append(row)
    print("KEY-PROOF",json.dumps(row),flush=True)
print("KEY-CONTINUITY",len(records),"releases",len(key_cache),"unique trust anchors",flush=True)
