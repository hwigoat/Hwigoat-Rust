"""Fixed-scope authorized product manifest signing on hosted Windows only. No publication."""
import base64, hashlib, json, os, subprocess, zipfile
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

ENV=os.environ
if (ENV.get("GITHUB_REPOSITORY"),ENV.get("GITHUB_REF"),ENV.get("GITHUB_EVENT_NAME"),ENV.get("RUNNER_OS")) != (
        "hwigoat/Hwigoat-Rust","refs/heads/verify/131d-manual-product-signed","push","Windows"):
    raise SystemExit("Not the designated one-time manual signer job.")
if ENV.get("GITHUB_RUN_ATTEMPT") != "1":
    raise SystemExit("Re-run is not covered by this one-time lane.")
if subprocess.check_output(["git","rev-parse","HEAD"], text=True).strip()!=ENV.get("GITHUB_SHA") or subprocess.run(["git","diff","--quiet","HEAD","--"]).returncode:
    raise SystemExit("Signing source is not immutable.")
def require(ok, reason):
    if not ok: raise SystemExit(reason)
def digest(b): return hashlib.sha256(b).hexdigest()
public64=ENV.get("UPDATE_PUBLIC_KEY","").encode("ascii")
public=base64.b64decode(public64,validate=True)
require(len(public)==32 and base64.b64encode(public)==public64 and digest(public)=="3e91ad3eb28e20a9328cd6ec6ef3b784dbdf0d20647e88452c16c7954cdd073e","Wrong shipped public anchor.")
browser=Path("pre-sign-inputs/hwigoat-rust.exe").read_bytes()
worker=Path("pre-sign-inputs/worker.exe").read_bytes()
require(digest(browser)=="840d090291332477acd81f32c3ded09eb69922b0d3b8d7fd04ff888494403424","Browser not exact first-stage reviewed input.")
require(digest(worker)=="ba0442aab6e9fd45845c223102310f597a60cf5418e2a1f96f526836fe178c6b" and public64 in worker,"Worker not exact first-stage reviewed input.")
bundle=Path("manual-stage/bundle")
require(bundle.is_dir() and digest((bundle/"worker.exe").read_bytes())==digest(worker),"Prepared worker not exact.")
archive_name="Hwigoat-The-Next-1.3.1d-Windows-x64.zip"
zip_path=bundle/archive_name
require(not zip_path.exists(),"Refusing to overwrite archive.")
with zipfile.ZipFile(zip_path,"x",compression=zipfile.ZIP_DEFLATED,compresslevel=9) as z:
    z.writestr(zipfile.ZipInfo("hwigoat-rust.exe",(2026,12,24,0,0,0)),browser,compress_type=zipfile.ZIP_DEFLATED,compresslevel=9)
archive=zip_path.read_bytes()
require(len(archive)<=32<<20 and len(browser)<=32<<20,"Managed runtime/archive exceeds cap.")
with zipfile.ZipFile(zip_path) as z:
    require(z.namelist()==["hwigoat-rust.exe"] and z.read("hwigoat-rust.exe")==browser,"Archive differs from immutable runtime.")
raw=json.dumps({"channel":"next-webview2-win64-v1","version":"1.3.1d","archive":archive_name,
                "size":len(archive),"sha256":digest(archive),"required":False},separators=(",",":")).encode("ascii")
message=b"Hwigoat The Next WebView2 update v1\x00"+raw
# This is the same product signer-key derivation and verification convention as
# the prior authorized opt-in CI. Scope is one canonical managed manifest only.
seed=ENV.get("UPDATE_SIGNING_KEY")
require(bool(seed),"No authorized product signer; refusing substitute key.")
sk=Ed25519PrivateKey.from_private_bytes(base64.b64decode(seed,validate=True))
require(sk.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)==public,"Product signer mismatch.")
signature=sk.sign(message)
Ed25519PublicKey.from_public_bytes(public).verify(signature,message)
with (bundle/"next-webview2-update.json").open("xb") as f: f.write(raw)
with (bundle/"next-webview2-update.sig").open("xb") as f: f.write(base64.b64encode(signature))
print("PASS exact canonical 1.3.1d managed manifest, product signature independently verified. No release or legacy metadata.")
