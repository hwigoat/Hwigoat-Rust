"""Sign only the exact locally assembled beta candidate for the ephemeral CI test."""
import base64, hashlib, json, os, subprocess, zipfile
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
env=os.environ
assert __debug__ and env['GITHUB_REPOSITORY']=='hwigoat/Hwigoat-Rust'
assert env['GITHUB_REF']=='refs/heads/verify/1.3.1-stability' and env['GITHUB_EVENT_NAME']=='push'
assert subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip()==env['GITHUB_SHA']
assert not subprocess.run(['git','diff','--quiet','HEAD','--']).returncode
def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
out=Path('out')
z=out/'Hwigoat-The-Next-1.3.1-pb-Windows-x64.zip'
exe=out/'NextBeta.exe'
assert sha(z)==env['PACKAGE_HASH'] and sha(exe)==env['LAUNCHER_HASH']
with zipfile.ZipFile(z) as package:
    assert package.read(z.stem+'/SOURCE.txt').decode().strip()==env['GITHUB_SHA']
m=dict(Channel='hwigoat-next/windows-x64/public-beta/v1',Tag='1.3.1_pb',Source=env['GITHUB_SHA'],SHA256=sha(z),Bootstrap=sha(exe),Size=z.stat().st_size)
b=json.dumps(m,separators=(',',':')).encode('ascii')
k=Ed25519PrivateKey.from_private_bytes(base64.b64decode(env['UPDATE_SIGNING_KEY'],validate=True))
assert k.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)==base64.b64decode(env['UPDATE_PUBLIC_KEY'],validate=True)
sig=k.sign(b)
k.public_key().verify(sig,b)
(out/'next-beta.json').write_bytes(b)
(out/'next-beta.sig').write_bytes(sig)
print('PASS production Ed25519 beta manifest',m,'signature sha256',hashlib.sha256(sig).hexdigest())
