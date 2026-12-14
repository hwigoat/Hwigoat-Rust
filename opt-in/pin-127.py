"""Freeze the candidate before the Windows transaction and recheck after return."""
import base64, hashlib, json, os, subprocess, sys
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

source = 'ca4eb58ff76f4893758b5427ddc0fd9b3c1438a3'
ref = 'refs/heads/verify/rebuild-invite-127'
assert __debug__ and os.environ['GITHUB_REF']==ref and os.environ['GITHUB_RUN_ATTEMPT']=='1'
assert 'UPDATE_SIGNING_KEY' not in os.environ
def git(*args):
    return subprocess.check_output(['git',*args])
def digest(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
assert git('rev-parse','HEAD^').decode().strip()==source
assert git('rev-parse','HEAD').decode().strip()==os.environ['GITHUB_SHA']
assert set(git('diff','--name-only',source,'HEAD').decode().splitlines())=={
    'opt-in/verify_sign.py','opt-in/pin-127.py','.github/workflows/verify-optin-126.yml'}
assert git('show',source+':opt-in/verify_sign.py').replace(b'refs/heads/verify/next-invite-126',ref.encode())==git('show','HEAD:opt-in/verify_sign.py')
assert not git('diff','--name-only','HEAD')
if sys.argv[1]=='source':
    print('Verified candidate app source and Windows tests are unchanged',source)
    sys.exit()
d=Path('bridge')
setup='Hwigoat_Rust_Setup_v1.2.7_x64.exe'
files=[setup,'update.json','update.sig','descriptor.txt','descriptor.sig']
key=Ed25519PublicKey.from_public_bytes(base64.b64decode(os.environ['UPDATE_PUBLIC_KEY'],validate=True))
for data,signature in [('update.json','update.sig'),('descriptor.txt','descriptor.sig')]:
    key.verify(base64.b64decode((d/signature).read_bytes(),validate=True),(d/data).read_bytes())
assert (d/'descriptor.txt').read_bytes()==b"""Hwigoat/opt-in/windows-x64/v1
1.2.7
1.3.0b_pb
1.3.0
65b39fe8680355ee32c88d5f53a29ea2c9e8dadb
Hwigoat-The-Next-1.3.0b-pb-Windows-x64.zip
252666355
433c37ee557ee275e101c40b8911cdabed84c26696a4125e4af1ef807baa6842
"""
pins={name:digest(d/name) for name in files}
assert pins[setup]==os.environ['BUILT_SHA'].lower()
assert (d/'update.json').read_bytes()==json.dumps(dict(Version='1.2.7',SHA256=pins[setup],Size=(d/setup).stat().st_size,File=setup),separators=(',',':')).encode()
data=''.join(f'{pins[name]}  {name}\n' for name in files).encode('ascii')
if sys.argv[1]=='freeze':
    assert {p.name for p in d.iterdir()}==set(files)
    (d/'SHA256.txt').write_bytes(data)
else:
    assert sys.argv[1]=='check' and digest(d/'SHA256.txt')==os.environ['PINNED_SHA'].lower()
assert (d/'SHA256.txt').read_bytes()==data
assert {p.name for p in d.iterdir()}==set(files+['SHA256.txt'])
print('LOCKED',sys.argv[1],source,json.dumps({**pins,'SHA256.txt':digest(d/'SHA256.txt'),'installed':digest(Path('work/prebuilt.exe'))}))
