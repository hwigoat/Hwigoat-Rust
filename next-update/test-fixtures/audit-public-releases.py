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

with fetch(api) as fp:
    raw = fp.read((4<<20)+1)
if len(raw) > 4<<20:
    raise ValueError("oversized official release list")
releases = json.loads(raw)
facts = []
with tempfile.TemporaryDirectory() as td:
    for rel in releases:
        tag = rel["tag_name"]
        assert re.fullmatch(r"[A-Za-z0-9_.-]{1,80}",tag), tag
        assert not rel["draft"], "unexpected draft in public list"
        row = dict(tag=tag, prerelease=rel["prerelease"], target=rel["target_commitish"], assets=[])
        for a in rel["assets"]:
            name = a["name"]
            assert re.fullmatch(r"[A-Za-z0-9_.-]{1,160}",name), name
            assert a["browser_download_url"] == f"{origin}{tag}/{name}", "unexpected asset origin"
            item = dict(name=name, size=a["size"], digest=a["digest"])
            if name.lower().endswith(".zip"):
                if not (0 < a["size"] <= 420*1024*1024 and re.fullmatch(r"sha256:[0-9a-f]{64}",a["digest"] or "")):
                    raise ValueError("unbounded or unpinned ZIP")
                archive = Path(td)/"historical.zip"
                with fetch(a["browser_download_url"]) as fp, archive.open("wb") as out:
                    remaining = a["size"]
                    while remaining:
                        b = fp.read(min(1<<20,remaining))
                        if not b: break
                        out.write(b)
                        remaining -= len(b)
                    assert remaining == 0 and fp.read(1) == b"", "size mismatch"
                with archive.open("rb") as fp:
                    assert "sha256:"+hashlib.file_digest(fp,"sha256").hexdigest() == a["digest"], "digest mismatch"
                with zipfile.ZipFile(archive) as z:
                    names = z.namelist()
                    item["member_count"] = len(names)
                    item["notable_members"] = [n for n in names if not n.endswith("/") and n.lower().endswith((".exe",".manifest","archive.json","version.json",".sig"))]
                archive.unlink()
            elif name.lower() in ("update.json","manifest.json","beta-update.json","cef-update.json"):
                if 0 < a["size"] <= 16384:
                    with fetch(a["browser_download_url"]) as fp:
                        qb = fp.read(16385)
                    if len(qb) != a["size"]:
                        raise ValueError("manifest size mismatch")
                    try:
                        item["metadata"] = json.loads(qb)
                    except ValueError:
                        item["metadata"] = "not JSON"
            row["assets"].append(item)
        facts.append(row)
        print(json.dumps(row, sort_keys=True),flush=True)
print("RELEASE_TOTAL",len(facts),
      "INSTALLER",sum(any(a["name"].lower().endswith(".exe") for a in r["assets"]) for r in facts),
      "ZIP",sum(any(a["name"].lower().endswith(".zip") for a in r["assets"]) for r in facts),
      "LINK_ONLY",sum(not r["assets"] for r in facts), flush=True)
