"""One-time release for the exact verified bridge. No changes to preexisting assets."""
import base64,hashlib,http.client,json,os,subprocess,sys,time,urllib.error,urllib.request
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey,Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
repo='hwigoat/Hwigoat-Rust'
sha=os.environ['GITHUB_SHA']
branch='verify/1.2.6-next-return'
source='580e2fc12976706493f5f6ca9c7f1b9c270e350c'
verify_sha='3c9a9ca4da36e235782d8f2427aec4ea413de516'
cef='65b39fe8680355ee32c88d5f53a29ea2c9e8dadb'
pub_sha='9b2ae6ecea23564e004c9abafe8c0eeb70b318a9'
stable='261214_1.2.6'
old='v261211_1.2.6'
beta='1.3.0b_pb'
zipname='Hwigoat-The-Next-1.3.0b-pb-Windows-x64.zip'
ziphash='433c37ee557ee275e101c40b8911cdabed84c26696a4125e4af1ef807baa6842'
setup='Hwigoat_Rust_Setup_v261214_1.2.6_x64.exe'
pin='58af4d2b055b5e1dcb1d3fa99834f46947afa2f0315d2cd116109f0568aba7db'
sign_digest='b6713471b9c0e716e18ea2bee2edc618ec8c200771894dcc8d7565489c589fd4'
build_id=49198649076
url='https://github.com/'+repo
dist=Path('bridge')
ci=url+'/actions/runs/'+str(build_id)
assert __debug__ and os.environ['GITHUB_REF']=='refs/heads/'+branch and os.environ['GITHUB_REPOSITORY']==repo
assert os.environ['GITHUB_EVENT_NAME']=='push' and os.environ['GITHUB_RUN_ATTEMPT']=='1'
assert subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip()==sha
assert subprocess.check_output(['git','rev-parse','HEAD^^'],text=True).strip()==verify_sha
def digest(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def public_download(tag,name,h):
    for i in range(6):
        try:
            with urllib.request.urlopen(url+'/releases/download/'+tag+'/'+name,timeout=240) as r:
                assert r.geturl().startswith('https://') and hashlib.file_digest(r,'sha256').hexdigest()==h
            print('Confirmed anonymous download',name,h)
            return
        except urllib.error.HTTPError as e:
            if i==5 or e.code!=404:raise
            time.sleep(10)
public=base64.b64decode(os.environ['UPDATE_PUBLIC_KEY'],validate=True)
key=Ed25519PublicKey.from_public_bytes(public)
msg=(dist/'update.json').read_bytes()
exe=dist/setup
assert digest(exe)==pin and 0<exe.stat().st_size<=128<<20
assert msg==json.dumps(dict(Version=stable,SHA256=pin,Size=exe.stat().st_size,File=setup),separators=(',',':')).encode()
assert (dist/'update.sig.sha256').read_text().strip()==sign_digest
desc=(dist/'descriptor.txt').read_bytes()
assert desc==('\n'.join(['Hwigoat/opt-in/windows-x64/v1',stable,beta,'1.3.0',cef,zipname,'252666355',ziphash,''])).encode()
key.verify(base64.b64decode((dist/'descriptor.sig').read_bytes(),validate=True),desc)
if sys.argv[1]=='signature':
    assert 'GH_TOKEN' not in os.environ
    seed=base64.b64decode(os.environ['UPDATE_SIGNING_KEY'],validate=True)
    sk=Ed25519PrivateKey.from_private_bytes(seed)
    assert sk.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)==public
    sig=base64.b64encode(sk.sign(msg))
    assert hashlib.sha256(sig).hexdigest()==sign_digest
    key.verify(base64.b64decode(sig,validate=True),msg)
    (dist/'update.sig').write_bytes(sig)
    print('Exact Ed25519 signature reproduced and verified against Windows-tested digest',sign_digest)
    sys.exit()
assert sys.argv[1]=='publish' and 'UPDATE_SIGNING_KEY' not in os.environ
assert digest(dist/'update.sig')==sign_digest
key.verify(base64.b64decode((dist/'update.sig').read_bytes(),validate=True),msg)
(dist/'SHA256.txt').write_text(pin+'  '+setup+'\n',encoding='ascii')
headers={'Authorization':'Bearer '+os.environ['GH_TOKEN'],'Accept':'application/vnd.github+json','Content-Type':'application/json'}
def api(path,verb='GET',payload=None,absent=False):
    req=urllib.request.Request('https://api.github.com/repos/'+repo+'/'+path,
        headers=headers,method=verb,data=json.dumps(payload).encode() if payload else None)
    try:
        with urllib.request.urlopen(req,timeout=50) as r:return json.load(r)
    except urllib.error.HTTPError as e:
        if absent and e.code==404:return None
        error=json.loads(e.read())
        print('GitHub:',verb,path,e.code,error.get('message'),str(error.get('errors',''))[:380],e.headers.get('X-GitHub-Request-Id'),e.headers.get('X-RateLimit-Remaining'))
        raise
def guard():
    assert api('git/ref/heads/'+branch)['object']['sha']==sha
    assert api('git/ref/heads/release/1.2.6-verified-bridge')['object']['sha']==source
    assert api('releases/latest')['tag_name']==old
    assert api('git/ref/tags/'+old)['object']['sha']=='a5b3e3dafab168698ae9e55a6ffc8bad7b37c0b0'
    assert api('git/ref/tags/1.3.0_pb')['object']['sha']=='7b02bbb7d6ae1785774426b99b84d51bee6f6d3d'
    for runid,commit in [(build_id,verify_sha),(49190706897,cef),(49198784805,pub_sha),(49199067810,'f9038cc30f1c13880816af4427257473bb10c459')]:
        run=api('actions/runs/'+str(runid))
        assert run['head_sha']==commit and run['conclusion']=='success'
    verified=api('actions/artifacts/16711488550')
    assert verified['workflow_run']['id']==build_id and not verified['expired']
    assert verified['digest']=='sha256:635582e93eb22f84dbf5542b8dadc079255d22099ece4f2324e160cf39e70a28'
    assert api('git/ref/tags/'+beta)['object']['sha']==cef
    assert api('releases/tags/'+old)['draft'] is False
    assert api('releases/tags/1.3.0_pb')['prerelease'] is True
    item=api('releases/tags/'+beta)
    assert item['prerelease'] and not item['draft']
    assert [x['digest'] for x in item['assets'] if x['name']==zipname]==['sha256:'+ziphash]
def confirm_entry(r,expected,hashes):
    for k in ('id','tag_name','name','prerelease','target_commitish'):
        assert r[k]==expected[k],k
    assert {a['name']:a['digest'] for a in r['assets'] if a['state']=='uploaded'}==hashes
def stage(tag,source,label,is_beta,notes,files,pin):
    assert api('git/ref/tags/'+tag,absent=True) is None
    body=notes+f"\n\n---\n\n[소스 {source[:12]}]({url}/commit/{source}) · [Windows 검증]({ci})\n\nSHA-256\n\n`{pin}`\n"
    payload=dict(tag_name=tag,name=label,target_commitish=source,body=body,prerelease=is_beta,draft=True,make_latest='false')
    draft=api('releases','POST',payload)
    assert draft['draft'] and draft['tag_name']==tag
    path='releases/'+str(draft['id'])
    print('New draft',draft['id'],draft['html_url'],flush=True)
    hashes={}
    for p in files:
        hashes[p.name]='sha256:'+digest(p)
        con=http.client.HTTPSConnection('uploads.github.com',timeout=300)
        with p.open('rb') as data:
            con.request('POST','/repos/'+repo+'/'+path+'/assets?name='+p.name,body=data,headers={
                **headers,'Content-Type':'application/octet-stream','Content-Length':str(p.stat().st_size),'User-Agent':'Hwigoat-Return'})
            response=con.getresponse()
            entry=json.loads(response.read())
        con.close()
        assert response.status==201 and entry['name']==p.name and entry['digest']==hashes[p.name]
    expected={**payload,'id':draft['id']}
    confirm_entry(api(path),expected,hashes)
    return path,expected,hashes
def publish(record):
    path,expected,hashes=record
    guard()
    assert api(path)['draft']
    assert api('git/ref/tags/'+expected['tag_name'],absent=True) is None
    confirm_entry(api(path),expected,hashes)
    live=api(path,'PATCH',dict(draft=False,prerelease=expected['prerelease'],make_latest='false' if expected['prerelease'] else 'true'))
    assert not live['draft']
    confirm_entry(api(path),expected,hashes)
    assert api('git/ref/tags/'+expected['tag_name'])['object']['sha']==expected['target_commitish']
    print('Verified live release',live['html_url'],flush=True)
guard()
assert api('git/ref/tags/'+stable,absent=True) is None
assert not any(r['tag_name']==stable for r in api('releases?per_page=100'))
public_download(beta,zipname,ziphash)
public_download(beta,'SHA256.txt','caabeff15b35b9d621bf1cf1c6813fb531fb73f8c4a6876af9b12d8bdf1e72d3')
notes=Path('opt-in/bridge-notes.md').read_text(encoding='utf8')
s=stage(stable,source,'휘고트 러스트 1.2.6 | 베타 선택과 복귀',False,notes,
        [dist/n for n in (setup,'update.json','update.sig','SHA256.txt','descriptor.txt','descriptor.sig')],pin)
publish(s)
for i in range(8):
    if api('releases/latest')['tag_name']==stable:break
    time.sleep(5)
else:raise RuntimeError('latest is not the new stable tag')
for name in (setup,'update.json','update.sig','SHA256.txt'):
    public_download(stable,name,digest(dist/name))
for i in range(10):
    with urllib.request.urlopen('https://api.github.com/repos/'+repo+'/releases?per_page=30',timeout=40) as r:
        listing=json.load(r)
    if any(item['tag_name']==stable and not item['draft'] and not item['prerelease'] and
        {setup,'update.json','update.sig'}.issubset({a['name'] for a in item['assets']})
        for item in listing):break
    time.sleep(10)
else:raise RuntimeError('Anonymous feed does not yet contain the published stable offer')
print('Confirmed public stable listing and signed delivery',pin)
