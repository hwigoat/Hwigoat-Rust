"""Sign the authorized Christmas delivery without weakening updater trust."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import sys
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from release_126_exception import signing_evidence, APP_SHA

VERSION='261211_1.2.6'
if os.environ.get('GITHUB_REPOSITORY','').lower()!='hwigoat/hwigoat-rust' or os.environ.get('GITHUB_REF')!='refs/heads/dev/v1.2.5d-christmas':
    raise SystemExit('Unauthorized repository or candidate branch')
commit=os.environ.get('GITHUB_SHA','')
if not re.fullmatch('[0-9a-f]{40}',commit):raise SystemExit('Exact source SHA required')
root=Path(sys.argv[1]);candidate=Path(sys.argv[2]);old=Path(sys.argv[3]);local=Path(sys.argv[4]);youtube=Path(sys.argv[5])
# The sole user-authorized exception is verified against immutable prior artifacts.
# It remains unverified; all current native, binary and signature gates still apply.
exception=signing_evidence(candidate,local,youtube)
exe_hash=hashlib.sha256(candidate.read_bytes()).hexdigest()
if hashlib.sha256(Path('work/prebuilt.exe').read_bytes()).hexdigest()!=exe_hash:
    raise SystemExit('Installer embedded payload differs from current tested executable')
private=Ed25519PrivateKey.from_private_bytes(base64.b64decode(os.environ['UPDATE_SIGNING_KEY'],validate=True))
public=private.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)
expected=base64.b64decode(os.environ['UPDATE_PUBLIC_KEY'],validate=True)
if public!=expected:raise SystemExit('Existing update public key mismatch; refusing to sign')
old_manifest=(old/'update.json').read_bytes()
Ed25519PublicKey.from_public_bytes(expected).verify(base64.b64decode((old/'update.sig').read_bytes(),validate=True),old_manifest)
m=json.loads(old_manifest)
old_binary=old/'Hwigoat_Rust_Setup_v1.2.5d_pb_x64.exe'
if m!={'Version':'1.2.5d_pb','SHA256':hashlib.sha256(old_binary.read_bytes()).hexdigest(),'Size':old_binary.stat().st_size,'File':old_binary.name}:
    raise SystemExit('Shipped signed installer identity mismatch')
installer=root/f'Hwigoat_Rust_Setup_v{VERSION}_x64.exe'
blob=installer.read_bytes()
if not 0<len(blob)<=128*1024*1024:raise SystemExit('Invalid installer size')
sha=hashlib.sha256(blob).hexdigest()
data=json.dumps(dict(Version=VERSION,SHA256=sha,Size=len(blob),File=installer.name),separators=(',',':')).encode()
signature=private.sign(data)
Ed25519PublicKey.from_public_bytes(expected).verify(signature,data)
(root/'update.json').write_bytes(data)
(root/'update.sig').write_bytes(base64.b64encode(signature))
(root/'SHA256.txt').write_text(f'{sha}  {installer.name}\n',encoding='ascii')
(root/'release-proof.json').write_text(json.dumps(dict(source_sha=commit,app_source_sha=APP_SHA,version='1.2.6',deployment=VERSION,
    candidate_exe_sha256=exe_hash,installer_sha256=sha,native_report_sha256=hashlib.sha256(local.read_bytes()).hexdigest(),
    youtube_report_sha256=hashlib.sha256(youtube.read_bytes()).hexdigest(),youtube_release_exception=exception,
    run_id=os.environ.get('GITHUB_RUN_ID'),
    scope='Native checks passed; YouTube recommendation unverified under explicit one-release owner authorization; existing tags unchanged'),indent=2),encoding='utf-8')
print('Signed exact tested Christmas installer; recommendation remains UNVERIFIED:',installer.name)
