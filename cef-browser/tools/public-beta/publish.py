"""One-shot publication. Never edit an existing release or ref."""
import http.client,hashlib,json,os,subprocess,urllib.request,urllib.error
from pathlib import Path

repo=os.environ['GITHUB_REPOSITORY']
sha=os.environ['GITHUB_SHA']
tag='1.3.0_pb'
stable='v261211_1.2.6'
title='휘고트 더 넥스트 1.3.0 | Public Beta'
asset='Hwigoat-The-Next-1.3.0-pb-Windows-x64.zip'
assert __debug__ and repo=='hwigoat/Hwigoat-Rust' and os.environ['GITHUB_REF']=='refs/heads/release/1.3.0-pb-next'
assert subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip()==sha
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
files=[asset,'SHA256.txt','Windows-evidence.json','1.3.0_pb.md']
digests={}
for name in files:
    with (folder/name).open('rb') as f:digests[name]=hashlib.file_digest(f,'sha256').hexdigest()
assert (folder/'SHA256.txt').read_text().strip()==digests[asset]+'  '+asset
assert proof['zip_sha256']==digests[asset]
notes=Path('release-notes/1.3.0_pb.md').read_text(encoding='utf8')
assert notes==(folder/'1.3.0_pb.md').read_text(encoding='utf8')
url=f'https://github.com/{repo}'
ci=f"{url}/actions/runs/{os.environ['GITHUB_RUN_ID']}"
body=notes+f"\n\n---\n\n[소스 {sha[:12]}]({url}/commit/{sha}) · [Windows 검증 기록]({ci})\n\nZIP SHA-256\n\n`{digests[asset]}`\n"
def preflight():
    assert api('git/ref/heads/release/1.3.0-pb-next')['object']['sha']==sha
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
