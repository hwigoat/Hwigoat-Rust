"""One-shot publication. Never edit an existing release or ref."""
import http.client,hashlib,json,os,subprocess,urllib.request,urllib.error
from pathlib import Path

repo=os.environ['GITHUB_REPOSITORY']
workflow_sha=os.environ['GITHUB_SHA']
sha='65b39fe8680355ee32c88d5f53a29ea2c9e8dadb'
assert os.environ['GITHUB_RUN_ATTEMPT']=='1' and os.environ['GITHUB_EVENT_NAME']=='push'
assert subprocess.check_output(['git','rev-parse','HEAD^'],text=True).strip()==sha
tag='1.3.0b_pb'
stable='v261211_1.2.6'
title='휘고트 더 넥스트 1.3.0b | Public Beta'
asset='Hwigoat-The-Next-1.3.0b-pb-Windows-x64.zip'
assert __debug__ and repo=='hwigoat/Hwigoat-Rust' and os.environ['GITHUB_REF']=='refs/heads/release/1.3.0b-pb-verified'
assert subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip()==workflow_sha
def api(path,method='GET',data=None,missing=False):
    headers={'Authorization':'Bearer '+os.environ['GH_TOKEN'],'Accept':'application/vnd.github+json','Content-Type':'application/json'}
    req=urllib.request.Request('https://api.github.com/repos/'+repo+'/'+path,
        headers=headers,method=method,data=json.dumps(data).encode() if data else None)
    try:
        with urllib.request.urlopen(req,timeout=45) as r:return json.load(r)
    except urllib.error.HTTPError as e:
        if missing and e.code==404:return None
        print(method,path,e.code,e.read().decode()[:400]);raise

folder=Path('out')
proof=json.loads((folder/'Windows-evidence.json').read_text())
assert proof['source']==sha
for k in ['startup','vp9','normal_browsing','native_folder','private','theme','isolated_install']:
    assert proof[k],k
files=[asset,'SHA256.txt','Windows-evidence.json','1.3.0b_pb.md']
digests={}
for name in files:
    with (folder/name).open('rb') as f:digests[name]=hashlib.file_digest(f,'sha256').hexdigest()
assert (folder/'SHA256.txt').read_text().strip()==digests[asset]+'  '+asset
assert proof['zip_sha256']==digests[asset]=='433c37ee557ee275e101c40b8911cdabed84c26696a4125e4af1ef807baa6842'
assert (folder/asset).stat().st_size==252666355
run=api('actions/runs/49190706897')
assert run['head_sha']==sha and run['conclusion']=='success'
info=api('actions/artifacts/16707429438')
assert info['workflow_run']['id']==49190706897 and not info['expired']
assert info['digest']=='sha256:dca2925a88bb4b2adaf50f7db3768aad98b5cde941dd249c8975097afa600a1b'
assert api('actions/runs/49196102768')['conclusion']=='success'
notes=Path('release-notes/1.3.0b_pb.md').read_text(encoding='utf8')
assert notes==(folder/'1.3.0b_pb.md').read_text(encoding='utf8')
url=f'https://github.com/{repo}'
ci=f"{url}/actions/runs/{os.environ['GITHUB_RUN_ID']}"
notes+='''

**배포 범위**

이 릴리스는 Windows x64 베타 구성 파일입니다. 1.2.6용 호환 업데이트는 별도로 배포합니다. 호환 업데이트가 설치되어도 설정에서 전환을 확정하기 전까지 1.2.6이 유지됩니다.

- 복귀 후 다시 참여하려면 안정판을 닫고 시작 메뉴 → **휘고트 베타 선택**을 연 뒤 설정에서 다시 확인하세요.
- 1.2.5d는 출시 전 Windows에서 호환 업데이트를 직접 적용해 검증했습니다. 1.2.4 업데이터는 과거 v1.2.6을 선택하며 이 베타에 직접 진입할 수 없습니다.
- 처음 설치하는 경우 [크리스마스 1.2.6](https://github.com/hwigoat/Hwigoat-Rust/releases/tag/v261211_1.2.6)을 사용하세요.
'''
body=notes+f"\n\n---\n\n[소스 {sha[:12]}]({url}/commit/{sha}) · [Windows 빌드]({url}/actions/runs/49190706897) · [복귀 검증]({url}/actions/runs/49196102768) · [공개 ZIP 대조]({ci})\n\nZIP SHA-256\n\n`{digests[asset]}`\n"
def preflight():
    assert api('git/ref/heads/release/1.3.0b-pb-verified')['object']['sha']==workflow_sha
    assert api('git/ref/tags/v261211_1.2.6')['object']['sha']=='a5b3e3dafab168698ae9e55a6ffc8bad7b37c0b0'
    assert api('git/ref/tags/1.3.0_pb')['object']['sha']=='7b02bbb7d6ae1785774426b99b84d51bee6f6d3d'
    assert api('releases/latest')['tag_name']==stable
    assert api('git/ref/tags/'+tag,missing=True) is None, 'Tag already exists'
preflight()
assert not any(r['tag_name']==tag for r in api('releases?per_page=100'))
payload=dict(tag_name=tag,name=title,target_commitish=sha,body=body,prerelease=True,make_latest='false',draft=True)
draft=api('releases','POST',payload)
assert draft['draft'] and draft['prerelease'] and draft['tag_name']==tag
print('Created draft',draft['id'],draft['html_url'],flush=True)
path='releases/'+str(draft['id'])
for name in files:
    # Upload to this new draft ID only, without any replacement option.
    conn=http.client.HTTPSConnection("uploads.github.com",timeout=240)
    file=folder/name
    with file.open("rb") as data:
        conn.request("POST","/repos/"+repo+"/"+path+"/assets?name="+name,body=data,headers={
            "Authorization":"Bearer "+os.environ["GH_TOKEN"],"Content-Type":"application/octet-stream",
            "Content-Length":str(file.stat().st_size),"User-Agent":"Hwigoat-Next-Public-Beta"})
        response=conn.getresponse()
        result=json.loads(response.read())
    conn.close()
    if response.status!=201:raise RuntimeError((response.status,result.get('message')))
    assert result["name"]==name and result["digest"]=="sha256:"+digests[name]
    print("Verified upload",name,flush=True)
def verify(release):
    assert release['target_commitish']==sha and release['prerelease'] and release['name']==title
    assert release['id']==draft['id'] and release['tag_name']==tag
    assert {a['name']:a['digest'] for a in release['assets'] if a['state']=='uploaded'}=={k:'sha256:'+v for k,v in digests.items()}
staged=api(path)
verify(staged)
assert staged['draft']
preflight()
live=api(path,'PATCH',dict(draft=False,prerelease=True,make_latest='false'))
assert not live['draft']
verify(api(path))
assert api('git/ref/tags/'+tag)['object']['sha']==sha
assert api('releases/latest')['tag_name']==stable
print('Verified',live['html_url'],sha,digests[asset])
