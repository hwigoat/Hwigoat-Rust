"""Verify stock public 1.2.5d -> public 1.2.6 through the normal Windows UI.
The test downloads ONLY the old installer before the app starts. No staged new
bundle, agent command, IPC, CDP, injected page script, private key or API token.
Only allowlisted public URLs, hashes, version labels and verdicts are exported.
"""
from __future__ import annotations
import base64
import ctypes as C
from ctypes import wintypes as W
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import re
import subprocess as sp
import sys
import tempfile
import threading
import time
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.parse import urlsplit
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

OLD_TAG='1.2.5d_pb'
OLD_ID='261209_1.2.6b'
NEW_ID='261211_1.2.6'
NEW_TAG='v'+NEW_ID
BASE='https://github.com/hwigoat/Hwigoat-Rust/releases/download/'
LIST='https://api.github.com/repos/hwigoat/Hwigoat-Rust/releases?per_page=30'
OLD_FILE='Hwigoat_Rust_Setup_v1.2.5d_pb_x64.exe'
NEW_FILE='Hwigoat_Rust_Setup_v261211_1.2.6_x64.exe'
OLD_SETUP_SHA='90850329efd3cf8f824c9e92560d9f28d4fcd3316577772caa1634485f1e4893'
OLD_EXE_SHA='aa2fd32e0e9c89755570e612dfb81925595cdf381cc766a8ca9133b0145ce59f'
NEW_SETUP_SHA='e08576a95f278864821f94a48a7a65a3bbafc6797b10b8bee892280a40713e21'
NEW_EXE_SHA='739e1d9d9d3c9551209b0407773b4d479a82f33da15ef6403cd128b5fae24e53'
RELEASE_SHA='a5b3e3dafab168698ae9e55a6ffc8bad7b37c0b0'
PUBLIC_KEY='HB3IZ9jga4h2afH7eHeHncWv4sH3WwDr96CbZnmDCb8='
PINS={
 'update.json':'0ad0d1bac7e52428bb21b74d37d697ffdaa59a4be61ac4fd4551e47c86a6fb4c',
 'update.sig':'af9ab70488345c052995199b26e88061fdbb9dbf99a94e8fac3c33fdb404827c',
 'release-proof.json':'2732cbdc6e1bc3b277deaa596f83d1a98b30a8a85c73720a9c4d7c06f60e8f9b'}
MENU='\uc124\uc815 \ubc0f \uae30\ub85d'
ABOUT='\ube0c\ub77c\uc6b0\uc800 \uc815\ubcf4'
AUTO='\uc790\ub3d9 \uc5c5\ub370\uc774\ud2b8'
RESTART='\uc9c0\uae08 \uc5c5\ub370\uc774\ud2b8\ud558\uace0 \uc7ac\uc2dc\uc791'
CURRENT='\ud604\uc7ac \ubc84\uc804 '
NEW_LABEL='\uc0c8 \ubc84\uc804 1.2.6'
PHASES={'checking','downloading','ready','installing','installed','current','error','disabled','unavailable'}

class Failure(RuntimeError):pass

def require(ok,code):
    if not ok:raise Failure(code)

def sha(path):
    with Path(path).open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def read_json(path):
    # Do not use CRT fopen here: its sharing flags can deny atomic replacement.
    # Match the app's nonexclusive reader, including FILE_SHARE_DELETE.
    k=C.WinDLL('kernel32',use_last_error=True)
    create=k.CreateFileW;create.argtypes=[W.LPCWSTR,W.DWORD,W.DWORD,C.c_void_p,W.DWORD,W.DWORD,W.HANDLE];create.restype=W.HANDLE
    read=k.ReadFile;read.argtypes=[W.HANDLE,C.c_void_p,W.DWORD,C.POINTER(W.DWORD),C.c_void_p];read.restype=W.BOOL
    close=k.CloseHandle;close.argtypes=[W.HANDLE];close.restype=W.BOOL
    h=create(str(path),0x80000000,7,None,3,0x80,None)
    if h in (None,C.c_void_p(-1).value):return {}
    try:
        buf=C.create_string_buffer(65537);count=W.DWORD()
        if not read(h,buf,len(buf),C.byref(count),None) or count.value>65536:return {}
        return json.loads(buf.raw[:count.value].decode('utf-8-sig'))
    except (OSError,ValueError):return {}
    finally:close(h)

class PublicRedirects(HTTPRedirectHandler):
    def redirect_request(self,req,fp,code,msg,headers,newurl):
        u=urlsplit(newurl)
        require(u.scheme=='https' and u.hostname in {'github.com','api.github.com','objects.githubusercontent.com','release-assets.githubusercontent.com'} and not u.username and u.port in (None,443),'public_download_redirect_rejected')
        return super().redirect_request(req,fp,code,msg,headers,newurl)

def fetch(url,limit=2<<20):
    req=Request(url,headers={'User-Agent':'Hwigoat-Public-Update-Verification'})
    with build_opener(PublicRedirects()).open(req,timeout=60) as r:
        require(r.status==200,'public_metadata_http_failure')
        b=r.read(limit+1)
    require(0<len(b)<=limit,'public_download_size_invalid')
    return b


def main():
    require(os.name=='nt' and os.environ.get('GITHUB_ACTIONS')=='true','dedicated_disposable_windows_runner_required')
    out=Path(sys.argv[1]).resolve();out.mkdir(parents=True,exist_ok=True)
    sys.path.insert(0,str(Path(sys.argv[2]).resolve()))
    from compare import Windows,bind
    w=Windows();u=C.WinDLL('user32');k=C.WinDLL('kernel32')
    image=bind(k,'QueryFullProcessImageNameW',W.BOOL,W.HANDLE,W.DWORD,W.LPWSTR,C.POINTER(W.DWORD))
    exit_code=bind(k,'GetExitCodeProcess',W.BOOL,W.HANDLE,C.POINTER(W.DWORD))
    cursor=bind(u,'SetCursorPos',W.BOOL,C.c_int,C.c_int)
    mouse=bind(u,'mouse_event',None,W.DWORD,W.DWORD,W.DWORD,W.DWORD,C.c_size_t)
    lab=Path(tempfile.mkdtemp(prefix='public-update-',dir=os.environ['RUNNER_TEMP']))
    local=lab/'local';roaming=lab/'roaming';temp=lab/'temp'
    for p in (local,roaming,temp,lab/'input'):p.mkdir()
    setup=local/'HwigoatRustSetup';profile=local/'HwigoatRust'/'session.json'
    exe=local/'Programs'/'Hwigoat Rust'/'Hwigoat Rust.exe'
    ledger=setup/'installed-version.txt';pending=setup/'pending-update'
    env={key:value for key,value in os.environ.items() if not key.upper().startswith(('HWIGOAT_','WEBVIEW2_')) and key.upper() not in ('UPDATE_SIGNING_KEY','GH_TOKEN','GITHUB_TOKEN')}
    env.update(LOCALAPPDATA=str(local),APPDATA=str(roaming),TEMP=str(temp),TMP=str(temp))
    report=dict(status='running',verification_source_sha=os.environ.get('GITHUB_SHA'),stock_tag=OLD_TAG,
        release_tag=NEW_TAG,release_commit=RELEASE_SHA,run_id=os.environ.get('GITHUB_RUN_ID'),
        urls=dict(stock_installer=BASE+OLD_TAG+'/'+OLD_FILE,public_release_list=LIST,
            released_installer=BASE+NEW_TAG+'/'+NEW_FILE,manifest=BASE+NEW_TAG+'/update.json',signature=BASE+NEW_TAG+'/update.sig'),
        normal_entry='stock installer normal launch -> automatic startup check -> About -> Update now and restart',
        no_manual_pending_or_cache=True,no_agent_invocation=True,no_private_signing_key=True,
        no_product_build_or_modification=True,phases=[],checks=[])
    stop=threading.Event();guard=threading.Lock();started=time.monotonic();process=None;hwnd=None;stage='initialize'
    current_state={}
    def record_state():
        nonlocal current_state
        previous=None
        while not stop.is_set():
            state=read_json(setup/'upgrade-state.json')
            if state.get('phase') in PHASES:
                with guard:current_state=state
                identity=(state.get('phase'),state.get('version'))
                if identity!=previous:
                    v=state.get('version','')
                    row=dict(phase=state['phase'],version=v if v in ('',OLD_ID,NEW_ID) else 'unexpected_version',elapsed_seconds=round(time.monotonic()-started,2))
                    with guard:report['phases'].append(row)
                    previous=identity
            stop.wait(.01)
    observer=threading.Thread(target=record_state,daemon=True)
    def state():
        with guard:return dict(current_state)
    def check(ok,name):
        require(ok,name);report['checks'].append(name);print('PASS:',name,flush=True)
    def wait(fn,code,seconds=45):
        end=time.monotonic()+seconds
        while time.monotonic()<end:
            found=fn()
            if found:return found
            time.sleep(.1)
        raise Failure(code)
    class Process:
        def __init__(self,pid):
            self.pid=pid;self.handle=w.open(0x1000,False,pid)
            require(bool(self.handle),'process_read_handle_failed')
        def poll(self):
            code=W.DWORD()
            return None if exit_code(self.handle,C.byref(code)) and code.value==259 else code.value
        def close(self):
            if self.handle:w.close(self.handle);self.handle=None
    def find_browser(exclude=None):
        for pid,(_,name) in w.rows().items():
            if name!='hwigoat rust.exe' or pid==exclude:continue
            h=w.open(0x1000,False,pid)
            if not h:continue
            try:
                size=W.DWORD(32768);buf=C.create_unicode_buffer(size.value)
                if image(h,0,buf,C.byref(size)) and os.path.normcase(buf.value)==os.path.normcase(str(exe)):
                    return Process(pid)
            finally:w.close(h)
        return None
    def snap():
        require(process is not None and process.poll() is None,'browser_exited_before_ui_verification')
        r=sp.run([sys.executable,str(Path(__file__).with_name('uia_126_snapshot.py')),str(hwnd)],capture_output=True,timeout=20,creationflags=sp.CREATE_NO_WINDOW)
        require(r.returncode==0,'native_uia_snapshot_failed')
        return json.loads(r.stdout.decode('utf-8-sig'))
    def button(name,data=None):
        items=(data or snap())['items']
        rows=[x for x in items if x['name']==name and x['type']=='ControlType.Button' and x['enabled']]
        return rows[0] if len(rows)==1 else None
    def click(name):
        target=wait(lambda:button(name),'normal_ui_control_not_available')
        require(w.foreground()==hwnd,'browser_foreground_lost')
        require(cursor(round(target['x']),round(target['y'])),'native_pointer_failed')
        mouse(2,0,0,0,0);mouse(4,0,0,0,0);time.sleep(.25)
    def version_shown(version):
        return any(x['name'].startswith(CURRENT+version) for x in snap()['items'])
    class Fixture(BaseHTTPRequestHandler):
        def log_message(self,*args):pass
        def do_GET(self):
            body=b'<!doctype html><meta charset="utf-8"><title>Public update verification</title><h1>Public update verification page</h1>'
            self.send_response(200);self.send_header('Content-Type','text/html; charset=utf-8');self.send_header('Content-Length',str(len(body)));self.end_headers();self.wfile.write(body)
    server=ThreadingHTTPServer(('127.0.0.2',0),Fixture)
    server_thread=threading.Thread(target=server.serve_forever,daemon=True);server_thread.start()
    try:
        stage='download-stock-only'
        old_bytes=fetch(BASE+OLD_TAG+'/'+OLD_FILE,128<<20)
        check(hashlib.sha256(old_bytes).hexdigest()==OLD_SETUP_SHA,'stock_public_installer_hash_matches')
        stock=lab/'input'/OLD_FILE;stock.write_bytes(old_bytes)
        del old_bytes
        old_manifest=fetch(BASE+OLD_TAG+'/update.json',8192);old_sig=fetch(BASE+OLD_TAG+'/update.sig',1024)
        Ed25519PublicKey.from_public_bytes(base64.b64decode(PUBLIC_KEY)).verify(base64.b64decode(old_sig,validate=True),old_manifest)
        m=json.loads(old_manifest)
        check(m==dict(Version=OLD_TAG,SHA256=OLD_SETUP_SHA,Size=stock.stat().st_size,File=OLD_FILE),'stock_public_manifest_signature_verified')
        origin='http://127.0.0.2:'+str(server.server_port)+'/fixture'
        entry=dict(url=origin,title='Public update verification')
        profile.parent.mkdir()
        profile.write_text(json.dumps(dict(auto_update=True,auto_release=False,light=True,bookmarks=[dict(title='Preserved test bookmark',url='https://example.org/')],tabs=[entry],active=0,windows=[dict(tabs=[entry],active=0)])),encoding='utf-8')
        check(not setup.exists() and not exe.exists(),'initial_install_receipt_agent_pending_and_cache_all_absent')
        check(not any(local.rglob(NEW_FILE)),'new_installer_absent_before_stock_start')
        observer.start()
        stage='stock-install-and-normal-startup'
        # Normal installer entry. It launches the normal browser itself.
        with (lab/'installer-private.log').open('wb') as log:
            installer=sp.Popen([str(stock)],cwd=stock.parent,env=env,stdin=sp.PIPE,stdout=log,stderr=log)
            installer.communicate(input=b'\r\n',timeout=180)
        check(installer.returncode==0,'stock_installer_normal_entry_success')
        check(ledger.read_text().strip()==OLD_ID and sha(exe)==OLD_EXE_SHA,'installed_stock_receipt_and_browser_bytes_exact')
        check(sha(setup/('update-agent-'+OLD_ID+'.exe'))==OLD_SETUP_SHA,'installed_stock_agent_is_exact_published_binary')
        process=wait(find_browser,'stock_normal_browser_missing');hwnd=w.get_window(process);w.focus(hwnd,process)
        stage='normal-about-and-startup-discovery'
        click(MENU);click(ABOUT)
        wait(lambda:version_shown('1.2.5d'),'stock_version_not_visible_in_about')
        check(read_json(profile).get('auto_update') is True and button(AUTO) is not None,'automatic_updates_on_in_normal_profile_and_ui')
        ready=wait(lambda:state() if state().get('phase') in ('ready','error','current') else None,'stock_public_discovery_timed_out',240)
        if ready['phase']=='error':raise Failure('stock_agent_public_discovery_error')
        check(ready['phase']=='ready' and ready.get('version')==NEW_ID,'stock_agent_selected_published_126')
        with guard:phases=list(report['phases'])
        check(all(p in [x['phase'] for x in phases] for p in ('checking','downloading','ready')),'fresh_public_lookup_download_and_ready_observed')
        stage='verify-app-downloaded-payload'
        downloaded=pending/NEW_FILE
        check(downloaded.is_file() and sha(downloaded)==NEW_SETUP_SHA,'app_downloaded_installer_matches_public_sha256')
        report['downloaded_installer_sha256']=sha(downloaded)
        manifest_bytes=(pending/'update.json').read_bytes();sig_bytes=(pending/'update.sig').read_bytes()
        check(hashlib.sha256(manifest_bytes).hexdigest()==PINS['update.json'] and hashlib.sha256(sig_bytes).hexdigest()==PINS['update.sig'],'downloaded_public_manifest_and_signature_exact')
        Ed25519PublicKey.from_public_bytes(base64.b64decode(PUBLIC_KEY)).verify(base64.b64decode(sig_bytes,validate=True),manifest_bytes)
        check(json.loads(manifest_bytes)==dict(Version=NEW_ID,SHA256=NEW_SETUP_SHA,Size=downloaded.stat().st_size,File=NEW_FILE),'app_downloaded_payload_signature_size_and_hash_verified')
        # Independent public read only AFTER the stock app downloaded the payload.
        listing=json.loads(fetch(LIST));released=[x for x in listing if x.get('tag_name')==NEW_TAG and not x.get('draft')]
        check(len(released)==1 and released[0]['target_commitish']==RELEASE_SHA,'same_release_visible_in_actual_public_list')
        assets={x['name']:x for x in released[0]['assets']}
        check(assets[NEW_FILE]['browser_download_url']==BASE+NEW_TAG+'/'+NEW_FILE and assets[NEW_FILE]['digest']=='sha256:'+NEW_SETUP_SHA,'public_asset_url_and_digest_confirmed')
        proof_bytes=fetch(BASE+NEW_TAG+'/release-proof.json')
        check(hashlib.sha256(proof_bytes).hexdigest()==PINS['release-proof.json'] and json.loads(proof_bytes)['candidate_exe_sha256']==NEW_EXE_SHA,'public_release_proof_binds_expected_app_binary')
        data=wait(lambda:snap() if button(RESTART) is not None else None,'normal_update_restart_action_missing')
        check(any(CURRENT+'1.2.5d' in x['name'] and NEW_LABEL in x['name'] for x in data['items']),'about_shows_stock_and_new_release_before_restart')
        stage='native-update-now-click'
        old_process=process;old_pid=process.pid
        click(RESTART)
        wait(lambda:old_process.poll() is not None,'normal_update_did_not_close_old_browser',45)
        check(old_process.poll()==0,'old_browser_normal_exit_after_update_click')
        stage='stock-signed-install-and-relaunch'
        wait(lambda:ledger.exists() and ledger.read_text().strip()==NEW_ID,'signed_update_did_not_commit_new_receipt',180)
        process=wait(lambda:find_browser(exclude=old_pid),'updater_did_not_relaunch_new_browser',90)
        old_process.close();hwnd=w.get_window(process);w.focus(hwnd,process)
        check(sha(exe)==NEW_EXE_SHA,'automatically_installed_executable_matches_release_proof')
        check(sha(Path(str(exe)+'.previous'))==OLD_EXE_SHA,'exact_stock_browser_preserved_for_rollback')
        check(sha(setup/('update-agent-'+NEW_ID+'.exe'))==NEW_SETUP_SHA,'installed_new_agent_matches_downloaded_public_installer')
        check(not pending.exists(),'verified_pending_payload_consumed_by_stock_agent')
        stage='restarted-normal-ui'
        click(MENU);click(ABOUT)
        wait(lambda:version_shown('1.2.6'),'restarted_normal_ui_does_not_show_126')
        check(process.poll() is None,'updater_relaunched_normal_126_window')
        saved=read_json(profile)
        check(saved.get('auto_update') is True and saved.get('light') is True and any(x.get('url')=='https://example.org/' for x in saved.get('bookmarks',[])),'automatic_update_and_profile_preferences_preserved')
        check(any(x.get('url')==origin for x in saved.get('tabs',[])),'normal_tab_session_preserved')
        wait(lambda:state().get('phase') in ('current','error'),'new_app_startup_check_did_not_finish',240)
        check(state().get('phase')=='current','restarted_126_reports_no_newer_signed_release')
        report.update(status='passed',stock_executable_sha256=OLD_EXE_SHA,installed_executable_sha256=sha(exe),installation_receipt=NEW_ID,
            installed_public_manifest_verified=True,signed_install_and_automatic_relaunch='passed',
            url_evidence='stock release endpoints plus observed checking/downloading/ready and exact downloaded signed bytes; no TLS interception')
        stage='normal-final-close'
        require(w.message(hwnd,0x0010,0,0),'normal_close_request_failed')
        wait(lambda:process.poll() is not None,'restarted_browser_normal_close_failed',20)
        check(process.poll()==0,'restarted_browser_normal_close_success')
        stage='completed'
    except Exception as error:
        report.update(status='failed',stage=stage,error=str(error) if isinstance(error,Failure) else 'test_error_'+type(error).__name__)
        raw=str(state().get('message','')).casefold()
        report['stock_agent_phase']=state().get('phase','not_observed')
        p=pending/NEW_FILE
        report['downloaded_payload_present_at_failure']=p.is_file()
        if p.is_file():
            report['downloaded_payload_size_at_failure']=p.stat().st_size
            report['downloaded_payload_sha256_at_failure']=sha(p)
        report['ledger_is_still_stock_at_failure']=ledger.exists() and ledger.read_text().strip()==OLD_ID
        try:
            known={'update-agent-'+OLD_ID+'.exe':'stock_update_agent','hwigoat_rust_setup_v261211_1.2.6_x64.exe':'candidate_installer'}
            report['live_process_roles_at_failure']=sorted({known[name] for _,name in w.rows().values() if name in known})
            report['ui_reports_update_error']=any(x['name']=='\uc5c5\ub370\uc774\ud2b8\ub97c \uc644\ub8cc\ud558\uc9c0 \ubabb\ud588\uc2b5\ub2c8\ub2e4. \uc885\ub8cc \uc2dc \ub2e4\uc2dc \ud655\uc778\ud569\ub2c8\ub2e4.' for x in snap()['items'])
        except Exception:report['failure_diagnostic_complete']=False
        if match:=re.search(r'http (\d{3})',raw):report['public_http_status']=int(match[1])
        for term,label in [('signature invalid','signature_invalid'),('untrusted','untrusted_url'),('timeout','network_timeout'),('no such host','dns_error'),('signing key','embedded_key_missing'),('tag mismatch','signed_tag_mismatch'),('size mismatch','size_mismatch')]:
            if term in raw:report['stock_agent_error_kind']=label;break
    finally:
        if process is not None and process.poll() is None and hwnd:
            w.message(hwnd,0x0010,0,0)
            end=time.monotonic()+15
            while process.poll() is None and time.monotonic()<end:time.sleep(.1)
        if process is not None:process.close()
        stop.set()
        if observer.is_alive():observer.join(timeout=3)
        server.shutdown();server.server_close();server_thread.join(timeout=3)
        report['stage']=stage
        (out/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
        print(json.dumps(report,indent=2),flush=True)
    return 0 if report['status']=='passed' else 1

if __name__=='__main__':
    raise SystemExit(main())
