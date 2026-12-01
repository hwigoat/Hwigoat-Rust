"""1.2.2 RC: local autocomplete and native download management."""
from pathlib import Path
import sys, shutil
root=Path(sys.argv[1])
here=Path(__file__).parent
def edit(name,changes):
    p=root/name
    s=p.read_text(encoding='utf-8')
    for old,new,count in changes:
        if s.count(old)!=count: raise RuntimeError(f'{name}: expected {count} of {old[:120]!r}, got {s.count(old)}')
        s=s.replace(old,new)
    p.write_text(s,encoding='utf-8')
for name in ('project/Cargo.toml','project/src/ui.html','test_ui.py','setup.go','make_brand.py'):
    p=root/name
    s=p.read_text(encoding='utf-8')
    assert '1.2.1' in s,name
    p.write_text(s.replace('1.2.1','1.2.2'),encoding='utf-8')
shutil.copyfile(here/'features_122.rs',root/'project/src/features_122.rs')
edit('make_brand.py',[('0xFEEF04BD,0x10000,0x10002,0x10000,0x10002,0x10000','0xFEEF04BD,0x10000,0x10002,0x20000,0x10002,0x20000',1)])
edit('project/src/main.rs',[
('const FEEDBACK:&str=', 'mod features_122;\nuse features_122::*;\nconst FEEDBACK:&str=',1),
('AudioChanged(u64),FullscreenKey','AudioChanged(u64),DownloadRefresh,FullscreenKey',1),
('struct App {fullscreen:', 'struct App {suggest_height:u32,fullscreen:',1),
('App{fullscreen:FullscreenState::default()', 'App{suggest_height:0,fullscreen:FullscreenState::default()',2),
('fn show(&mut self){if self.tabs.is_empty()', 'fn show(&mut self){self.close_suggestions();if self.tabs.is_empty()',1),
('let d=p.clone();let ds=p.clone();let builder=', 'let builder=',1),
('else if private||muted{builder.with_url("about:blank")}else{builder.with_url(&requested)};', 'else{builder.with_url("about:blank")};',1),
('.with_download_started_handler(move |_,_|{let _=ds.send_event(Msg::DownloadStart(id));true}).with_download_completed_handler(move |_,_,ok|{let _=d.send_event(Msg::Download(id,ok));})','',1),
('    register_audio_handlers(&v,id,self.proxy.clone());\n    if (private||muted)&&std::env::var_os("HWIGOAT_SMOKE_FILE").is_none(){','    register_audio_handlers(&v,id,self.proxy.clone());\n    register_downloads(&v,id,private,self.proxy.clone());\n    if std::env::var_os("HWIGOAT_SMOKE_FILE").is_none(){',1),
('fn bar(&self)->u32 { if self.fullscreen.active(){0}else{BAR + if self.saved.shortcuts.is_empty(){0}else{SHORTCUT_BAR}} }','''fn bar(&self)->u32 { if self.fullscreen.active(){0}else{BAR + (if self.saved.shortcuts.is_empty(){0}else{SHORTCUT_BAR}) + if self.panel{0}else{self.suggest_height}} }
fn close_suggestions(&mut self){
    if self.suggest_height!=0{
        self.suggest_height=0;
        let _=self.chrome.evaluate_script("window.clearAddressSuggestions?.()");
        self.last_layout.set(None);
    }
}
fn update_download_counts(&mut self){
    let mut changed=false;
    for t in &mut self.tabs{let count=busy_count(t.id);if t.downloads!=count{t.downloads=count;changed=true;}}
    if changed{self.layout();}
    self.sync();
}
fn download_scope(&self)->(bool,u64){
    self.tabs.get(self.active).map(|t|(t.private,t.id)).unwrap_or((false,0))
}''',1),
('fn apply_fullscreen(&mut self){\n    let desired=self.fullscreen.active();','fn apply_fullscreen(&mut self){\n    let desired=self.fullscreen.active();\n    if desired{self.close_suggestions();}',1),
('if t.downloads>0 || auth_url','if t.downloads>0 || busy_count(t.id)>0 || auth_url',1),
('let data=serde_json::json!({"tabs":tabs,','''let (private,tab)=self.download_scope();
    let downloads=if self.panel{download_rows(private,tab)}else{vec![]};
    let data=serde_json::json!({"download_count":download_count(private,tab),"downloads":downloads,"tabs":tabs,''',1),
('fn command(&mut self,c:Command){\n    if c.action=="mute_tab"','''fn command(&mut self,c:Command){
    if c.action=="suggest_query"{
        if let Ok(r)=serde_json::from_str::<SuggestRequest>(&c.value){
            if !self.panel&&!self.fullscreen.active()&&self.active_id()==Some(c.id)&&r.query.len()<=1024{
                let rows=if self.download_scope().0{vec![]}else{suggest(&self.saved,&r.query)};
                if let (Ok(q),Ok(rows))=(serde_json::to_string(&r.query),serde_json::to_string(&rows)){
                    let _=self.chrome.evaluate_script(&format!("window.renderSuggestions?.({},{},{},{})",r.seq,c.id,q,rows));
                }
            }
        }
        return;
    }
    if c.action=="suggest_height"{
        let value=c.value.parse::<u32>().unwrap_or(0).min(263);
        let allowed=!self.panel&&!self.fullscreen.active()&&!self.download_scope().0&&self.active_id()==Some(c.id);
        let next=if allowed{value}else{0};
        if next!=self.suggest_height{self.suggest_height=next;self.last_layout.set(None);self.layout();}
        return;
    }
    if c.action.starts_with("download_"){
        let (private,tab)=self.download_scope();
        if download_action(&c.action,c.id,private,tab){self.notice.clear();}
        else{self.notice="다운로드 작업을 수행할 수 없습니다.".into();}
        let _=self.proxy.inner.send_event(Msg::DownloadRefresh);self.sync();return;
    }
    if c.action=="close"&&busy_count(c.id)>0{
        self.notice="다운로드 진행 중입니다. 완료하거나 다운로드 화면에서 취소해 주세요.".into();self.sync();return;
    }
    if c.action=="mute_tab"''',1),
('"open_tabs"|"open_history"|"open_bookmarks"|"open_settings"','"open_tabs"|"open_history"|"open_bookmarks"|"open_settings"|"open_downloads"',1),
('"open_history"=>"window.focusSection?.(\'historySection\')",','"open_history"=>"window.focusSection?.(\'historySection\')",\n            "open_downloads"=>"window.focusSection?.(\'downloadSection\')",',1),
('0x48=>Some(("open_history",0)),0x09=>','0x48=>Some(("open_history",0)),0x4a=>Some(("open_downloads",0)),0x09=>',1),
('Event::UserEvent(Msg::AudioChanged(id))=>{app.refresh_audio(id);},','Event::UserEvent(Msg::DownloadRefresh)=>{poll_downloads();app.update_download_counts();},\n            Event::UserEvent(Msg::AudioChanged(id))=>{app.refresh_audio(id);},',1),
('let mut next_memory=Instant::now()+Duration::from_secs(30);','let mut next_memory=Instant::now()+Duration::from_secs(30);\n    let mut next_download_tick=Instant::now();',1),
('        let mut settings_changed=false;\n        match event{','        let mut settings_changed=false;\n        let mut refresh_downloads=false;\n        match event{',1),
('Event::UserEvent(Msg::OpenWindow)=>{new_window=true;}','Event::UserEvent(Msg::OpenWindow)=>{new_window=true;}\n            Event::UserEvent(Msg::DownloadRefresh)=>{refresh_downloads=true;}',1),
('                                        "window_close"=>close=Some((id,false)),','''                                        "close" if busy_count(c.id)>0=>{
                                            app.notice="다운로드 진행 중입니다. 완료하거나 다운로드 화면에서 취소해 주세요.".into();app.sync();
                                        },
                                        "window_close"=>close=Some((id,false)),''',1),
('        if settings_changed{\n            for w in windows.values_mut(){','''        if refresh_downloads||(polling_needed()&&Instant::now()>=next_download_tick){
            let changed_download=poll_downloads();
            next_download_tick=Instant::now()+Duration::from_millis(300);
            if changed_download||refresh_downloads{for w in windows.values_mut(){w.app.update_download_counts();}}
        }
        // Do not interrupt an active download or its retained controller.
        if let Some((id,_))=close{
            if let Some(w)=windows.get_mut(&id){
                if w.app.tabs.iter().any(|t|busy_count(t.id)>0){
                    w.app.notice="다운로드 진행 중입니다. 완료하거나 취소한 뒤 창을 닫아 주세요.".into();
                    w.app.sync();close=None;
                }
            }
        }
        if settings_changed{
            for w in windows.values_mut(){''',1),
('        let now=Instant::now();\n        for w in windows.values_mut(){','''        if changed{
            let live:std::collections::HashSet<u64>=windows.values().flat_map(|w|w.app.tabs.iter().map(|t|t.id)).collect();
            prune_downloads(&live);
        }
        let now=Instant::now();
        for w in windows.values_mut(){''',1),
('        if active_drag.is_some(){due=due.min(next_drag_tick);}','        if active_drag.is_some(){due=due.min(next_drag_tick);}\n        if polling_needed(){due=due.min(next_download_tick);}',1),
])
edit('project/src/ui.html',[
('</style><body>',(here/'features_122.css').read_text(encoding='utf-8')+'\n</style><body>',1),
('const paths={audio:', '''const paths={download:'<path d="M12 3v12m-5-5 5 5 5-5M4 17v4h16v-4"/>',audio:''',1),
('<span id="notice" class="status"', '<button id="downloadButton" class="icon" title="다운로드 (Ctrl+J)" aria-label="다운로드" data-a="open_downloads" data-icon="download"></button><span id="notice" class="status"',1),
('<div id="quick" hidden', '<div id="suggestions" role="listbox" aria-label="주소 추천" hidden></div><div id="quick" hidden',1),
('<button data-section="historySection">방문 기록</button>','<button data-section="historySection">방문 기록</button><button data-section="downloadSection">다운로드</button>',1),
('<section id="tabSearchSection"', '''<section id="downloadSection" class="section"><h2>다운로드</h2><p>이 실행 세션의 파일 다운로드를 관리합니다. 파일은 WebView2의 기본 저장 위치에 저장됩니다. 시크릿 탭의 목록은 해당 탭에서만 표시됩니다.</p><div class="actions"><button data-a="download_clear">완료·취소된 목록 지우기</button></div><p id="downloadEmpty" class="empty">다운로드 내역이 없습니다.</p><div id="downloadList"></div></section><section id="tabSearchSection"''',1),
('<div>방문 기록 <kbd>Ctrl+H</kbd></div>','<div>방문 기록 <kbd>Ctrl+H</kbd></div><div>다운로드 <kbd>Ctrl+J</kbd></div>',1),
("else if(!e.shiftKey&&k==='h')action='open_history';","else if(!e.shiftKey&&k==='h')action='open_history';\n    else if(!e.shiftKey&&k==='j')action='open_downloads';",1),
("const addressInput=$('address');","const addressInput=$('address');\n"+(here/'features_122.js').read_text(encoding='utf-8')+"\nconst downloadBadge=document.createElement('span');downloadBadge.id='downloadBadge';downloadBadge.hidden=true;$('downloadButton').append(downloadBadge);",1),
("$('nav').onsubmit=e=>{e.preventDefault();send('navigate',$('address').value);$('address').blur()};","",1),
("window.renderState=s=>{state=s;","window.renderState=s=>{if(state.active!==s.active||s.panel||s.private_active||s.fullscreen)clearSuggestions(false);state=s;renderDownloads(s);",1),
])
# Put the badge after data-icon initialization; the icon builder replaces children.
p=root/'project/src/ui.html'
s=p.read_text(encoding='utf-8')
# All static icon initialization precedes addressInput initialization.
assert s.index('const downloadBadge=')>s.index("querySelectorAll('[data-icon]')")
p.write_text(s,encoding='utf-8')
edit('test_ui.py',[
('["tab_geometry","drag_hover","drag_cancel"]','["tab_geometry","drag_hover","drag_cancel","suggest_query","suggest_height"]',1),
("    page.locator('#address').fill('test query')",'''    # Local address completion: mock a response from Rust and verify keyboard,
    # stale-response rejection, privacy scope and normal search fallback.
    render(panel=False,private_active=False)
    page.evaluate('messages.length=0;telemetry.length=0')
    address=page.locator('#address')
    address.fill('y')
    q=page.evaluate("telemetry.filter(m=>m.action==='suggest_query').at(-1)")
    payload=__import__('json').loads(q['value'])
    rows=[dict(url='https://www.youtube.com/',title='YouTube',completion='youtube.com')]
    page.evaluate('args=>window.renderSuggestions(...args)',[payload['seq'],state['active'],'y',rows])
    assert address.input_value()=='youtube.com'
    assert address.evaluate('e=>e.selectionStart')==1
    assert page.locator('#suggestions .suggestion').count()==1
    assert page.locator('#suggestions').is_visible()
    address.press('Enter')
    assert page.evaluate('messages.at(-1).value')=='https://www.youtube.com/'
    assert not page.locator('#suggestions').is_visible()
    address.fill('y');q=page.evaluate("telemetry.filter(m=>m.action==='suggest_query').at(-1)")
    old=__import__('json').loads(q['value'])
    address.fill('different')
    page.evaluate('args=>window.renderSuggestions(...args)',[old['seq'],state['active'],'y',rows])
    assert address.input_value()=='different' and not page.locator('#suggestions').is_visible()
    render(private_active=True)
    page.evaluate('telemetry.length=0')
    address.fill('y')
    assert page.evaluate("telemetry.filter(m=>m.action==='suggest_query').length")==0
    render(private_active=False)
    address.blur()
    page.locator('#downloadButton').click()
    assert page.evaluate('messages.at(-1).action')=='open_downloads'
    page.keyboard.press('Control+j')
    assert page.evaluate('messages.at(-1).action')=='open_downloads'
    dl=[dict(id=11,name='sample.zip',received=512,total=1024,status='downloading',can_resume=False),dict(id=12,name='done.txt',received=12,total=12,status='complete',can_resume=False)]
    render(panel=True,downloads=dl,download_count=1)
    assert page.locator('#downloadBadge').inner_text()=='1'
    assert page.locator('#downloadList .download-row').count()==2
    assert page.locator('#downloadList progress').first.evaluate('e=>e.value')==50
    page.locator('#downloadList .download-row').first.get_by_text('일시정지',exact=True).click()
    assert page.evaluate('messages.at(-1).action')=='download_pause'
    dl[0]['status']='paused';dl[0]['can_resume']=True
    render(downloads=dl)
    page.locator('#downloadList .download-row').first.get_by_text('재개',exact=True).click()
    assert page.evaluate('messages.at(-1).action')=='download_resume'
    page.locator('#downloadList .download-row').last.get_by_text('폴더에서 보기',exact=True).click()
    assert page.evaluate('messages.at(-1).id')==12
    assert page.evaluate('messages.at(-1).action')=='download_reveal'
    render(panel=False,downloads=[],download_count=0)
    page.locator('#address').fill('test query')''',1)
])
