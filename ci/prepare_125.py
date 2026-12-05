"""1.2.5 RC: stable address drawer, categorized settings, recent downloads and incremental chrome."""
from pathlib import Path
import re, sys
root=Path(sys.argv[1])
def edit(name, changes):
    p=root/name; s=p.read_text(encoding='utf-8')
    for old,new,n in changes:
        if s.count(old)!=n: raise RuntimeError(f'{name}: expected {n}, got {s.count(old)}: {old[:100]!r}')
        s=s.replace(old,new)
    p.write_text(s,encoding='utf-8')
for name in ('project/Cargo.toml','project/src/ui.html','test_ui.py','setup.go','make_brand.py'):
    p=root/name; s=p.read_text(encoding='utf-8'); assert '1.2.4' in s,name; p.write_text(s.replace('1.2.4','1.2.5'),encoding='utf-8')
edit('make_brand.py',[('0xFEEF04BD,0x10000,0x10002,0x40000,0x10002,0x40000','0xFEEF04BD,0x10000,0x10002,0x50000,0x10002,0x50000',1)])
edit('project/src/main.rs',[
('struct App {upgrade:UpgradeState,','struct App {download_preview:bool,chrome_visible:Cell<Option<bool>>,last_download_count:Cell<usize>,upgrade:UpgradeState,',1),
('App{upgrade:UpgradeState::default(),','App{download_preview:false,chrome_visible:Cell::new(None),last_download_count:Cell::new(0),upgrade:UpgradeState::default(),',2),
('fn show(&mut self){self.close_suggestions();','fn show(&mut self){self.close_transients();',1),
('self.suggest_height+if self.upgrade_banner&&self.suggest_height==0{76}else{0}','if self.download_preview{264}else{self.suggest_height+if self.upgrade_banner&&self.suggest_height==0{76}else{0}}',1),
('fn close_suggestions(&mut self){','''fn close_transients(&mut self){
    self.download_preview=false;
    self.close_suggestions();
}
fn close_suggestions(&mut self){''',1),
('    if desired{self.close_suggestions();}','    if desired{self.close_transients();}',1),
('    if changed{self.layout();}\n    self.sync();\n}\nfn download_scope','''    if changed{self.layout();}
    let (private,tab)=self.download_scope();
    // Byte progress alone does not warrant serializing every closed drawer.
    if changed||self.panel||self.download_preview||download_count(private,tab)!=self.last_download_count.get(){self.sync();}
}
fn download_scope''',1),
('let downloads=if self.panel{download_rows(private,tab)}else{vec![]};','''let downloads=if self.panel||self.download_preview{download_rows(private,tab)}else{vec![]};
    let count=download_count(private,tab);self.last_download_count.set(count);''',1),
('"download_count":download_count(private,tab),"downloads":downloads,','"download_count":count,"download_preview":self.download_preview,"downloads":downloads,',1),
('    if c.action=="suggest_query"{','''    if c.action=="download_preview"||c.action=="download_preview_close"{
        let open=c.action=="download_preview"&&!self.download_preview&&!self.panel&&!self.fullscreen.active();
        if open{self.close_suggestions();}
        if open!=self.download_preview{self.download_preview=open;self.layout();self.sync();}
        return;
    }
    if c.action=="suggest_query"{''',1),
('if !self.panel&&!self.fullscreen.active()&&self.active_id()==Some(c.id)&&r.query.len()<=1024{','if !self.panel&&!self.download_preview&&!self.fullscreen.active()&&self.active_id()==Some(c.id)&&r.query.len()<=1024{',1),
('let allowed=!self.panel&&!self.fullscreen.active()&&!self.download_scope().0&&self.active_id()==Some(c.id);','let allowed=!self.panel&&!self.download_preview&&!self.fullscreen.active()&&!self.download_scope().0&&self.active_id()==Some(c.id);',1),
('if next!=self.suggest_height{self.suggest_height=next;self.last_layout.set(None);self.layout();}','if next!=self.suggest_height{self.suggest_height=next;self.layout();}',1),
('if windows.values().any(|w|w.app.panel){300}else{1000}','if windows.values().any(|w|w.app.panel||w.app.download_preview){300}else{1000}',1),
# Memory: avoid unnecessary WebView2 COM queries on visible, already-protected
# tabs; leave the engine low-memory policy, media and download protection intact.
('''        let chrome_ok=if self.fullscreen.active(){self.chrome.set_visible(false).is_ok()}
        else{self.chrome.set_bounds(rect(&self.window,0,if self.panel{None}else{Some(bar)})).is_ok()&&self.chrome.set_visible(true).is_ok()};''','''        let want_visible=!self.fullscreen.active();
        let bounds_ok=!want_visible||self.chrome.set_bounds(rect(&self.window,0,if self.panel{None}else{Some(bar)})).is_ok();
        let visible_ok=if self.chrome_visible.get()==Some(want_visible){true}else if bounds_ok&&self.chrome.set_visible(want_visible).is_ok(){self.chrome_visible.set(Some(want_visible));true}else{false};
        let chrome_ok=bounds_ok&&visible_ok;''',1),
('let low=self.saved.memory_saver&&i!=self.active&&t.downloads==0&&!auth_url(&t.entry.url)&&quiet_view(v);','let low=self.saved.memory_saver&&i!=self.active&&t.downloads==0&&!t.audio.playing&&!t.audio.unsupported&&!auth_url(&t.entry.url)&&quiet_view(v);',1),
# Do not invalidate cached layout just because shared history changed.
('''                w.app.saved=global.clone();
                if !w.app.fullscreen.active()&&w.app.window.is_decorated()!=frame{w.app.window.set_decorations(frame);}
                w.app.layout();w.app.sync();''','''                let layout_changed=w.app.saved.memory_saver!=global.memory_saver||w.app.saved.shortcuts.is_empty()!=global.shortcuts.is_empty()||w.app.saved.native_frame!=global.native_frame;
                if w.app.saved!=global{w.app.saved=global.clone();}
                if !w.app.fullscreen.active()&&w.app.window.is_decorated()!=frame{w.app.window.set_decorations(frame);}
                if layout_changed{w.app.layout();}w.app.sync();''',1),
])
# Restructure settings without destroying existing controls or IDs.
p=root/'project/src/ui.html';s=p.read_text(encoding='utf-8')
a=s.index('<main id="panel" hidden>');b=s.index('</main><script>',a)
old=s[a:b]; head=re.search(r'<header id="settingsTop".*?</header>',old,re.S).group(); actions=re.search(r'</header>(<div class="actions">.*?</div>)<nav',old,re.S).group(1)
sections=re.findall(r'<section(?:\s[^>]*)?>.*?</section>',old,re.S); assert len(sections)==9,len(sections)
by_id={re.search(r'<section id="([^"]+)"',x).group(1):x for x in sections if re.search(r'<section id="([^"]+)"',x)}
by_name={re.search(r'<h2>(.*?)</h2>',x).group(1):x for x in sections}
head=head.replace('Hwigoat Rust 설정','설정').replace('RELEASE CANDIDATE · MONOCHROME','HWIGOAT RUST').replace('V1.2.5 · Rust / Chromium WebView2','1.2.5 RC')
actions=actions.replace('<button class="primary" data-a="panel_close">웹페이지로 돌아가기</button>','')
private=re.search(r'<p class="subtle">시크릿 탭.*?</p>',old,re.S).group()
appearance='<section class="section"><h2>브라우저 모양과 동작</h2><p>테마, 창 프레임과 페이지 확대 수준을 설정합니다.</p>'+actions+'</section>'+by_name['전체화면']+'<section class="section"><h2>시크릿 브라우징</h2>'+private+'</section>'
page_specs=[('appearance','settingsTop','모양 및 브라우저','globe',appearance),('performance','performanceSection','성능','sleep',by_id['performanceSection']),('tabs','tabSearchSection','열린 탭','search',by_id['tabSearchSection']),('library','bookmarkSection','북마크 및 기록','star',by_name['북마크 및 방문 기록']),('downloads','downloadSection','다운로드','download',by_id['downloadSection']),('shortcuts','shortcutSection','사용자 바로가기','plus',by_name['사용자 바로가기'].replace('<section class="section">','<section id="shortcutSection" class="section">',1)),('keyboard','keyboardSection','키보드 단축키','menu',by_id['keyboardSection']),('about','updateSection','브라우저 정보','restore',by_id['updateSection']+by_name['공개 테스트 · 피드백'].replace('공개 테스트 · 피드백','도움말 및 진단'))]
keywords={'appearance':'테마 창 확대 축소 전체화면 시크릿','performance':'메모리 램 RAM 절약 엔진 자동 해제 작업 관리자','tabs':'탭 검색 복제 닫기 음소거','library':'북마크 방문 기록 삭제 즐겨찾기','downloads':'다운로드 파일 일시정지 재개 취소 저장 폴더','shortcuts':'바로가기 사용자 추가 삭제','keyboard':'키보드 단축키 Ctrl F11','about':'업데이트 업그레이드 버전 도움말 진단'}
nav=''.join(f'<button data-keywords="{keywords[key]}" data-section="{target}" data-category="{key}" data-icon="{icon}" aria-current="false">{label}</button>' for key,target,label,icon,_ in page_specs)
pages=''.join(f'<div class="settings-page" data-page="{key}"'+('' if key=='appearance' else ' hidden')+f'><h1 class="page-title">{label}</h1>{content}</div>' for key,_,label,_,content in page_specs)
new='<main id="panel" hidden><div class="settings-shell"><aside class="settings-sidebar">'+head+'<input id="settingsSearch" class="field" placeholder="설정 검색" aria-label="설정 검색" autocomplete="off"><nav id="settingsNav" aria-label="설정 분류">'+nav+'</nav><p id="settingsNoMatch" class="empty" hidden>일치하는 설정이 없습니다.</p></aside><div class="settings-content"><div class="settings-topline"><span>설정</span><button class="back-web" data-a="panel_close" data-icon="close">웹페이지로 돌아가기</button></div><p id="panelNotice" role="status"></p>'+pages+'</div></div>'
s=s[:a]+new+s[b:];p.write_text(s,encoding='utf-8')
edit('project/src/ui.html',[
('<button id="feedbackButton" class="icon" title="공개 테스트 피드백 (Discord)" aria-label="피드백 보내기" data-a="feedback" data-icon="feedback"></button>','',1),
('data-a="open_downloads" data-icon="download"></button>','aria-expanded="false" aria-controls="downloadPreview" data-a="download_preview" data-icon="download"></button>',1),
('<aside id="upgradeBanner"','''<div id="downloadPreview" hidden><section class="recent-downloads" aria-label="최근 다운로드"><header><h2>최근 다운로드</h2><button class="icon" aria-label="다운로드 패널 닫기" data-a="download_preview_close" data-icon="close"></button></header><div id="recentDownloadBody"></div><footer><button data-a="open_downloads">모든 다운로드 <span aria-hidden="true">›</span></button></footer></section></div><aside id="upgradeBanner"''',1),
('<p id="downloadEmpty" class="empty">다운로드 내역이 없습니다.</p><div id="downloadList"></div>','<div id="fullDownloadBody"><p id="downloadEmpty" class="empty">다운로드 내역이 없습니다.</p><div id="downloadList"></div></div>',1),
('''window.focusSection=id=>{
    const el=$(id);if(!el)return;
    requestAnimationFrame(()=>{if(!state.panel)return;el.scrollIntoView({block:'start',behavior:'instant'});
        if(id==='tabSearchSection'){$('tabSearch').focus({preventScroll:true});$('tabSearch').select();}
        else if(id==='bookmarkSection'||id==='historySection'){el.focus({preventScroll:true});}
    });
};
document.querySelectorAll('[data-section]').forEach(b=>b.onclick=()=>window.focusSection(b.dataset.section));''','''let settingsPage='appearance';
function selectSettings(id,focus=true){
    const el=$(id);if(!el)return;
    const page=id==='settingsTop'?'appearance':el.closest('[data-page]')?.dataset.page;
    if(!page)return;settingsPage=page;
    document.querySelectorAll('[data-page]').forEach(p=>p.hidden=p.dataset.page!==page);
    document.querySelectorAll('[data-category]').forEach(b=>b.setAttribute('aria-current',String(b.dataset.category===page)));
    if(page==='tabs'){renderTabSearch();refreshAudioButtons(state.tabs||[]);}
    if(page==='library')lists();
    if(page==='downloads')renderDownloads(state);
    if(focus){requestAnimationFrame(()=>{if(!state.panel||settingsPage!==page)return;
        const content=document.querySelector('.settings-content');content.scrollTop=0;
        if(id==='tabSearchSection'){$('tabSearch').focus({preventScroll:true});$('tabSearch').select();}
        else if(id==='bookmarkSection'||id==='historySection'){el.scrollIntoView({block:'start',behavior:'instant'});el.focus({preventScroll:true});}
    });}
}
window.focusSection=id=>selectSettings(id);
document.querySelectorAll('[data-section]').forEach(b=>b.onclick=()=>selectSettings(b.dataset.section));
const settingsSearch=$('settingsSearch');
function filterSettings(){
    const q=settingsSearch.value.trim().toLowerCase();let n=0;
    document.querySelectorAll('[data-category]').forEach(b=>{b.hidden=!!q&&!(b.textContent+' '+b.dataset.keywords).toLowerCase().includes(q);if(!b.hidden)n++;});
    $('settingsNoMatch').hidden=n!==0;
}
settingsSearch.addEventListener('input',filterSettings);
settingsSearch.addEventListener('keydown',e=>{if(e.key==='Enter'){e.preventDefault();const b=document.querySelector('[data-category]:not([hidden])');if(b)b.click();}});''',1),
('s.upgrade_banner&&!s.panel&&!s.fullscreen&&suggestionBox.hidden','s.upgrade_banner&&!s.panel&&!s.download_preview&&!s.fullscreen&&suggestionBox.hidden',1),
('    const height=suggestionBox.hidden?0:Math.ceil(suggestionBox.getBoundingClientRect().height);','    const height=suggestionBox.hidden?0:180;',1),
('    suggestionBox.hidden=true;suggestionBox.replaceChildren();','    suggestionBox.hidden=true;suggestionBox.replaceChildren();suggestionBox.removeAttribute("aria-busy");',1),
('function chooseSuggestion(url){\n    clearSuggestions(false);','function chooseSuggestion(url){\n    if(suggestionBox.getAttribute("aria-busy")==="true")return;\n    clearSuggestions(false);',1),
('    suggestionBox.replaceChildren();\n    const f=document.createDocumentFragment();','    suggestionBox.removeAttribute("aria-busy");suggestionBox.replaceChildren();\n    const f=document.createDocumentFragment();',1),
('    suggestionBox.append(f);suggestionBox.hidden=!suggestRows.length;','''    if(!suggestRows.length&&!suggestionBox.hidden){const msg=document.createElement('div');msg.className='suggest-empty';msg.textContent='일치하는 방문 기록이 없습니다. Enter로 검색합니다.';f.append(msg);}
    suggestionBox.append(f);suggestionBox.hidden=!suggestRows.length&&suggestionBox.hidden;''',1),
('''    clearSuggestions(false);
    const query=addressInput.value;
    if(suggestCompose||state.panel||state.private_active||state.fullscreen||!state.active||!query.trim()||query.length>256||document.activeElement!==addressInput)return;
    suggestTyped=query;''','''    const query=addressInput.value;
    if(suggestCompose||state.panel||state.private_active||state.fullscreen||!state.active||!query.trim()||query.length>256||document.activeElement!==addressInput){clearSuggestions(false);return;}
    // Keep the existing reserved drawer and nodes until the current response.
    // Stale rows are not actionable and never selected by Enter.
    suggestSeq++;suggestRequest=null;suggestRows=[];suggestIndex=-1;suggestInline=false;
    if(!suggestionBox.hidden){suggestionBox.setAttribute('aria-busy','true');suggestionBox.querySelectorAll('button').forEach(b=>{b.disabled=true;b.setAttribute('aria-selected','false');});}
    addressInput.removeAttribute('aria-activedescendant');suggestTyped=query;''',1),
("addressInput.addEventListener('compositionstart',()=>{suggestCompose=true;clearSuggestions(false);});", "addressInput.addEventListener('compositionstart',()=>{suggestCompose=true;suggestSeq++;suggestRequest=null;suggestRows=[];suggestIndex=-1;suggestInline=false;addressInput.removeAttribute('aria-activedescendant');if(!suggestionBox.hidden){suggestionBox.setAttribute('aria-busy','true');suggestionBox.querySelectorAll('button').forEach(b=>{b.disabled=true;b.setAttribute('aria-selected','false');});}});",1),
('function drawSuggestions(){','''function paintSuggestionSelection(){
    for(const [i,b] of Array.from(suggestionBox.querySelectorAll('[role=option]')).entries())b.setAttribute('aria-selected',String(i===suggestIndex));
    if(suggestIndex>=0){addressInput.setAttribute('aria-activedescendant','suggestion-'+suggestIndex);$('suggestion-'+suggestIndex)?.scrollIntoView({block:'nearest',inline:'nearest'});}
    else addressInput.removeAttribute('aria-activedescendant');
}
function drawSuggestions(){''',1),
("        drawSuggestions();\n    }else if(e.key==='ArrowRight'", "        paintSuggestionSelection();\n    }else if(e.key==='ArrowRight'",1),
("suggestInline=false;suggestTyped=addressInput.value;suggestIndex=-1;drawSuggestions();", "suggestInline=false;suggestTyped=addressInput.value;suggestIndex=-1;paintSuggestionSelection();",1),
('||state.private_active||state.panel||state.fullscreen||suggestCompose','||state.private_active||state.panel||state.download_preview||state.fullscreen||suggestCompose',1),
('    if(!s.panel)return;\n    const rows=Array.isArray(s.downloads)?s.downloads:[];','''    const preview=!!s.download_preview&&!s.panel&&!s.fullscreen;
    $('downloadPreview').hidden=!preview;$('downloadButton').setAttribute('aria-expanded',String(preview));
    if(!preview&&(!s.panel||settingsPage!=='downloads')){if(downloadNodes.size){$('downloadList').replaceChildren();downloadNodes.clear();$('downloadEmpty').hidden=false;}return;}
    const target=preview?$('recentDownloadBody'):$('fullDownloadBody');
    if($('downloadList').parentElement!==target){target.append($('downloadEmpty'),$('downloadList'));}
    const rows=Array.isArray(s.downloads)?(preview?s.downloads.slice(0,5):s.downloads):[];''',1),
("root.append(head,progress,actions);n={root,title,status,progress,controls};", "const glyph=document.createElement('div');glyph.className='download-glyph';glyph.append(icon('download'));const details=document.createElement('div');details.className='download-details';details.append(head,progress,actions);root.append(glyph,details);n={root,title,status,progress,controls};",1),
("        n.title.textContent=r.name||'Download';n.title.title=n.title.textContent;", "        const name=r.name||'Download';if(n.title.textContent!==name){n.title.textContent=name;n.title.title=name;}",1),
("n.progress.hidden=r.status!=='downloading'&&r.status!=='paused'&&r.status!=='complete';", "n.root.dataset.status=r.status;n.progress.hidden=r.status!=='downloading'&&r.status!=='paused';",1),
("addressInput.addEventListener('focus',()=>addressInput.select());", """addressInput.addEventListener('focus',()=>{addressInput.select();if(state.download_preview)send('download_preview_close');});
$('downloadButton').onclick=()=>{if(state.panel)send('open_downloads');else send('download_preview');};
window.addEventListener('blur',()=>{if(state.download_preview)send('download_preview_close');});
document.addEventListener('pointerdown',e=>{if(state.download_preview&&!e.target.closest('#downloadPreview,#downloadButton'))send('download_preview_close');},true);
document.addEventListener('keydown',e=>{if(e.key==='Escape'&&state.download_preview){e.preventDefault();e.stopImmediatePropagation();send('download_preview_close');}},true);""",1),
('if(state.active!==s.active||s.panel||s.private_active||s.fullscreen)clearSuggestions(false);state=s;renderDownloads(s);','if(state.active!==s.active||s.panel||s.download_preview||s.private_active||s.fullscreen){if(suggestRequest||!suggestionBox.hidden)clearSuggestions(false);}const wasPanel=!!state.panel;const activeChanged=state.active!==s.active;const frameChanged=!!state.native_frame!==!!s.native_frame;state=s;if(s.panel&&!wasPanel){settingsSearch.value="";filterSettings();selectSettings("settingsTop",false);}renderDownloads(s);',1),
('if(s.panel)renderTabSearch();','if(s.panel&&settingsPage==="tabs")renderTabSearch();',1),
("if(document.activeElement!==$('address'))$('address').value=s.url;", "if(activeChanged||document.activeElement!==addressInput){const next=s.url||'';if(addressInput.value!==next)addressInput.value=next;if(activeChanged&&document.activeElement===addressInput)addressInput.select();}",1),
("$('windowControls').hidden=!!s.native_frame;", "$('windowControls').hidden=!!s.native_frame;if(frameChanged)geometryChanged();",1),
("$('siteIcon').replaceChildren(icon(insecure?'warning':s.private_active?'private':'globe'));", "const siteMode=insecure?'warning':s.private_active?'private':'globe';if($('siteIcon').dataset.mode!==siteMode){$('siteIcon').dataset.mode=siteMode;$('siteIcon').replaceChildren(icon(siteMode));}",1),
("$('maximize').replaceChildren(icon(s.maximized?'unmaximize':'maximize'));", "const maxMode=s.maximized?'unmaximize':'maximize';if($('maximize').dataset.mode!==maxMode){$('maximize').dataset.mode=maxMode;$('maximize').replaceChildren(icon(maxMode));}",1),
("if(s.panel&&listKey!==JSON.stringify([s.bookmarks,s.history,$('filter').value.toLowerCase()]))lists();geometryChanged()", "if(s.panel&&settingsPage==='library'&&listKey!==JSON.stringify([s.bookmarks,s.history,$('filter').value.toLowerCase()]))lists();",1),
])
# Keyed tab reconciliation: preserve actual DOM and focus on title/audio changes.
s=p.read_text(encoding='utf-8');start=s.index('const nextTabKey=JSON.stringify([structuralTabs(s.tabs),s.active]);');end=s.index('refreshAudioButtons(s.tabs||[]);',start)
assert start<end
s=s[:start]+'''const nextTabKey=JSON.stringify([structuralTabs(s.tabs),s.active]);if(nextTabKey!==tabKey&&!tabDrag){
    tabKey=nextTabKey;const strip=$('tabs');const old=new Map(Array.from(strip.children,n=>[n.dataset.tabId,n]));const keep=new Set();let cursor=strip.firstElementChild;
    for(const t of s.tabs){const id=String(t.id);let div=old.get(id);if(!div){div=document.createElement('div');div.dataset.tabId=id;const label=button('',()=>send('select','',t.id));label.className='select';label.setAttribute('role','tab');const n=document.createElement('span');n.className='name';label.append(icon('globe'),n);const close=button('',()=>send('close','',t.id));close.className='close';close.title='탭 닫기';close.setAttribute('aria-label','탭 닫기');close.append(icon('close'));div.append(label,tabAudioButton(t),close);}
        keep.add(id);const cls='tab'+(t.id===s.active?' active':'')+(t.private?' private-tab':'');if(div.className!==cls)div.className=cls;const label=div.querySelector('.select');label.setAttribute('aria-selected',String(t.id===s.active));const tooltip=t.url+(t.sleep?' · 로딩 대기':t.low?' · 메모리 절약':'');if(label.title!==tooltip)label.title=tooltip;const name=label.querySelector('.name');if(name.textContent!==(t.title||t.url))name.textContent=t.title||t.url;const mode=t.private?'private':t.sleep?'sleep':'globe';if(label.dataset.iconMode!==mode){label.dataset.iconMode=mode;label.firstElementChild.replaceWith(icon(mode));}
        if(div===cursor)cursor=cursor.nextElementSibling;else strip.insertBefore(div,cursor);
    }
    for(const [id,n] of old){if(!keep.has(id))n.remove();}
    if(lastActiveTab!==s.active){lastActiveTab=s.active;const a=strip.querySelector('.active');if(a)a.scrollIntoView({block:'nearest',inline:'nearest'});}
    geometryChanged();
}'''+s[end:];s=s.replace("let state={},tabKey='',listKey='',quickKey='';","let state={},tabKey='',listKey='',quickKey='',lastActiveTab=null;",1);p.write_text(s,encoding='utf-8')
# CSS overrides keep the 40 + 48 logical-pixel chrome contract.
css='''
/* 1.2.5: restrained monochrome, stable chrome geometry and categorized settings. */
body{--panel:#101010;--toolbar:#171717;--field:#090909;--hover:#2a2a2a;--line:#303030;--muted:#a9a9a9;--tab-active:#202020;--tab-idle:#090909}
body.light{--panel:#f7f8fa;--toolbar:#fff;--field:#eff1f3;--hover:#e8ebef;--line:#dfe1e6;--muted:#62676f;--tab-active:#fff;--tab-idle:#e7e7e7}
.strip{border-top-color:transparent}.tab{border-radius:12px 12px 0 0}.tab.active{box-shadow:none}.tab .audio-toggle{width:22px}.toolbar form{border-color:transparent;border-radius:22px}.toolbar form:focus-within{border-color:var(--line);box-shadow:inset 0 0 0 1px var(--accent)}
.toolbar .icon{width:32px;height:32px}.toolbar form .icon{width:27px;height:27px}.toolbar{position:relative}
.toolbar .status{position:absolute;top:-27px;right:150px;max-width:min(40vw,380px);padding:5px 9px;border-radius:7px;background:var(--hover);pointer-events:none;z-index:3}.toolbar .status:empty{display:none}
#suggestions{height:180px;max-height:180px;padding:6px 12px;background:var(--toolbar);overflow-y:auto;scrollbar-width:thin;overscroll-behavior:contain;border-bottom:1px solid var(--line)}
.suggestion{max-width:900px;margin:0 auto;height:42px;border-radius:8px}.suggestion-label strong{font-weight:500}.suggestion-label small{opacity:.9}.suggest-empty{max-width:900px;margin:10px auto;color:var(--muted);padding:12px}.suggestion:disabled{opacity:.8;cursor:default}
#panel{height:calc(100vh - 88px);min-height:0;padding:0;overflow:hidden;background:var(--panel)}
body:has(#quick:not([hidden])) #panel{height:calc(100vh - 118px)}body:has(#panel:not([hidden])){overflow:hidden}
.settings-shell{height:100%;display:grid;grid-template-columns:236px minmax(0,1fr);max-width:1440px;margin:auto}
.settings-sidebar{min-height:0;overflow:auto;padding:18px 14px;border-right:1px solid var(--line);background:var(--panel);scrollbar-width:thin}
.settings-head{gap:10px;margin:0 0 22px}.settings-head .emblem{width:38px;height:38px;border-radius:10px}.emblem svg{width:29px;height:29px}.settings-head h1{font-size:20px;letter-spacing:-.4px}.settings-head p{font-size:11px}.settings-head .eyebrow{font-size:9px;letter-spacing:.8px}
#settingsSearch{width:100%;height:36px;border-radius:18px;margin-bottom:12px}
#settingsNav{display:flex;flex-direction:column;gap:3px;margin:0;padding:0}#settingsNav button{justify-content:flex-start;text-align:left;border:0;border-radius:8px;padding:11px 12px;font-weight:500;gap:12px;color:var(--muted);white-space:normal}#settingsNav button svg{order:-1;width:17px;height:17px}#settingsNav button[aria-current=true]{background:var(--hover);color:var(--text);font-weight:650;box-shadow:inset 3px 0 0 var(--accent)}
.settings-content{height:100%;overflow:auto;padding:18px clamp(16px,3vw,46px) 32px;scrollbar-width:thin;overscroll-behavior:contain}.settings-topline{max-width:850px;margin:0 auto;display:flex;justify-content:space-between;align-items:center;color:var(--muted);font-size:12px}.back-web{border:1px solid var(--line);border-radius:8px;padding:7px 10px}.back-web svg{width:14px;height:14px}.settings-page{max-width:850px;margin:0 auto}.page-title{font-size:25px;letter-spacing:-.55px;font-weight:600;margin:6px 0 18px}.settings-page .section{border:1px solid var(--line);border-radius:12px;padding:20px;margin:12px 0}.settings-page .section h2{font-size:15px}.settings-page .section p{font-size:12px}.settings-page .switch{padding:9px 0;border-top:1px solid var(--line)}#panelNotice{max-width:850px;margin:8px auto;min-height:0}#panelNotice:empty{display:none}.settings-page .actions button,.settings-page .mode-row button{border-radius:8px}.settings-page #shortcutHelp{grid-template-columns:repeat(auto-fit,minmax(220px,1fr))}
#downloadPreview{height:264px;padding:8px 12px;background:var(--toolbar);display:flex;justify-content:flex-end;border-bottom:1px solid var(--line)}
.recent-downloads{width:min(440px,100%);height:248px;display:flex;flex-direction:column;border:1px solid var(--line);border-radius:12px;background:var(--panel);overflow:hidden;box-shadow:0 3px 10px #0002}.recent-downloads header,.recent-downloads footer{display:flex;align-items:center;justify-content:space-between;padding:8px 12px;flex:none}.recent-downloads header h2{margin:0;font-size:14px}.recent-downloads header .icon{height:26px;width:26px}.recent-downloads footer{border-top:1px solid var(--line);justify-content:center}.recent-downloads footer button{padding:5px 12px;border-radius:6px;color:var(--text)}#recentDownloadBody{flex:1;min-height:0;overflow:auto;scrollbar-width:thin;padding:0 10px}.recent-downloads #downloadEmpty{padding:14px 5px}
.download-row{display:flex;flex-direction:row;align-items:flex-start;gap:12px;padding:12px;border:0;border-bottom:1px solid var(--line);border-radius:0;margin:0;background:transparent}.download-glyph{width:34px;height:34px;display:grid;place-items:center;background:var(--hover);border-radius:9px;flex:none}.download-glyph svg{width:17px;height:17px}.download-details{flex:1;min-width:0;display:flex;flex-direction:column;gap:8px}.download-head strong{font-size:13px;font-weight:600;overflow-wrap:anywhere}.download-head small{font-size:11px}.download-actions button{font-size:11px;padding:5px 9px;border-radius:6px}.download-row progress{height:4px}.recent-downloads .download-row{padding:9px 4px;gap:9px}.recent-downloads .download-glyph{width:29px;height:29px}.recent-downloads .download-details{gap:6px}#downloadButton[aria-expanded=true]{background:var(--hover)}
@media(max-width:750px){.settings-shell{grid-template-columns:160px minmax(0,1fr)}.settings-sidebar{padding:12px 9px}.settings-content{padding:12px 12px 25px}.settings-page .section{padding:14px}.settings-head .emblem{display:none}.settings-head h1{font-size:17px}#settingsNav button{gap:6px;padding:10px 8px;font-size:12px}.page-title{font-size:20px}.toolbar .icon{width:28px}.toolbar .status{display:block;right:112px;max-width:30vw}.toolbar .status:empty{display:none}.back-web{font-size:11px}.tab{max-width:160px}}
'''
s=p.read_text(encoding='utf-8');s=s.replace('</style><body>',css+'\n</style><body>',1);p.write_text(s,encoding='utf-8')
# Keep the original regression coverage and navigate the real categories before
# exercising controls. The download toolbar now opens a recent-items drawer.
edit('test_ui.py',[
("    page.locator('#feedbackButton').click()\n    assert page.evaluate('messages.at(-1).action')=='feedback'","    assert page.locator('#feedbackButton').count()==0",1),
("    def render(**changes):\n        state.update(changes)\n        page.evaluate('s=>window.renderState(s)', state)","    def render(**changes):\n        state.update(changes)\n        page.evaluate('s=>window.renderState(s)', state)\n    def section(id):\n        page.evaluate('id=>window.focusSection(id)',id)",1),
("    page.locator('[data-a=update_status]').click()","    assert page.locator('[data-page=appearance]').is_visible()\n    page.locator('#settingsSearch').fill('업데이트')\n    assert page.locator('[data-category=about]').is_visible()\n    assert not page.locator('[data-category=keyboard]').is_visible()\n    page.locator('#settingsSearch').press('Enter')\n    assert page.locator('[data-page=about]').is_visible()\n    page.locator('#settingsSearch').fill('')\n    page.locator('[data-a=update_status]').click()",1),
("    page.locator('[data-mode=standard]').click()","    section('performanceSection')\n    page.locator('[data-mode=standard]').click()",1),
("    page.locator('[data-a=add_shortcut]').click()","    section('shortcutSection')\n    page.locator('[data-a=add_shortcut]').click()",1),
("    assert '런타임 그룹 1개' in page.locator('#stats').inner_text()","    section('performanceSection')\n    assert '런타임 그룹 1개' in page.locator('#stats').inner_text()",1),
("    render(panel=True,update_status='Update 1.2.5 ready')","    render(panel=True,update_status='Update 1.2.5 ready')\n    section('updateSection')",1),
("    assert page.locator('#upgradeCenterActions').is_visible()","    section('updateSection')\n    assert page.locator('#upgradeCenterActions').is_visible()",1),
("    render(panel=True);page.locator('#tabSearch').fill('')","    render(panel=True);section('tabSearchSection');page.locator('#tabSearch').fill('')",1),
("    page.locator('#downloadButton').click()\n    assert page.evaluate('messages.at(-1).action')=='open_downloads'","    page.locator('#downloadButton').click()\n    assert page.evaluate('messages.at(-1).action')=='download_preview'",1),
("    render(panel=True,downloads=dl,download_count=1)","    render(panel=False,download_preview=True,downloads=dl,download_count=1)\n    assert page.locator('#downloadPreview').is_visible()\n    assert page.locator('#recentDownloadBody #downloadList .download-row').count()==2\n    assert page.locator('#downloadPreview').bounding_box()['height']==264\n    page.locator('#downloadPreview [data-a=open_downloads]').click()\n    assert page.evaluate('messages.at(-1).action')=='open_downloads'\n    render(panel=True,download_preview=False,downloads=dl,download_count=1)\n    section('downloadSection')\n    assert not page.locator('#downloadPreview').is_visible()",1),
("    page.locator('#filter').fill('')\n    for selector", "    section('historySection')\n    page.locator('#filter').fill('')\n    for selector",1),
("    page.locator('#tabSearch').fill('')\n    page.locator('#tabSearchResults .duplicate').last.click()","    section('tabSearchSection')\n    page.locator('#tabSearch').fill('')\n    page.locator('#tabSearchResults .duplicate').last.click()",1),
("    assert page.locator('#suggestions').is_visible()\n    address.press('Enter')","""    assert page.locator('#suggestions').is_visible()
    # A new query and a late response must not collapse/reopen the reserved drawer.
    page.evaluate('telemetry.length=0')
    address.fill('yo')
    assert page.locator('#suggestions').is_visible()
    assert page.locator('#suggestions').get_attribute('aria-busy')=='true'
    assert page.evaluate("telemetry.filter(m=>m.action==='suggest_height').length")==0
    q2=page.evaluate("telemetry.filter(m=>m.action==='suggest_query').at(-1)")
    seq2=__import__('json').loads(q2['value'])['seq']
    page.evaluate('args=>window.renderSuggestions(...args)',[payload['seq'],state['active'],'y',rows])
    assert address.input_value()=='yo'
    page.evaluate('args=>window.renderSuggestions(...args)',[seq2,state['active'],'yo',rows])
    assert page.evaluate("telemetry.filter(m=>m.action==='suggest_height').length")==0
    assert address.input_value()=='youtube.com'
    address.press('Enter')""",1),
("    # Local address completion: mock a response", """    # Preserve tab nodes, address selection and icon nodes during unrelated updates.
    page.evaluate("window.stableTab=document.querySelector('#tabs .tab');window.stableSite=document.querySelector('#siteIcon svg')")
    original_tabs=[dict(t) for t in state['tabs']]
    modified=[dict(t) for t in original_tabs];modified[0]['title']='Changed title'
    render(tabs=modified,notice='Status changed')
    assert page.evaluate("stableTab===document.querySelector('#tabs .tab') && stableSite===document.querySelector('#siteIcon svg')")
    render(tabs=original_tabs,notice='')
    # Local address completion: mock a response""",1),
("    page.locator('#diagnostics').evaluate", "    section('updateSection')\n    page.locator('#diagnostics').evaluate",1),
("    page.locator('#shortcutTitle').fill('')\n    page.locator('#shortcutUrl').fill('')", "    section('shortcutSection')\n    page.locator('#shortcutTitle').fill('')\n    page.locator('#shortcutUrl').fill('')\n    section('performanceSection')",1),
])
# Transient geometry changes do not run the background memory policy.
edit('project/src/main.rs',[
('fn layout(&self){\n    let bar=self.bar();','fn layout(&self){self.layout_impl(true);}\nfn layout_transient(&self){self.layout_impl(false);}\nfn layout_impl(&self,refresh_memory:bool){\n    let bar=self.bar();',1),
('        let visible=i==self.active&&!self.panel;\n        if i==self.active','        let visible=i==self.active&&!self.panel;\n        if !refresh_memory&&!visible{continue;}\n        if i==self.active',1),
('self.download_preview=open;self.layout();self.sync();','self.download_preview=open;self.layout_transient();self.sync();',1),
('self.suggest_height=next;self.layout();','self.suggest_height=next;self.layout_transient();',1),
# Only serialize large data and refresh expensive status for the visible category.
('struct App {download_preview:bool,','struct App {panel_page:&\'static str,download_preview:bool,',1),
('App{download_preview:false,','App{panel_page:"appearance",download_preview:false,',2),
('    if c.action=="download_preview"||c.action=="download_preview_close"{','''    if c.action=="panel_section"{
        if self.panel{
            let next=match c.value.as_str(){"performance"=>"performance","tabs"=>"tabs","library"=>"library","downloads"=>"downloads","shortcuts"=>"shortcuts","keyboard"=>"keyboard","about"=>"about","appearance"=>"appearance",_=>return};
            if self.panel_page!=next{self.panel_page=next;self.sync();}
        }
        return;
    }
    if c.action=="download_preview"||c.action=="download_preview_close"{''',1),
('        self.panel=c.action!="focus_address";','        self.panel=c.action!="focus_address";self.panel_page=match c.action.as_str(){"open_downloads"=>"downloads","open_tabs"=>"tabs","open_bookmarks"|"open_history"=>"library",_=>"appearance"};',1),
('"panel"=>{self.panel=!self.panel;if self.panel{','"panel"=>{self.panel=!self.panel;if self.panel{self.panel_page="appearance";',1),
('if changed||self.panel||self.download_preview||download_count(private,tab)!=self.last_download_count.get()','if changed||(self.panel&&self.panel_page=="downloads")||self.download_preview||download_count(private,tab)!=self.last_download_count.get()',1),
('let downloads=if self.panel||self.download_preview{download_rows(private,tab)}else{vec![]};','let downloads=if (self.panel&&self.panel_page=="downloads")||self.download_preview{download_rows(private,tab)}else{vec![]};',1),
('"download_count":count,"download_preview":self.download_preview,','"panel_page":self.panel_page,"download_count":count,"download_preview":self.download_preview,',1),
('if self.panel{(&self.saved.bookmarks,&self.saved.history)}else{(&[],&[])}','if self.panel&&self.panel_page=="library"{(&self.saved.bookmarks,&self.saved.history)}else{(&[],&[])}',1),
('"update_status":if self.panel{update_status()}else{String::new()}','"update_status":if self.panel&&self.panel_page=="about"{update_status()}else{String::new()}',1),
('"engine_groups":if self.panel{self.engine_groups()}else{0}','"engine_groups":if self.panel&&matches!(self.panel_page,"about"|"performance"){self.engine_groups()}else{0}',1),
('if w.app.panel{w.app.sync();}','if w.app.panel&&w.app.panel_page=="about"{w.app.sync();}',1),
('if windows.values().any(|w|w.app.panel){schedule(next_status);}','if windows.values().any(|w|w.app.panel&&w.app.panel_page=="about"){schedule(next_status);}',1),
('if windows.values().any(|w|w.app.panel||w.app.download_preview){300}else{1000}','if windows.values().any(|w|(w.app.panel&&w.app.panel_page=="downloads")||w.app.download_preview){300}else{1000}',1),
])
edit('project/src/ui.html',[
('function selectSettings(id,focus=true){','function selectSettings(id,focus=true,notify=true){',1),
('if(!page)return;settingsPage=page;','if(!page)return;settingsPage=page;if(notify&&state.panel&&state.panel_page!==page)send("panel_section",page);',1),
('selectSettings("settingsTop",false);','const target={appearance:"settingsTop",performance:"performanceSection",tabs:"tabSearchSection",library:"bookmarkSection",downloads:"downloadSection",shortcuts:"shortcutSection",keyboard:"keyboardSection",about:"updateSection"}[s.panel_page]||"settingsTop";selectSettings(target,false,false);',1),
])
edit('test_ui.py',[
('["tab_geometry","drag_hover","drag_cancel","suggest_query","suggest_height"]','["tab_geometry","drag_hover","drag_cancel","suggest_query","suggest_height","panel_section"]',1),
("    # Local address completion: mock a response",'''    # A busy tab title should not recreate other tabs, even in a long strip.
    many=[dict(id=100+i,title='Tab '+str(i),url='https://example.com/'+str(i),private=False,sleep=False,low=False) for i in range(20)]
    render(tabs=many,active=100,url=many[0]['url'])
    page.evaluate("window.stableNodes=Array.from(document.querySelectorAll('#tabs .tab'))")
    for i in range(8):
        many[8]['title']='Background '+str(i)
        render(tabs=many)
    assert page.evaluate("stableNodes.every((n,i)=>n===document.querySelectorAll('#tabs .tab')[i])")
    render(tabs=original_tabs,active=original_tabs[0]['id'],url=original_tabs[0]['url'])
    # Local address completion: mock a response''',1),
("    page.locator('#downloadPreview [data-a=open_downloads]').click()",'''    page.evaluate("window.downloadRow=document.querySelector('#downloadList .download-row')")
    dl[0]['received']=768;render(downloads=dl)
    assert page.evaluate("downloadRow===document.querySelector('#downloadList .download-row')")
    assert page.locator('#downloadList progress').first.evaluate('e=>e.value')==75
    dl[0]['received']=512;render(downloads=dl)
    page.keyboard.press('Escape')
    assert page.evaluate('messages.at(-1).action')=='download_preview_close'
    render(download_preview=False)
    assert not page.locator('#downloadPreview').is_visible()
    render(download_preview=True)
    page.locator('#downloadPreview [data-a=open_downloads]').click()''',1),
])
# Rapid category changes must always reach Rust; stale acknowledgements must not
# swallow a click back to the previous category.
edit('project/src/ui.html',[
('if(notify&&state.panel&&state.panel_page!==page)send("panel_section",page);','if(notify&&state.panel)send("panel_section",page);',1),
])
edit('test_ui.py',[
("    assert page.locator('[data-page=about]').is_visible()\n    page.locator('#settingsSearch').fill('')","    assert page.locator('[data-page=about]').is_visible()\n    assert page.evaluate(\"telemetry.filter(m=>m.action==='panel_section').at(-1).value\")=='about'\n    page.locator('#settingsSearch').fill('')",1),
("    assert page.locator('#downloadPreview').bounding_box()['height']==264", "    assert page.locator('#downloadPreview').bounding_box()['height']==264\n    page.screenshot(path=str(Path(__file__).parent/'downloads-preview.png'))",1),
("    assert page.locator('#address').bounding_box()['width']>80", "    assert page.locator('#address').bounding_box()['width']>80\n    render(panel=True)\n    section('performanceSection')\n    assert page.locator('[data-page=performance]').is_visible()\n    assert page.locator('.settings-sidebar').bounding_box()['width']<=180\n    assert page.locator('.settings-content').bounding_box()['width']>400\n    render(panel=False)",1),
])
