"""Windows CI only. Fixed descriptor and one fixed bridge. No publication."""
import base64,hashlib,json,os,re,sys,urllib.request,subprocess
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey,Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
env=os.environ
assert __debug__ and env['GITHUB_REPOSITORY']=='hwigoat/Hwigoat-Rust'
assert env['GITHUB_REF']=='refs/heads/verify/1.2.6-optin-next' and env['GITHUB_EVENT_NAME']=='push'
assert subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip()==env['GITHUB_SHA']
assert not subprocess.run(['git','diff','--quiet','HEAD','--']).returncode
root=Path('stock')
pins={"Cargo.lock":"569a3853cab6aa0f7f8c96478012dd5a7e090b00d8dc18a0fe51ef65e5b48cdd","Hwigoat_Rust_Setup_v261211_1.2.6_x64.exe":"e08576a95f278864821f94a48a7a65a3bbafc6797b10b8bee892280a40713e21","release-proof.json":"2732cbdc6e1bc3b277deaa596f83d1a98b30a8a85c73720a9c4d7c06f60e8f9b","SHA256.txt":"36203e83a2fb82feb6f4e5990f2238e169cafd6336a644fb9021e919d7b914e7","update.json":"0ad0d1bac7e52428bb21b74d37d697ffdaa59a4be61ac4fd4551e47c86a6fb4c","update.sig":"af9ab70488345c052995199b26e88061fdbb9dbf99a94e8fac3c33fdb404827c"}
pub=base64.b64decode(env['UPDATE_PUBLIC_KEY'],validate=True)
key=Ed25519PublicKey.from_public_bytes(pub)
def digest(p):return hashlib.sha256(p.read_bytes()).hexdigest()
def verify_stock():
    for name,pin in pins.items():
        assert digest(root/name)==pin,name
    msg=(root/'update.json').read_bytes()
    key.verify(base64.b64decode((root/'update.sig').read_bytes(),validate=True),msg)
    exe='Hwigoat_Rust_Setup_v261211_1.2.6_x64.exe'
    assert json.loads(msg)==dict(Version='261211_1.2.6',File=exe,SHA256=pins[exe],Size=(root/exe).stat().st_size)
    stock=json.loads((root/'release-proof.json').read_bytes())['candidate_exe_sha256']
    assert re.fullmatch('[0-9a-f]{64}',stock)
    return stock
def sign(data):
    seed=env.get('UPDATE_SIGNING_KEY')
    if not seed:raise SystemExit('No authorized UPDATE_SIGNING_KEY on this verification branch. No substitute signing key.')
    sk=Ed25519PrivateKey.from_private_bytes(base64.b64decode(seed,validate=True))
    assert sk.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)==pub
    sig=sk.sign(data)
    key.verify(sig,data)
    return base64.b64encode(sig)
mode=sys.argv[1]
if mode=='fetch':
    root.mkdir()
    for name in pins:
        with urllib.request.urlopen('https://github.com/hwigoat/Hwigoat-Rust/releases/download/v261211_1.2.6/'+name,timeout=90) as r:
            assert r.geturl().startswith('https://')
            (root/name).write_bytes(r.read(16<<20))
    print('PASS published v261211_1.2.6, installed EXE pin',verify_stock())
    sys.exit()
stock=verify_stock()
bridge='261214_1.2.6'
dist=Path('bridge')
assert digest(Path('work/prebuilt.exe'))==digest(Path('work/project/target/x86_64-pc-windows-msvc/release/hwigoat-rust.exe'))
if mode=='descriptor':
    # This message cannot be parsed as a stable update manifest.
    descriptor=b"""Hwigoat/opt-in/windows-x64/v1
261214_1.2.6
1.3.0_pb
1.3.0
7b02bbb7d6ae1785774426b99b84d51bee6f6d3d
Hwigoat-The-Next-1.3.0-pb-Windows-x64.zip
252666594
8c5c274518194979cf8d772f8396811a798b29ea9c1bb052ce57eb27ec767a39
"""
    dist.mkdir()
    (dist/'descriptor.sig').write_bytes(sign(descriptor))
    print('PASS opt-in Ed25519 signature bound to Windows ZIP and source')
elif mode=='bridge':
    p=dist/f'Hwigoat_Rust_Setup_v{bridge}_x64.exe'
    assert 0<p.stat().st_size<=128<<20 and p.read_bytes()[:2]==b'MZ'
    assert digest(p)==env['BUILT_SHA'].lower()
    data=json.dumps(dict(Version=bridge,SHA256=digest(p),Size=p.stat().st_size,File=p.name),separators=(',',':')).encode()
    (dist/'update.json').write_bytes(data)
    (dist/'update.sig').write_bytes(sign(data))
    print('PASS signed stable-compatible bridge only on ephemeral runner',digest(p))
else:raise ValueError('unknown operation')
