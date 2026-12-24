"""Inspect the exact fixed-entry manual package; never signs, executes, or publishes."""
import argparse
import json
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from validate_stage import (
    ANCHOR, CHANNEL, LIMIT, MANAGED, MANAGED_DOMAIN, ZIP, archive_body,
    cert_table, check_local_inventory, digest, only_fields, plain_dir, read_at,
    require, signed, strict_b64,
)

SETUP = "Hwigoat-Next-Setup.exe"
WORKER = "bundle/worker.exe"
DISPATCHER = "bundle/dispatcher.exe"
ARCHIVE = "bundle/" + ZIP
MANIFEST = "bundle/next-webview2-update.json"
SIGNATURE = "bundle/next-webview2-update.sig"
LIMITS = {SETUP: LIMIT, WORKER: LIMIT, DISPATCHER: LIMIT, ARCHIVE: LIMIT,
          MANIFEST: 8192, SIGNATURE: 88}


def inspect_package(root, public):
    """The caller supplies a public anchor. The CLI also enforces the deployed fingerprint."""
    check_local_inventory(root, set(LIMITS))
    data = {p: read_at(root, p, n) for p, n in LIMITS.items()}
    pk = strict_b64(public, 32)
    key = Ed25519PublicKey.from_public_bytes(pk)
    meta = only_fields(signed(key, data[MANIFEST], data[SIGNATURE],
                              MANAGED_DOMAIN, True),
                       ["channel", "version", "archive", "size", "sha256", "required"],
                       "managed manual manifest")
    archive = data[ARCHIVE]
    require(meta["channel"] == CHANNEL and meta["version"] == MANAGED
            and meta["archive"] == ZIP and type(meta["size"]) is int
            and meta["size"] == len(archive) and meta["sha256"] == digest(archive)
            and type(meta["required"]) is bool, "managed manual manifest mismatch")
    runtime = archive_body(archive)
    setup, worker, dispatcher = data[SETUP], data[WORKER], data[DISPATCHER]
    wd, dd = digest(worker).encode("ascii"), digest(dispatcher).encode("ascii")
    require(len({digest(x) for x in (setup, worker, dispatcher, runtime)}) == 4,
            "owned executables must be distinct")
    require(public in worker and public in setup and wd in dispatcher
            and wd in setup and dd in setup, "manual setup or entry pins mismatch")
    pes = {"Managed-Setup.exe":setup, "Managed-Browser.exe":runtime,
           "Managed-Dispatcher.exe":dispatcher, "Managed-Worker.exe":worker}
    for name, buf in pes.items():
        off, size = cert_table(buf)
        require(off > 0 and size >= 8 and off + size <= len(buf),
                "unsigned first-party PE: " + name)
    return {
       "scope":"offline manual candidate inspection; not a verified Windows signature or release",
       "version":MANAGED, "package_sha256":{p:digest(v) for p,v in data.items()},
       "executable_sha256":{p:digest(v) for p,v in pes.items()},
    }, pes


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("package", type=Path)
    ap.add_argument("public_key", type=Path)
    ap.add_argument("snapshot", type=Path)
    args = ap.parse_args()
    root, snapshot = plain_dir(args.package), plain_dir(args.snapshot)
    key_file = args.public_key.absolute()
    require(root not in snapshot.parents and root not in key_file.parents
            and snapshot != root and root not in [key_file],
            "public verification reference and scratch must be separate from package")
    public = read_at(plain_dir(key_file.parent), key_file.name, 100).strip()
    require(digest(strict_b64(public, 32)) == ANCHOR, "wrong deployed product public key")
    require(not any(snapshot.iterdir()), "snapshot must be empty")
    result, pes = inspect_package(root, public)
    for name, buf in pes.items():
        with (snapshot/name).open("xb") as f:
            f.write(buf)
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
