"""Generate the bridge on top of the exact Christmas build chain."""
from pathlib import Path
import subprocess,sys,zipfile,hashlib,shutil
def patch(p,a,b,n=1):
    t=p.read_text(encoding='utf8')
    if t.count(a)!=n:raise RuntimeError((p,a,t.count(a)))
    p.write_text(t.replace(a,b),encoding='utf8')
root=Path(sys.argv[1])
here=Path(__file__).parent
assert not root.exists()
src=Path('hwigoat-source.zip')
b=src.read_bytes()
assert hashlib.sha1(b'blob '+str(len(b)).encode()+b'\0'+b).hexdigest()=='fd77a49aac22cf93a08d7a59dcd3ee4cc4da1a58'
with zipfile.ZipFile(src) as z:z.extractall(root)
for stage in '103 104 105 106 107 108 110 111 112 120 121 122 123 124 125 125_polish 125_popup 125c 125d 125d_christmas 126_delivery'.split():
    subprocess.run([sys.executable,f'ci/prepare_{stage}.py',str(root)],check=True)
    if len(sys.argv)>2 and stage==sys.argv[2]:
        shutil.copyfile(here/'discover_test.go',root/'discover_test.go')
        if stage!='124':shutil.copyfile(here/'tag_compat_test.go',root/'tag_compat_test.go')
        (root/'prebuilt.exe').write_bytes(b'transport test only')
        sys.exit(0)
subprocess.run([sys.executable,str(root/'make_brand.py')],check=True)
old='261211_1.2.6'
# Internal monotone receipt for a CI-only transaction. No tag or public release.
bridge='1.2.7'
p=root/'project/src/main.rs'
ui=root/'project/src/ui.html'
patch(root/'setup.go',f'const deploymentID = "{old}"',f'const deploymentID = "{bridge}"')
patch(root/'upgrade_123_test.go',f'const id="{old}"','const id="261214_1.2.6"',2)
patch(root/'upgrade_123_test.go','if id!=deploymentID{','if !newer(deploymentID,id){')
patch(root/'upgrade_123_test.go','if deploymentID!=id ||','if !newer(deploymentID,id) ||')
patch(root/'setup.go','if runUpgradeMode(root)','if runChoice(root)||runUpgradeMode(root)')
patch(p,f'update-agent-{old}.exe',f'update-agent-{bridge}.exe',2)
# Keep stable update discovery and its format independent from this choice.
patch(p,'    wait_upgrade_install()?;', '''    wait_upgrade_install()?;
    if next_committed()? {return Ok(());}''')
patch(p,'fn upgrade_request()', (here/'choice.rs').read_text(encoding='utf8')+'\nfn upgrade_request()')
patch(p,'let mut restart_upgrade:Option<u64>=None;', 'let mut restart_upgrade:Option<u64>=None; let mut explicit_beta=false;')
patch(p,'"upgrade_later"=>{upgrade_dismissed=true;},','''"upgrade_later"=>{upgrade_dismissed=true;},
                                        "next_confirm" if app.panel && app.panel_page=="about" &&
                                            app.tabs.get(app.active).is_some_and(|t|!t.private && t.id==c.id) => {
                                            if startup_agent.is_some() || upgrade.phase=="ready" {
                                                app.notice="정식 업데이트 확인을 마치고 다시 시도하세요.".into();app.sync();
                                            } else { explicit_beta=true;restart_upgrade=Some(id); }
                                        },''')
patch(p,'if saved&&spawn_upgrade("--upgrade-restart",&request,Some(&upgrade.version)).is_some(){',
    '''if saved && (if explicit_beta { start_choice(&request) } else {
                    spawn_upgrade("--upgrade-restart",&request,Some(&upgrade.version)).is_some()
                }) {''')
patch(ui,'<p id="upgradeVersion">',(here/'settings.html').read_text(encoding='utf8')+'<p id="upgradeVersion">')
patch(ui,'function send(action,', (here/'settings.js').read_text(encoding='utf8')+'\nfunction send(action,')
patch(ui,'$("updateToggle").setAttribute','renderChoice(s);$("updateToggle").setAttribute')
for name in ['choice.go','return.go','choice_test.go','ready_windows.go','ready_other.go']:
    shutil.copy(here/name,root/name)
# Exclude GitHub prereleases even if a future prerelease has a parseable tag.
patch(root/'update.go','Tag_name string; Draft bool;', 'Tag_name string; Draft bool; Prerelease bool;')
for file in ['upgrade_123.go','update.go']:
    patch(root/file,'if r.Draft||!ok||','if r.Draft||r.Prerelease||!ok||')

patch(root/'setup.go','return writeInstalledVersion(root,deploymentID)', '''if err=anchor(root,true);err!=nil{return err}
        if err=registerReturn(root);err!=nil{return err}
        return writeInstalledVersion(root,deploymentID)''')

archive=Path('runtime/Hwigoat-The-Next-1.3.0b-pb-Windows-x64.zip')
if archive.exists():
    assert hashlib.sha256(archive.read_bytes()).hexdigest()=="433c37ee557ee275e101c40b8911cdabed84c26696a4125e4af1ef807baa6842"
    assert 0<archive.stat().st_size<=384<<20
    assert archive.stat().st_size==252666355
elif __import__('os').environ.get('GITHUB_ACTIONS')=='true':
    raise SystemExit('missing verified beta artifact')
patch(root/'setup.go','if automatic{_ = os.Setenv("HWIGOAT_AUTOMATIC","1")}', '''if !automatic || !verifiedDelivery(root) {
        alert("기존 휘고트의 서명된 업데이트를 통해서만 적용할 수 있습니다.")
        os.Exit(2)
    }
    _ = os.Setenv("HWIGOAT_AUTOMATIC","1")''')

# Reuse the local trusted chrome and its existing clipped flyout surface.
patch(p,'upgrade_banner:bool,','upgrade_banner:bool,invite:bool,')
patch(p,'upgrade_banner:false,','upgrade_banner:false,invite:false,',2)
patch(p,'"upgrade_banner":self.upgrade_banner,','"upgrade_banner":self.upgrade_banner,"next_invite":self.invite,')
patch(p,'fn close_transients(&mut self){','fn close_transients(&mut self){\n    self.invite=false;')
patch(p,'if escape&&self.download_preview{','if escape&&self.invite{self.hide_invite();return;}\n    if escape&&self.download_preview{')
patch(p,'let popup=self.download_preview&&','let popup=(self.download_preview||self.invite)&&')
patch(p,'if open{self.close_suggestions();}', 'if open{self.invite=false;self.close_suggestions();}')
patch(p,'let next=if allowed{value}else{0};','let next=if allowed{value}else{0};\n        if next>0 && self.invite{self.invite=false;self.sync();}')
patch(p,'self.saved.idle_snow && !self.panel','self.saved.idle_snow && !self.invite && !self.panel')
patch(p,'fn run_multi()', (here/'invite.rs').read_text(encoding='utf8')+'\nfn run_multi()')
patch(p,'let mut upgrade_dismissed=false;', 'let mut invitation=NextInvite::new(&base);\n    let mut upgrade_dismissed=false;')
patch(p,'Msg::HostActivity(tab)=>{if tab==0||app.active_id()==Some(tab){',
    'Msg::HostActivity(tab)=>{if tab==0||app.active_id()==Some(tab){invitation.typing();')
patch(p,'if now>=next_status{','''let invite_due=invitation.tick(&mut windows,now,
            startup_agent.is_none() && upgrade.phase!="ready" && active_drag.is_none());
        if now>=next_status{''')
patch(p,'if startup_agent.is_some(){schedule(next_upgrade_poll);}', '''if let Some(t)=invite_due{schedule(t);}
        if startup_agent.is_some(){schedule(next_upgrade_poll);}''')
patch(p,'"next_confirm" if app.panel', '''"invite_try"|"invite_later" if app.invite && app.active_id()==Some(c.id) => {
                                            if c.action=="invite_try" && NextInvite::available(app) {
                                                app.panel=true;
                                                app.panel_page="about";
                                                app.show();
                                                let _=app.chrome.focus();
                                                let _=app.chrome.evaluate_script("openChoice()");
                                            } else {app.hide_invite();}
                                        },
                                        "next_confirm" if app.panel''')
patch(ui,'</style><body>',(here/'invite.css').read_text(encoding='utf8')+'</style><body>'+(here/'invite.html').read_text(encoding='utf8'))
