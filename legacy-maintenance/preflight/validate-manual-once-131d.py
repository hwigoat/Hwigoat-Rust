"""One-time unsigned PE exception, limited to this manual 1.3.1d package.
The normal manual/OTA Authenticode gates remain unchanged.
"""
import argparse, base64, hashlib, io, json, os, zipfile
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from validate_stage import ANCHOR, CHANNEL, LIMIT, MANAGED, MANAGED_DOMAIN, ZIP, archive_body, cert_table, digest, only_fields, require, signed, strict_b64

SETUP="Hwigoat-Next-Setup.exe"
WORKER="bundle/worker.exe"
DISPATCHER="bundle/dispatcher.exe"
ARCHIVE="bundle/"+ZIP
MANIFEST="bundle/next-webview2-update.json"
SIGNATURE="bundle/next-webview2-update.sig"
LIMITS={SETUP:LIMIT,WORKER:LIMIT,DISPATCHER:LIMIT,ARCHIVE:LIMIT,MANIFEST:8192,SIGNATURE:88}
BROWSER_PIN="840d090291332477acd81f32c3ded09eb69922b0d3b8d7fd04ff888494403424"
WORKER_PIN="ba0442aab6e9fd45845c223102310f597a60cf5418e2a1f96f526836fe178c6b"

def inspect(path, public64):
    public=strict_b64(public64,32)
    require(digest(public)==ANCHOR,"Wrong shipped publisher public anchor")
    key=Ed25519PublicKey.from_public_bytes(public)
    require(path.stat().st_size<=128<<20,"Outer manual package exceeds cap")
    with zipfile.ZipFile(path) as z:
        infos=z.infolist()
        files={i.filename:i for i in infos if not i.is_dir()}
        require(len(files)==len([i for i in infos if not i.is_dir()]) and set(files)==set(LIMITS),
                "Manual ZIP contains missing, duplicate, or extra files")
        require(all(i.filename=="bundle/" for i in infos if i.is_dir()),"Unexpected directory")
        data={}
        for name,info in files.items():
            import stat
            kind=stat.S_IFMT(info.external_attr>>16) if info.create_system==3 else 0
            require(0<info.file_size<=LIMITS[name] and not info.flag_bits&1 and kind in (0,stat.S_IFREG)
                    and info.compress_type in (zipfile.ZIP_STORED,zipfile.ZIP_DEFLATED),"Unsafe manual ZIP member")
            with z.open(info) as f: payload=f.read(info.file_size+1)
            require(len(payload)==info.file_size,"Manual ZIP member size mismatch")
            data[name]=payload
    m=only_fields(signed(key,data[MANIFEST],data[SIGNATURE],MANAGED_DOMAIN,True),
                  ["channel","version","archive","size","sha256","required"],"manual managed manifest")
    inner=data[ARCHIVE]
    require(m=={"channel":CHANNEL,"version":MANAGED,"archive":ZIP,"size":len(inner),"sha256":digest(inner),"required":False}
            and type(m["size"]) is int and m["required"] is False,"Wrong one-time manual manifest")
    runtime=archive_body(inner)
    setup,worker,dispatcher=data[SETUP],data[WORKER],data[DISPATCHER]
    require(digest(runtime)==BROWSER_PIN and digest(worker)==WORKER_PIN,"Runtime/worker differs from reviewed pre-sign artifacts")
    wd,dd=digest(worker).encode("ascii"),digest(dispatcher).encode("ascii")
    require(len({digest(x) for x in (setup,worker,dispatcher,runtime)})==4 and public64 in worker and public64 in setup
            and wd in dispatcher and wd in setup and dd in setup,"Fixed manual package identity/pins mismatch")
    for pe in (setup,runtime,worker,dispatcher):
        require(cert_table(pe)==(0,0),"Exception lane expected only explicitly unsigned first-party PE files")
    return {"version":MANAGED,"distribution":"MANUAL_ONLY_ONE_TIME_WINDOWS_UNSIGNED_EXCEPTION",
            "sha256":digest(path.read_bytes()),"files":{p:digest(v) for p,v in data.items()},
            "runtime_sha256":digest(runtime),"manifest_product_signature":"verified"}

if __name__=="__main__":
    ap=argparse.ArgumentParser()
    ap.add_argument("package",type=Path)
    a=ap.parse_args()
    print(json.dumps(inspect(a.package,os.environ["UPDATE_PUBLIC_KEY"].encode("ascii")),sort_keys=True))
