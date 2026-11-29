"""1.1.2: native WebView2 element fullscreen and browser F11 fullscreen."""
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
    p.write_text(s.replace('1.1.1','1.1.2'),encoding='utf-8')
edit('make_brand.py',[('0xFEEF04BD,0x10000,0x10001,0x10000,0x10001,0x10000','0xFEEF04BD,0x10000,0x10001,0x20000,0x10001,0x20000',1)])
edit('project/src/main.rs',[
('use windows_core::Interface;', '''use windows_core::Interface;
use webview2_com::{AcceleratorKeyPressedEventHandler,ContainsFullScreenElementChangedEventHandler};
use webview2_com::Microsoft::Web::WebView2::Win32::COREWEBVIEW2_KEY_EVENT_KIND_KEY_DOWN;''',1),
('UiLoaded(String),Routed(u64,Box<Msg>),OpenWindow}', 'UiLoaded(String),PageFullscreen(u64),FullscreenKey(u64,bool),Routed(u64,Box<Msg>),OpenWindow}',1),
('struct App {chrome:', '''// Browser (F11) and document/video fullscreen are independent. Neither is
// persisted. Exiting a video entered from browser fullscreen preserves F11.
#[derive(Default)]
struct FullscreenState{browser:bool,page:Option<u64>}
impl FullscreenState{
    fn active(&self)->bool{self.browser||self.page.is_some()}
    fn page_changed(&mut self,tab:u64,entered:bool,active:Option<u64>,panel:bool){
        if entered&&active==Some(tab)&&!panel{self.page=Some(tab);}
        else if self.page==Some(tab){self.page=None;}
    }
}
struct App {fullscreen:FullscreenState,fullscreen_applied:bool,chrome:''',1),
('App{window,chrome,ctx:shared_ctx,','App{fullscreen:FullscreenState::default(),fullscreen_applied:false,window,chrome,ctx:shared_ctx,',2),
('trace("UI WebView created");','register_fullscreen_handlers(&chrome,0,proxy.clone(),false);\n    trace("UI WebView created");',2),
('self.tabs[self.active].view.is_none(){let bar=self.bar();','self.tabs[self.active].view.is_none(){let bar=self.bar();',1),
('} if self.tabs[self.active].view.is_none(){','} self.reconcile_fullscreen();if self.tabs[self.active].view.is_none(){',1),
('trace("Content WebView created");let _=v.zoom','register_fullscreen_handlers(&v,id,self.proxy.clone(),true);\n    trace("Content WebView created");let _=v.zoom',1),
('fn bar(&self)->u32 { BAR + if self.saved.shortcuts.is_empty(){0}else{SHORTCUT_BAR} }','''fn bar(&self)->u32 { if self.fullscreen.active(){0}else{BAR + if self.saved.shortcuts.is_empty(){0}else{SHORTCUT_BAR}} }
fn active_id(&self)->Option<u64>{self.tabs.get(self.active).map(|t|t.id)}
fn apply_fullscreen(&mut self){
    let desired=self.fullscreen.active();
    if desired==self.fullscreen_applied{return;}
    self.fullscreen_applied=desired;
    self.last_layout.set(None);
    if desired{
        self.panel=false;
        self.window.set_fullscreen(Some(tao::window::Fullscreen::Borderless(self.window.current_monitor())));
    }else{
        self.window.set_fullscreen(None);
        // Use the latest normal-frame preference, including changes in another window.
        self.window.set_decorations(self.saved.native_frame||std::env::var_os("HWIGOAT_NATIVE_FRAME").is_some());
    }
}
fn exit_page_fullscreen(&mut self){
    if let Some(id)=self.fullscreen.page.take(){
        if let Some(v)=self.tabs.iter().find(|t|t.id==id).and_then(|t|t.view.as_ref()){
            // Also handles fullscreen iframe elements in the top-level document.
            let _=v.evaluate_script("if(document.fullscreenElement){document.exitFullscreen().catch(()=>{});}");
        }
    }
}
fn reconcile_fullscreen(&mut self){
    if self.fullscreen.page.is_some()&&self.fullscreen.page!=self.active_id(){self.exit_page_fullscreen();}
    if self.panel&&self.fullscreen.active(){self.exit_page_fullscreen();self.fullscreen.browser=false;}
    self.apply_fullscreen();
}
fn page_fullscreen_event(&mut self,id:u64){
    // Re-read the current native property on the UI thread. A queued event
    // from an old controller or a hidden tab must not fullscreen this window.
    let Some(v)=self.tabs.iter().find(|t|t.id==id).and_then(|t|t.view.as_ref()) else{return;};
    let mut entered=Default::default();
    if unsafe{v.webview().ContainsFullScreenElement(&mut entered)}.is_err(){return;}
    let entered=entered.as_bool();
    let active=self.active_id();
    if entered&&(active!=Some(id)||self.panel){
        let _=v.evaluate_script("if(document.fullscreenElement){document.exitFullscreen().catch(()=>{});}");
    }
    self.fullscreen.page_changed(id,entered,active,self.panel);
    self.apply_fullscreen();self.layout();self.sync();
}
fn fullscreen_key(&mut self,id:u64,escape:bool){
    if id!=0&&self.active_id()!=Some(id){return;}
    if escape{
        if self.fullscreen.page.is_some(){self.exit_page_fullscreen();}
        else if self.fullscreen.browser{self.fullscreen.browser=false;}
        else{return;}
    }else if self.fullscreen.page.is_some(){
        self.exit_page_fullscreen();self.fullscreen.browser=false;
    }else{
        self.fullscreen.browser=!self.fullscreen.browser;
        if self.fullscreen.browser{self.panel=false;}
    }
    self.apply_fullscreen();self.layout();self.sync();
    if let Some(v)=self.tabs.get(self.active).and_then(|t|t.view.as_ref()){let _=v.focus();}
}''',1),
('    if resized && self.chrome.set_bounds(rect(&self.window,0,if self.panel{None}else{Some(bar)})).is_ok(){self.last_layout.set(Some(key));}','''    if resized{
        // A fullscreen content controller occupies the complete client area.
        // Hide the trusted chrome view instead of leaving a one-pixel overlay.
        let chrome_ok=if self.fullscreen.active(){self.chrome.set_visible(false).is_ok()}
        else{self.chrome.set_bounds(rect(&self.window,0,if self.panel{None}else{Some(bar)})).is_ok()&&self.chrome.set_visible(true).is_ok()};
        if chrome_ok{self.last_layout.set(Some(key));}
    }''',1),
('"panel":self.panel,"private_active":','"panel":self.panel,"fullscreen":self.fullscreen.active(),"video_fullscreen":self.fullscreen.page.is_some(),"private_active":',1),
('fn command(&mut self,c:Command){','fn command(&mut self,c:Command){\n    if c.action=="fullscreen"{self.fullscreen_key(0,false);return;}',1),
('fn browser_pid(v:&WebView)->Option<u32>{','''// Subscribe to genuine native WebView2 events. Content pages never receive
// the privileged chrome IPC handler, and cannot synthesize host F11 keys.
fn register_fullscreen_handlers(v:&WebView,id:u64,proxy:ScopedProxy,content:bool){
    if content{
        let p=proxy.clone();
        let handler=ContainsFullScreenElementChangedEventHandler::create(Box::new(move |_,_|{
            let _=p.send_event(Msg::PageFullscreen(id));Ok(())
        }));
        let mut token=0;
        if let Err(e)=unsafe{v.webview().add_ContainsFullScreenElementChanged(&handler,&mut token)}{trace(&format!("Fullscreen event registration failed: {e}"));}
    }
    let handler=AcceleratorKeyPressedEventHandler::create(Box::new(move |_,args|{
        let Some(args)=args else{return Ok(());};
        let mut key=0u32;let mut kind=Default::default();let mut lparam=0i32;
        unsafe{args.VirtualKey(&mut key)?;args.KeyEventKind(&mut kind)?;args.KeyEventLParam(&mut lparam)?;}
        if key==0x7a{
            // Intercept F11 at the controller (even when the webpage has focus).
            unsafe{args.SetHandled(true)?;}
            if kind==COREWEBVIEW2_KEY_EVENT_KIND_KEY_DOWN&&(lparam&(1<<30))==0{let _=proxy.send_event(Msg::FullscreenKey(id,false));}
        }else if key==0x1b&&kind==COREWEBVIEW2_KEY_EVENT_KIND_KEY_DOWN&&(lparam&(1<<30))==0{
            // Leave Escape available to WebView2's native video/DOM handling.
            let _=proxy.send_event(Msg::FullscreenKey(id,true));
        }
        Ok(())
    }));
    let mut token=0;
    if let Err(e)=unsafe{v.controller().add_AcceleratorKeyPressed(&handler,&mut token)}{trace(&format!("Fullscreen accelerator registration failed: {e}"));}
}
fn browser_pid(v:&WebView)->Option<u32>{''',1),
('            Event::UserEvent(Msg::Probe(is_ui,result))=>{','''            Event::UserEvent(Msg::PageFullscreen(id))=>{app.page_fullscreen_event(id);},
            Event::UserEvent(Msg::FullscreenKey(id,escape))=>{if started&&smoke.is_none(){app.fullscreen_key(id,escape);}},
            Event::UserEvent(Msg::Probe(is_ui,result))=>{''',1),
('Msg::Title(id,_)|Msg::Loaded(id,_)|Msg::Popup(id,_)|Msg::Download(id,_)|Msg::DownloadStart(id)=>Some(*id),','''Msg::Title(id,_)|Msg::Loaded(id,_)|Msg::Popup(id,_)|Msg::Download(id,_)|Msg::DownloadStart(id)|Msg::PageFullscreen(id)=>Some(*id),
        Msg::FullscreenKey(id,_) if *id!=0=>Some(*id),''',1),
('if !w.started||w.app.window.is_minimized(){return None;}','if !w.started||w.app.window.is_minimized()||w.app.fullscreen.active(){return None;}',1),
('if active_drag.is_none()&&mouse_held(){','if active_drag.is_none()&&!app.fullscreen.active()&&mouse_held(){',1),
('                        Msg::UiLoaded(_)=>{app.invalidate_ui();app.sync();}','''                        Msg::UiLoaded(_)=>{app.invalidate_ui();app.sync();}
                        Msg::PageFullscreen(tab)=>{app.page_fullscreen_event(tab);}
                        Msg::FullscreenKey(tab,escape)=>{if w.started{app.fullscreen_key(tab,escape);}}''',1),
('if w.app.window.is_decorated()!=frame{w.app.window.set_decorations(frame);}','if !w.app.fullscreen.active()&&w.app.window.is_decorated()!=frame{w.app.window.set_decorations(frame);}',1),
('windows.get(&d.source).map(|w|w.app.tabs.iter().any(|t|t.id==d.tab))','windows.get(&d.source).map(|w|!w.app.fullscreen.active()&&w.app.tabs.iter().any(|t|t.id==d.tab))',1),
('mod tests {','''mod tests {
    #[test] fn fullscreen_state_respects_active_tab_and_nested_browser_mode(){
        use super::FullscreenState;
        let mut f=FullscreenState::default();
        assert!(!f.active());
        f.page_changed(7,true,Some(8),false);assert!(!f.active());
        f.page_changed(8,true,Some(8),true);assert!(!f.active());
        f.page_changed(8,true,Some(8),false);assert!(f.active());assert_eq!(f.page,Some(8));
        f.page_changed(7,false,Some(8),false);assert_eq!(f.page,Some(8));
        f.page_changed(8,false,Some(8),false);assert!(!f.active());
        f.browser=true;f.page_changed(8,true,Some(8),false);
        f.page_changed(8,false,Some(8),false);assert!(f.active());assert!(f.page.is_none());
        f.browser=false;assert!(!f.active());
    }''',1)
])
edit('project/src/ui.html',[
('<section class="section"><h2>자동 업데이트 · 로그인 호환성</h2>','''<section class="section"><h2>전체화면</h2><p>F11로 브라우저 전체화면을 켜거나 끌 수 있습니다. 동영상 플레이어의 전체화면 버튼도 지원합니다. Esc 또는 F11로 복귀할 수 있습니다.</p><div class="actions"><button id="fullscreenButton" data-a="fullscreen" aria-pressed="false">전체화면 (F11)</button></div></section><section class="section"><h2>자동 업데이트 · 로그인 호환성</h2>''',1),
("state=s;","state=s;$('fullscreenButton').setAttribute('aria-pressed',String(!!s.fullscreen));$('fullscreenButton').textContent=s.fullscreen?'전체화면 종료 (F11)':'전체화면 (F11)';",1),
("if(e.ctrlKey&&!e.shiftKey&&!e.altKey&&e.key.toLowerCase()==='n')","if(e.key==='F11'){e.preventDefault();if(!e.repeat)send('fullscreen');return;}\nif(e.ctrlKey&&!e.shiftKey&&!e.altKey&&e.key.toLowerCase()==='n')",1)
])
edit('test_ui.py',[
("    page.locator('#address').fill('test query')",'''    # Fullscreen UI command and F11 fallback; native events are tested by
    # Rust and require a Windows WebView2 runtime for end-to-end verification.
    render(panel=True,fullscreen=False)
    page.locator('#fullscreenButton').click()
    assert page.evaluate('messages.at(-1).action')=='fullscreen'
    page.keyboard.press('F11')
    assert page.evaluate('messages.at(-1).action')=='fullscreen'
    render(fullscreen=True)
    assert page.locator('#fullscreenButton').get_attribute('aria-pressed')=='true'
    assert page.locator('#fullscreenButton').inner_text()=='전체화면 종료 (F11)'
    render(panel=False,fullscreen=False)
    assert page.locator('#fullscreenButton').get_attribute('aria-pressed')=='false'
    page.locator('#address').fill('test query')''',1)
])
