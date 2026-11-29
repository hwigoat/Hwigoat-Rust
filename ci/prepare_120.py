"""1.2.0 release candidate: native shortcuts, tab search, navigation and settings."""
from pathlib import Path
import sys
root=Path(sys.argv[1])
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
    assert '1.1.2' in s,name
    p.write_text(s.replace('1.1.2','1.2.0'),encoding='utf-8')
edit('make_brand.py',[('0xFEEF04BD,0x10000,0x10001,0x20000,0x10001,0x20000','0xFEEF04BD,0x10000,0x10002,0,0x10002,0',1)])
edit('project/src/main.rs',[
('FullscreenKey(u64,bool),Routed','FullscreenKey(u64,bool),BrowserKey(u64,&\'static str,u64),Routed',1),
('fn command(&mut self,c:Command){\n    if c.action=="fullscreen"','''fn command(&mut self,c:Command){
    if matches!(c.action.as_str(),"focus_address"|"open_tabs"|"open_history"|"open_bookmarks"|"open_settings"){
        self.exit_page_fullscreen();self.fullscreen.browser=false;
        self.panel=c.action!="focus_address";
        self.apply_fullscreen();self.show();self.save();
        let _=self.chrome.focus();
        // Commands are fixed literals, never website-provided JavaScript.
        let script=match c.action.as_str(){
            "focus_address"=>"window.focusAddress?.()",
            "open_tabs"=>"window.focusSection?.('tabSearchSection')",
            "open_history"=>"window.focusSection?.('historySection')",
            "open_bookmarks"=>"window.focusSection?.('bookmarkSection')",
            _=>"window.focusSection?.('settingsTop')",
        };
        let _=self.chrome.evaluate_script(script);return;
    }
    if c.action=="fullscreen"''',1),
('"ready"=>{},"new"|"private"=>{self.add(Entry{url:HOME.into(),title:"New tab".into()},c.action=="private");self.panel=false;},','''"ready"=>{},"new"|"private"=>{let private=c.action=="private"||self.tabs.get(self.active).map(|t|t.private).unwrap_or(false);self.add(Entry{url:HOME.into(),title:"New tab".into()},private);self.panel=false;},
"next_tab"|"previous_tab"|"tab_number"=>{if !self.tabs.is_empty(){let n=self.tabs.len();self.active=match c.action.as_str(){"next_tab"=>(self.active+1)%n,"previous_tab"=>(self.active+n-1)%n,_=>match c.value.parse::<usize>(){Ok(9)=>n-1,Ok(i) if (1..=8).contains(&i)&&i<=n=>i-1,_=>self.active}};self.panel=false;}},
"duplicate_tab"=>{if let Some(t)=self.tabs.get(self.active){let e=t.entry.clone();let private=t.private;self.add(e,private);self.panel=false;}},''',1),
('"bookmark"=>{let t=&self.tabs[self.active];if !t.private&&!self.saved.bookmarks.iter().any(|e|e.url==t.entry.url){self.saved.bookmarks.push(t.entry.clone());self.notice="Bookmark saved".into();}},','''"bookmark"=>{let t=&self.tabs[self.active];if t.private{self.notice="시크릿 탭의 주소는 자동 저장하지 않습니다.".into();}
else if allowed(&t.entry.url){if self.saved.bookmarks.iter().any(|e|e.url==t.entry.url){self.saved.bookmarks.retain(|e|e.url!=t.entry.url);self.notice="북마크 삭제됨".into();}else{self.saved.bookmarks.push(t.entry.clone());self.notice="북마크 저장됨".into();}}},''',1),
('"clear_history"=>self.saved.history.clear(),"panel"=>','"delete_history"=>self.saved.history.retain(|e|e.url!=c.value),"clear_history"=>self.saved.history.clear(),"panel"=>',1),
('"bookmarks":bookmarks,"history":history,','''"bookmarks":bookmarks,"history":history,"bookmarked":active.map(|t|!t.private&&self.saved.bookmarks.iter().any(|e|e.url==t.entry.url)).unwrap_or(false),"closed_count":self.closed.len(),''',1),
('fn register_fullscreen_handlers(v:&WebView,id:u64,proxy:ScopedProxy,content:bool){','''// Native accelerator routing is scoped to content controllers. The trusted
// browser chrome handles its own DOM keyboard events, avoiding duplicates.
fn browser_shortcut(key:u32,ctrl:bool,shift:bool,alt:bool)->Option<(&'static str,u64)>{
    if ctrl&&alt{return None;} // preserve AltGr and international keyboard input
    if alt&&!ctrl&&!shift{return match key{0x25=>Some(("back",0)),0x27=>Some(("forward",0)),_=>None};}
    if !ctrl&&!alt&&!shift&&key==0x74{return Some(("reload",0));}
    if !ctrl||alt{return None;}
    if shift{return match key{
        0x54=>Some(("restore",0)),0x4e=>Some(("private",0)),0x41=>Some(("open_tabs",0)),0x4f=>Some(("open_bookmarks",0)),0x09=>Some(("previous_tab",0)),_=>None
    };}
    match key{
        0x4c=>Some(("focus_address",0)),0x54=>Some(("new",0)),0x4e=>Some(("new_window",0)),
        0x57=>Some(("close",0)),0x52=>Some(("reload",0)),0x44=>Some(("bookmark",0)),
        0x48=>Some(("open_history",0)),0x09=>Some(("next_tab",0)),
        0x31..=0x39=>Some(("tab_number",(key-0x30) as u64)),_=>None,
    }
}
fn register_fullscreen_handlers(v:&WebView,id:u64,proxy:ScopedProxy,content:bool){''',1),
('''        }
        Ok(())
    }));
    let mut token=0;
    if let Err(e)=unsafe{v.controller().add_AcceleratorKeyPressed''','''        }else if content{
            let ctrl=(unsafe{GetAsyncKeyState(0x11)})<0;
            let shift=(unsafe{GetAsyncKeyState(0x10)})<0;
            let alt=(unsafe{GetAsyncKeyState(0x12)})<0;
            if let Some((action,arg))=browser_shortcut(key,ctrl,shift,alt){
                unsafe{args.SetHandled(true)?;}
                // SYSTEM_KEY_DOWN covers Alt+Left/Right.
                if (kind==COREWEBVIEW2_KEY_EVENT_KIND_KEY_DOWN||kind==webview2_com::Microsoft::Web::WebView2::Win32::COREWEBVIEW2_KEY_EVENT_KIND_SYSTEM_KEY_DOWN)&&(lparam&(1<<30))==0{
                    let _=proxy.send_event(Msg::BrowserKey(id,action,arg));
                }
            }
        }
        Ok(())
    }));
    let mut token=0;
    if let Err(e)=unsafe{v.controller().add_AcceleratorKeyPressed''',1),
('Msg::FullscreenKey(id,_) if *id!=0=>Some(*id),','Msg::FullscreenKey(id,_) if *id!=0=>Some(*id),\n        Msg::BrowserKey(id,_,_)=>Some(*id),',1),
('''                    match *msg{
                        Msg::UiLoaded(_)''','''                    // Route native accelerator commands through the same close/new
                    // window policy as UI buttons, and discard stale hidden-tab keys.
                    let event=match *msg{
                        Msg::BrowserKey(tab,action,arg) if w.started&&app.active_id()==Some(tab)&&!app.panel=>{
                            Msg::Command(serde_json::json!({"action":action,"id":tab,"value":arg.to_string()}).to_string())
                        },
                        other=>other,
                    };
                    match event{
                        Msg::UiLoaded(_)''',1),
('mod tests {','''mod tests {
    #[test] fn browser_shortcuts_are_scoped_and_preserve_altgr(){
        use super::browser_shortcut as k;
        assert_eq!(k(0x4c,true,false,false),Some(("focus_address",0)));
        assert_eq!(k(0x54,true,true,false),Some(("restore",0)));
        assert_eq!(k(0x57,true,false,false),Some(("close",0)));
        assert_eq!(k(0x09,true,true,false),Some(("previous_tab",0)));
        assert_eq!(k(0x39,true,false,false),Some(("tab_number",9)));
        assert_eq!(k(0x25,false,false,true),Some(("back",0)));
        assert_eq!(k(0x74,false,false,false),Some(("reload",0)));
        assert_eq!(k(0x4c,true,false,true),None);
        assert_eq!(k(0x43,true,false,false),None); // copy remains a website action
        assert_eq!(k(0x56,true,false,false),None); // paste remains a website action
        assert_eq!(k(0x46,true,false,false),None); // native find remains available
    }
''',1)
])
# Check generated command match-arm separators before handing source to rustfmt.
# This specifically catches delimiter duplication caused by text overlays.
generated=(root/'project/src/main.rs').read_text(encoding='utf-8')
command=generated.split('fn command(&mut self,c:Command){',1)[1].split('fn browser_shortcut(',1)[0]
if ',,' in command:
    raise RuntimeError('Generated browser command has duplicated match-arm delimiter')

edit('project/src/ui.html',[
('PUBLIC BETA · MONOCHROME','RELEASE CANDIDATE · MONOCHROME',1),
('Hwigoat Rust 1.2.0 Public Beta','Hwigoat Rust 1.2.0 RC',1),
('</style><body>','''/* RC navigation: keep the existing 88px browser chrome footprint. */
#tabSearchButton{width:31px}
#bookmarkButton[aria-pressed=true] svg{fill:currentColor;stroke:currentColor}
#bookmarkButton:disabled{opacity:.42}
#settingsNav{display:flex;flex-wrap:wrap;gap:7px;margin:14px 0 20px}
#settingsNav button{border:1px solid var(--line);border-radius:9px;padding:9px 12px;font-weight:600;background:var(--field)}
#settingsNav button:hover{background:var(--hover)}
#tabSearchResults .entry{align-items:center;gap:8px}
#tabSearchResults .entry button:first-child{min-width:0;flex:1;text-align:left;justify-content:flex-start;overflow:hidden}
#tabSearchResults .tab-result{display:flex;flex-direction:column;align-items:flex-start;min-width:0}
#tabSearchResults .tab-result span{max-width:100%;overflow:hidden;white-space:nowrap;text-overflow:ellipsis}
#tabSearchResults .tab-result small{max-width:100%;overflow:hidden;white-space:nowrap;text-overflow:ellipsis;color:var(--muted);font-size:11px}
#tabSearchResults .entry[aria-current=true]{border-color:var(--accent)}
#tabSearchResults .entry .remove{flex:none}
#shortcutHelp{display:grid;grid-template-columns:repeat(auto-fit,minmax(200px,1fr));gap:8px 16px}
#shortcutHelp div{display:flex;align-items:center;justify-content:space-between;gap:10px;padding:8px;border-bottom:1px solid var(--line)}
kbd{font:11px 'Segoe UI',sans-serif;color:var(--text);background:var(--field);border:1px solid var(--line);border-radius:5px;padding:4px 6px;white-space:nowrap}
</style><body>''',1),
('<div id="dragArea" title=','<button class="icon" id="tabSearchButton" title="탭 검색 (Ctrl+Shift+A)" aria-label="탭 검색" data-a="open_tabs" data-icon="search"></button><div id="dragArea" title=',1),
('const paths={newwindow:','const paths={search:\'<circle cx="10.5" cy="10.5" r="6.5"/><path d="m16 16 5 5"/>\',newwindow:',1),
('title="북마크 저장" aria-label="북마크 저장" data-a="bookmark"','id="bookmarkButton" title="북마크 저장 (Ctrl+D)" aria-label="북마크 저장" aria-pressed="false" data-a="bookmark"',1),
('<header class="settings-head">','<header id="settingsTop" class="settings-head" tabindex="-1">',1),
('<p id="panelNotice" role="status"></p>','''<nav id="settingsNav" aria-label="설정 바로가기"><button data-section="tabSearchSection">열린 탭</button><button data-section="bookmarkSection">북마크</button><button data-section="historySection">방문 기록</button><button data-section="performanceSection">성능</button><button data-section="updateSection">업데이트</button><button data-section="keyboardSection">단축키</button></nav><p id="panelNotice" role="status"></p>
<section id="tabSearchSection" class="section"><h2>열린 탭 검색</h2><p>현재 창의 탭을 제목이나 주소로 검색하세요. Enter로 선택할 수 있습니다.</p><input id="tabSearch" class="field" placeholder="탭 제목 또는 URL 검색" autocomplete="off" aria-label="열린 탭 검색"><div class="actions"><button data-a="duplicate_tab">현재 탭 복제</button><button data-a="restore">닫은 탭 복원</button><button data-a="new_window">새 창</button></div><div id="tabSearchResults"></div></section>
<section id="keyboardSection" class="section"><h2>키보드 단축키</h2><div id="shortcutHelp"><div>주소창 선택 <kbd>Ctrl+L</kbd></div><div>새 탭 <kbd>Ctrl+T</kbd></div><div>새 창 <kbd>Ctrl+N</kbd></div><div>시크릿 탭 <kbd>Ctrl+Shift+N</kbd></div><div>탭 닫기 <kbd>Ctrl+W</kbd></div><div>닫은 탭 복원 <kbd>Ctrl+Shift+T</kbd></div><div>다음 탭 <kbd>Ctrl+Tab</kbd></div><div>이전 탭 <kbd>Ctrl+Shift+Tab</kbd></div><div>번호로 탭 전환 <kbd>Ctrl+1~9</kbd></div><div>열린 탭 검색 <kbd>Ctrl+Shift+A</kbd></div><div>북마크 전환 <kbd>Ctrl+D</kbd></div><div>북마크 열기 <kbd>Ctrl+Shift+O</kbd></div><div>방문 기록 <kbd>Ctrl+H</kbd></div><div>새로고침 <kbd>F5 / Ctrl+R</kbd></div><div>뒤로·앞으로 <kbd>Alt+← / →</kbd></div><div>전체화면 <kbd>F11</kbd></div></div></section>''',1),
('<section class="section"><h2>자동 업데이트 · 로그인 호환성</h2>','<section id="updateSection" class="section"><h2>자동 업데이트 · 로그인 호환성</h2>',1),
('<section class="section"><h2>성능 · 메모리 절약</h2>','<section id="performanceSection" class="section"><h2>성능 · 메모리 절약</h2>',1),
('<h2>북마크</h2><div id="bookmarks"></div><h2 style="margin-top:20px">방문 기록</h2>','<h2 id="bookmarkSection" tabindex="-1">북마크</h2><div id="bookmarks"></div><h2 id="historySection" tabindex="-1" style="margin-top:20px">방문 기록</h2>',1),
("const addressInput=$('address');",'''window.focusAddress=()=>{const el=$('address');el.focus();el.select();};
window.focusSection=id=>{
    const el=$(id);if(!el)return;
    requestAnimationFrame(()=>{if(!state.panel)return;el.scrollIntoView({block:'start',behavior:'instant'});
        if(id==='tabSearchSection'){$('tabSearch').focus({preventScroll:true});$('tabSearch').select();}
        else if(id==='bookmarkSection'||id==='historySection'){el.focus({preventScroll:true});}
    });
};
document.querySelectorAll('[data-section]').forEach(b=>b.onclick=()=>window.focusSection(b.dataset.section));
let searchKey='';
function matchingTabs(){const q=$('tabSearch').value.trim().toLowerCase();return (state.tabs||[]).filter(t=>((t.title||'')+' '+(t.url||'')).toLowerCase().includes(q));}
function renderTabSearch(){
    const rows=matchingTabs();
    const k=JSON.stringify([rows,state.active,$('tabSearch').value]);
    if(k===searchKey)return;searchKey=k;
    const f=document.createDocumentFragment();
    for(const t of rows){
        const row=document.createElement('div');row.className='entry';row.setAttribute('aria-current',String(t.id===state.active));
        const select=button('',()=>send('select','',t.id));select.title=t.url;
        const label=document.createElement('span');label.className='tab-result';
        const name=document.createElement('span');name.textContent=(t.private?'시크릿 · ':'')+(t.title||t.url);
        const url=document.createElement('small');url.textContent=t.url;
        label.append(name,url);select.append(icon(t.private?'private':'globe'),label);
        const close=button('닫기',()=>send('close','',t.id));close.className='remove';close.setAttribute('aria-label','검색 결과 탭 닫기');
        row.append(select,close);f.append(row);
    }
    if(!rows.length){const empty=document.createElement('p');empty.className='empty';empty.textContent='일치하는 탭이 없습니다.';f.append(empty);}
    $('tabSearchResults').replaceChildren(f);
}
$('tabSearch').oninput=renderTabSearch;
$('tabSearch').addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();const t=matchingTabs()[0];if(t)send('select','',t.id);}});
$('tabs').addEventListener('auxclick',e=>{const t=e.target.closest('.tab');if(e.button===1&&t){e.preventDefault();send('close','',Number(t.dataset.tabId));}});
const addressInput=$('address');''',1),
("k==='bookmarks'?'delete_bookmark':null","k==='bookmarks'?'delete_bookmark':'delete_history'",1),
("state=s;$('fullscreenButton')","""state=s;const bookmark=$('bookmarkButton');bookmark.setAttribute('aria-pressed',String(!!s.bookmarked));bookmark.disabled=!!s.private_active;bookmark.title=s.private_active?'시크릿 탭에서는 북마크 변경 안 함':s.bookmarked?'북마크 삭제 (Ctrl+D)':'북마크 저장 (Ctrl+D)';bookmark.setAttribute('aria-label',bookmark.title);
if(s.panel)renderTabSearch();
$('fullscreenButton')""",1),
("if(e.key==='F11'){e.preventDefault();if(!e.repeat)send('fullscreen');return;}","""if(e.key==='F11'){e.preventDefault();if(!e.repeat)send('fullscreen');return;}
if(e.key==='F5'&&!e.ctrlKey&&!e.altKey&&!e.shiftKey){e.preventDefault();if(!e.repeat)send('reload');return;}
if(e.altKey&&!e.ctrlKey&&!e.shiftKey&&['ArrowLeft','ArrowRight'].includes(e.key)){e.preventDefault();if(!e.repeat)send(state.panel&&e.key==='ArrowLeft'?'panel_close':e.key==='ArrowLeft'?'back':'forward');return;}
if(e.ctrlKey&&!e.altKey){
    const k=e.key.toLowerCase();
    let action='',value='';
    if(k==='tab')action=e.shiftKey?'previous_tab':'next_tab';
    else if(e.shiftKey&&k==='a')action='open_tabs';
    else if(e.shiftKey&&k==='o')action='open_bookmarks';
    else if(!e.shiftKey&&k==='h')action='open_history';
    else if(!e.shiftKey&&/^[1-9]$/.test(k)){action='tab_number';value=k;}
    if(action){e.preventDefault();if(!e.repeat)send(action,value);return;}
}""",1),
("if(e.ctrlKey&&['l','t','w','r','d'].includes(e.key.toLowerCase()))","if(e.ctrlKey&&!e.altKey&&['l','t','w','r','d'].includes(e.key.toLowerCase()))",1),
("case'l':$('address').focus();$('address').select();break;","case'l':if(state.panel)send('focus_address');else window.focusAddress();break;",1)
])
edit('test_ui.py',[
("Hwigoat Rust 1.2.0 Public Beta","Hwigoat Rust 1.2.0 RC",1),
("    page.locator('#address').fill('test query')",'''    # Release candidate shortcuts, tab search and bookmark state.
    render(panel=False,bookmarked=False)
    page.keyboard.press('Control+Tab')
    assert page.evaluate('messages.at(-1).action')=='next_tab'
    page.keyboard.press('Control+Shift+Tab')
    assert page.evaluate('messages.at(-1).action')=='previous_tab'
    page.keyboard.press('Control+2')
    assert page.evaluate('messages.at(-1).action')=='tab_number'
    assert page.evaluate('messages.at(-1).value')=='2'
    page.keyboard.press('Control+h')
    assert page.evaluate('messages.at(-1).action')=='open_history'
    page.keyboard.press('Control+Shift+o')
    assert page.evaluate('messages.at(-1).action')=='open_bookmarks'
    page.locator('#tabSearchButton').click()
    assert page.evaluate('messages.at(-1).action')=='open_tabs'
    render(panel=True)
    page.evaluate("window.focusSection('tabSearchSection')")
    page.locator('#tabSearch').fill('naver')
    assert page.locator('#tabSearchResults .entry').count()==1
    page.locator('#tabSearch').press('Enter')
    assert page.evaluate('messages.at(-1).action')=='select'
    page.locator('#tabSearch').fill('no matching tab 123')
    assert page.locator('#tabSearchResults .entry').count()==0
    page.locator('#tabSearch').fill('')
    assert page.locator('#tabSearchResults .entry').count()==len(state['tabs'])
    render(panel=False,bookmarked=True)
    assert page.locator('#bookmarkButton').get_attribute('aria-pressed')=='true'
    page.locator('#bookmarkButton').click()
    assert page.evaluate('messages.at(-1).action')=='bookmark'
    render(bookmarked=False,private_active=True)
    assert page.locator('#bookmarkButton').is_disabled()
    render(private_active=False)
    page.locator('#tabs .select').first.click(button='middle')
    assert page.evaluate('messages.at(-1).action')=='close'
    page.keyboard.press('F5')
    assert page.evaluate('messages.at(-1).action')=='reload'
    page.locator('#address').fill('test query')''',1)
])
