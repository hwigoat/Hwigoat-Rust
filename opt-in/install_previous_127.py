"""Provision only the historical, superseded 261214 origin from its public signed files."""
import os, json, hashlib, base64, urllib.request, time
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
assert __debug__ and os.environ['GITHUB_ACTIONS']=='true'
assert not any(k in os.environ for k in ('GH_TOKEN','GITHUB_TOKEN','UPDATE_SIGNING_KEY','LAB_OFFER','LAB_ROOT','HWIGOAT_SMOKE_FILE'))
origins=json.loads(Path('opt-in/origins-127.json').read_bytes())
key=Ed25519PublicKey.from_public_bytes(base64.b64decode(os.environ['UPDATE_PUBLIC_KEY'],validate=True))
stock='v261211_1.2.6'
previous='261214_1.2.6'
def acquire(tag,d):
    assert tag in (stock,previous)
    d.mkdir()
    name='Hwigoat_Rust_Setup_v'+tag.removeprefix('v')+'_x64.exe'
    for n in [name,'update.json','update.sig']+(['release-proof.json'] if tag==stock else []):
        with urllib.request.urlopen('https://github.com/hwigoat/Hwigoat-Rust/releases/download/'+tag+'/'+n,timeout=100) as r:
            assert r.geturl().startswith('https://')
            data=r.read(128<<20)
        assert hashlib.sha256(data).hexdigest()==origins[tag]['assets'][n]
        (d/n).write_bytes(data)
    msg=(d/'update.json').read_bytes()
    key.verify(base64.b64decode((d/'update.sig').read_bytes(),validate=True),msg)
    assert json.loads(msg)==dict(Version=tag.removeprefix('v'),Size=(d/name).stat().st_size,File=name,SHA256=origins[tag]['assets'][name])
    return origins[tag]['assets'][name]

acquire(stock,Path('stock'))
from windows import log,read,launch,get,close,quiet,installer,pin,digest,until,processes
local=Path(os.environ['RUNNER_TEMP']).resolve()/'official-auto-127'
local.mkdir()
env=dict(os.environ,LOCALAPPDATA=str(local))
browser=local/'Programs/Hwigoat Rust/Hwigoat Rust.exe'
root=local/'HwigoatRustSetup'
receipt=root/'installed-version.txt'
pending=root/'pending-update'
initial=root/'update-agent-261211_1.2.6.exe'
agent=root/'update-agent-261214_1.2.6.exe'
profile=local/'HwigoatRust'
profile.mkdir()
# Use an isolated bootstrap profile to avoid skipping the superseded version.
# It is parked intact before the test. The tested profile starts entirely empty.
(profile/'session.json').write_text('{"auto_update":false}',encoding='utf8')
launch([installer],env)
w=get(browser)
assert read(receipt)=='261211_1.2.6' and digest(initial)==digest(installer) and digest(browser)==pin
parent=w[1].pid
close(w);quiet(initial)
assert not pending.exists()
h=acquire(previous,pending)
assert h=='58af4d2b055b5e1dcb1d3fa99834f46947afa2f0315d2cd116109f0568aba7db'
launch([initial,'--upgrade-restart',parent,previous,'126-1'],env)
assert read(receipt)==previous and digest(agent)==h and not pending.exists()
w=get(browser);quiet(agent)
assert not json.loads((profile/'session.json').read_bytes())['auto_update']
close(w);quiet(agent)
def park():
    try:profile.rename(local/'bootstrap-profile');return True
    except PermissionError:return False
until(park,'original profile released',45)
assert not profile.exists() and not processes(browser) and not pending.exists()
assert not (root/'next-130b').exists() and read(root/'next-channel.txt')=='stable'
assert not (root/'update-agent-1.2.7.exe').exists()
log('Previous release only installed by original signed update transaction; no v1.2.7 bytes provisioned',
    agent=h,previous=read(receipt),empty_profile=True,empty_queue=True,exe=digest(browser))
