"""Rebuild the unchanged candidate locally. Never package, sign, or publish it."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import re
import shutil
import subprocess as sp
import sys
import urllib.request
from urllib.parse import urlsplit
import zipfile

HERE = Path(__file__).resolve().parent
PINS = json.loads((HERE / 'pins.json').read_text(encoding='utf-8'))
CHAIN = ('103','104','105','106','107','108','110','111','112','120','121','122',
         '123','124','125','125_polish','125_popup','125c','125d','125d_christmas','126_delivery')

def sha(path: Path) -> str:
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()

def run(args: list[str], cwd: Path, env=None, capture=False):
    result = sp.run(args, cwd=cwd, env=env, check=True, text=True,
                    stdout=sp.PIPE if capture else None, timeout=1200)
    return result.stdout.strip() if capture else None

class SafeRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        u = urlsplit(newurl)
        if u.scheme != 'https' or not (u.hostname == 'github.com' or (u.hostname or '').endswith('.githubusercontent.com')):
            raise RuntimeError('Unexpected dependency-lock download redirect')
        return super().redirect_request(req, fp, code, msg, headers, newurl)

def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source', type=Path, help='Optional exact, clean Git checkout')
    parser.add_argument('--out', type=Path, required=True, help='New directory; never an installed profile')
    args = parser.parse_args()
    if os.name != 'nt' or sys.version_info[:2] != (3,12):
        parser.error('Windows x64 and Python 3.12 required')
    for tool in ('git', 'rustup'):
        if not shutil.which(tool):
            parser.error(f'{tool} is missing; use a Windows development machine with the MSVC C++ build tools')
    out = args.out.resolve()
    out.mkdir(parents=True, exist_ok=False)
    source = args.source.resolve(strict=True) if args.source else out / 'source'
    if args.source is None:
        source.mkdir()
        run(['git','init'], source)
        run(['git','remote','add','origin','https://github.com/hwigoat/Hwigoat-Rust.git'], source)
        run(['git','fetch','--depth=1','origin',PINS['source_sha']], source)
        run(['git','checkout','--detach','FETCH_HEAD'], source)
    head = run(['git','rev-parse','HEAD'], source, capture=True)
    if head != PINS['source_sha'] or run(['git','status','--porcelain'], source, capture=True):
        raise RuntimeError('Candidate checkout is not the exact clean pinned source')
    archive = source / 'hwigoat-source.zip'
    data = archive.read_bytes()
    blob = hashlib.sha1(b'blob ' + str(len(data)).encode() + b'\0' + data).hexdigest()
    if blob != PINS['source_zip_git_blob']:
        raise RuntimeError('Historical source archive Git blob mismatch')
    work = out / 'work'
    with zipfile.ZipFile(archive) as z:
        if z.testzip() is not None:
            raise RuntimeError('Source archive CRC error')
        for item in z.infolist():
            p = PurePosixPath(item.filename)
            if p.is_absolute() or '..' in p.parts or '\\' in item.filename or ':' in item.filename:
                raise RuntimeError('Unsafe source archive member')
        z.extractall(work)
    for version in CHAIN:
        run([sys.executable,str(source / f'ci/prepare_{version}.py'),str(work)], source)
    for relative, expected in PINS['generated_source_normalized_sha256'].items():
        actual = hashlib.sha256((work / relative).read_bytes().replace(b'\r\n',b'\n')).hexdigest()
        if actual != expected:
            raise RuntimeError('Generated candidate differs from verified artifact: ' + relative)
    run([sys.executable,str(work / 'make_brand.py')], source)
    opener = urllib.request.build_opener(SafeRedirect())
    with opener.open('https://github.com/hwigoat/Hwigoat-Rust/releases/download/v1.2.5/Cargo.lock', timeout=45) as response:
        lock = response.read(1024 * 1024 + 1)
    if len(lock) > 1024 * 1024 or hashlib.sha256(lock).hexdigest() != PINS['cargo_lock_sha256']:
        raise RuntimeError('Published dependency lock mismatch')
    text, count = re.subn(r'(?m)(^name = "hwigoat-rust"\r?\nversion = ")1\.2\.5(")',r'\g<1>1.2.6\2',lock.decode('utf-8'))
    if count != 1:
        raise RuntimeError('Expected one historical root package version in Cargo.lock')
    project = work / 'project'
    (project / 'Cargo.lock').write_text(text, encoding='utf-8', newline='')
    toolchain = PINS['rust_toolchain']
    run(['rustup','toolchain','install',toolchain,'--profile','minimal','--no-self-update'], source)
    run(['rustup','target','add','x86_64-pc-windows-msvc','--toolchain',toolchain], source)
    env = dict(os.environ, CARGO_TARGET_DIR=str(out / 'target'))
    for command in ('test', 'build'):
        flags = ['--release'] if command == 'build' else []
        run(['rustup','run',toolchain,'cargo',command,*flags,'--locked','--target','x86_64-pc-windows-msvc'], project, env)
    binary = out / 'target/x86_64-pc-windows-msvc/release/hwigoat-rust.exe'
    run(['git','diff','--exit-code'], source)
    manifest = dict(source_sha=head, binary_sha256=sha(binary), executable=str(binary), source_root=str(source),
                    work_root=str(work), windows=platform.platform(), python=platform.python_version(),
                    rust=run(['rustup','run',toolchain,'rustc','--version'],source,capture=True),
                    lock_sha256=sha(project / 'Cargo.lock'), generated_source_artifact=PINS['generated_artifact_id'],
                    pins_sha256=sha(HERE / 'pins.json'), prior_binary_sha256=PINS['prior_binary_sha256'],
                    byte_identical_to_prior_run=sha(binary)==PINS['prior_binary_sha256'],
                    scope='same pinned source rebuilt; not a release or signed installer', release_approved=False)
    (out / 'build-manifest.json').write_text(json.dumps(manifest,indent=2)+'\n',encoding='utf-8')
    print('PREPARED: ' + str(out / 'build-manifest.json'))
    print('No binary uploaded, no updater installed, no website contacted by this preparation.')

if __name__ == '__main__':
    main()
