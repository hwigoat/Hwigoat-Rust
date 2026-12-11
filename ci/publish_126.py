"""Publish only a verified, signed Christmas candidate under a NEW tag."""
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess as sp
import sys
import tempfile
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey
from release_126_exception import APP_SHA, RUN, JOB, POLICY, PRIOR_REPORT, ARCHIVES

VERSION='261211_1.2.6';TAG='v'+VERSION
root=Path(sys.argv[1]);commit=sys.argv[2];repo=os.environ['GITHUB_REPOSITORY']
if repo.lower()!='hwigoat/hwigoat-rust' or os.environ.get('GITHUB_REF')!='refs/heads/dev/v1.2.5d-christmas' or not re.fullmatch('[0-9a-f]{40}',commit):
    raise SystemExit('Unauthorized candidate/ref')
key=Ed25519PublicKey.from_public_bytes(base64.b64decode(os.environ['UPDATE_PUBLIC_KEY'],validate=True))

def run(*args):return sp.run(args,check=True,text=True,capture_output=True).stdout

def sha(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

names=(f'Hwigoat_Rust_Setup_v{VERSION}_x64.exe','update.json','update.sig','SHA256.txt','Cargo.lock','release-proof.json')
assets={name:root/name for name in names}
installer=assets[names[0]];digest=sha(installer);size=installer.stat().st_size
manifest=assets['update.json'].read_bytes()
key.verify(base64.b64decode(assets['update.sig'].read_bytes(),validate=True),manifest)
if not 0<size<=128*1024*1024 or json.loads(manifest)!=dict(Version=VERSION,SHA256=digest,Size=size,File=installer.name):raise SystemExit('Signed manifest mismatch')
if assets['SHA256.txt'].read_text().strip()!=f'{digest}  {installer.name}':raise SystemExit('Incorrect checksum')
proof=json.loads(assets['release-proof.json'].read_text())
if proof.get('source_sha')!=commit or proof.get('deployment')!=VERSION or proof.get('installer_sha256')!=digest or proof.get('signed_upgrade_rehearsal')!='passed' or proof.get('shipped_agent_signature_rejection')!='passed':raise SystemExit('Native/signed upgrade proof missing')
exception=proof.get('youtube_release_exception',{})
expected=dict(policy=POLICY,recommendation_status='unverified',first_watch_status='passed_in_prior_run',
    app_source_sha=APP_SHA,evidence_run_id=RUN,evidence_job_id=JOB,evidence_report_sha256=PRIOR_REPORT,
    evidence_artifact_id=ARCHIVES['verification.zip'][0],evidence_archive_sha256=ARCHIVES['verification.zip'][1],
    generated_source_files_identical=21,current_exe_sha256=proof.get('candidate_exe_sha256'),site_reaccessed=False)
if proof.get('app_source_sha')!=APP_SHA or any(exception.get(k)!=v for k,v in expected.items()):
    raise SystemExit('Missing exact, explicit UNVERIFIED recommendation exception evidence')
# Never update, replace or move any existing tag or release, including v1.2.6.
for route in (f'releases/tags/{TAG}',f'git/ref/tags/{TAG}'):
    p=sp.run(['gh','api',f'repos/{repo}/{route}','--include'],text=True,capture_output=True)
    lines=p.stdout.splitlines()
    if not lines or not re.fullmatch(r'HTTP/\S+ 404(?: .*)?',lines[0]):raise SystemExit('Existing or inaccessible delivery identity; no overwrite: '+route)
head=json.loads(run('gh','api',f'repos/{repo}/git/ref/heads/dev/v1.2.5d-christmas'))['object']['sha']
if head!=commit:raise SystemExit('Candidate branch advanced; not publishing stale bytes')
run('gh','release','create',TAG,*map(str,assets.values()),'--repo',repo,'--target',commit,'--title','Hwigoat Rust 1.2.6 - Christmas Theme Update','--draft','--latest=false','--notes-file','release-notes/v1.2.6-christmas.md')
draft=json.loads(run('gh','release','view',TAG,'--repo',repo,'--json','tagName,targetCommitish,isDraft,isPrerelease,assets'))
if draft['tagName']!=TAG or draft['targetCommitish']!=commit or not draft['isDraft'] or draft['isPrerelease'] or {a['name']:a['size'] for a in draft['assets']}!={n:p.stat().st_size for n,p in assets.items()}:raise SystemExit('Draft metadata mismatch; left unpublished')
with tempfile.TemporaryDirectory() as temp:
    run('gh','release','download',TAG,'--repo',repo,'--dir',temp)
    for name,path in assets.items():
        if sha(Path(temp)/name)!=sha(path):raise SystemExit('Draft uploaded bytes differ; left unpublished')
run('gh','release','edit',TAG,'--repo',repo,'--draft=false','--prerelease=false','--latest')
ref=json.loads(run('gh','api',f'repos/{repo}/git/ref/tags/{TAG}'))['object']
if ref['type']!='commit' or ref['sha']!=commit:raise SystemExit('New tag target mismatch')
with tempfile.TemporaryDirectory() as temp:
    for name,path in assets.items():
        target=Path(temp)/name
        run('curl','-fsSL','--proto','=https','--proto-redir','=https','--retry','3','--max-time','60',f'https://github.com/{repo}/releases/download/{TAG}/{name}','-o',str(target))
        if sha(target)!=sha(path):raise SystemExit('Public release bytes differ')
print(f'Published and independently verified https://github.com/{repo}/releases/tag/{TAG}')
