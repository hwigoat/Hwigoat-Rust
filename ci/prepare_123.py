"""1.2.3 RC: quiet lifecycle updates, verified startup choice and upgrade center."""
from pathlib import Path
import sys, shutil
root=Path(sys.argv[1]); here=Path(__file__).parent

def edit(name,changes):
    p=root/name; s=p.read_text(encoding='utf-8')
    for old,new,count in changes:
        if s.count(old)!=count: raise RuntimeError(f'{name}: expected {count} of {old[:100]!r}, got {s.count(old)}')
        s=s.replace(old,new)
    p.write_text(s,encoding='utf-8')
for name in ('project/Cargo.toml','project/src/ui.html','test_ui.py','setup.go','make_brand.py'):
    p=root/name; s=p.read_text(encoding='utf-8'); assert '1.2.2' in s,name; p.write_text(s.replace('1.2.2','1.2.3'),encoding='utf-8')
for name in ('upgrade_123.go','upgrade_123_test.go','upgrade_windows.go','upgrade_other.go'):
    shutil.copyfile(here/name,root/name)
edit('make_brand.py',[('0xFEEF04BD,0x10000,0x10002,0x20000,0x10002,0x20000','0xFEEF04BD,0x10000,0x10002,0x30000,0x10002,0x30000',1)])
edit('setup.go',[
('if handleUpdateMode(root){return}', 'if runUpgradeMode(root)||handleUpdateMode(root){return}',1),
('c.Stdin = os.Stdin\n\treturn c.Run()', 'if os.Getenv("HWIGOAT_AUTOMATIC")=="1"{hideUpgradeProcess(c)}else{c.Stdin=os.Stdin}\n\treturn c.Run()',1),
('b, e := exec.Command("reg.exe", "query", k, "/v", "pv", v).Output()', 'c:=exec.Command("reg.exe", "query", k, "/v", "pv", v);if os.Getenv("HWIGOAT_AUTOMATIC")=="1"{hideUpgradeProcess(c)};b,e:=c.Output()',1),
('c := exec.CommandContext(ctx, exe)\n\tc.Dir', 'c := exec.CommandContext(ctx, exe)\n\tif os.Getenv("HWIGOAT_AUTOMATIC")=="1"{hideUpgradeProcess(c)}\n\tc.Dir',1),
('out = io.MultiWriter(os.Stdout, f)', 'if automatic{out=f}else{out=io.MultiWriter(os.Stdout,f)}',1),
# An automatic patch must not start a WebView2 runtime bootstrapper. Manual
# repair remains possible and no installer UI can appear unexpectedly.
('if !webInstalled() {\n\t\tp := filepath.Join(tmp, "WebView2Setup.exe")','if !webInstalled() {\n        if os.Getenv("HWIGOAT_AUTOMATIC")=="1"{return errors.New("WebView2 Runtime unavailable; use the official manual installer to repair") }\n\t\tp := filepath.Join(tmp, "WebView2Setup.exe")',1),
])
edit('project/src/main.rs',[
('struct App {suggest_height:u32,','''#[derive(Clone,Default,Serialize,Deserialize,PartialEq,Eq)]
struct UpgradeState{request:String,phase:String,version:String,message:String}
struct App {upgrade:UpgradeState,upgrade_banner:bool,suggest_height:u32,''',1),
('App{suggest_height:0,','App{upgrade:UpgradeState::default(),upgrade_banner:false,suggest_height:0,',2),
('+ if self.panel{0}else{self.suggest_height}} }','+ if self.panel{0}else{self.suggest_height+if self.upgrade_banner&&self.suggest_height==0{76}else{0}}} }',1),
('"update_status":if self.panel{update_status()}else{String::new()},','"update_status":if self.panel{update_status()}else{String::new()},"upgrade":self.upgrade,"upgrade_banner":self.upgrade_banner,',1),
('"auto_update"=>{self.saved.auto_update=!self.saved.auto_update;if self.saved.auto_update{let _=update_agent("--check");}},','"auto_update"=>{self.saved.auto_update=!self.saved.auto_update;},',1),
('"update_check"=>{self.notice=if update_agent("--check"){"Update check started. Use Update status to refresh.".into()}else{"Updater unavailable. Install the official precompiled package.".into()};},','"update_check"=>{self.notice="Updates are checked at startup and final exit.".into();},',1),
('fn update_status()->String{','''fn upgrade_request()->String{
    format!("{}-{}",std::process::id(),std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap_or_default().as_nanos())
}
fn spawn_upgrade(mode:&str,request:&str,expected:Option<&str>)->Option<std::process::Child>{
    use std::os::windows::process::CommandExt;
    if std::env::var_os("HWIGOAT_SMOKE_FILE").is_some(){return None;}
    let agent=update_root()?.join(concat!("update-agent-",env!("CARGO_PKG_VERSION"),".exe"));
    if !agent.is_file(){return None;}
    let mut cmd=std::process::Command::new(agent);
    cmd.arg(mode).creation_flags(0x08000000);
    if mode!="--upgrade-start"{cmd.arg(std::process::id().to_string());}
    if let Some(v)=expected{cmd.arg(v);}
    cmd.arg(request).spawn().ok()
}
fn read_upgrade(request:&str)->Option<UpgradeState>{
    let path=update_root()?.join("upgrade-state.json");
    if fs::metadata(&path).ok()?.len()>16384{return None;}
    let state:UpgradeState=serde_json::from_slice(&fs::read(path).ok()?).ok()?;
    if state.request!=request{return None;}
    Some(state)
}
// Named gate exists only while executable replacement/verification is active.
// Close each probe handle immediately; the install process owns the lifetime.
fn wait_upgrade_install()->Result<(),Box<dyn std::error::Error>>{
    let name:Vec<u16>="Local\\\\HwigoatRustUpgradeInstall".encode_utf16().chain(Some(0)).collect();
    let until=Instant::now()+Duration::from_secs(480);
    loop{
        let (h,e)=unsafe{let h=CreateMutexW(std::ptr::null_mut(),0,name.as_ptr());(h,GetLastError())};
        if h==0{return Err(std::io::Error::from_raw_os_error(e as i32).into());}
        unsafe{CloseHandle(h);}
        if e!=183{return Ok(());}
        if Instant::now()>=until{return Err("Update installation still running; retry after it finishes".into());}
        thread::sleep(Duration::from_millis(250));
    }
}
fn update_status()->String{''',1),
('.with_min_inner_size(LogicalSize::new(620,400)).build(&ev)?;','.with_min_inner_size(LogicalSize::new(620,400)).with_visible(std::env::var_os("HWIGOAT_AUTOMATIC").is_none()).build(&ev)?;',1),
('    let mut next_update=Instant::now();\n    let mut next_update_status=Instant::now();','    let mut next_update_status=Instant::now();',1),
('''                if app.saved.auto_update{
                    if now>=next_update{let _=update_agent("--check");next_update=now+Duration::from_secs(1800);}
                    deadline=Some(deadline.map(|d|d.min(next_update)).unwrap_or(next_update));
                }else{next_update=now;}
''','',1),
('fn run_multi()->Result<(),Box<dyn std::error::Error>>{\n    use std::collections::BTreeMap;','fn run_multi()->Result<(),Box<dyn std::error::Error>>{\n    use std::collections::BTreeMap;\n    wait_upgrade_install()?;',1),
('let (tx,worker)=start_writer(path);\n    let mut writer=Some((tx,worker));','let (tx,worker)=start_writer(path.clone());\n    let mut writer=Some((tx,worker));',1),
('    let mut next_update=Instant::now();\n    let mut next_status=Instant::now();','''    // Exactly one startup lookup per real browser process. Reading local
    // status files is not another network check. No periodic update timer.
    let request=upgrade_request();
    let mut startup_agent=if global.auto_update{spawn_upgrade("--upgrade-start",&request,None)}else{None};
    let mut upgrade=UpgradeState{request:request.clone(),phase:(if startup_agent.is_some(){"checking"}else if global.auto_update{"unavailable"}else{"disabled"}).into(),version:String::new(),message:String::new()};
    let mut upgrade_dismissed=false;
    let mut next_upgrade_poll=Instant::now();
    let mut next_status=Instant::now();''',1),
('        let mut new_window=false;\n        let mut detach:','        let mut new_window=false;\n        let mut restart_upgrade:Option<u64>=None;\n        let mut detach:',1),
('                                        "new_window"=>new_window=true,','''                                        "new_window"=>new_window=true,
                                        "upgrade_later"=>{upgrade_dismissed=true;},
                                        "upgrade_now"=>{if global.auto_update&&upgrade.phase=="ready"{restart_upgrade=Some(id);}},''',1),
('        if let Some((source,tab))=begin_drag{','''        if let Some(id)=restart_upgrade{
            let busy=windows.values().any(|w|w.app.tabs.iter().any(|t|busy_count(t.id)>0||t.downloads>0));
            if busy||active_drag.is_some()||begin_drag.is_some(){
                if let Some(w)=windows.get_mut(&id){w.app.notice="다운로드 또는 탭 이동을 끝낸 후 업데이트해 주세요.".into();w.app.sync();}
            }else{
                // Drain the central writer, then require a durable session save
                // before launching the restart agent. On failure retain windows.
                let snapshot=snapshot_windows(&global,&windows);
                for w in windows.values_mut(){w.app.save_tx.take();}
                if let Some((tx,worker))=writer.take(){drop(tx);let _=worker.join();}
                let saved=write_session(&path,&snapshot).is_ok();
                if saved&&spawn_upgrade("--upgrade-restart",&request,Some(&upgrade.version)).is_some(){
                    windows.clear();*flow=ControlFlow::Exit;return;
                }
                let (tx,worker)=start_writer(path.clone());
                for w in windows.values_mut(){w.app.save_tx=Some(tx.clone());}
                writer=Some((tx,worker));
                if let Some(w)=windows.get_mut(&id){w.app.notice="업데이트를 시작하지 못했습니다. 브라우저는 그대로 유지됩니다.".into();w.app.sync();}
            }
        }
        if let Some((source,tab))=begin_drag{''',1),
('                if let Some((tx,worker))=writer.take(){let _=tx.send(snapshot);drop(tx);let _=worker.join();}\n                if apply{let _=update_agent("--apply");}','                if let Some((tx,worker))=writer.take(){drop(tx);let _=worker.join();}\n                let durable=write_session(&path,&snapshot).is_ok();\n                if !durable{let _=fs::write(path.with_extension("error.log"),"Final session save failed; update skipped.");}\n                if apply&&durable{let _=spawn_upgrade("--upgrade-exit",&request,None);}',1),
('''        if global.auto_update{
            if now>=next_update{let _=update_agent("--check");next_update=now+Duration::from_secs(1800);}
        }else{next_update=now;}
''','''        if startup_agent.is_some()&&now>=next_upgrade_poll{
            next_upgrade_poll=now+Duration::from_millis(500);
            if let Some(s)=read_upgrade(&request){upgrade=s;}
            let finished=match startup_agent.as_mut().unwrap().try_wait(){Ok(None)=>false,_=>true};
            if finished{
                startup_agent=None;
                if let Some(s)=read_upgrade(&request){upgrade=s;}
                if !matches!(upgrade.phase.as_str(),"ready"|"current"|"error"){
                    upgrade.phase="error".into();upgrade.message="Update agent stopped before confirmation.".into();
                }
            }
        }
        let offer=if global.auto_update&&!upgrade_dismissed&&upgrade.phase=="ready"&&startup_agent.is_none(){
            windows.iter().find(|(_,w)|w.started&&!w.app.window.is_minimized()&&!w.app.fullscreen.active()).map(|(id,_)|*id)
        }else{None};
        for (id,w) in windows.iter_mut(){
            let banner=offer==Some(*id);
            if w.app.upgrade!=upgrade||w.app.upgrade_banner!=banner{
                w.app.upgrade=upgrade.clone();w.app.upgrade_banner=banner;w.app.layout();w.app.sync();
            }
        }
''',1),
('        if global.auto_update{due=due.min(next_update);}','        if startup_agent.is_some(){due=due.min(next_upgrade_poll);}',1),
])
edit('project/src/ui.html',[
("function reportSuggestHeight(){", "function renderUpgradeBanner(s){const u=s.upgrade||{};$('upgradeBanner').hidden=!(s.auto_update!==false&&u.phase==='ready'&&s.upgrade_banner&&!s.panel&&!s.fullscreen&&suggestionBox.hidden); }\nfunction reportSuggestHeight(){renderUpgradeBanner(state);",1),
('</style><body>', '''#upgradeBanner{box-sizing:border-box;height:76px;display:flex;align-items:center;justify-content:space-between;gap:12px;padding:8px 14px;background:var(--toolbar);border-bottom:1px solid var(--line)}
#upgradeBanner[hidden]{display:none}#upgradeBanner .upgrade-text{min-width:0;flex:1}#upgradeBanner strong{font-size:13px}#upgradeBanner p{font-size:11px;margin:5px 0 0;color:var(--muted)}
.upgrade-actions{display:flex;align-items:center;gap:7px;flex-wrap:wrap}.upgrade-actions button{white-space:nowrap;border:1px solid var(--line);border-radius:8px;padding:8px 11px;font-weight:600}.upgrade-actions button.primary{background:var(--accent);color:var(--button-text)}.upgrade-actions[hidden]{display:none}
#upgradeVersion{font-weight:650;font-size:18px}#upgradePhase{font-size:13px;color:var(--muted);overflow-wrap:anywhere}
@media(max-width:750px){#upgradeBanner{padding:7px 9px;gap:6px}#upgradeBanner p{font-size:10px}.upgrade-actions button{padding:7px 8px}}
</style><body>''',1),
('<div id="quick" hidden aria-label="사용자 바로가기"></div>','''<div id="quick" hidden aria-label="사용자 바로가기"></div><aside id="upgradeBanner" hidden aria-label="새 업데이트"><div class="upgrade-text"><strong id="upgradeBannerTitle">업데이트 준비 완료</strong><p>지금 재시작하거나 계속 사용하세요. 입력 중인 내용과 시크릿 탭은 복원되지 않을 수 있습니다.</p></div><div class="upgrade-actions"><button class="primary" data-a="upgrade_now">지금 업데이트</button><button data-a="upgrade_later">나중에</button></div></aside>''',1),
('<h2>자동 업데이트 · 로그인 호환성</h2><p>실행할 때와 실행 중 30분마다 공식 업데이트를 확인합니다. 서명된 파일만 자동 다운로드하고 정상 종료 후 적용합니다. 다음 실행에 새 버전을 사용합니다.</p><div class="mode-row"><button id="updateToggle" data-a="auto_update" aria-pressed="true">자동 업데이트</button><button data-a="update_check">업데이트 확인</button><button data-a="update_status">업데이트 상태</button></div><p id="updateState" role="status">업데이트 확인 중</p>','''<h2>Hwigoat Rust 업그레이드 센터</h2><p id="upgradeVersion">현재 버전 1.2.3 RC</p><p id="upgradePhase" role="status">실행 직후 업데이트를 확인합니다.</p><p>실행 직후 서명된 업데이트를 백그라운드에서 준비하고, 마지막 창 종료 시 한 번 더 확인합니다. 지금 업데이트를 선택하면 모든 일반 탭을 저장한 뒤 재시작합니다. 시크릿 탭 및 저장하지 않은 웹 작업은 복원되지 않을 수 있습니다.</p><div id="upgradeCenterActions" class="upgrade-actions" hidden><button class="primary" data-a="upgrade_now">지금 업데이트하고 재시작</button><button data-a="upgrade_later">종료할 때 업데이트</button></div><div class="mode-row"><button id="updateToggle" data-a="auto_update" aria-pressed="true">자동 업데이트</button><button data-a="update_status">상태 보기</button></div><p id="updateState" role="status">업데이트 확인 중</p>''',1),
("$('updateState').textContent=s.update_status||'아직 업데이트 확인 기록이 없습니다.';",'''$('updateState').textContent=s.update_status||'아직 업데이트 확인 기록이 없습니다.';
const up=s.upgrade||{};const enabled=s.auto_update!==false;const ready=enabled&&up.phase==='ready';
renderUpgradeBanner(s);
$('upgradeBannerTitle').textContent='Hwigoat Rust '+(up.version||'')+' 업데이트 준비 완료';
$('upgradeVersion').textContent='현재 버전 1.2.3 RC'+(up.version?' · 새 버전 '+up.version:'');
$('upgradePhase').textContent=!enabled?'자동 업데이트 꺼짐':({checking:'최신 버전 확인 중',downloading:'백그라운드 다운로드 및 검증 중',ready:'업데이트 준비 완료',current:'최신 버전입니다.',error:'업데이트를 완료하지 못했습니다. 종료 시 다시 확인합니다.',disabled:'다음 정상 종료 시 확인합니다.',unavailable:'업데이트 에이전트가 없습니다. 공식 설치기로 복구해 주세요.'}[up.phase]||'실행 직후 업데이트를 확인합니다.');
$('upgradeCenterActions').hidden=!ready;''',1),
])
edit('test_ui.py',[
("    page.locator('[data-a=update_check]').click()\n    assert page.evaluate('messages.at(-1).action')=='update_check'\n",'',1),
("    render(panel=False,update_status='')",'''    render(panel=False,update_status='',auto_update=True,upgrade=dict(phase='checking',version='',message='',request='1-2'),upgrade_banner=False)
    assert not page.locator('#upgradeBanner').is_visible()
    render(upgrade=dict(phase='ready',version='1.2.4',message='verified',request='1-2'),upgrade_banner=True)
    assert page.locator('#upgradeBanner').is_visible()
    assert page.locator('#upgradeBanner').bounding_box()['height']==76
    page.locator('#upgradeBanner [data-a=upgrade_later]').click()
    assert page.evaluate('messages.at(-1).action')=='upgrade_later'
    render(upgrade_banner=False)
    assert not page.locator('#upgradeBanner').is_visible()
    render(panel=True)
    assert page.locator('#upgradeCenterActions').is_visible()
    page.locator('#upgradeCenterActions [data-a=upgrade_now]').click()
    assert page.evaluate('messages.at(-1).action')=='upgrade_now'
    render(auto_update=False)
    assert not page.locator('#upgradeCenterActions').is_visible()
    render(panel=False,auto_update=True,upgrade={},upgrade_banner=False)''',1),
])
