"""Frozen Windows CEF developer bundle. Integrity record, not a signature."""
import hashlib
import json
from pathlib import Path
import re
import shutil
import stat
import sys
import zipfile

NAME = "Hwigoat-CEF-1.3.1d-UNSIGNED-DEV-Windows-x64.zip"
SOURCE = "a4a9c486dd94af4954083e99196dcfe1c0394429"
SDK_SHA = "023833365c59078555fc083642083dfdd047213bc91f2fbf54074089bfc3e9af"
NOTE = ("UNSIGNED DEVELOPMENT BUILD. Not an installer or automatic update.\n"
        "Standalone optional CEF preview; does not replace normal WebView2.\n"
        "Keep this directory intact and launch HwigoatRustCef.exe for isolated testing.\n"
        "Do not bypass Windows security warnings or use this as a daily browser.\n")
REQUIRED = {"HwigoatRustCef.exe", "HwigoatRustCef.dll", "HwigoatRustCef.exe.manifest",
            "libcef.dll", "chrome_elf.dll", "resources.pak", "icudtl.dat",
            "chrome_100_percent.pak", "chrome_200_percent.pak",
            "v8_context_snapshot.bin", "locales/en-US.pak", "archive.json",
            "CREDITS.html", "LICENSE.txt", "SOURCE.txt", "UNSIGNED-DEV.txt"}


def sha(stream):
    return hashlib.file_digest(stream, "sha256").hexdigest()


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def name_ok(name):
    return bool(re.fullmatch(r"(?:locales/)?[A-Za-z0-9_.-]+", name) and
                name.split("/")[-1] not in {".", ".."})


def inventory(root):
    result = {}
    for p in sorted(root.rglob("*")):
        mode = p.lstat()
        require(not p.is_symlink() and not getattr(mode, "st_file_attributes", 0) & 0x400,
                f"link or reparse point {p}")
        if stat.S_ISDIR(mode.st_mode):
            require(p.relative_to(root).as_posix() == "locales", f"unexpected directory {p}")
            continue
        rel = p.relative_to(root).as_posix()
        require(stat.S_ISREG(mode.st_mode) and name_ok(rel), f"unsupported member {rel}")
        with p.open("rb") as f:
            result[rel] = {"size": mode.st_size, "sha256": sha(f)}
    require(REQUIRED <= result.keys(), "required runtime or attribution file is missing")
    require(len({k.lower() for k in result}) == len(result), "case-colliding member names")
    require(all(i["size"] > 0 for i in result.values()), "empty file in bundle")
    cef = json.loads((root / "archive.json").read_bytes())
    require(cef["sha256"] == SDK_SHA and cef["cef"] == "158.0.7" and
            cef["chromium"] == "158.0.8127.108", "unexpected runtime provenance")
    require((root / "SOURCE.txt").read_bytes() == (SOURCE + "\n").encode("ascii")
            and (root / "UNSIGNED-DEV.txt").read_bytes() == NOTE.encode("ascii"),
            "source or unsigned development labeling changed")
    return result


def freeze(root, out):
    out.mkdir()
    for n, data in (("SOURCE.txt", SOURCE + "\n"), ("UNSIGNED-DEV.txt", NOTE)):
        with (root / n).open("xb") as f:
            f.write(data.encode("ascii"))
    files = inventory(root)
    path = out / NAME
    with zipfile.ZipFile(path, "x") as z:
        for name in sorted(files):
            item = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            item.create_system = 3
            item.external_attr = (stat.S_IFREG | 0o644) << 16
            item.compress_type = zipfile.ZIP_DEFLATED
            with z.open(item, "w") as dst, (root / name).open("rb") as src:
                shutil.copyfileobj(src, dst)
    with path.open("rb") as f:
        digest = sha(f)
    manifest = dict(channel="cef-unsigned-developer-only", source=SOURCE,
                    runtime="CEF 158.0.7 / Chromium 158.0.8127.108",
                    sdk_sha256=SDK_SHA, name=NAME, sha256=digest,
                    size=path.stat().st_size, files=files)
    (out / "CEF-DEV-PROVENANCE.json").write_bytes(
        (json.dumps(manifest, indent=2, sort_keys=True) + "\n").encode("ascii"))
    (out / "SHA256.txt").write_bytes(f"{digest}  {NAME}\n".encode("ascii"))


def verify(root, out, extract):
    path = out / NAME
    m = json.loads((out / "CEF-DEV-PROVENANCE.json").read_bytes())
    with path.open("rb") as f:
        digest = sha(f)
    require(m["name"] == NAME and m["source"] == SOURCE and m["sdk_sha256"] == SDK_SHA
            and m["channel"] == "cef-unsigned-developer-only" and m["sha256"] == digest
            and m["size"] == path.stat().st_size
            and (out / "SHA256.txt").read_bytes() == f"{digest}  {NAME}\n".encode("ascii"),
            "ZIP or provenance digest mismatch")
    if extract:
        root.mkdir()
    with zipfile.ZipFile(path) as z:
        entries = z.infolist()
        require(len(entries) == len(m["files"]) and
                {i.filename for i in entries} == m["files"].keys() and
                len({i.filename.lower() for i in entries}) == len(entries),
                "missing, extra, or duplicate ZIP members")
        for i in entries:
            name = i.filename
            expected = m["files"][name]
            require(name_ok(name) and stat.S_ISREG(i.external_attr >> 16)
                    and i.file_size == expected["size"], f"invalid member {name}")
            if extract:
                dest = root / name
                dest.parent.mkdir(parents=True, exist_ok=True)
                with z.open(i) as src, dest.open("xb") as dst:
                    shutil.copyfileobj(src, dst)
    require(inventory(root) == m["files"], "extracted file or provenance changed")
    print(f"Verified frozen ZIP {digest} size {m['size']} files {len(m['files'])} source {SOURCE}")


if __name__ == "__main__":
    mode, root, out, base = sys.argv[1:]
    require(base == SOURCE, "unverified source commit")
    root, out = Path(root), Path(out)
    if mode == "freeze":
        freeze(root, out)
    else:
        require(mode in {"verify", "recheck"}, "unrecognized command")
        verify(root, out, mode == "verify")
