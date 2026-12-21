"""Read-only release gate for already prepared assets; never signs or publishes."""
import argparse
import base64
import hashlib
import io
import json
import os
from pathlib import Path
import re
import stat
import struct
import time
import zipfile

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

ANCHOR = "3e91ad3eb28e20a9328cd6ec6ef3b784dbdf0d20647e88452c16c7954cdd073e"
STOCK_SETUP = "e08576a95f278864821f94a48a7a65a3bbafc6797b10b8bee892280a40713e21"
STOCK_BROWSER = "739e1d9d9d3c9551209b0407773b4d479a82f33da15ef6403cd128b5fae24e53"
STOCK_DESCRIPTOR = "f72da896964bfe8e4267222d19e130b69eacbf0599e821c200ee8905afcdfc7d"
STOCK_DESCRIPTOR_SIG = "3a6efe16caf402a2f66cee14360964a16d4a2eebe61d59b6ab63f92590b005c4"
CHANNEL = "next-webview2-win64-v1"
MANAGED = "1.3.1d"
WIRE = "1.2.8"  # Current staged source emits this provisional ID, not an approved public tag.
LIMIT = 32 << 20
MANAGED_DOMAIN = b"Hwigoat The Next WebView2 update v1\x00"
CONTROL_DOMAIN = b"Hwigoat The Next WebView2 channel policy v1\x00"
ZIP = f"Hwigoat-The-Next-{MANAGED}-Windows-x64.zip"
LEGACY = f"Hwigoat_Rust_Setup_v{WIRE}_x64.exe"
PE_NAMES = ("Managed-Setup.exe", "Managed-Browser.exe", "Legacy-Setup.exe",
            "Legacy-Browser.exe", "Historical-Setup.exe", "Historical-Browser.exe")
FIXED_PE = {
    "managed/bundle/dispatcher.exe": "Managed-Dispatcher.exe",
    "managed/bundle/worker.exe": "Managed-Worker.exe",
}


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def digest(b):
    return hashlib.sha256(b).hexdigest()


def indirect(st):
    return stat.S_ISLNK(st.st_mode) or getattr(st, "st_file_attributes", 0) & getattr(stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x400)


def plain_dir(path):
    path = Path(os.path.abspath(path))
    for p in [path, *path.parents]:
        st = p.lstat()
        require(stat.S_ISDIR(st.st_mode) and not indirect(st), f"unsafe directory: {p.name}")
    return path


def read_at(root, path, limit):
    p = root.joinpath(*path.split("/"))
    plain_dir(p.parent)
    st = p.lstat()
    require(stat.S_ISREG(st.st_mode) and not indirect(st) and 0 < st.st_size <= limit,
            f"unexpected file type or size: {path}")
    with p.open("rb") as stream:
        loaded = os.fstat(stream.fileno())
        require(os.path.samestat(st, loaded), f"file changed while opening: {path}")
        b = stream.read(limit + 1)
    require(len(b) == st.st_size, f"file changed while reading: {path}")
    return b


def only_fields(obj, fields, label):
    require(type(obj) is dict and list(obj) == fields, f"{label}: incorrect fields or order")
    return obj


def strict_b64(b, length):
    decoded = base64.b64decode(b, validate=True)
    require(len(decoded) == length and base64.b64encode(decoded) == b, "invalid canonical Base64")
    return decoded


def bare_json(raw):
    def distinct(pairs):
        obj = {}
        for k,v in pairs:
            require(k not in obj, "duplicate JSON field")
            obj[k]=v
        return obj
    return json.loads(raw,object_pairs_hook=distinct)


def signed(key, raw, sig, purpose=b"", canonical=False):
    key.verify(strict_b64(sig, 64), purpose + raw)
    if not canonical:
        return None
    parsed = bare_json(raw)
    require(json.dumps(parsed, separators=(",", ":"), ensure_ascii=True).encode() == raw,
            "manifest/policy is not canonical")
    return parsed


def cert_table(data):
    require(data[:2] == b"MZ" and len(data) >= 64, "not a Windows PE")
    p = struct.unpack_from("<I", data, 60)[0]
    require(p + 176 <= len(data) and data[p:p + 4] == b"PE\0\0", "invalid PE offset")
    require(struct.unpack_from("<H", data, p + 4)[0] == 0x8664, "not Windows x64 PE")
    require(struct.unpack_from("<H", data, p + 20)[0] >= 152
            and struct.unpack_from("<H", data, p + 24)[0] == 0x20B, "PE32+ optional header required")
    return struct.unpack_from("<II", data, p + 24 + 144)


def exact_stock_pair(original_setup):
    original_setup = Path(os.path.abspath(original_setup))
    b = read_at(plain_dir(original_setup.parent), original_setup.name, LIMIT)
    require(digest(b) == STOCK_SETUP, "historical setup differs from published hash")
    hits = []
    for m in re.finditer(b"MZ", b):
        start = m.start()
        try:
            p = start + struct.unpack_from("<I", b, start + 60)[0]
            if p + 176 > len(b) or b[p:p+4] != b"PE\0\0" or struct.unpack_from("<H",b,p+4)[0] != 0x8664:
                continue
            if struct.unpack_from("<H",b,p+24)[0] != 0x20B:
                continue
            n = struct.unpack_from("<H",b,p+6)[0]
            table = p+24+struct.unpack_from("<H",b,p+20)[0]
            if not 1 <= n <= 64 or table+40*n>len(b):
                continue
            cert = struct.unpack_from("<II",b,p+24+144)
            end = max([struct.unpack_from("<I",b,p+24+60)[0],sum(cert)]+[
                sum(struct.unpack_from("<II",b,table+40*j+16)) for j in range(n)
            ])
            if 0 < end <= len(b)-start:
                exact = b[start:start+end]
                if digest(exact) == STOCK_BROWSER:
                    hits.append(exact)
        except struct.error:
            continue
    require(len(hits) == 1, "exact pinned historical browser PE not found uniquely")
    return b, hits[0]


def stock_snapshot(original_setup):
    b, app = exact_stock_pair(original_setup)
    return {"setup_sha256":digest(b), "setup_size":len(b), "setup_certificate_table":cert_table(b),
            "browser_sha256":digest(app), "browser_size":len(app), "browser_certificate_table":cert_table(app)}


def check_local_inventory(root, expected_paths):
    paths = set()
    dirs = {parent.as_posix() for f in expected_paths for parent in Path(f).parents if parent != Path(".")}
    def collect(directory):
        for p in directory.iterdir():
            st = p.lstat()
            rel = p.relative_to(root).as_posix()
            require(not indirect(st), f"indirect local-only stage entry: {rel}")
            if stat.S_ISDIR(st.st_mode):
                require(rel in dirs, f"unexpected local-only stage directory: {rel}")
                collect(p)
            else:
                require(stat.S_ISREG(st.st_mode), f"unexpected local-only stage entry: {rel}")
                paths.add(rel)
    collect(root)
    require(paths == set(expected_paths), "local-only stage contains an unexpected or missing file")


def reject_embedded_stock(assets, historical_pair):
    for name, body in assets:
        require(not any(prior in body for prior in historical_pair), f"historical PE redistributed in {name}")


def archive_body(b):
    with zipfile.ZipFile(io.BytesIO(b)) as z:
        entries = z.infolist()
        require(len(entries) == 1, "managed ZIP must contain exactly one entry")
        f = entries[0]
        unix_type = stat.S_IFMT(f.external_attr >> 16) if f.create_system == 3 else 0
        require(f.filename == "hwigoat-rust.exe" and unix_type in (0, stat.S_IFREG) and
                not f.is_dir() and 2 <= f.file_size <= LIMIT and not f.flag_bits & 1 and
                f.compress_type in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED), "unexpected managed ZIP entry")
        with z.open(f) as stream:
            leaf = stream.read(f.file_size + 1)
        require(len(leaf) == f.file_size, "managed ZIP executable size mismatch")
    return leaf


def fixed_executables(reviewed, setup, successor, publisher):
    d = reviewed["managed/bundle/dispatcher.exe"]
    w = reviewed["managed/bundle/worker.exe"]
    d_pin, w_pin = digest(d).encode("ascii"), digest(w).encode("ascii")
    require(d_pin != w_pin and all(x != setup for x in (d, w)), "fixed entry and worker must be distinct binaries")
    require(d_pin in setup and w_pin in setup and w_pin in d and publisher in w, "reviewed fixed entry or worker has incorrect embedded pins")
    require(d in successor and w in successor, "legacy successor does not embed exact reviewed fixed entry and worker")
    return {name: reviewed[path] for path, name in FIXED_PE.items()}


def validate(root, snapshot, historical_reference=None, fixed_entry=False):
    local_only = historical_reference is not None
    require(not fixed_entry or local_only, "fixed-entry delivery requires local-only historical recovery")
    if local_only:
        historical_reference = Path(os.path.abspath(historical_reference))
        require(root not in historical_reference.parents and snapshot not in historical_reference.parents,
                "historical comparison reference must stay outside delivery and Authenticode snapshot")
        prior_setup, prior_app = exact_stock_pair(historical_reference)
    pk64 = read_at(root, "review/legacy-public-key.b64", 100).strip()
    public = strict_b64(pk64, 32)
    require(digest(public) == ANCHOR, "wrong deployed legacy Ed25519 public key fingerprint")
    key = Ed25519PublicKey.from_public_bytes(public)
    r = {}
    limits = {
        f"legacy/{LEGACY}": 128 << 20, "legacy/update.json": 8192, "legacy/update.sig": 1024,
        "managed/Hwigoat-Next-Setup.exe": LIMIT, f"managed/bundle/{ZIP}": LIMIT,
        "managed/bundle/next-webview2-update.json": 8192, "managed/bundle/next-webview2-update.sig": 88,
        "control/next-webview2-channel-policy.json": 2048, "control/next-webview2-channel-policy.sig": 88,
        "recovery/descriptor.txt": 8192, "recovery/descriptor.sig": 88,
        "recovery/Historical-Setup.exe": LIMIT, "recovery/Historical-Browser.exe": LIMIT,
        "review/Legacy-Browser.exe": LIMIT,
    }
    if fixed_entry:
        limits.update({path: LIMIT for path in FIXED_PE})
    if local_only:
        del limits["recovery/Historical-Setup.exe"], limits["recovery/Historical-Browser.exe"]
        check_local_inventory(root, set(limits) | {"review/legacy-public-key.b64", "review/windows-reviewed-bytes.json"})
    for path, maximum in limits.items():
        r[path] = read_at(root, path, maximum)
    reviewed = bare_json(read_at(root, "review/windows-reviewed-bytes.json", 12000))
    only_fields(reviewed, ["legacy_commit", "managed_commit", "windows_run_ids", "sha256"], "review evidence")
    for c in ("legacy_commit", "managed_commit"):
        require(re.fullmatch(r"[a-f0-9]{40}", reviewed[c]), "expected immutable 40-digit source commits")
    ids = reviewed["windows_run_ids"]
    require(type(ids) is list and len(ids) >= 2 and all(type(x) is int and x > 0 for x in ids), "missing Windows run references")
    expected = reviewed["sha256"]
    require(type(expected) is dict and set(expected) == set(r) | {"review/Managed-Browser.exe"}, "exact review digest inventory required")
    for path, data in r.items():
        require(digest(data) == expected[path], f"reviewed bytes differ: {path}")

    lraw, lsig, legacy = r["legacy/update.json"], r["legacy/update.sig"], r[f"legacy/{LEGACY}"]
    signed(key, lraw, lsig.strip())
    l = bare_json(lraw)
    require(type(l) is dict and set(l) == {"Version", "Size", "SHA256", "File"}, "legacy manifest shape mismatch")
    require(type(l["Size"]) is int and l == {"Version":WIRE,"Size":len(legacy),"SHA256":digest(legacy),"File":LEGACY}, "legacy wire receipt/size/hash mismatch")

    mraw = r["managed/bundle/next-webview2-update.json"]
    msig = r["managed/bundle/next-webview2-update.sig"]
    archive = r[f"managed/bundle/{ZIP}"]
    m = only_fields(signed(key,mraw,msig,MANAGED_DOMAIN,True),
                    ["channel","version","archive","size","sha256","required"], "managed manifest")
    require(type(m["size"]) is int and m["size"] == len(archive) and m["sha256"] == digest(archive) and
            m["version"] == MANAGED and m["channel"] == CHANNEL and m["archive"] == ZIP and
            type(m["required"]) is bool, "managed release tag/size/hash mismatch")

    pr = "control/next-webview2-channel-policy."
    p = only_fields(signed(key,r[pr+"json"],r[pr+"sig"],CONTROL_DOMAIN,True),
                    ["schema","channel","sequence","issued_at","expires_at","action","target","minimum_floor"], "publisher control")
    n = int(time.time())
    require(type(p["schema"]) is int and p["schema"] == 1 and p["channel"] == CHANNEL and
            all(type(p[f]) is int for f in ("sequence","issued_at","expires_at")) and
            0 < p["sequence"] < 2**64 and 0 < p["issued_at"] <= n < p["expires_at"] <= p["issued_at"] + 14*86400,
            "invalid/expired publisher control")
    eligible = {"1.3.1","1.3.1a","1.3.1b","1.3.1c"}
    require((p["action"] == "pause" and p["target"] == p["minimum_floor"] == "") or
            (p["action"] == "offer" and p["target"] == MANAGED and p["minimum_floor"] in eligible),
            "publisher control is not pause or an exact eligible managed offer")

    desc, old_sig = r["recovery/descriptor.txt"], r["recovery/descriptor.sig"]
    require(digest(desc) == STOCK_DESCRIPTOR and digest(old_sig) == STOCK_DESCRIPTOR_SIG, "legacy CEF recovery descriptor altered")
    signed(key, desc, old_sig)
    managed_runtime = archive_body(archive)
    require(digest(managed_runtime) == expected["review/Managed-Browser.exe"], "managed runtime differs from exact Windows-reviewed browser")
    setup = r["managed/Hwigoat-Next-Setup.exe"]
    legacy_app = r["review/Legacy-Browser.exe"]
    require(pk64 in setup and pk64 in legacy, "staged helper/installer lacks expected embedded public anchor")
    for inner in (setup, archive, mraw, msig, old_sig, legacy_app):
        require(inner in legacy, "legacy successor does not embed the exact reviewed bootstrap bytes")
    final = (setup, managed_runtime, legacy, legacy_app)
    if local_only:
        # Inspect each final PE plus the raw managed ZIP and its only decoded
        # member. The verified old bytes are never copied into the stage.
        pes = dict(zip(PE_NAMES[:4], final))
        if fixed_entry:
            pes.update(fixed_executables(r, setup, legacy, pk64))
        reject_embedded_stock([*pes.items(), (ZIP, archive)], (prior_setup, prior_app))
    else:
        prior_setup, prior_app = r["recovery/Historical-Setup.exe"], r["recovery/Historical-Browser.exe"]
        require(digest(prior_setup) == STOCK_SETUP and digest(prior_app) == STOCK_BROWSER, "exact stock rollback pins changed")
        require(prior_setup in legacy and prior_app in legacy, "historic embedded recovery differs")
        pes = dict(zip(PE_NAMES, (*final, prior_setup, prior_app)))
    missing = []
    for name,b in pes.items():
        off, size = cert_table(b)
        if not (off > 0 and size >= 8 and off + size <= len(b)):
            missing.append(name)
    require(not missing, "AUTHENTICODE historical recovery pins or final PE unsigned: " + ", ".join(missing))
    for name,b in pes.items():
        with (snapshot / name).open("xb") as out:
            out.write(b)
    return dict(scope="offline signed-stage inspection; not production authorization",
                layout="local-only" if local_only else "embedded",
                fixed_entry=fixed_entry,
                action=p["action"], legacy_wire=WIRE, managed_tag=MANAGED,
                key_fingerprint=ANCHOR, windows_reviews=ids,
                executable_sha256={name:digest(b) for name,b in pes.items()})


def local_recovery(root, expected_agent=STOCK_SETUP, expected_browser=STOCK_BROWSER):
    # Evidence only. This does not register, copy, restore or run an EXE.
    agent = "HwigoatRustSetup/update-agent-261211_1.2.6.exe"
    browser = "Programs/Hwigoat Rust/Hwigoat Rust.exe"
    def matches(path, expected):
        try:
            return digest(read_at(root, path, LIMIT)) == expected
        except (ValueError, OSError):
            return False
    a = matches(agent, expected_agent)
    exact = [name for name in (browser, browser + ".previous") if matches(name, expected_browser)]
    return {"agent_pin_present": a, "browser_pin_present": bool(exact),
            "local_recovery_inputs_present": a and bool(exact),
            "scope": "eligibility evidence only; local recovery is not installed or executed"}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="mode",required=True)
    p = sub.add_parser("stage")
    p.add_argument("stage")
    p.add_argument("snapshot")
    p.add_argument("--fixed-entry", action="store_true", help="require two reviewed fixed-entry assets and their Windows trust checks")
    p.add_argument("--historical-reference", help="verify local-only delivery with external exact original Windows Setup; never copied or executed")
    local = sub.add_parser("local-recovery")
    local.add_argument("local_app_data")
    stock = sub.add_parser("stock-snapshot")
    stock.add_argument("original_setup")
    args = ap.parse_args()
    if args.mode == "stock-snapshot":
        print(json.dumps(stock_snapshot(args.original_setup), sort_keys=True))
        return
    if args.mode == "local-recovery":
        print(json.dumps(local_recovery(plain_dir(args.local_app_data)), sort_keys=True))
        return
    stage = plain_dir(args.stage)
    snapshot = plain_dir(args.snapshot)
    require(stage != snapshot and snapshot not in stage.parents and stage not in snapshot.parents and
            not list(snapshot.iterdir()), "use a separate empty snapshot folder")
    print(json.dumps(validate(stage, snapshot, args.historical_reference, args.fixed_entry), sort_keys=True))


if __name__ == "__main__":
    main()
