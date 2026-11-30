"""1.2.1 RC: independent native audio state and controls for every tab."""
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
    assert '1.2.0' in s,name
    p.write_text(s.replace('1.2.0','1.2.1'),encoding='utf-8')
edit('make_brand.py',[('0xFEEF04BD,0x10000,0x10002,0,0x10002,0','0xFEEF04BD,0x10000,0x10002,0x10000,0x10002,0x10000',1)])
edit('project/src/main.rs',[
('use webview2_com::{AcceleratorKeyPressedEventHandler,ContainsFullScreenElementChangedEventHandler};','use webview2_com::{AcceleratorKeyPressedEventHandler,ContainsFullScreenElementChangedEventHandler,IsDocumentPlayingAudioChangedEventHandler,IsMutedChangedEventHandler};',1),
('PageFullscreen(u64),FullscreenKey','PageFullscreen(u64),AudioChanged(u64),FullscreenKey',1),
('struct Tab {id:u64,entry:Entry,private:bool,','''#[derive(Clone,Copy,Default,PartialEq,Eq)]
struct TabAudio{muted:bool,playing:bool,unsupported:bool}
struct Tab {audio:TabAudio,id:u64,entry:Entry,private:bool,''',1),
('self.tabs.push(Tab{id,entry:e,private,','self.tabs.push(Tab{audio:TabAudio::default(),id,entry:e,private,',1),
('let private=t.private;let requested=t.entry.url.clone();','let private=t.private;let muted=t.audio.muted;let requested=t.entry.url.clone();',1),
('else if private{builder.with_url("about:blank")}else{builder.with_url(&requested)};','else if private||muted{builder.with_url("about:blank")}else{builder.with_url(&requested)};',1),
('''        if let Err(e)=v.load_url(&requested){self.notice=format!("Private navigation failed: {e}");}
    }
    register_fullscreen_handlers(&v,id,self.proxy.clone(),true);''','''    }
    // Apply a remembered mute before loading an unloaded tab, avoiding an
    // audible burst. Fail closed instead of silently reopening it unmuted.
    if muted&&set_webview_mute(&v,true).is_err(){
        self.notice="Audio control unavailable; unmute the tab before retrying or update WebView2.".into();
        self.panel=true;self.layout();self.sync();return;
    }
    register_audio_handlers(&v,id,self.proxy.clone());
    if (private||muted)&&std::env::var_os("HWIGOAT_SMOKE_FILE").is_none(){
        if let Err(e)=v.load_url(&requested){self.notice=format!("Navigation failed: {e}");}
    }
    register_fullscreen_handlers(&v,id,self.proxy.clone(),true);''',1),
('self.tabs[self.active].view=Some(v);self.tabs[self.active].low.set(None);','self.tabs[self.active].audio=read_tab_audio(&v).unwrap_or(TabAudio{muted,playing:false,unsupported:true});self.tabs[self.active].view=Some(v);self.tabs[self.active].low.set(None);',1),
('t.view.take();t.low.set(None);t.shown.set(None);','t.view.take();t.audio.playing=false;t.audio.unsupported=false;t.low.set(None);t.shown.set(None);',1),
('"low":t.low.get()==Some(true)}','"low":t.low.get()==Some(true),"muted":t.audio.muted,"playing":t.audio.playing,"audio_unsupported":t.audio.unsupported}',1),
('fn command(&mut self,c:Command){','''fn refresh_audio(&mut self,id:u64){
    let Some(t)=self.tabs.iter_mut().find(|t|t.id==id) else{return;};
    let Some(v)=t.view.as_ref() else{return;};
    let Some(next)=read_tab_audio(v) else{return;};
    if t.audio==next{return;}
    let playback_changed=t.audio.playing!=next.playing;
    t.audio=next;
    if playback_changed{self.layout();}
    self.sync();
}
fn toggle_tab_audio(&mut self,id:u64){
    let Some(t)=self.tabs.iter_mut().find(|t|t.id==id) else{return;};
    let desired=!t.audio.muted;
    if let Some(v)=t.view.as_ref(){
        if set_webview_mute(v,desired).is_err(){
            self.notice="Audio control unavailable. Update Microsoft WebView2 Runtime.".into();
            self.sync();return;
        }
        // Read native state after the setter; UI reflects confirmed state.
        t.audio=read_tab_audio(v).unwrap_or(TabAudio{muted:desired,..t.audio});
    }else{t.audio.muted=desired;t.audio.playing=false;}
    self.notice.clear();self.sync();
    // Do not select, load, navigate or write the session to toggle a tab.
}
fn command(&mut self,c:Command){
    if c.action=="mute_tab"{self.toggle_tab_audio(c.id);return;}''',1),
('fn quiet_view(v:&WebView)->bool{','''fn set_webview_mute(v:&WebView,muted:bool)->windows_core::Result<()>{
    let core=v.webview().cast::<ICoreWebView2_8>()?;
    unsafe{core.SetIsMuted(muted)}
}
fn read_tab_audio(v:&WebView)->Option<TabAudio>{
    let core=v.webview().cast::<ICoreWebView2_8>().ok()?;
    let mut muted=Default::default();let mut playing=Default::default();
    unsafe{core.IsMuted(&mut muted).ok()?;core.IsDocumentPlayingAudio(&mut playing).ok()?;}
    Some(TabAudio{muted:muted.as_bool(),playing:playing.as_bool(),unsupported:false})
}
fn register_audio_handlers(v:&WebView,id:u64,proxy:ScopedProxy){
    let Ok(core)=v.webview().cast::<ICoreWebView2_8>() else{return;};
    let p=proxy.clone();
    let playing=IsDocumentPlayingAudioChangedEventHandler::create(Box::new(move |_,_|{
        let _=p.send_event(Msg::AudioChanged(id));Ok(())
    }));
    let muted=IsMutedChangedEventHandler::create(Box::new(move |_,_|{
        let _=proxy.send_event(Msg::AudioChanged(id));Ok(())
    }));
    let mut playing_token=0;let mut muted_token=0;
    if let Err(e)=unsafe{core.add_IsDocumentPlayingAudioChanged(&playing,&mut playing_token)}{trace(&format!("Audio playback event registration failed: {e}"));}
    if let Err(e)=unsafe{core.add_IsMutedChanged(&muted,&mut muted_token)}{trace(&format!("Audio mute event registration failed: {e}"));}
}
fn quiet_view(v:&WebView)->bool{''',1),
('Event::UserEvent(Msg::PageFullscreen(id))=>{app.page_fullscreen_event(id);},','Event::UserEvent(Msg::AudioChanged(id))=>{app.refresh_audio(id);},\n            Event::UserEvent(Msg::PageFullscreen(id))=>{app.page_fullscreen_event(id);},',1),
('Msg::PageFullscreen(id)=>Some(*id),','Msg::PageFullscreen(id)|Msg::AudioChanged(id)=>Some(*id),',1),
('Msg::PageFullscreen(tab)=>{app.page_fullscreen_event(tab);}','Msg::AudioChanged(tab)=>{app.refresh_audio(tab);}\n                        Msg::PageFullscreen(tab)=>{app.page_fullscreen_event(tab);}',1),
('mod tests {','''mod tests {
    #[test] fn audio_event_routes_by_tab_identity(){
        use super::{Msg,content_tab,TabAudio};
        assert_eq!(content_tab(&Msg::AudioChanged(4294967298)),Some(4294967298));
        let mut a=TabAudio::default();let b=TabAudio::default();
        a.muted=true;a.playing=true;
        assert!(a.muted&&a.playing);assert!(!b.muted&&!b.playing);
    }
''',1)
])
edit('project/src/ui.html',[
('</style><body>','''/* Audio controls remain accessible even for silent tabs. */
#tabs .tab{min-width:92px}
.tab .audio-toggle{width:24px;height:24px;flex:none;border-radius:7px;opacity:.68;color:var(--muted);margin-right:1px}
.tab .audio-toggle svg{width:15px;height:15px;stroke-width:1.8}
.tab .audio-toggle[data-audio=playing]{opacity:1;color:var(--text)}
.tab .audio-toggle[data-audio=muted]{opacity:1;color:var(--text);background:var(--hover)}
.tab .audio-toggle:hover,.tab .audio-toggle:focus-visible{opacity:1;color:var(--text);background:var(--hover)}
.tab .audio-toggle:disabled{opacity:.38}
#tabSearchResults .audio-toggle{height:32px;width:36px;border:1px solid var(--line);border-radius:8px;flex:none}
#tabSearchResults .audio-toggle[aria-pressed=true]{background:var(--hover);color:var(--text)}
#tabSearchResults .audio-toggle:disabled{opacity:.38}
</style><body>''',1),
('const paths={search:', '''const paths={audio:'<path d="M11 5 6 9H3v6h3l5 4zM15 9a4 4 0 0 1 0 6m3-9a8 8 0 0 1 0 12"/>',audio_idle:'<path d="M11 5 6 9H3v6h3l5 4zM15 9a4 4 0 0 1 0 6"/>',audio_muted:'<path d="M11 5 6 9H3v6h3l5 4zM16 9l6 6m0-6-6 6"/>',search:''',1),
("let searchKey='';",'''function updateAudioButton(b,t){
    const mode=t.muted?'muted':t.playing?'playing':'idle';
    const disabled=!!t.audio_unsupported;
    if(b.dataset.audio!==mode){b.dataset.audio=mode;b.replaceChildren(icon(mode==='muted'?'audio_muted':mode==='playing'?'audio':'audio_idle'));}
    const text=disabled?'WebView2 \\uc624\\ub514\\uc624 \\uc81c\\uc5b4 \\ubbf8\\uc9c0\\uc6d0':t.muted?'\\ud0ed \\uc74c\\uc18c\\uac70 \\ud574\\uc81c':'\\ud0ed \\uc74c\\uc18c\\uac70';
    b.title=text;b.setAttribute('aria-label',text);b.setAttribute('aria-pressed',String(!!t.muted));b.disabled=disabled;
}
function tabAudioButton(t){
    const b=button('',e=>{e.stopPropagation();send('mute_tab','',t.id);});
    b.className='audio-toggle';b.dataset.audioId=String(t.id);updateAudioButton(b,t);return b;
}
function refreshAudioButtons(tabs){
    const byId=new Map(tabs.map(t=>[String(t.id),t]));
    document.querySelectorAll('#tabs .audio-toggle,#tabSearchResults .audio-toggle').forEach(b=>{const t=byId.get(b.dataset.audioId);if(t)updateAudioButton(b,t);});
}
function structuralTabs(tabs){return (tabs||[]).map(({muted,playing,audio_unsupported,...t})=>t);}
let searchKey='';'''.replace('\\u','\\u'),1),
("const k=JSON.stringify([rows,state.active,$('tabSearch').value]);","const k=JSON.stringify([structuralTabs(rows),state.active,$('tabSearch').value]);",1),
("row.append(select,close);f.append(row);","row.append(select,tabAudioButton(t),close);f.append(row);",1),
("const nextTabKey=JSON.stringify([s.tabs,s.active]);","const nextTabKey=JSON.stringify([structuralTabs(s.tabs),s.active]);",1),
("div.append(label,close);f.append(div)","div.append(label,tabAudioButton(t),close);f.append(div)",1),
("const shortcuts=s.shortcuts||[];","refreshAudioButtons(s.tabs||[]);const shortcuts=s.shortcuts||[];",1),
("const t=e.target.closest('.tab');if(e.button===1&&t)","const t=e.target.closest('.tab');if(e.button===1&&t&&!e.target.closest('.audio-toggle'))",1),
("ghost.setAttribute('aria-hidden','true');ghost.inert=true;","ghost.setAttribute('aria-hidden','true');ghost.inert=true;",1),
])
edit('test_ui.py',[
("    page.locator('#address').fill('test query')",'''    # Independent audio controls: sound state updates do not replace tab nodes.
    regular=[dict(t) for t in state['tabs']]
    a,b=[dict(t,muted=False,playing=True,audio_unsupported=False) for t in regular]
    render(panel=False,tabs=[a,b],active=a['id'])
    first=page.locator('#tabs .tab').first
    second=page.locator('#tabs .tab').nth(1)
    first_audio=first.locator('.audio-toggle');second_audio=second.locator('.audio-toggle')
    assert first_audio.get_attribute('data-audio')=='playing'
    assert second_audio.get_attribute('data-audio')=='playing'
    page.evaluate("window.audioTestNode=document.querySelectorAll('#tabs .audio-toggle')[1];messages.length=0")
    second_audio.click()
    assert page.evaluate('messages.map(m=>m.action)')==['mute_tab']
    assert page.evaluate('messages.at(-1).id')==b['id']
    b['muted']=True;render(tabs=[a,b])
    assert second_audio.get_attribute('aria-pressed')=='true'
    assert first_audio.get_attribute('aria-pressed')=='false'
    assert page.evaluate("window.audioTestNode===document.querySelectorAll('#tabs .audio-toggle')[1]")
    assert first.get_attribute('class').find('active')>=0
    b['playing']=False;render(tabs=[a,b])
    assert second_audio.get_attribute('data-audio')=='muted'
    second_audio.press('Enter')
    assert page.evaluate('messages.at(-1).action')=='mute_tab'
    b['muted']=False;render(tabs=[a,b])
    assert second_audio.get_attribute('data-audio')=='idle'
    render(panel=True);page.locator('#tabSearch').fill('')
    result=page.locator('#tabSearchResults .entry').nth(1).locator('.audio-toggle')
    result.click();assert page.evaluate('messages.at(-1).id')==b['id']
    assert page.evaluate('messages.at(-1).action')=='mute_tab'
    b['audio_unsupported']=True;render(tabs=[a,b])
    assert result.is_disabled() and second_audio.is_disabled()
    render(panel=False,tabs=regular,active=regular[0]['id'])
    page.locator('#address').fill('test query')''',1)
])
