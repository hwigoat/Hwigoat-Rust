"""One-release owner authorization: recommendation remains UNVERIFIED, never passed.
Uses only pinned GitHub evidence; never opens YouTube or changes product trust.
"""
from __future__ import annotations
import hashlib
import json
import os
from pathlib import Path
import subprocess as sp
import sys
import zipfile

APP_SHA = '9b1d623145c6a38d9092e41e2301e6a3195523fd'
RUN = 48694610283
JOB = 149678457817
REPO = 'hwigoat/Hwigoat-Rust'
POLICY = 'owner-authorized-126-recommendation-only-20261211'
ARCHIVES = {
    'verification.zip': (16479030239, '8bc7e4501e97b008349a26fb9e6f474a1e561466fac5415a3a573be29b48d25c'),
    'generated.zip': (16478256524, 'a6c02ef9a2802fe4945a0fd9ff54c392cf96cf1ebcbad305e134ffc9a64566f8'),
}
CHANGED = {
    '.github/workflows/v125d-christmas-verify.yml', 'ci/release_126_exception.py',
    'ci/test_release_126_exception.py', 'ci/sign_126.py', 'ci/publish_126.py',
    'ci/rehearse_126.ps1', 'release-notes/v1.2.6-christmas.md',
}
WATCH = 'https://www.youtube.com/watch?v=aqz-KE-bpKQ'
PRIOR_EXE = 'acd6e1e5bf758b91189a8b097219dac3768ffee5eca1e992d5ef0944bbb4c554'
PRIOR_REPORT = '13dde6dd47ce723786dba46fbd6c62b5d41e106de005c646a8cb161fc164ccde'

def require(ok, message):
    if not ok:
        raise ValueError(message)

def sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()

def api(route):
    return json.loads(sp.check_output(['gh', 'api', f'repos/{REPO}/{route}']))

def fetch(root):
    root.mkdir(parents=True, exist_ok=False)
    run = api(f'actions/runs/{RUN}')
    require(run['head_sha'] == APP_SHA and run['status'] == 'completed' and run['conclusion'] == 'failure', 'Wrong archived run')
    job = api(f'actions/jobs/{JOB}')
    require(job['run_id'] == RUN and job['conclusion'] == 'failure', 'Wrong archived job')
    steps = {s['name']: s['conclusion'] for s in job['steps']}
    for name in ('Rust tests and optimized binary', 'Launch actual browser with disposable profile',
                 'Existing updater compatibility and new delivery anti-replay tests',
                 'Actual Windows snow switches, full source copy and unchanged content bounds'):
        require(steps.get(name) == 'success', 'Archived required check failed: ' + name)
    require(steps.get('Real signed-out YouTube home, watch and recommendation address checks') == 'failure', 'Wrong site-check outcome')
    for name, (identifier, digest) in ARCHIVES.items():
        meta = api(f'actions/artifacts/{identifier}')
        require(not meta['expired'] and meta['workflow_run']['id'] == RUN and meta['workflow_run']['head_sha'] == APP_SHA, 'Wrong artifact provenance')
        require(meta['digest'] == 'sha256:' + digest, 'Artifact digest changed')
        with (root / name).open('wb') as out:
            sp.run(['gh', 'api', f'repos/{REPO}/actions/artifacts/{identifier}/zip'], stdout=out, check=True)
        require(sha(root / name) == digest, 'Downloaded archive hash mismatch')
    archived(root)
    print('Pinned prior evidence verified; recommendation is unverified. No site access.')

def validate_report(report, before, final, native):
    require(report['status'] == 'blocked' and report['stage'] == 'recommendation', 'Only recommendation-stage blocking is authorized')
    require(report['error'] == "YouTube access restriction shown: confirm you're not a bot", 'Only the observed bot restriction is authorized')
    require(report['source_sha'] == APP_SHA and report['binary_sha256'] == PRIOR_EXE, 'Wrong prior application identity')
    require(report.get('alive_before_close') is True, 'Prior application was not alive')
    require(report['checks'] == ['watch: full actual watch URL displayed before focus and copied unchanged'], 'First watch check missing or result changed')
    watches = [s for s in report['steps'] if s['stage'] == 'watch']
    require(len(watches) == 1, 'One actual first-watch result required')
    first = watches[0]
    require(first['displayed_before_click'] == first['copied'] == WATCH and first['document_urls'] == [WATCH], 'First-watch full URL/copy mismatch')
    fields = [x for x in before['items'] if x.get('id') == 'address' and x.get('type') in ('ControlType.ComboBox', 'ControlType.Edit')]
    require(len(fields) == 1 and fields[0]['value'] == WATCH and fields[0]['focused'] is False, 'Pre-click address evidence missing')
    require(any(x['type'] == 'ControlType.Document' and x['value'] == WATCH for x in before['items']), 'Actual document URL missing')
    text = '\n'.join(x['name'] for x in final['items']).replace('\u2019', "'").lower()
    require("sign in to confirm you're not a bot" in text, 'Explicit restriction evidence missing')
    require(native['status'] == 'passed' and len(native['checks']) >= 100, 'Prior Windows native checks incomplete')

def archived(root):
    for name, (_, digest) in ARCHIVES.items():
        require(sha(root / name) == digest, 'Pinned evidence archive changed')
    with zipfile.ZipFile(root / 'verification.zip') as z:
        raw = z.read('christmas-youtube-results/report.json')
        require(hashlib.sha256(raw).hexdigest() == PRIOR_REPORT, 'Pinned prior report changed')
        report = json.loads(raw)
        before = json.loads(z.read('christmas-youtube-results/watch-before-address-click.json'))
        final = json.loads(z.read('christmas-youtube-results/final.json'))
        native = json.loads(z.read('christmas-native-results/report.json'))
    validate_report(report, before, final, native)
    return report

def sources(work, root):
    archived(root)
    paths = sp.check_output(['git', 'diff', '--name-only', APP_SHA, os.environ['GITHUB_SHA']], text=True).splitlines()
    require(set(paths) <= CHANGED, 'Application/source inputs changed outside release-only allowlist: ' + str(set(paths) - CHANGED))
    with zipfile.ZipFile(root / 'generated.zip') as z:
        require(len(z.namelist()) == 21 and len(set(z.namelist())) == 21, 'Wrong generated-source set')
        expected = set(z.namelist())
        actual = {str(p.relative_to(work)).replace('\\', '/') for pattern in ('project/src/*.rs', 'project/src/*.html', 'project/src/*.js', '*.go') for p in work.glob(pattern)}
        actual.update(('project/Cargo.toml', 'project/build.rs', 'test_ui.py'))
        require(actual == expected, 'Generated source file set changed')
        for name in expected:
            require((work / name).read_bytes() == z.read(name), 'Application source bytes changed: ' + name)
    print('PASS: all 21 generated source files and application inputs identical to ' + APP_SHA)

def native(exe, support, out, root):
    digest = sha(exe)
    sp.run([sys.executable, 'ci/smoke_126_host.py', str(exe), str(support), str(out)], check=True)
    require(sha(exe) == digest, 'Executable changed during native checks')
    report = json.loads((out / 'report.json').read_text(encoding='utf-8'))
    require(report['status'] == 'passed' and len(report['checks']) >= 100, 'Current Windows checks incomplete')
    (out / 'binary-binding.json').write_text(json.dumps(dict(source_sha=os.environ['GITHUB_SHA'], app_source_sha=APP_SHA,
        binary_sha256=digest, native_report_sha256=sha(out / 'report.json')), indent=2), encoding='utf-8')
    archived(root)
    target = Path('christmas-youtube-results')
    target.mkdir(exist_ok=True)
    # Keep the prior blocked report unchanged. Do not manufacture a passed report.
    with zipfile.ZipFile(root / 'verification.zip') as z:
        (target / 'report.json').write_bytes(z.read('christmas-youtube-results/report.json'))
    print('YouTube recommendation: UNVERIFIED, explicitly accepted for this release only.')

def signing_evidence(candidate, local, youtube, work=Path('work'), root=Path('release-evidence')):
    sources(work, root)
    report = archived(root)
    require(json.loads(youtube.read_text(encoding='utf-8')) == report and sha(youtube) == PRIOR_REPORT, 'Prior site evidence was replaced')
    binding = json.loads(local.with_name('binary-binding.json').read_text(encoding='utf-8'))
    require(binding == dict(source_sha=os.environ['GITHUB_SHA'], app_source_sha=APP_SHA,
        binary_sha256=sha(candidate), native_report_sha256=sha(local)), 'Current tested binary/report binding mismatch')
    require(json.loads(local.read_text(encoding='utf-8'))['status'] == 'passed', 'Current native check did not pass')
    return dict(policy=POLICY, recommendation_status='unverified', first_watch_status='passed_in_prior_run',
        authorization='Explicit owner release instruction; recommendation-stage CI bot restriction only; follow-up patch',
        app_source_sha=APP_SHA, evidence_run_id=RUN, evidence_job_id=JOB,
        evidence_artifact_id=ARCHIVES['verification.zip'][0], evidence_archive_sha256=ARCHIVES['verification.zip'][1],
        evidence_report_sha256=PRIOR_REPORT, prior_exe_sha256=PRIOR_EXE,
        generated_source_archive_sha256=ARCHIVES['generated.zip'][1], generated_source_files_identical=21,
        current_exe_sha256=sha(candidate), site_reaccessed=False)

if __name__ == '__main__':
    mode, *args = sys.argv[1:]
    if mode == 'fetch': fetch(Path(args[0]))
    elif mode == 'sources': sources(Path(args[0]), Path(args[1]))
    elif mode == 'native': native(*(Path(x) for x in args))
    else: raise SystemExit('Unknown release evidence mode')
