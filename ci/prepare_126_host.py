"""Host-only 1.2.6 Christmas switches/snow and live WebView2 address updates.
Apply AFTER prepare_125d_christmas.py, retaining its suggestion-overlay changes.
No version ordering, signature, updater feed, or deployment changes here.
"""
from pathlib import Path
import shutil
import sys

root=Path(sys.argv[1])
here=Path(__file__).resolve().parent
main=root/'project/src/main.rs'
s=main.read_text(encoding='utf-8')
def edit(old,new,count=1):
    global s
    actual=s.count(old)
    if actual!=count:raise RuntimeError(f'Host patch expected {count}, found {actual}: {old[:100]!r}')
    s=s.replace(old,new)

shutil.copyfile(here/'christmas_snow.rs',root/'project/src/christmas_snow.rs')
edit('mod tab_visual;', 'mod christmas_snow;\nmod tab_visual;')
edit('struct Saved {windows:', 'struct Saved {christmas_theme:bool,idle_snow:bool,windows:')
edit('Self{windows:vec![],tabs:vec![],active:0,bookmarks:', 'Self{christmas_theme:false,idle_snow:false,windows:vec![],tabs:vec![],active:0,bookmarks:')
edit('enum Msg {IconReset', 'enum Msg {SourceChanged(u64),HostActivity(u64),IconReset')
edit('struct App {panel_page:', 'struct App {snow:RefCell<christmas_snow::Snow>,panel_page:')
edit('App{panel_page:', 'App{snow:RefCell::new(Default::default()),panel_page:',2)
edit('fn show(&mut self){self.close_transients();', 'fn show(&mut self){self.snow.borrow_mut().activity();self.close_transients();')
edit('    register_audio_handlers(&v,id,self.proxy.clone());', '    register_source_handler(&v,id,self.proxy.clone());\n    register_audio_handlers(&v,id,self.proxy.clone());')
edit('fn sync(&self){', '''fn snow_tick(&self)->Option<Instant>{
    let active=self.tabs.get(self.active);
    let enabled=self.saved.idle_snow && !self.panel && !self.download_preview
        && self.suggest_height==0 && active.is_some_and(|t|t.view.is_some());
    let top=(self.bar() as f64*self.window.scale_factor()).round() as i32;
    self.snow.borrow_mut().tick(self.window.hwnd(),active.map(|t|t.id),enabled,top)
}
fn source_changed(&mut self,id:u64){
    // Read the CURRENT controller on its UI thread, not a stale callback URL.
    // Moved tabs are routed by process-wide ID through content_tab().
    let Some(t)=self.tabs.iter_mut().find(|t|t.id==id)else{return;};
    let Some(url)=t.view.as_ref().and_then(live_source)else{return;};
    if t.entry.url==url{return;}
    t.entry.url=url;
    if self.active_id()==Some(id){self.snow.borrow_mut().activity();}
    self.sync();self.save();
}
fn sync(&self){''')
edit('    let active=self.tabs.get(self.active);\n    let (bookmarks,history)', '''    let active=self.tabs.get(self.active);
    let address=active.and_then(|t|t.view.as_ref()).and_then(live_source)
        .or_else(||active.map(|t|t.entry.url.clone())).unwrap_or_default();
    let (bookmarks,history)''')
edit('"url":active.map(|t|t.entry.url.as_str()).unwrap_or("")', '"url":address')
edit('"light":self.saved.light', '"light":self.saved.light,"christmas_theme":self.saved.christmas_theme,"idle_snow":self.saved.idle_snow')
edit('fn command(&mut self,c:Command){', '''fn command(&mut self,c:Command){
    self.snow.borrow_mut().activity();
    if c.action=="christmas_theme" || c.action=="idle_snow" {
        if !self.panel || self.panel_page!="appearance"{return;}
        let enabled=match c.value.as_str(){"on"=>true,"off"=>false,_=>return};
        if c.action=="christmas_theme"{self.saved.christmas_theme=enabled;}
        else{self.saved.idle_snow=enabled;}
        self.sync();self.save();return;
    }
    if c.action=="current_address" {
        if self.active_id()!=Some(c.id){return;}
        let Ok(seq)=c.value.parse::<u64>()else{return;};
        if seq>9_007_199_254_740_991{return;}
        let Some(url)=self.tabs.get(self.active).and_then(|t|t.view.as_ref()).and_then(live_source)else{return;};
        if let Ok(value)=serde_json::to_string(&url){
            let _=self.chrome.evaluate_script(&format!("window.receiveCurrentAddress?.({seq},{},{value})",c.id));
        }
        return;
    }''')
edit('fn register_audio_handlers(v:&WebView,id:u64,proxy:ScopedProxy){', '''fn live_source(v:&WebView)->Option<String>{
    let mut raw=windows_core::PWSTR::null();
    unsafe{v.webview().Source(&mut raw)}.ok()?;
    let url=webview2_com::CoTaskMemPWSTR::from(raw).to_string();
    (allowed(&url)||url=="about:blank").then_some(url)
}
fn register_source_handler(v:&WebView,id:u64,proxy:ScopedProxy){
    let handler=webview2_com::SourceChangedEventHandler::create(Box::new(move |_,_|{
        let _=proxy.send_event(Msg::SourceChanged(id));Ok(())
    }));
    if unsafe{v.webview().add_SourceChanged(&handler,&mut 0)}.is_err(){
        trace("Native SourceChanged registration failed");
    }
}
fn register_audio_handlers(v:&WebView,id:u64,proxy:ScopedProxy){''')
# Native keyboard input is observed but never marked handled by the snow layer.
edit('''    let handler=AcceleratorKeyPressedEventHandler::create(Box::new(move |_,args|{
        let Some(args)=args else{return Ok(());};''', '''    let handler=AcceleratorKeyPressedEventHandler::create(Box::new(move |_,args|{
        let Some(args)=args else{return Ok(());};
        let _=proxy.send_event(Msg::HostActivity(id));''')
edit('''        Msg::Title(id,_)|Msg::Loaded(id,_)|Msg::Popup''', '''        Msg::HostActivity(id) if *id!=0=>Some(*id),
        Msg::SourceChanged(id)|Msg::Title(id,_)|Msg::Loaded(id,_)|Msg::Popup''')
edit('''            Event::UserEvent(Msg::Title(id,s))=>''', '''            Event::UserEvent(Msg::SourceChanged(id))=>{app.source_changed(id);},
            Event::UserEvent(Msg::HostActivity(id))=>{if id==0||app.active_id()==Some(id){app.snow.borrow_mut().activity();}},
            Event::UserEvent(Msg::Title(id,s))=>''')
edit('''                        Msg::Title(tab,s)=>''', '''                        Msg::SourceChanged(tab)=>{app.source_changed(tab);}
                        Msg::HostActivity(tab)=>{if tab==0||app.active_id()==Some(tab){app.snow.borrow_mut().activity();}}
                        Msg::Title(tab,s)=>''')
# Retain existing Loaded/history policy, but ignore obsolete finished-navigation URLs.
edit('''}if allowed(&u){if let Some(t)=app.tabs.iter_mut().find(|t|t.id==id){t.entry.url=u;''', '''}if allowed(&u)&&app.tabs.iter().find(|t|t.id==id).and_then(|t|t.view.as_ref()).and_then(live_source).as_deref()==Some(u.as_str()){if let Some(t)=app.tabs.iter_mut().find(|t|t.id==id){t.entry.url=u;''')
edit('''Msg::Loaded(tab,u)=>{if allowed(&u){''', '''Msg::Loaded(tab,u)=>{if allowed(&u)&&app.tabs.iter().find(|t|t.id==tab).and_then(|t|t.view.as_ref()).and_then(live_source).as_deref()==Some(u.as_str()){''')
# Reset immediately on native focus/size/input events. Child WebView mouse/scroll
# input also changes GetLastInputInfo, checked before every visible snow frame.
edit('''        let mut refresh_downloads=false;
        match event{''', '''        let mut refresh_downloads=false;
        if let Event::WindowEvent{window_id,..}=&event {
            if let Some(w)=windows.values().find(|w|w.app.window.id()==*window_id){w.app.snow.borrow_mut().activity();}
        }
        match event{''')
edit('''        if polling_needed(){schedule(next_download_tick);}
        *flow=due.map''', '''        if polling_needed(){schedule(next_download_tick);}
        for w in windows.values(){if let Some(next)=w.app.snow_tick(){schedule(next);}}
        *flow=due.map''')
edit('''                *flow=match deadline{Some(due)=>ControlFlow::WaitUntil(due),None=>ControlFlow::Wait};''', '''                if let Some(next)=app.snow_tick(){deadline=Some(deadline.map_or(next,|d|d.min(next)));}
                *flow=match deadline{Some(due)=>ControlFlow::WaitUntil(due),None=>ControlFlow::Wait};''')
main.write_text(s,encoding='utf-8')

ui=root/'project/src/ui.html'
s=ui.read_text(encoding='utf-8')
old_start=s.index('<script>\n(()=>{\nconst section=document.querySelector(\'[data-page="appearance"]\');')
old_end=s.index('</script>',old_start)+len('</script>')
s=s[:old_start]+'<script>\n'+(here/'christmas_ui.js').read_text(encoding='utf-8')+'\n</script>'+s[old_end:]
# Native URL responses never overwrite typing, composition, or another tab.
edit("let suggestSeq=0,suggestRows=[],suggestIndex=-1,suggestTyped='',suggestInline=false,suggestCompose=false,suggestRequest=null,suggestHeight=0;", """let suggestSeq=0,suggestRows=[],suggestIndex=-1,suggestTyped='',suggestInline=false,suggestCompose=false,suggestRequest=null,suggestHeight=0;
let addressDirty=false,addressReadSeq=0;
function dirtyAddress(){addressDirty=true;addressReadSeq++;}
addressInput.addEventListener('beforeinput',dirtyAddress,true);
addressInput.addEventListener('input',dirtyAddress,true);
addressInput.addEventListener('compositionstart',dirtyAddress,true);
addressInput.addEventListener('blur',()=>{addressReadSeq++;addressDirty=false;});
window.receiveCurrentAddress=(seq,tab,url)=>{
    if(seq!==addressReadSeq||tab!==state.active||addressDirty||suggestCompose||document.activeElement!==addressInput||typeof url!=='string')return;
    addressInput.value=url;addressInput.select();
};
window.requestCurrentAddress=()=>{
    if(addressDirty||suggestCompose||!state.active)return;
    // Use the latest engine snapshot immediately; confirm from the current
    // controller without allowing an async reply to replace a later edit.
    addressInput.value=state.url||'';addressInput.select();
    send('current_address',String(++addressReadSeq),state.active);
};""")
edit("window.focusAddress=()=>{const el=$('address');el.focus();el.select();};", "window.focusAddress=()=>{const el=$('address');el.focus();window.requestCurrentAddress?.();el.select();};")
edit("addressInput.addEventListener('focus',()=>{addressInput.select();if(state.download_preview)send('download_preview_close');});", "addressInput.addEventListener('focus',()=>{window.requestCurrentAddress();addressInput.select();if(state.download_preview)send('download_preview_close');});")
edit("if(activeChanged||document.activeElement!==addressInput){const next=s.url||'';if(addressInput.value!==next)addressInput.value=next;if(activeChanged&&document.activeElement===addressInput)addressInput.select();}", "if(activeChanged)addressReadSeq++;if(!suggestCompose&&(document.activeElement!==addressInput||!addressDirty)){const next=s.url||'';if(addressInput.value!==next){const selected=document.activeElement===addressInput&&addressInput.selectionStart===0&&addressInput.selectionEnd===addressInput.value.length;addressInput.value=next;if(selected||activeChanged&&document.activeElement===addressInput)addressInput.select();}}")
# Keep both palette variants readable without touching the saved light preference.
edit('body.christmas #christmasTheme{', 'body.christmas,body.christmas.light{background:#09251b}body.christmas .switch button[aria-checked=true]{background:#70242e;border-color:#e9c779}body.christmas #christmasTheme{')
ui.write_text(s,encoding='utf-8')

p=root/'test_ui.py'
s=p.read_text(encoding='utf-8')
edit('"suggest_height","panel_section"', '"suggest_height","panel_section","current_address"')
start=s.index('    # Optional palette; default and toggle must not change the ordinary theme.')
end=s.index('    # Real browser mouse gestures',start)
s=s[:start]+'''    # Host-owned preferences: two independent switches and previous theme restoration.
    assert page.locator('#christmasTheme').get_attribute('aria-checked')=='false'
    assert page.locator('#idleSnow').get_attribute('aria-checked')=='false'
    section('settingsTop');render(panel=True)
    page.locator('#christmasTheme').click()
    assert page.evaluate('messages.at(-1)')==dict(action='christmas_theme',value='on',id=0)
    render(christmas_theme=True,idle_snow=False)
    assert page.locator('body').evaluate("e=>getComputedStyle(e).getPropertyValue('--toolbar').trim()")=='#123b2c'
    page.locator('#idleSnow').click()
    assert page.evaluate('messages.at(-1)')==dict(action='idle_snow',value='on',id=0)
    render(christmas_theme=True,idle_snow=True,light=True)
    page.locator('#christmasTheme').click()
    assert page.evaluate('messages.at(-1)')==dict(action='christmas_theme',value='off',id=0)
    render(christmas_theme=False,idle_snow=True)
    assert page.locator('#idleSnow').get_attribute('aria-checked')=='true'
    assert page.locator('body').evaluate("e=>getComputedStyle(e).getPropertyValue('--toolbar').trim()")=='#fff'
    page.locator('#idleSnow').click()
    render(idle_snow=False,light=False,panel=False)
    # Whole engine URL, selection, typing and composition guards.
    full='https://www.youtube.com/watch?v=fixtureID&list=fixtureList&t=17#fixture'
    render(url=full)
    page.evaluate('window.focusAddress()')
    assert page.locator('#address').input_value()==full
    assert page.locator('#address').evaluate('e=>e.selectionStart===0&&e.selectionEnd===e.value.length')
    page.locator('#address').fill('unfinished input')
    render(url=full+'&other=1')
    assert page.locator('#address').input_value()=='unfinished input'
    page.locator('#address').dispatch_event('compositionstart')
    render(url=full+'&other=2')
    assert page.locator('#address').input_value()=='unfinished input'
    page.locator('#address').dispatch_event('compositionend')
    page.locator('#address').blur()
    render(url='https://www.naver.com/')
''' + s[end:]
p.write_text(s,encoding='utf-8')
