"""One-shot promotion of a single Windows-tested archive. No private key in this job."""
import base64,hashlib,http.client,json,os,subprocess,sys,time,urllib.error,urllib.request,zipfile
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat

repo='hwigoat/Hwigoat-Rust'
branch='release/stable-invite-127'
source='ca4eb58ff76f4893758b5427ddc0fd9b3c1438a3'
verified='65ceaca21e7f9d82ed5a8099f5d5dbbe216004bb'
build_id=49222458474
url='https://github.com/'+repo
ci=url+'/actions/runs/'+str(build_id)
tag='v1.2.7'
old='261214_1.2.6'
beta='1.3.0b_pb'
setup='Hwigoat_Rust_Setup_v1.2.7_x64.exe'
zipname='Hwigoat-The-Next-1.3.0b-pb-Windows-x64.zip'
dist=Path('payload')
sha=os.environ['GITHUB_SHA']
pins=json.loads(Path('opt-in/release-127.json').read_bytes())
origins=json.loads(Path('opt-in/origins-127.json').read_bytes())
assert __debug__ and 'UPDATE_SIGNING_KEY' not in os.environ and os.environ['GITHUB_REPOSITORY']==repo
assert os.environ['GITHUB_REF']=='refs/heads/'+branch and os.environ['GITHUB_RUN_ATTEMPT']=='1'
assert os.environ['GITHUB_EVENT_NAME']=='push' and pins['source']==source and pins['run']==build_id
assert subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip()==sha
assert subprocess.check_output(['git','rev-parse','HEAD^'],text=True).strip()==source
def digest(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
names=[setup,'update.json','update.sig','descriptor.txt','descriptor.sig','SHA256.txt']
assert set(pins['files'])==set(names)
hashes={n:'sha256:'+pins['files'][n] for n in names}
assert digest(Path('signed.zip'))==pins['archive_sha256']
if sys.argv[1]=='verify':
    assert 'GH_TOKEN' not in os.environ
    with zipfile.ZipFile('signed.zip') as z:
        assert sorted(z.namelist())==sorted(names)
        assert all(0<i.file_size<=128<<20 for i in z.infolist()) and z.testzip() is None
        dist.mkdir()
        for name in names:(dist/name).write_bytes(z.read(name))
assert {p.name:digest(p) for p in dist.iterdir()}==pins['files']
assert (dist/'SHA256.txt').read_bytes()==''.join(pins['files'][n]+'  '+n+'\n' for n in names[:-1]).encode()
assert (dist/'update.json').read_bytes()==json.dumps(dict(Version='1.2.7',SHA256=pins['files'][setup],Size=(dist/setup).stat().st_size,File=setup),separators=(',',':')).encode()
assert (dist/'descriptor.txt').read_bytes()==('\n'.join(['Hwigoat/opt-in/windows-x64/v1','1.2.7',beta,'1.3.0',
    origins[beta]['source'],zipname,'252666355',origins[beta]['assets'][zipname],''])).encode()
pub=Ed25519PublicKey.from_public_bytes(base64.b64decode(os.environ['UPDATE_PUBLIC_KEY'],validate=True))
for f in ('update.json','descriptor.txt'):
    sig=base64.b64decode((dist/Path(f).with_suffix('.sig')).read_bytes(),validate=True)
    pub.verify(sig,(dist/f).read_bytes())
    if sys.argv[1]=='verify':
        Path('public.pem').write_bytes(pub.public_bytes(Encoding.PEM,PublicFormat.SubjectPublicKeyInfo))
        Path('raw.sig').write_bytes(sig)
        subprocess.run(['openssl','pkeyutl','-verify','-pubin','-inkey','public.pem','-rawin','-in',str(dist/f),'-sigfile','raw.sig'],check=True)
        print('PASS Ed25519 via cryptography and OpenSSL',f)
if sys.argv[1]=='verify':
    print('All release hashes match the locked Windows-tested files',hashes)
    sys.exit()
assert sys.argv[1]=='publish'
headers={'Authorization':'Bearer '+os.environ['GH_TOKEN'],'Accept':'application/vnd.github+json','Content-Type':'application/json'}
def api(path,verb='GET',payload=None,absent=False):
    req=urllib.request.Request('https://api.github.com/repos/'+repo+'/'+path,
        headers=headers,method=verb,data=json.dumps(payload).encode() if payload else None)
    try:
        with urllib.request.urlopen(req,timeout=60) as r:return json.load(r)
    except urllib.error.HTTPError as e:
        if absent and e.code==404:return None
        print('GitHub request failed',verb,path,e.code,json.loads(e.read()).get('message'))
        raise
def public_download(which,name,h):
    for i in range(6):
        try:
            with urllib.request.urlopen(url+'/releases/download/'+which+'/'+name,timeout=240) as r:
                assert r.geturl().startswith('https://') and hashlib.file_digest(r,'sha256').hexdigest()==h
            print('PASS anonymous download',which,name,h)
            return
        except urllib.error.HTTPError as e:
            if i==5 or e.code!=404:raise
            time.sleep(8)

def origins_intact():
    for t in ['v261211_1.2.6',old,beta]:
        ref=origins[t]
        assert api('git/ref/tags/'+t)['object']['sha']==ref['source']
        r=api('releases/tags/'+t)
        assert r['id']==ref['id'] and not r['draft'] and r['prerelease']==ref['beta']
        assert {a['name']:a['digest'] for a in r['assets']}=={n:'sha256:'+h for n,h in ref['assets'].items()}
def guard():
    assert api('git/ref/heads/'+branch)['object']['sha']==sha
    assert api('git/ref/heads/verify/next-invite-126')['object']['sha']==source
    assert api('releases/latest')['tag_name']==old
    assert api('git/ref/tags/'+tag,absent=True) is None
    for runid,commit in [(build_id,verified),(49220884941,source)]:
        r=api('actions/runs/'+str(runid))
        assert r['head_sha']==commit and r['conclusion']=='success' and r['run_attempt']==1
    a=api('actions/artifacts/'+str(pins['artifact']))
    assert not a['expired'] and a['workflow_run']['id']==build_id and a['name']=='signed-127-windows'
    assert a['digest']=='sha256:'+pins['archive_sha256']
    origins_intact()
def primed():
    jobs=api('actions/runs/'+os.environ['GITHUB_RUN_ID']+'/jobs?per_page=100')['jobs']
    for j in jobs:
        if j['name']=='receive':
            assert j['status']!='completed',j['conclusion']
            return any(s['name']=='Prime pristine 261214 before publication' and s['conclusion']=='success' for s in j['steps'])
    return False
def check(r):
    for k in ('id','name','tag_name','prerelease','target_commitish'):
        assert r[k]==expected[k],k
    assert len(r['assets'])==len(names)
    assert {a['name']:a['digest'] for a in r['assets'] if a['state']=='uploaded'}==hashes

guard()
assert not any(r['tag_name']==tag for r in api('releases?per_page=100'))
public_download(beta,zipname,origins[beta]['assets'][zipname])
for i in range(65):
    if primed():break
    time.sleep(9)
else:raise RuntimeError('No confirmed 261214 public origin. Keep stable unchanged.')
guard()
body=Path('opt-in/stable-127.md').read_text(encoding='utf8')
body+=f"\n---\n\n[소스 {source[:12]}]({url}/commit/{source}) · [Windows 게시 전 검증]({ci}) · [공개 수신 검증 기록]({url}/actions/runs/{os.environ['GITHUB_RUN_ID']})\n\n"
body+="업데이트 EXE SHA-256\n\n"+chr(96)+pins['files'][setup]+chr(96)+"\n"
request=dict(tag_name=tag,name='휘고트 러스트 1.2.7 | 안정판 · 더 넥스트 초대',target_commitish=source,body=body,
             prerelease=False,draft=True,make_latest='false')
assert not any(r['tag_name']==tag for r in api('releases?per_page=100'))
draft=api('releases','POST',request)
assert draft['draft'] and draft['tag_name']==tag and draft['target_commitish']==source
path='releases/'+str(draft['id'])
expected={**request,'id':draft['id']}
print('New draft',draft['id'],draft['html_url'],flush=True)
for name in names:
    p=dist/name
    assert digest(p)==pins['files'][name]
    con=http.client.HTTPSConnection('uploads.github.com',timeout=240)
    with p.open('rb') as data:
        con.request('POST','/repos/'+repo+'/'+path+'/assets?name='+name,body=data,headers={
            **headers,'Content-Type':'application/octet-stream','Content-Length':str(p.stat().st_size),'User-Agent':'Hwigoat-127'})
        response=con.getresponse()
        entry=json.loads(response.read())
    con.close()
    assert response.status==201 and entry['name']==name and entry['digest']==hashes[name]
    print('Staged exact bytes',name,entry['digest'])
guard()
assert primed()
before=api(path)
assert before['draft'] and before['body'].replace('\r\n','\n').strip()==body.strip()
check(before)
live=api(path,'PATCH',dict(draft=False,prerelease=False,make_latest='true'))
assert not live['draft'] and not live['prerelease']
print('Published',live['html_url'],flush=True)
check(api(path))
assert api('git/ref/tags/'+tag)['object']['sha']==source
origins_intact()
for i in range(12):
    if api('releases/latest')['tag_name']==tag:break
    time.sleep(5)
else:raise RuntimeError('Stable latest mismatch')
for n in names:public_download(tag,n,pins['files'][n])
for i in range(15):
    with urllib.request.urlopen('https://api.github.com/repos/'+repo+'/releases?per_page=30',timeout=45) as r:
        catalog=json.load(r)
    entries=[x for x in catalog if x['tag_name']==tag]
    if entries:
        assert len(entries)==1 and not entries[0]['draft'] and not entries[0]['prerelease']
        check(entries[0])
        break
    time.sleep(7)
else:raise RuntimeError('Anonymous GitHub feed not updated')
print('PASS stable latest, target SHA, public listing, all six downloads and unchanged original releases')
