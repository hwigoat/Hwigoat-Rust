#![cfg_attr(not(debug_assertions), windows_subsystem = "windows")]
use std::{cell::{Cell,RefCell}, fs, io::Write, path::{Path, PathBuf}, sync::mpsc, thread, time::{Duration, Instant}};
use serde::{Serialize,Deserialize};
use tao::{dpi::{LogicalSize,LogicalPosition}, event::{Event,WindowEvent}, event_loop::{ControlFlow,EventLoopBuilder,EventLoopProxy,EventLoopWindowTarget}, window::{Window,WindowBuilder,Icon}};
use wry::{WebViewExtWindows,WebView,WebContext,Rect};
use tao::platform::windows::{WindowBuilderExtWindows,WindowExtWindows};
mod features_122;
mod reporting;
use hwigoat_rust::{navigation::*,profile::*,tabs::*};
mod webview2_backend;
#[cfg(feature = "next-webview2")]
mod beta_metadata;
#[cfg(feature = "next-webview2")]
mod next_launcher;
mod native_chrome;
mod future_files;
mod future_workspace;
#[cfg(not(feature = "next-webview2"))]
mod video_engine;
use webview2_backend::*;
use features_122::*;
const RELEASE_DISPLAY: &str = "1.3.1d";
const NEXT_WEBVIEW2: bool = cfg!(feature = "next-webview2");
const NEXT_PROFILE: &str = "HwigoatTheNext131WebView2";
const PRODUCT_NAME: &str = if NEXT_WEBVIEW2 {"Hwigoat The Next"} else {"Hwigoat Rust"};
const HOME:&str="https://www.google.com/";
const BAR:u32=88;
const SHORTCUT_BAR:u32=30;
use windows_core::Interface;
fn release_delay(minutes:u64)->Duration{Duration::from_secs(match minutes{3=>180,30=>1800,_=>600})}
const TEST_URL:&str="hwigoat-test://localhost/";
const TEST_HTML:&str="<!doctype html><html><head><meta charset=utf-8><title>Hwigoat engine test</title></head><body><main id=engine-test>HWIGOAT_RENDER_OK</main></body></html>";
fn trace(s:&str) {
    if let Some(mark)=std::env::var_os("HWIGOAT_SMOKE_FILE") {
        if let Ok(mut f)=fs::OpenOptions::new().create(true).append(true).open(PathBuf::from(mark).with_extension("log")) {
            let _=writeln!(f,"{s}");
        }
    }
}
fn test_origin(s:&str)->bool {matches!(s,"hwigoat-test://localhost/"|"https://hwigoat-test.localhost/"|"hwigoat-test://localhost"|"https://hwigoat-test.localhost")}

#[derive(Deserialize)] struct Command {action:String, #[serde(default)] value:String, #[serde(default)] id:u64}
#[derive(Debug)] enum Msg {Command(String),FutureCommand(u64,String),FutureFiles(u64),FutureSmoke(String),ReportSmoke(String),Noop,Title(u64,String),Loaded(u64,String),Popup(u64,String),Download(u64,bool), DownloadStart(u64), Probe(bool,String), UiLoaded(String),PageFullscreen(u64),AudioChanged(u64),DownloadRefresh,FullscreenKey(u64,bool),BrowserKey(u64,&'static str,u64),Routed(u64,Box<Msg>),OpenWindow}
#[derive(Clone)] struct ScopedProxy{inner:EventLoopProxy<Msg>,id:u64}
impl ScopedProxy{
    fn send_event(&self,msg:Msg)->Result<(),()>{
        let routed=if self.id==0{msg}else{Msg::Routed(self.id,Box::new(msg))};
        self.inner.send_event(routed).map_err(|_|())
    }
}
#[derive(Clone,Copy,Default,PartialEq,Eq)]
struct TabAudio{muted:bool,playing:bool,unsupported:bool}
struct Tab {audio:TabAudio,id:u64,entry:Entry,private:bool,view:Option<WebView>,zoom:f64,low:Cell<Option<bool>>,shown:Cell<Option<bool>>, hidden_since:Cell<Option<Instant>>, downloads:u32}
// Browser (F11) and document/video fullscreen are independent. Neither is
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
#[derive(Clone,Default,Serialize,Deserialize,PartialEq,Eq)]
struct UpgradeState{
    request:String,phase:String,version:String,message:String,
    // Older update agents only report a phase. Missing counts mean
    // indeterminate progress instead of guessing a percentage.
    #[serde(default)]
    received:Option<u64>,
    #[serde(default)]
    total:Option<u64>,
}
struct App {future:Option<future_workspace::Workspace>,future_epoch:u64,panel_page:&'static str,download_preview:bool,chrome_visible:Cell<Option<bool>>,last_download_count:Cell<usize>,native:Option<native_chrome::NativeChrome>,upgrade:UpgradeState,upgrade_banner:bool,suggest_height:u32,fullscreen:FullscreenState,fullscreen_applied:bool,chrome:WebView,tabs:Vec<Tab>,ctx:WebContext,window:Window,active:usize,next:u64,saved:Saved,closed:Vec<Entry>,panel:bool,proxy:ScopedProxy,notice:String, last_ui:RefCell<String>, save_due:Option<Instant>, save_tx:Option<mpsc::Sender<Saved>>, save_thread:Option<thread::JoinHandle<()>>, last_layout:Cell<Option<(u32,u32,u64,u32,bool)>>}
fn rect(w:&Window,top:u32,height:Option<u32>)->Rect {let s=w.inner_size().to_logical::<u32>(w.scale_factor());Rect{position:LogicalPosition::new(0,top as i32).into(),size:LogicalSize::new(s.width.max(1),height.unwrap_or(s.height.saturating_sub(top)).max(1)).into()}}
impl App {
fn future_active(&self)->bool{self.future.as_ref().is_some_and(|f|f.ready)&&!self.panel&&!self.fullscreen.active()}
fn content_rect(&self,bar:u32)->Rect{
    if self.future_active() {
        let size=self.window.inner_size().to_logical::<u32>(self.window.scale_factor());
        Rect{position:LogicalPosition::new(future_workspace::RAIL as i32,future_workspace::HEADER as i32).into(),
             size:LogicalSize::new(size.width.saturating_sub(future_workspace::RAIL).max(1),size.height.saturating_sub(future_workspace::HEADER).max(1)).into()}
    }else{rect(&self.window,bar,None)}
}
fn open_future(&mut self){
    if !NEXT_WEBVIEW2||self.future.is_some(){return;}
    self.future_epoch=self.future_epoch.saturating_add(1);
    match future_workspace::Workspace::new(&self.window,&mut self.ctx,&self.chrome,self.proxy.clone(),self.future_epoch){
        Ok(f)=>{self.future=Some(f);}
        Err(_)=>{self.notice="퓨처글래스를 열지 못했습니다. 기본 모드를 유지합니다.".into();self.sync();}
    }
}
fn future_loaded(&mut self){
    if let Some(f)=self.future.as_mut(){
        if f.ready{f.invalidate_shell_snapshot();self.sync();return;}
        f.ready=true;
    }
    self.exit_page_fullscreen();self.fullscreen.browser=false;self.apply_fullscreen();
    self.panel=false;self.close_transients();self.last_layout.set(None);
    self.layout();self.sync();
    if let Some(f)=self.future.as_ref(){let _=f.view.focus();}
}
fn close_future_overlay(&mut self){
    if let Some(f)=self.future.as_mut(){f.close_overlay();}
    self.last_layout.set(None);self.layout();self.sync();
    if let Some(v)=self.tabs.get(self.active).and_then(|t|t.view.as_ref()){let _=v.focus();}
}
fn future_action(&mut self,c:&Command)->bool{
    match c.action.as_str(){
        "future_close"=>{
            self.future.take();self.invalidate_ui();self.last_layout.set(None);self.close_transients();
            self.layout();self.sync();let _=self.chrome.focus();
        },
        "future_overlay_close"=>self.close_future_overlay(),
        "future_overlay_open"|"focus_address"|"open_tabs"=>{
            let files=c.value=="files";
            let hotkey=c.action!="future_overlay_open";
            let Some(f)=self.future.as_mut() else{return true;};
            f.open(files);self.last_layout.set(None);self.layout();self.sync();
            if let Some(f)=self.future.as_mut(){
                let _=f.view.focus();
                if hotkey {let _=f.view.evaluate_script(if c.action=="open_tabs"{"window.openFutureCommand?.('tabs',false)"}else{"window.openFutureCommand?.('web',false)"});}
                f.render_files();
            }
        },
        "future_select_folder"|"future_refresh"|"future_search"|"future_open"|"future_parent"=>{
            if !self.future_active(){return true;}
            let Some(f)=self.future.as_mut().filter(|f|f.overlay&&f.files) else{return true;};
            match c.action.as_str(){
                "future_select_folder"=>f.select_folder(&self.window,self.proxy.clone()),
                "future_refresh"=>f.refresh(self.proxy.clone()),
                "future_search"=>f.query(c.value.clone(),c.id),
                "future_open"=>{if let Ok(id)=usize::try_from(c.id){f.navigate_result(Some(id),&self.window);}},
                "future_parent"=>f.navigate_result(None,&self.window),
                _=>{},
            }
            f.render_files();
        },
        _=>return false,
    }
    true
}
fn add(&mut self,e:Entry,private:bool){if self.tabs.len()>=80{self.notice="Tab limit reached (80)".into();return;}let id=self.next;self.next+=1;self.tabs.push(Tab{audio:TabAudio::default(),id,entry:e,private,view:None,zoom:1.,low:Cell::new(None),shown:Cell::new(None),hidden_since:Cell::new(None),downloads:0});self.active=self.tabs.len()-1;}
fn show(&mut self){self.close_transients();if self.tabs.is_empty(){self.add(Entry{url:HOME.into(),title:"New tab".into()},false);} self.reconcile_fullscreen();if self.tabs[self.active].view.is_none(){let bar=self.bar();let t=&self.tabs[self.active];let id=t.id;let private=t.private;let muted=t.audio.muted;let requested=t.entry.url.clone();let result=build_content(&self.window,&mut self.ctx,&self.chrome,self.proxy.clone(),id,private,&t.entry.url,bar);match result{Ok(v)=>{
    if private {
        // Never navigate a private tab until the runtime confirms an InPrivate controller.
        if !in_private(&v){self.notice="Private mode unavailable. Update Microsoft WebView2 Runtime.".into();self.panel=true;self.layout();self.sync();return;}
    }
    // Apply a remembered mute before loading an unloaded tab, avoiding an
    // audible burst. Fail closed instead of silently reopening it unmuted.
    if muted&&set_webview_mute(&v,true).is_err(){
        self.notice="Audio control unavailable; unmute the tab before retrying or update WebView2.".into();
        self.panel=true;self.layout();self.sync();return;
    }
    register_audio_handlers(&v,id,self.proxy.clone());
    register_downloads(&v,id,private,self.proxy.clone());
    if std::env::var_os("HWIGOAT_SMOKE_FILE").is_none(){
        if let Err(e)=v.load_url(&requested){self.notice=format!("Navigation failed: {e}");}
    }
    register_fullscreen_handlers(&v,id,self.proxy.clone(),true);
    trace("Content WebView created");let _=v.zoom(self.tabs[self.active].zoom);self.tabs[self.active].audio=read_tab_audio(&v).unwrap_or(TabAudio{muted,playing:false,unsupported:true});self.tabs[self.active].view=Some(v);self.tabs[self.active].low.set(None);self.tabs[self.active].shown.set(None);},Err(e)=>{trace(&format!("Content creation failed: {e}"));self.notice=format!("Engine error: {e}");self.panel=true;if std::env::var_os("HWIGOAT_SMOKE_FILE").is_some(){std::process::exit(3);}}}}
self.layout();self.sync();}
fn bar(&self)->u32 { if self.fullscreen.active(){0}else if self.native.is_some()&&!self.panel{native_chrome::HEIGHT+if self.download_preview{264}else{self.native.as_ref().map_or(0,|n|n.suggestion_height())}}else{BAR + (if self.saved.shortcuts.is_empty(){0}else{SHORTCUT_BAR}) + if self.panel{0}else if self.download_preview{264}else{self.suggest_height+if self.upgrade_banner&&self.suggest_height==0{76}else{0}}} }
fn close_transients(&mut self){
    self.download_preview=false;
    self.close_suggestions();
}
fn close_suggestions(&mut self){
    if let Some(native)=&self.native{native.clear_suggestions();}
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
    let (private,tab)=self.download_scope();
    if changed||(self.panel&&self.panel_page=="downloads")||self.download_preview||download_count(private,tab)!=self.last_download_count.get(){self.sync();}
}
fn download_scope(&self)->(bool,u64){
    self.tabs.get(self.active).map(|t|(t.private,t.id)).unwrap_or((false,0))
}
fn active_id(&self)->Option<u64>{self.tabs.get(self.active).map(|t|t.id)}
fn apply_fullscreen(&mut self){
    let desired=self.fullscreen.active();
    if desired{self.close_transients();}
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
}
fn layout(&self){self.layout_impl(true);}
fn layout_transient(&self){self.layout_impl(false);}
fn layout_impl(&self,refresh_memory:bool){
    let bar=if self.future_active(){future_workspace::HEADER}else{self.bar()};
    let size=self.window.inner_size();
    let key=(size.width,size.height,self.window.scale_factor().to_bits(),bar,self.panel);
    let resized=self.last_layout.get()!=Some(key);
    if resized{
        // A fullscreen content controller occupies the complete client area.
        // Hide the trusted chrome view instead of leaving a one-pixel overlay.
        let show_native=self.native.is_some()&&!self.panel&&!self.fullscreen.active()&&!self.future_active();
        if let Some(native)=&self.native {native.show(size.width,self.window.scale_factor(),show_native);}
        let native_drawer=show_native&&self.download_preview;
        let future_visible=self.future_active();
        if let Some(f)=self.future.as_ref(){
            if future_visible{let _=f.view.set_bounds(rect(&self.window,0,None));}
            let _=f.view.set_visible(future_visible);
        }
        let chrome_visible=!self.fullscreen.active()&&!future_visible&&(!show_native||native_drawer);
        let bounds_ok=!chrome_visible||self.chrome.set_bounds(if native_drawer{rect(&self.window,native_chrome::HEIGHT,Some(264))}else{rect(&self.window,0,if self.panel{None}else{Some(bar)})}).is_ok();
        let visible_ok=self.chrome_visible.get()==Some(chrome_visible)||(bounds_ok&&self.chrome.set_visible(chrome_visible).is_ok());
        if visible_ok{self.chrome_visible.set(Some(chrome_visible));}
        let chrome_ok=bounds_ok&&visible_ok;
        if chrome_ok{self.last_layout.set(Some(key));}
    }
    for(i,t)in self.tabs.iter().enumerate(){if let Some(v)=&t.view{
        let visible=display_content(i==self.active,self.panel || (self.future_active()&&self.future.as_ref().is_some_and(|f|f.overlay)));
        if !refresh_memory&&!visible{continue;}
        if i==self.active {t.hidden_since.set(None);} else if t.hidden_since.get().is_none(){t.hidden_since.set(Some(Instant::now()));}
        // Hide before applying the low-memory hint; restore before showing.
        if !visible && t.shown.get()!=Some(false){if v.set_visible(false).is_ok(){t.shown.set(Some(false));}}
        // Do not lower the active tab just because the settings panel covers it.
        let low=memory_hint(self.saved.memory_saver,i==self.active,t.downloads!=0||t.audio.playing||t.audio.unsupported,auth_url(&t.entry.url),||quiet_view(v));
        if t.low.get()!=Some(low){
            t.low.set(set_memory_target(v,low).then_some(low));
        }
        // Hidden controllers do not need resize work; resize before first display.
        if visible && (resized||t.shown.get()!=Some(true)){
            if v.set_bounds(self.content_rect(bar)).is_err(){self.last_layout.set(None);}
        }
        if visible && t.shown.get()!=Some(true){if v.set_visible(true).is_ok(){t.shown.set(Some(true));}}
        if visible&&self.future_active(){future_workspace::raise(v);}
    }}
}
fn release_background(&mut self, automatic:bool){
    let mut released=0;
    let mut skipped=0;
    for (i,t) in self.tabs.iter_mut().enumerate(){
        if i==self.active || t.private || t.view.is_none(){continue;}
        if automatic && !t.hidden_since.get().map(|at|at.elapsed()>=release_delay(self.saved.release_minutes)).unwrap_or(false){continue;}
        if !can_release(ReleaseContext { active:false, private:t.private, has_view:t.view.is_some(), visible:t.shown.get()!=Some(false), downloading:t.downloads>0||busy_count(t.id)>0, auth:auth_url(&t.entry.url), audio_quiet:quiet_view(t.view.as_ref().unwrap()), media_known_safe: !automatic }) {skipped+=1;continue;}
        // Releasing the controller permits actual reclamation, not just a working-set trim.
        t.view.take();t.audio.playing=false;t.audio.unsupported=false;t.low.set(None);t.shown.set(None);t.hidden_since.set(None);released+=1;
    }
    if released>0 || !automatic {self.notice=format!("Released {released} inactive tabs; protected {skipped}. Reload on selection.");self.sync();}
}
fn engine_groups(&self)->usize{
    let mut pids=std::collections::HashSet::new();
    if let Some(pid)=browser_pid(&self.chrome){pids.insert(pid);}
    for t in &self.tabs{if let Some(v)=&t.view{if let Some(pid)=browser_pid(v){pids.insert(pid);}}}
    pids.len()
}
fn sync_future_shell(&self)->Option<bool>{
    let f=self.future.as_ref()?;
    if !self.future_active(){return None;}
    let tabs: Vec<_>=self.tabs.iter().map(|t|serde_json::json!({"id":t.id,"title":t.entry.title,"url":t.entry.url,"private":t.private,"muted":t.audio.muted,"playing":t.audio.playing})).collect();
    let data=serde_json::json!({"tabs":tabs,"active":self.active_id(),"url":self.tabs.get(self.active).map(|t|t.entry.url.as_str()).unwrap_or(""),"future_overlay":f.overlay,"future_files":f.files,"native_frame":self.window.is_decorated(),"private_active":self.download_scope().0,"notice":self.notice,"maximized":self.window.is_maximized(),"browser_version":RELEASE_DISPLAY});
    let includes_private=self.tabs.iter().any(|t|t.private);
    f.render_shell_snapshot(data.to_string(),includes_private).ok()
}
fn sync(&self){
    if self.future_active(){
        self.sync_future_shell();
        return;
    }
    if let Some(f)=&self.future{f.invalidate_shell_snapshot();}
    if let Some(native)=&self.native {
        if !self.panel {
            if !self.fullscreen.active() {
                let rows=self.tabs.iter().map(|tab|{
                    let prefix=if tab.private{"Private: "}else if tab.audio.playing{"Audio: "}else{""};
                    native_chrome::Row{id:tab.id,title:format!("{prefix}{}",tab.entry.title.chars().take(28).collect::<String>())}
                }).collect();
                native.render(rows,self.active_id(),self.tabs.get(self.active).map(|tab|tab.entry.url.as_str()).unwrap_or(""));
            }
            // Render the compatibility panel only when it is visible.
            if !self.download_preview {
                let (private,id)=self.download_scope();
                self.last_download_count.set(download_count(private,id));
                self.invalidate_ui();
                return;
            }
        }
    }
    let tabs:Vec<_>=self.tabs.iter().map(|t|serde_json::json!({"id":t.id,"title":t.entry.title,"url":t.entry.url,"private":t.private,"sleep":t.view.is_none(),"low":t.low.get()==Some(true),"muted":t.audio.muted,"playing":t.audio.playing,"audio_unsupported":t.audio.unsupported})).collect();
    let active=self.tabs.get(self.active);
    let (bookmarks,history):(&[Entry],&[Entry])=if self.panel&&self.panel_page=="library"{(&self.saved.bookmarks,&self.saved.history)}else{(&[],&[])};
    let (private,tab)=self.download_scope();
    let downloads=if (self.panel&&self.panel_page=="downloads")||self.download_preview{download_rows(private,tab)}else{vec![]};
    let count=download_count(private,tab); self.last_download_count.set(count);
    let data=serde_json::json!({"download_count":count,"download_preview":self.download_preview,"native_drawer":self.native.is_some()&&self.download_preview&&!self.panel,"panel_page":self.panel_page,"downloads":downloads,"tabs":tabs,"active":active.map(|t|t.id),"url":active.map(|t|t.entry.url.as_str()).unwrap_or(""),"bookmarks":bookmarks,"history":history,"bookmarked":active.map(|t|!t.private&&self.saved.bookmarks.iter().any(|e|e.url==t.entry.url)).unwrap_or(false),"closed_count":self.closed.len(),"light":self.saved.light,"notice":self.notice,"panel":self.panel,"fullscreen":self.fullscreen.active(),"video_fullscreen":self.fullscreen.page.is_some(),"private_active":active.map(|t|t.private).unwrap_or(false),"update_status":if self.panel&&self.panel_page=="about"{update_status()}else{String::new()},"browser_version":if NEXT_WEBVIEW2{RELEASE_DISPLAY}else{env!("CARGO_PKG_VERSION")},"future_available":NEXT_WEBVIEW2&&self.future.is_none(),"browser_preview":!release_build(),"cef_update_preview":cef_ota_preview(),"upgrade":self.upgrade,"upgrade_banner":self.upgrade_banner,"shortcuts":self.saved.shortcuts,"memory_saver":self.saved.memory_saver,"auto_release":self.saved.auto_release&&automatic_release_ready(),"release_minutes":self.saved.release_minutes,"native_frame":self.window.is_decorated(),"auto_update":!NEXT_WEBVIEW2&&self.saved.auto_update,"maximized":self.window.is_maximized(),"engine_groups":if self.panel&&matches!(self.panel_page,"about"|"performance"){self.engine_groups()}else{0},"loaded":self.tabs.iter().filter(|t|t.view.is_some()).count(),"low_count":self.tabs.iter().filter(|t|t.view.is_some()&&t.low.get()==Some(true)).count()}).to_string();
    if *self.last_ui.borrow()==data{return;}
    if self.chrome.evaluate_script(&format!("if(typeof window.renderState==='function') window.renderState({data})")).is_ok(){*self.last_ui.borrow_mut()=data;}
}
fn invalidate_ui(&self){self.last_ui.borrow_mut().clear();if let Some(f)=&self.future{f.invalidate_shell_snapshot();}}
fn save(&mut self){if self.save_tx.is_some() && self.save_due.is_none(){self.save_due=Some(Instant::now()+Duration::from_millis(350));}}
fn flush_save(&mut self){
    self.save_due=None;
    if let Some(tx)=&self.save_tx {
        self.saved.active=self.tabs.iter().take(self.active).filter(|t|!t.private).count().min(self.tabs.iter().filter(|t|!t.private).count().saturating_sub(1));
        self.saved.tabs=self.tabs.iter().filter(|t|!t.private).map(|t|t.entry.clone()).collect();
        if tx.send(self.saved.clone()).is_err(){self.notice="Session writer unavailable".into();self.sync();}
    }
}
fn exit_clean(&mut self,last_tab:bool,updates:bool){
    let apply=updates&&self.saved.auto_update&&self.tabs.iter().all(|t|t.downloads==0);
    if last_tab{self.tabs.clear();self.active=0;}
    self.finish_save();
    if apply{let _=update_agent("--apply");}
}
fn finish_save(&mut self){self.flush_save();self.save_tx.take();if let Some(worker)=self.save_thread.take(){let _=worker.join();}}
fn refresh_audio(&mut self,id:u64){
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
    if c.action=="report_review" {
        if self.panel&&self.panel_page=="about"{
            let version=if NEXT_WEBVIEW2{RELEASE_DISPLAY}else{env!("CARGO_PKG_VERSION")};
            let result=reporting::review(version,&c.value);
            if let Ok(json)=serde_json::to_string(&result){
                let _=self.chrome.evaluate_script(&format!("window.renderBugReport?.({json})"));
            }
        }
        return;
    }
    if c.action=="report_open_issue" {
        if self.panel&&self.panel_page=="about" {
            let version=if NEXT_WEBVIEW2{RELEASE_DISPLAY}else{env!("CARGO_PKG_VERSION")};
            if reporting::review(version,&c.value).is_some(){
                // Fixed public issue composer only, no query/body, credential,
                // or automatic submit. The user copies their approved draft.
                self.notice=if open_external("https://github.com/hwigoat/Hwigoat-Rust/issues/new"){"공개 이슈 작성 화면을 열었습니다. 보고는 직접 제출해 주세요.".into()}else{"기본 브라우저에서 오류 보고 화면을 열지 못했습니다.".into()};
                self.sync();
            }
        }
        return;
    }

    if c.action=="future_enter"{self.open_future();return;}
    if self.future_active()&&matches!(c.action.as_str(),"focus_address"|"open_tabs"){
        self.future_action(&c);return;
    }
    #[cfg(not(feature = "next-webview2"))]
    if c.action=="open_video_engine"{
        // The trusted chrome supplies only a command; use the live tab's URL, not IPC input.
        self.notice=match self.tabs.get(self.active) {
            Some(tab)=>match video_engine::launch(&tab.entry.url,tab.private) {
                Ok(())=>"휘고트 비디오 엔진을 열었어. 영상 재생 후 Video PIP를 눌러줘.".into(),
                Err(e)=>e,
            },
            None=>"열려 있는 영상 페이지가 없어요.".into(),
        };
        if let Some(native)=&self.native{native.status(&self.notice);}
        self.sync();
        return;
    }
    if c.action=="native_suggest" {
        if let Some(native)=&self.native {
            if !self.panel&&!self.fullscreen.active()&&!self.download_preview&&self.active_id()==Some(c.id)&&!self.download_scope().0 {
                let rows=suggest(&self.saved,&c.value);
                if native.set_suggestions(&c.value,rows){self.layout_transient();}
            }
        }
        return;
    }
    if c.action=="native_suggest_close" {
        if let Some(native)=&self.native{if native.clear_suggestions(){self.layout_transient();}}
        return;
    }
    if c.action=="native_address_blur"{
        if let Some(native)=&self.native{native.blur_to_site();if native.clear_suggestions(){self.layout_transient();}self.sync();}
        return;
    }
    if c.action=="panel_section"{
        if self.panel {
            if let Some(next)=hwigoat_rust::shell::settings_section(&c.value) {
                if self.panel_page!=next{self.panel_page=next;self.sync();}
            }
        }
        return;
    }
    if c.action=="download_preview"||c.action=="download_preview_close"{
        let open=c.action=="download_preview"&&!self.download_preview&&!self.panel&&!self.fullscreen.active();
        if open{self.close_suggestions();}
        if open!=self.download_preview{self.download_preview=open;self.layout_transient();self.sync();}
        return;
    }
    if c.action=="suggest_query"{
        if let Ok(r)=serde_json::from_str::<SuggestRequest>(&c.value){
            if !self.panel&&!self.download_preview&&!self.fullscreen.active()&&self.active_id()==Some(c.id)&&r.query.len()<=1024{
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
        let allowed=!self.panel&&!self.download_preview&&!self.fullscreen.active()&&!self.download_scope().0&&self.active_id()==Some(c.id);
        let next=if allowed{value}else{0};
        if next!=self.suggest_height{self.suggest_height=next;self.layout_transient();}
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
    if c.action=="mute_tab"{self.toggle_tab_audio(c.id);return;}
    if matches!(c.action.as_str(),"focus_address"|"open_tabs"|"open_history"|"open_bookmarks"|"open_settings"|"open_downloads"|"open_update_center"){
        self.exit_page_fullscreen();self.fullscreen.browser=false;
        self.panel=c.action!="focus_address";self.panel_page=match c.action.as_str(){"open_downloads"=>"downloads","open_update_center"=>"about","open_tabs"=>"tabs","open_bookmarks"|"open_history"=>"library",_=>"appearance"};
        self.apply_fullscreen();self.show();self.save();
        if c.action=="focus_address" {
            if let Some(native)=&self.native {native.focus_address();return;}
        }
        let _=self.chrome.focus();
        // Commands are fixed literals, never website-provided JavaScript.
        let script=match c.action.as_str(){
            "focus_address"=>"window.focusAddress?.()",
            "open_tabs"=>"window.focusSection?.('tabSearchSection')",
            "open_history"=>"window.focusSection?.('historySection')",
            "open_downloads"=>"window.focusSection?.('downloadSection')",
            "open_update_center"=>"window.focusSection?.('updateSection')",
            "open_bookmarks"=>"window.focusSection?.('bookmarkSection')",
            _=>"window.focusSection?.('settingsTop')",
        };
        let _=self.chrome.evaluate_script(script);return;
    }
    if c.action=="fullscreen"{self.fullscreen_key(0,false);return;}
    // Settings is an overlay, not a navigation in the site underneath it.
    if c.action=="panel_close"||(c.action=="back"&&self.panel){
        if self.panel{self.panel=false;self.show();self.save();if let Some(v)=self.tabs.get(self.active).and_then(|t|t.view.as_ref()){let _=v.focus();}}
        return;
    }
    self.notice.clear();match c.action.as_str(){"ready"=>{},"new"|"private"=>{let private=c.action=="private"||self.tabs.get(self.active).map(|t|t.private).unwrap_or(false);self.add(Entry{url:HOME.into(),title:"New tab".into()},private);self.panel=false;},
"next_tab"|"previous_tab"|"tab_number"=>{if !self.tabs.is_empty(){let n=self.tabs.len();self.active=match c.action.as_str(){"next_tab"=>(self.active+1)%n,"previous_tab"=>(self.active+n-1)%n,_=>match c.value.parse::<usize>(){Ok(9)=>n-1,Ok(i) if (1..=8).contains(&i)&&i<=n=>i-1,_=>self.active}};self.panel=false;}},
"duplicate_tab"=>{let index=if c.id==0{Some(self.active)}else{self.tabs.iter().position(|t|t.id==c.id)};if let Some(t)=index.and_then(|i|self.tabs.get(i)){let e=t.entry.clone();let private=t.private;self.add(e,private);self.panel=false;}},"open_url_tab"=>{if let Some(u)=safe_address(&c.value){let private=self.tabs.get(self.active).map(|t|t.private).unwrap_or(false);self.add(Entry{url:u.clone(),title:u},private);self.panel=false;}},"select"=>{if let Some(i)=self.tabs.iter().position(|t|t.id==c.id){self.active=i;}self.panel=false;},"close"=>{if let Some(i)=self.tabs.iter().position(|t|t.id==c.id){let t=self.tabs.remove(i);if !t.private&&!sensitive_url(&t.entry.url){self.closed.push(t.entry);if self.closed.len()>80{self.closed.remove(0);}}if i<self.active{self.active-=1;}self.active=self.active.min(self.tabs.len().saturating_sub(1));}},"restore"=>{if !self.tabs.get(self.active).map(|t|t.private).unwrap_or(false){if let Some(e)=self.closed.pop(){self.add(e,false);self.panel=false;}}},"navigate"=>{let Some(u)=safe_address(&c.value) else{self.notice="Invalid or unsupported address; not sent to search.".into();self.sync();return;};let t=&mut self.tabs[self.active];t.entry.url=u.clone();t.entry.title=u.clone();if let Some(v)=&t.view{if let Err(e)=v.load_url(&u){self.notice=e.to_string();}}self.panel=false;},"home"=>{let t=&mut self.tabs[self.active];t.entry.url=HOME.into();if let Some(v)=&t.view{let _=v.load_url(HOME);}self.panel=false;},"back"|"forward"|"reload"|"zoom_in"|"zoom_out"|"zoom_reset"=>{let t=&mut self.tabs[self.active];if let Some(v)=&t.view{let _=match c.action.as_str(){"back"=>v.go_back(),"forward"=>v.go_forward(),"reload"=>v.reload(),_=>{t.zoom=match c.action.as_str(){"zoom_in"=>(t.zoom+0.1).min(3.),"zoom_out"=>(t.zoom-0.1).max(0.5),_=>1.};v.zoom(t.zoom)}};}},"bookmark"=>{let t=&self.tabs[self.active];if t.private{self.notice="시크릿 탭의 주소는 자동 저장하지 않습니다.".into();}
else if allowed(&t.entry.url)&&!sensitive_url(&t.entry.url){if self.saved.bookmarks.iter().any(|e|e.url==t.entry.url){self.saved.bookmarks.retain(|e|e.url!=t.entry.url);self.notice="북마크 삭제됨".into();}else{self.saved.bookmarks.push(t.entry.clone());self.notice="북마크 저장됨".into();}}},"delete_bookmark"=>self.saved.bookmarks.retain(|e|e.url!=c.value),
"add_shortcut"=>{let t=&self.tabs[self.active];if !t.private && allowed(&t.entry.url) && !sensitive_url(&t.entry.url) && self.saved.shortcuts.len()<100 && !self.saved.shortcuts.iter().any(|e|e.url==t.entry.url){self.saved.shortcuts.push(t.entry.clone());self.notice="Shortcut added".into();}},
"custom_shortcut"=>{if let Ok(e)=serde_json::from_str::<Entry>(&c.value){let raw=e.url.trim();let candidate=normalized_http(raw).or_else(||if !raw.contains("://")&&!raw.contains(char::is_whitespace)&&(raw.contains('.')||raw.starts_with("localhost")){normalized_http(&format!("https://{raw}"))}else{None});if let Some(u)=candidate.filter(|u|!sensitive_url(u)){if self.saved.shortcuts.len()<100&&!self.saved.shortcuts.iter().any(|x|x.url==u){let title:String=e.title.trim().chars().take(80).collect();self.saved.shortcuts.push(Entry{title:if title.is_empty(){u.clone()}else{title},url:u});self.notice="Shortcut added".into();}}else{self.notice="Invalid shortcut URL".into();}}},
"delete_shortcut"=>self.saved.shortcuts.retain(|e|e.url!=c.value),
"memory_saver"=>{self.saved.memory_saver=!self.saved.memory_saver;if !self.saved.memory_saver{self.saved.auto_release=false;}},
"auto_release"=>{if automatic_release_ready(){self.saved.auto_release=!self.saved.auto_release;}},
"memory_mode"=>match c.value.as_str(){"standard"=>{self.saved.memory_saver=false;self.saved.auto_release=false;},"balanced"=>{self.saved.memory_saver=true;self.saved.auto_release=false;},"aggressive" if automatic_release_ready()=>{self.saved.memory_saver=true;self.saved.auto_release=true;},_=>{}},
"release_minutes"=>{if let Ok(n)=c.value.parse::<u64>(){if matches!(n,3|10|30){self.saved.release_minutes=n;}}},
"native_frame"=>{if self.native.is_none(){self.saved.native_frame=!self.window.is_decorated();self.window.set_decorations(self.saved.native_frame);}},
"auto_update"=>{if !NEXT_WEBVIEW2{self.saved.auto_update=!self.saved.auto_update;}},
"update_check"=>{self.notice="Updates are checked at startup and final exit.".into();},
"update_status"=>{self.notice=update_status();},
"open_claude"=>{self.notice=if open_external("https://claude.ai/"){"Claude opened in default browser. Login sessions are not transferred.".into()}else{"Could not open external browser".into()};},


"engine_tasks"=>{if !open_engine_tasks(&self.chrome){self.notice="Engine task manager unavailable".into();}},
"delete_history"=>self.saved.history.retain(|e|e.url!=c.value),"clear_history"=>self.saved.history.clear(),"panel"=>{self.panel=!self.panel;if self.panel{self.panel_page="appearance";let _=self.chrome.focus();}},"theme"=>self.saved.light=!self.saved.light,"sleep"=>self.release_background(false),_=>{}}self.show();self.save();}
}
// Subscribe to genuine native WebView2 events. Content pages never receive
// the privileged chrome IPC handler, and cannot synthesize host F11 keys.
// Native accelerator routing is scoped to content controllers. The trusted
// browser chrome handles its own DOM keyboard events, avoiding duplicates.
fn browser_shortcut(key:u32,ctrl:bool,shift:bool,alt:bool)->Option<(&'static str,u64)>{
    if ctrl&&alt{return None;} // preserve AltGr and international keyboard input
    if alt&&!ctrl&&!shift{return match key{0x25=>Some(("back",0)),0x27=>Some(("forward",0)),0x44=>Some(("focus_address",0)),_=>None};}
    if !ctrl&&!alt&&!shift&&key==0x74{return Some(("reload",0));}
    if !ctrl||alt{return None;}
    if shift{return match key{
        0x54=>Some(("restore",0)),0x4e=>Some(("private",0)),0x41=>Some(("open_tabs",0)),0x4f=>Some(("open_bookmarks",0)),0x09=>Some(("previous_tab",0)),_=>None
    };}
    match key{
        0x4c|0x4b=>Some(("focus_address",0)),0x21=>Some(("previous_tab",0)),0x22=>Some(("next_tab",0)),0x54=>Some(("new",0)),0x4e=>Some(("new_window",0)),
        0x57=>Some(("close",0)),0x52=>Some(("reload",0)),0x44=>Some(("bookmark",0)),
        0x48=>Some(("open_history",0)),0x4a=>Some(("open_downloads",0)),0x09=>Some(("next_tab",0)),
        0x31..=0x39=>Some(("tab_number",(key-0x30) as u64)),_=>None,
    }
}
fn is_last_close(count:usize,first:Option<u64>,requested:u64)->bool{count==1&&first==Some(requested)}
#[link(name="shell32")] extern "system" {fn SetCurrentProcessExplicitAppUserModelID(id:*const u16)->i32;fn ShellExecuteW(hwnd:isize,operation:*const u16,file:*const u16,parameters:*const u16,directory:*const u16,show:i32)->isize;}
fn open_external(target:&str)->bool{if !allowed(target){return false;}
    let verb:Vec<u16>="open".encode_utf16().chain(Some(0)).collect();
    let url:Vec<u16>=target.encode_utf16().chain(Some(0)).collect();
    unsafe{ShellExecuteW(0,verb.as_ptr(),url.as_ptr(),std::ptr::null(),std::ptr::null(),1)>32}
}
fn cef_ota_preview()->bool{!NEXT_WEBVIEW2&&option_env!("HWIGOAT_CEF_OTA_PREVIEW")==Some("1")}
fn update_root()->Option<PathBuf>{
    if NEXT_WEBVIEW2 { return None; }
    Some(PathBuf::from(std::env::var_os("LOCALAPPDATA")?).join(if cef_ota_preview(){
        "HwigoatRust130CefUpdatePreview"
    }else{"HwigoatRustSetup"}))
}
fn update_agent(mode:&str)->bool{
    use std::os::windows::process::CommandExt;
    if cef_ota_preview()||std::env::var_os("HWIGOAT_SMOKE_FILE").is_some(){return false;}
    let Some(root)=update_root() else{return false;};
    let agent=root.join(concat!("update-agent-",env!("CARGO_PKG_VERSION"),".exe"));
    if !agent.is_file(){return false;}
    let mut command=std::process::Command::new(agent);
    command.arg(mode).creation_flags(0x08000000);
    if mode=="--apply"{command.arg(std::process::id().to_string());}
    command.spawn().is_ok()
}
fn upgrade_request()->String{
    format!("{}-{}",std::process::id(),std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap_or_default().as_nanos())
}
fn spawn_upgrade(mode:&str,request:&str,expected:Option<&str>)->Option<std::process::Child>{
    use std::os::windows::process::CommandExt;
    if std::env::var_os("HWIGOAT_SMOKE_FILE").is_some(){return None;}
    let (agent,action)=if cef_ota_preview(){
        let action=match mode{
            "--upgrade-start"=>"--cef-stage-preview",
            "--upgrade-restart"=>"--cef-restart-preview",
            // The preview never changes engines merely because a window closed.
            _=>return None,
        };
        let exe=std::env::current_exe().ok()?;
        (exe.parent()?.join("HwigoatRustCefUpdatePreview.exe"),action)
    }else{
        (update_root()?.join(concat!("update-agent-",env!("CARGO_PKG_VERSION"),".exe")),mode)
    };
    if !agent.is_file(){return None;}
    let work=agent.parent()?.to_owned();
    let mut cmd=std::process::Command::new(agent);
    cmd.arg(action).current_dir(work).creation_flags(0x08000000);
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
    let name:Vec<u16>="Local\\HwigoatRustUpgradeInstall".encode_utf16().chain(Some(0)).collect();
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
fn update_status()->String{
    update_root().and_then(|p|fs::read_to_string(p.join("update-status.txt")).ok()).map(|s|s.chars().take(300).collect()).unwrap_or_else(||"No update status yet.".into())
}
fn release_build()->bool {!NEXT_WEBVIEW2&&!cef_ota_preview()&&option_env!("HWIGOAT_130_INPLACE")==Some("1")}
const NEXT_APP_ID: &str = "Hwigoat.TheNext.131WebView2";
fn set_app_identity()->bool{let name=if NEXT_WEBVIEW2{NEXT_APP_ID}else if release_build(){"Hwigoat.Rust.Browser"}else if cef_ota_preview(){"Hwigoat.Rust.130CefUpdatePreview"}else{"Hwigoat.Rust.130Preview"};let id:Vec<u16>=name.encode_utf16().chain(Some(0)).collect();let hr=unsafe{SetCurrentProcessExplicitAppUserModelID(id.as_ptr())};if hr<0{trace(&format!("AppUserModelID HRESULT {hr:#x}"));}hr>=0}
fn main(){std::panic::set_hook(Box::new(|info|{trace(&format!("PANIC: {info}"));let base=std::env::var_os("LOCALAPPDATA").map(PathBuf::from).unwrap_or_else(std::env::temp_dir);let _=fs::write(base.join(if cef_ota_preview(){"HwigoatRust130CefUpdatePreview-error.log"}else{"HwigoatRust-error.log"}),format!("{info}"));}));if let Err(e)=run(){let base=std::env::var_os("LOCALAPPDATA").map(PathBuf::from).unwrap_or_else(std::env::temp_dir);let msg=format!("Hwigoat Rust could not start: {e}");trace(&msg);let _=fs::write(base.join(if cef_ota_preview(){"HwigoatRust130CefUpdatePreview-error.log"}else{"HwigoatRust-error.log"}),&msg);if std::env::var_os("HWIGOAT_SMOKE_FILE").is_none(){show_error(&msg);}std::process::exit(1);}}
#[link(name="user32")] extern "system" {fn MessageBoxW(hwnd:isize,text:*const u16,caption:*const u16,kind:u32)->i32;}
fn show_error(msg:&str){let text:Vec<u16>=msg.encode_utf16().chain(Some(0)).collect();let title:Vec<u16>="Hwigoat Rust".encode_utf16().chain(Some(0)).collect();unsafe{MessageBoxW(0,text.as_ptr(),title.as_ptr(),0x10);}}
#[link(name="kernel32")] extern "system" {fn CreateMutexW(attributes:*mut std::ffi::c_void,owner:i32,name:*const u16)->isize;fn GetLastError()->u32;fn CloseHandle(handle:isize)->i32;}
struct InstanceGuard(isize);
impl Drop for InstanceGuard{fn drop(&mut self){unsafe{CloseHandle(self.0);}}}
fn lock_instance(base:&Path)->Result<InstanceGuard,Box<dyn std::error::Error>>{
    use std::hash::{Hash,Hasher};
    let mut hasher=std::collections::hash_map::DefaultHasher::new();
    base.to_string_lossy().to_lowercase().hash(&mut hasher);
    let name:Vec<u16>=format!("Local\\HwigoatRustProfile-{:016x}",hasher.finish()).encode_utf16().chain(Some(0)).collect();
    let (handle,error)=unsafe{let h=CreateMutexW(std::ptr::null_mut(),0,name.as_ptr());(h,GetLastError())};
    if handle==0{return Err(std::io::Error::from_raw_os_error(error as i32).into());}
    let guard=InstanceGuard(handle);
    if error==183{return Err("Hwigoat Rust is already open for this profile".into());}
    Ok(guard)
}
fn ui_origin(s:&str)->bool {matches!(s,"https://hwigoat.localhost/"|"hwigoat://localhost/"|"https://hwigoat.localhost"|"hwigoat://localhost")}

fn run()->Result<(),Box<dyn std::error::Error>>{
    #[cfg(not(feature = "next-webview2"))]
    if let Some(url)=video_engine::launch_argument() {
        video_engine::launch(&url,false)?;
        return Ok(());
    }
    if std::env::var_os("HWIGOAT_SMOKE_FILE").is_some(){run_single()}else{run_multi()}
}
fn run_single()->Result<(),Box<dyn std::error::Error>> {
    let smoke=std::env::var_os("HWIGOAT_SMOKE_FILE").map(PathBuf::from);
    let launch_mark=if smoke.is_none(){std::env::var_os("HWIGOAT_LAUNCH_MARK").filter(|s|!s.is_empty()).map(PathBuf::from)}else{None};
    trace(concat!("Starting Rust application ", env!("CARGO_PKG_VERSION")));
    let base=if let Some(ref m)=smoke {m.with_extension("profile")} else {PathBuf::from(std::env::var("LOCALAPPDATA")?).join(if NEXT_WEBVIEW2 {NEXT_PROFILE} else {"HwigoatRust"})};
    fs::create_dir_all(&base)?;
    let instance=lock_instance(&base)?;
    let path=base.join("session.json");
    let saved:Saved=load_session(&path)?;
    set_app_identity();
    let ev=EventLoopBuilder::<Msg>::with_user_event().build();
    let proxy=ScopedProxy{inner:ev.create_proxy(),id:0};
    let app_icon=Icon::from_rgba(include_bytes!("app.rgba").to_vec(),64,64)?;
    let task_icon=Icon::from_rgba(include_bytes!("app.rgba").to_vec(),64,64)?;
    let shell_requested=native_chrome::requested();
    let native_frame=shell_requested||saved.native_frame||std::env::var_os("HWIGOAT_NATIVE_FRAME").is_some();
    let window=WindowBuilder::new().with_decorations(native_frame).with_undecorated_shadow(true).with_title(PRODUCT_NAME).with_window_icon(Some(app_icon)).with_taskbar_icon(Some(task_icon)).with_inner_size(LogicalSize::new(1280,820)).with_min_inner_size(LogicalSize::new(620,400)).with_visible(std::env::var_os("HWIGOAT_AUTOMATIC").is_none()).build(&ev)?;
    trace("Native window created; creating UI WebView");
    // Retain the existing browsing user-data folder; isolate the trusted UI in a named profile.
    let mut shared_ctx=WebContext::new(Some(base.join("web-profile")));
    let chrome=build_trusted_chrome(&window,&mut shared_ctx,None,proxy.clone())?;
    register_fullscreen_handlers(&chrome,0,proxy.clone(),false);
    trace("UI WebView created");
    let entries=saved.tabs.clone();let selected=saved.active;
    let (save_tx,save_thread)=if smoke.is_none(){let (tx,worker)=start_writer(path);(Some(tx),Some(worker))}else{(None,None)};
    let native=if shell_requested {native_chrome::NativeChrome::create(window.hwnd() as _,proxy.clone())}else{None};
    if shell_requested && native.is_none() {return Err("Native toolbar creation failed".into());}
    if native.is_some() {trace("Native browser controls created");}
    let mut app=App{future:None,future_epoch:0,panel_page:"appearance",download_preview:false,chrome_visible:Cell::new(None),last_download_count:Cell::new(0),native,upgrade:UpgradeState::default(),upgrade_banner:false,suggest_height:0,fullscreen:FullscreenState::default(),fullscreen_applied:false,window,chrome,ctx:shared_ctx,tabs:vec![],active:0,next:1,saved,closed:vec![],panel:false,proxy,notice:String::new(),last_ui:RefCell::new(String::new()),save_due:None,save_tx,save_thread,last_layout:Cell::new(None)};
    for e in entries.into_iter().filter(|e|allowed(&e.url)).take(80){app.add(e,false);}
    app.active=selected.min(app.tabs.len().saturating_sub(1));
    // A model exists before the page is initialized; create the second controller only
    // after the native message loop is running, not during initial window construction.
    if app.tabs.is_empty(){app.add(Entry{url:HOME.into(),title:"New tab".into()},false);}
    let mut next_update_status=Instant::now();
    let mut started=false;
    let mut ready=false;
    let mut ui_ok=false;
    let mut content_ok=false;
    let smoke_media=smoke.is_some()&&std::env::var_os("HWIGOAT_SMOKE_MEDIA_DIR").is_some();
    let mut media_ok=!smoke_media;
    let future_smoke=smoke.is_some()&&NEXT_WEBVIEW2&&std::env::var_os("HWIGOAT_SMOKE_FUTURE").is_some();
    let mut future_probe_done=false;
    let report_smoke=smoke.is_some()&&NEXT_WEBVIEW2&&std::env::var_os("HWIGOAT_SMOKE_REPORT").is_some();
    let mut report_started=false;
    let mut report_probe_done=false;
    let mut future_probing=false;
    let mut launch_reported=false;
    let mut next_probe=Instant::now();
    let mut next_release=Instant::now()+Duration::from_secs(30);
    let start_time=Instant::now();
    ev.run(move |event,_,flow|{
        let _keep=&instance;
        *flow=if smoke.is_some()||!started {ControlFlow::WaitUntil(Instant::now()+Duration::from_millis(500))}else{ControlFlow::Wait};
        match event {
            Event::WindowEvent{event:WindowEvent::CloseRequested,..}=>{app.exit_clean(false,smoke.is_none());*flow=ControlFlow::Exit;return;},
            Event::WindowEvent{event:WindowEvent::Resized(_)|WindowEvent::ScaleFactorChanged{..},..}=>{app.layout();app.sync();},
            Event::UserEvent(Msg::UiLoaded(u))=>{trace(&format!("UI load finished: {u}"));app.invalidate_ui();app.sync();},
            Event::UserEvent(Msg::FutureCommand(epoch,raw)) if future_smoke=>{
                if app.future.as_ref().is_some_and(|f| f.epoch==epoch)
                    && serde_json::from_str::<Command>(&raw).is_ok_and(|c|c.action=="ready"){
                    app.future_loaded();
                }
            },
            Event::UserEvent(Msg::FutureSmoke(result)) if future_smoke=>{
                if result=="true" && app.future_active() && app.tabs.get(app.active).is_some_and(|t|t.shown.get()==Some(false)){
                    app.future_action(&Command{action:"future_close".into(),value:String::new(),id:0});
                    if app.future.is_none()&&app.tabs.get(app.active).is_some_and(|t|t.shown.get()==Some(true)){
                        future_probe_done=true;
                        trace("Future Glass WebView, command surface, and return to original tab verified");
                    }
                }
                future_probing=false;
            },

            Event::UserEvent(Msg::ReportSmoke(result)) if report_smoke=>{
                if !report_probe_done{
                    let expected=reporting::review(RELEASE_DISPLAY,r#"{"component":"updater","error_code":"FILE_INTEGRITY_FAILURE"}"#).map(|r|r.draft_text());
                    let actual=serde_json::from_str::<String>(&result).ok();
                    if actual.is_some()&&actual==expected{
                        if let Some(ref marker)=smoke{
                            let receipt=serde_json::json!({"kind":"synthetic-ui-fixture","approved_fixture":true,"draft":actual.unwrap()}).to_string();
                            if fs::OpenOptions::new().write(true).create_new(true).open(marker.with_extension("report.json")).and_then(|mut f|f.write_all(receipt.as_bytes())).is_ok(){
                                report_probe_done=true;
                                trace("Bug report native review, exact typed fingerprint, and explicit draft approval controls verified");
                            }
                        }
                    }
                }
            },
            Event::UserEvent(Msg::Command(s))=>{
                if let Ok(c)=serde_json::from_str::<Command>(&s){
                    if c.action=="ready" {
                        if !ready{trace("UI IPC ready received");}
                        ready=true;
                        let _=app.chrome.evaluate_script("window.__hwigoatReadyAck=true");
                        app.invalidate_ui();if !started {started=true;app.show();} else {app.sync();}
                    } else if report_smoke&&started&&c.action=="report_review" {
                        app.command(c);
                    } else if started && smoke.is_none(){
                        match c.action.as_str(){
                            "window_close"=>{app.exit_clean(false,smoke.is_none());*flow=ControlFlow::Exit;return;},
                            "close" if is_last_close(app.tabs.len(),app.tabs.first().map(|t|t.id),c.id)=>{app.exit_clean(true,release_build());*flow=ControlFlow::Exit;return;},
                            "window_minimize"=>app.window.set_minimized(true),
                            "window_maximize"=>{app.window.set_maximized(!app.window.is_maximized());app.sync();},
                            "window_drag"=>{let _=app.window.drag_window();},
                            _=>app.command(c),
                        }
                    }
                }
            },
            Event::UserEvent(Msg::Popup(id,u))=>{if smoke.is_none(){if let Some(private)=app.tabs.iter().find(|t|t.id==id).map(|t|t.private){app.add(Entry{url:u,title:"New tab".into()},private);app.show();app.save();}}},
            Event::UserEvent(Msg::DownloadStart(id))=>{if let Some(t)=app.tabs.iter_mut().find(|t|t.id==id){t.downloads=t.downloads.saturating_add(1);}app.layout();app.sync();},
            Event::UserEvent(Msg::Download(id,ok))=>{if let Some(t)=app.tabs.iter_mut().find(|t|t.id==id){t.downloads=t.downloads.saturating_sub(1);app.notice=if ok{"Download completed".into()}else{"Download failed or cancelled".into()};}app.layout();app.sync();},
            Event::UserEvent(Msg::Title(id,s))=>{if smoke.is_some(){trace(&format!("Content title: {s}"));}if let Some(t)=app.tabs.iter_mut().find(|t|t.id==id){if t.entry.title!=s{t.entry.title=s;if !t.private{if let Some(h)=app.saved.history.iter_mut().find(|h|h.url==t.entry.url){h.title=t.entry.title.clone();}app.save();}app.sync();}}},
            Event::UserEvent(Msg::Loaded(id,u))=>{if smoke.is_some(){trace(&format!("Content load finished: {u}"));}if allowed(&u){if let Some(t)=app.tabs.iter_mut().find(|t|t.id==id){t.entry.url=u;if !t.private&&!sensitive_url(&t.entry.url){let e=t.entry.clone();app.saved.history.retain(|x|x.url!=e.url);app.saved.history.insert(0,e);app.saved.history.truncate(500);}}app.sync();app.save();}},
            Event::UserEvent(Msg::DownloadRefresh)=>{poll_downloads();app.update_download_counts();},
            Event::UserEvent(Msg::AudioChanged(id))=>{app.refresh_audio(id);},
            Event::UserEvent(Msg::PageFullscreen(id))=>{app.page_fullscreen_event(id);},
            Event::UserEvent(Msg::FullscreenKey(id,escape))=>{if started&&smoke.is_none(){app.fullscreen_key(id,escape);}},
            Event::UserEvent(Msg::Probe(is_ui,result))=>{
                if is_ui && result=="true" && !ui_ok {ui_ok=true;trace("UI DOM and IPC acknowledgement verified");}
                if !is_ui && result=="true" && !content_ok {content_ok=true;trace("Content DOM and JavaScript verified");}
                if !is_ui && result!="true" && smoke_media {
                    if let Ok(value)=serde_json::from_str::<serde_json::Value>(&result){
                        let h=&value["h264.mp4"];
                        let v=&value["vp9.webm"];
                        if !h.is_null()&&!v.is_null(){
                            trace(&format!("Normal tab codec results: {value}"));
                            if h["ok"].as_bool()==Some(true)&&v["ok"].as_bool()==Some(true){media_ok=true;}
                            else{std::process::exit(5);}
                        }
                    }
                }
            },
            _=>{}
        }
        // A missing UI handshake must not prevent the ordinary browser from trying to open.
        // Smoke mode still requires a real handshake before reporting success.
        if !started && start_time.elapsed()>=Duration::from_secs(3){trace("Deferred content startup (UI ready not received yet)");started=true;app.show();}
        if smoke.is_none(){
            if !launch_reported && ready && started && app.tabs.get(app.active).and_then(|t|t.view.as_ref()).is_some(){
                if let Some(ref mark)=launch_mark {launch_reported=fs::write(mark,concat!("version=",env!("CARGO_PKG_VERSION"),"\nnormal profile UI IPC and content controller ready\n")).is_ok();}
            }
            if app.save_due.map(|due|Instant::now()>=due).unwrap_or(false){app.flush_save();}
            if started {
                let auto=app.saved.memory_saver&&app.tabs.iter().enumerate().any(|(i,t)|i!=app.active&&!t.private&&t.view.is_some());
                if auto && Instant::now()>=next_release{next_release=Instant::now()+Duration::from_secs(30);app.layout();if app.saved.auto_release{app.release_background(true);}app.sync();}
                let mut deadline=if auto{Some(app.save_due.map(|d|d.min(next_release)).unwrap_or(next_release))}else{app.save_due};
                let now=Instant::now();
                if app.panel{
                    if now>=next_update_status{app.sync();next_update_status=now+Duration::from_secs(2);}
                    deadline=Some(deadline.map(|d|d.min(next_update_status)).unwrap_or(next_update_status));
                }else{next_update_status=now;}
                *flow=match deadline{Some(due)=>ControlFlow::WaitUntil(due),None=>ControlFlow::Wait};
            }
        }
        if let Some(ref m)=smoke {
            if future_smoke&&ready&&ui_ok&&content_ok&&!future_probe_done{
                if app.future.is_none(){app.open_future();}
                if !future_probing&&app.future_active(){
                    // No new renderState IPC for duplicate snapshots, even
                    // though the real WebView still needs the next title.
                    let _=app.sync_future_shell();
                    let dup_a=app.sync_future_shell();
                    let dup_b=app.sync_future_shell();
                    if dup_a!=Some(false)||dup_b!=Some(false){
                        trace("Future Glass duplicate shell snapshots were not suppressed");
                        std::process::exit(5);
                    }
                    if let Some(t)=app.tabs.get_mut(app.active){t.entry.title="Hwigoat fresh shell state".into();}
                    if app.sync_future_shell()!=Some(true){
                        trace("Future Glass changed shell snapshot was not dispatched");
                        std::process::exit(5);
                    }
                    trace("Future Glass skipped two duplicate shell IPC calls and dispatched the updated title");
                    if let Some(f)=app.future.as_ref(){
                        let p=app.proxy.clone();
                        future_probing=f.view.evaluate_script_with_callback(
                            "Boolean(document.querySelector('.rail')&&document.querySelector('#workspace')&&!document.querySelector('#workspace').hidden&&typeof window.renderFutureFiles==='function'&&document.querySelector('.tab-row.active .tab-select')?.textContent.includes('Hwigoat fresh shell state'))",
                            move |r|{let _=p.send_event(Msg::FutureSmoke(r));}).is_ok();
                    }
                }
            }
            if report_smoke&&ready&&ui_ok&&content_ok&&!report_probe_done&&!report_started {
                app.panel=true;app.panel_page="about";app.sync();report_started=true;
                let _=app.chrome.evaluate_script("document.getElementById('reportComponent').value='updater';document.getElementById('reportCode').value='FILE_INTEGRITY_FAILURE';document.getElementById('reportReview').click()");
            }
            if ready&&ui_ok&&content_ok&&media_ok && (!future_smoke||future_probe_done) && (!report_smoke||report_probe_done) && app.native.as_ref().is_none_or(|shell|shell.smoke_ready()) {
                if app.native.is_some(){trace("Native controls and populated tab strip verified");}
                let ui_pid=browser_pid(&app.chrome);
                let page_pid=app.tabs.get(app.active).and_then(|t|t.view.as_ref()).and_then(browser_pid);
                trace(&format!("Runtime process IDs: UI={ui_pid:?}, content={page_pid:?}"));
                if ui_pid.is_none()||ui_pid!=page_pid{trace("WARNING: shared runtime not confirmed; UI and content rendering passed");}else{trace("Shared runtime verified");}
                trace("All required smoke checks passed");
                if fs::write(m,concat!("UI IPC and content DOM verified\nversion=",env!("CARGO_PKG_VERSION"),"\n")).is_ok(){*flow=ControlFlow::Exit;return;}
                trace("Could not write success marker");std::process::exit(2);
            }
            if Instant::now()>=next_probe {
                next_probe=Instant::now()+Duration::from_secs(1);
                if report_smoke&&report_started&&!report_probe_done {
                    let p=app.proxy.clone();
                    let _=app.chrome.evaluate_script_with_callback("(()=>{const d=document.getElementById('reportDraft'),a=document.getElementById('reportApprove'),c=document.getElementById('reportCopy'),o=document.getElementById('reportOpen');if(!d||d.hidden||!d.value.includes('hwigoat:v1:1.3.1d:windows-x64:updater:FILE_INTEGRITY_FAILURE')||a.checked||!c.disabled||!o.disabled)return false;a.checked=true;a.dispatchEvent(new Event('change'));const enabled=!c.disabled&&!o.disabled;a.checked=false;a.dispatchEvent(new Event('change'));return enabled&&c.disabled&&o.disabled?d.value:''})()",move |r|{let _=p.send_event(Msg::ReportSmoke(r));});
                }
                if !ui_ok {
                    let p=app.proxy.clone();
                    let tab_check=if app.native.is_some(){"document.getElementById('tabs')"}else{"document.querySelector('#tabs .tab')"};
                    let check=format!("Boolean(window.__hwigoatReadyAck===true && typeof window.renderState==='function' && document.getElementById('address') && {tab_check} && !document.getElementById('feedbackButton') && document.getElementById('windowControls'))");
                    if let Err(e)=app.chrome.evaluate_script_with_callback(&check,move |r|{let _=p.send_event(Msg::Probe(true,r));}){trace(&format!("UI probe error: {e}"));}
                }
                if !content_ok {if let Some(v)=app.tabs.get(app.active).and_then(|t|t.view.as_ref()){
                    let p=app.proxy.clone();
                    if let Err(e)=v.evaluate_script_with_callback("Boolean(document.title==='Hwigoat engine test' && document.getElementById('engine-test')?.textContent==='HWIGOAT_RENDER_OK')",move |r|{let _=p.send_event(Msg::Probe(false,r));}){trace(&format!("Content probe error: {e}"));}
                }}
                if !media_ok {if let Some(v)=app.tabs.get(app.active).and_then(|t|t.view.as_ref()){
                    let p=app.proxy.clone();
                    if let Err(e)=v.evaluate_script_with_callback("window.codecResults || null",move |r|{let _=p.send_event(Msg::Probe(false,r));}){trace(&format!("Media probe error: {e}"));}
                }}
            }
            if start_time.elapsed()>=Duration::from_secs(75){trace(&format!("Smoke deadline: ready={ready}, ui_dom={ui_ok}, content_dom={content_ok}"));std::process::exit(4);}
        }
    });
}

const WINDOW_LIMIT:usize=12;
struct LiveWindow{app:App,ready:bool,started:bool,created:Instant,drop_geometry:DropGeometry}
#[link(name="kernel32")] extern "system"{
    fn CreateEventW(attributes:*mut std::ffi::c_void,manual_reset:i32,initial_state:i32,name:*const u16)->isize;
    fn SetEvent(handle:isize)->i32;
    fn WaitForSingleObject(handle:isize,milliseconds:u32)->u32;
}
fn open_window_signal(base:&Path)->Result<InstanceGuard,Box<dyn std::error::Error>>{
    use std::hash::{Hash,Hasher};
    let mut hasher=std::collections::hash_map::DefaultHasher::new();
    base.to_string_lossy().to_lowercase().hash(&mut hasher);
    let name:Vec<u16>=format!("Local\\HwigoatRustNewWindow-{:016x}",hasher.finish()).encode_utf16().chain(Some(0)).collect();
    let h=unsafe{CreateEventW(std::ptr::null_mut(),0,0,name.as_ptr())};
    if h==0{Err(std::io::Error::last_os_error().into())}else{Ok(InstanceGuard(h))}
}
// Content events carry a process-wide tab ID, not its initial window ID.
fn content_tab(msg:&Msg)->Option<u64>{
    match msg{
        Msg::Title(id,_)|Msg::Loaded(id,_)|Msg::Popup(id,_)|Msg::Download(id,_)|Msg::DownloadStart(id)|Msg::PageFullscreen(id)|Msg::AudioChanged(id)=>Some(*id),
        Msg::FullscreenKey(id,_) if *id!=0=>Some(*id),
        Msg::BrowserKey(id,_,_)=>Some(*id),
        _=>None
    }
}
fn active_after_remove(active:usize,removed:usize,remaining:usize)->usize{
    (if removed<active{active.saturating_sub(1)}else{active}).min(remaining.saturating_sub(1))
}
#[repr(C)]
#[derive(Clone,Copy)]
struct CursorPoint{x:i32,y:i32}
#[link(name="user32")] extern "system"{
    fn GetCursorPos(point:*mut CursorPoint)->i32;
    fn WindowFromPoint(point:CursorPoint)->isize;
    fn GetAncestor(hwnd:isize,flags:u32)->isize;
    fn ScreenToClient(hwnd:isize,point:*mut CursorPoint)->i32;
    fn GetAsyncKeyState(key:i32)->i16;
    fn CreateWindowExW(ex_style:u32,class:*const u16,title:*const u16,style:u32,x:i32,y:i32,width:i32,height:i32,parent:isize,menu:isize,instance:isize,param:*mut std::ffi::c_void)->isize;
    fn DestroyWindow(hwnd:isize)->i32;
    fn SetWindowPos(hwnd:isize,after:isize,x:i32,y:i32,cx:i32,cy:i32,flags:u32)->i32;
    fn ShowWindow(hwnd:isize,cmd:i32)->i32;
    fn GetWindowRect(hwnd:isize,rect:*mut NativeRect)->i32;
    fn GetClientRect(hwnd:isize,rect:*mut NativeRect)->i32;
    fn MonitorFromPoint(point:CursorPoint,flags:u32)->isize;
    fn GetMonitorInfoW(monitor:isize,info:*mut NativeMonitorInfo)->i32;
}
#[repr(C)]
#[derive(Clone,Copy,Default)]
struct NativeRect{left:i32,top:i32,right:i32,bottom:i32}
#[repr(C)]
struct NativeMonitorInfo{size:u32,monitor:NativeRect,work:NativeRect,flags:u32}
#[repr(C)]
struct NativeThumbnailProperties{flags:u32,destination:NativeRect,source:NativeRect,opacity:u8,visible:i32,client_only:i32}
#[link(name="dwmapi")] extern "system"{
    fn DwmRegisterThumbnail(destination:isize,source:isize,thumbnail:*mut isize)->i32;
    fn DwmUpdateThumbnailProperties(thumbnail:isize,properties:*const NativeThumbnailProperties)->i32;
    fn DwmUnregisterThumbnail(thumbnail:isize)->i32;
}
fn cursor_point()->Option<CursorPoint>{
    let mut p=CursorPoint{x:0,y:0};if unsafe{GetCursorPos(&mut p)}!=0{Some(p)}else{None}
}
fn mouse_held()->bool{(unsafe{GetAsyncKeyState(0x01)})<0}
fn escape_held()->bool{(unsafe{GetAsyncKeyState(0x1b)})<0}
fn work_area(p:CursorPoint)->Option<NativeRect>{
    let monitor=unsafe{MonitorFromPoint(p,2)};
    let mut info=NativeMonitorInfo{size:std::mem::size_of::<NativeMonitorInfo>() as u32,monitor:NativeRect::default(),work:NativeRect::default(),flags:0};
    if monitor!=0&&unsafe{GetMonitorInfoW(monitor,&mut info)}!=0{Some(info.work)}else{None}
}
// Keep the preview clear of the cursor, including on negative-coordinate monitors.
fn preview_origin(p:CursorPoint,width:i32,height:i32,area:NativeRect)->(i32,i32){
    let x=if p.x.saturating_add(18).saturating_add(width)<=area.right{p.x.saturating_add(18)}else{p.x.saturating_sub(width).saturating_sub(18)};
    let y=if p.y.saturating_add(18).saturating_add(height)<=area.bottom{p.y.saturating_add(18)}else{p.y.saturating_sub(height).saturating_sub(18)};
    // Avoid clamping the preview back on top of the cursor.
    (x,y)
}
fn bounded_window_origin(p:CursorPoint,width:i32,height:i32,area:NativeRect)->(i32,i32){
    let max_x=(area.right.saturating_sub(width)).max(area.left);
    let max_y=(area.bottom.saturating_sub(height)).max(area.top);
    (p.x.saturating_sub(80).clamp(area.left,max_x),p.y.saturating_sub(17).clamp(area.top,max_y))
}
// This is a real, non-activating native Windows preview window. DWM mirrors
// the live source window; the tab/controller itself is moved only on commit.
// Keep one grab offset throughout the gesture. Never flip across the pointer
// at monitor edges. A preview may be partially clipped at an edge.
fn preview_anchor(p:CursorPoint,width:i32,height:i32,area:NativeRect)->(i32,i32){
    let y=if p.y.saturating_add(height).saturating_add(12)<=area.bottom{12}else{-height-12};
    (-(width/3).min(80),y)
}
fn anchored_position(p:CursorPoint,offset:(i32,i32))->(i32,i32){
    (p.x.saturating_add(offset.0),p.y.saturating_add(offset.1))
}
struct NativeDragPreview{hwnd:isize,thumbnail:isize,offset:(i32,i32),shown:bool,last:Option<(i32,i32)>}
impl NativeDragPreview{
    fn create(source:isize,p:CursorPoint)->Option<Self>{
        let mut source_rect=NativeRect::default();
        if unsafe{GetWindowRect(source,&mut source_rect)}==0{return None;}
        let sw=(source_rect.right-source_rect.left).max(1);
        let sh=(source_rect.bottom-source_rect.top).max(1);
        let area=work_area(p).unwrap_or(NativeRect{left:p.x-1000,top:p.y-800,right:p.x+1000,bottom:p.y+800});
        let maxw=((area.right-area.left)/2-24).clamp(220,720);
        let maxh=((area.bottom-area.top)/2-24).clamp(150,460);
        let scale=(maxw as f64/sw as f64).min(maxh as f64/sh as f64).min(0.8);
        let width=((sw as f64*scale).round() as i32).max(120);
        let height=((sh as f64*scale).round() as i32).max(90);
        let offset=preview_anchor(p,width,height,area);
        let (x,y)=anchored_position(p,offset);
        let class:Vec<u16>="STATIC".encode_utf16().chain(Some(0)).collect();
        let title:Vec<u16>="Hwigoat Rust".encode_utf16().chain(Some(0)).collect();
        // WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE | WS_EX_TOPMOST; never a taskbar item.
        let hwnd=unsafe{CreateWindowExW(0x08000088,class.as_ptr(),title.as_ptr(),0x80800000,x,y,width,height,0,0,0,std::ptr::null_mut())};
        if hwnd==0{return None;}
        let mut thumbnail=0;
        if unsafe{DwmRegisterThumbnail(hwnd,source,&mut thumbnail)}<0{
            unsafe{DestroyWindow(hwnd)};return None;
        }
        let mut client=NativeRect::default();
        if unsafe{GetClientRect(hwnd,&mut client)}==0{
            unsafe{DwmUnregisterThumbnail(thumbnail);DestroyWindow(hwnd);};return None;
        }
        let properties=NativeThumbnailProperties{flags:0x1|0x4|0x8,destination:client,source:NativeRect::default(),opacity:255,visible:1,client_only:0};
        if unsafe{DwmUpdateThumbnailProperties(thumbnail,&properties)}<0{
            unsafe{DwmUnregisterThumbnail(thumbnail);DestroyWindow(hwnd);};return None;
        }
        Some(Self{hwnd,thumbnail,offset,shown:false,last:Some((x,y))})
    }
    fn position(&mut self,p:CursorPoint){
        let xy=anchored_position(p,self.offset);
        if self.last!=Some(xy){
            if unsafe{SetWindowPos(self.hwnd,0,xy.0,xy.1,0,0,0x0001|0x0004|0x0010)}!=0{self.last=Some(xy);}
        }
    }
    fn visible(&mut self,show:bool){
        if show!=self.shown{unsafe{ShowWindow(self.hwnd,if show{4}else{0});};self.shown=show;}
    }
}
impl Drop for NativeDragPreview{
    fn drop(&mut self){unsafe{DwmUnregisterThumbnail(self.thumbnail);DestroyWindow(self.hwnd);}}
}
struct NativeTabDrag{source:u64,tab:u64,started:Instant,preview:Option<NativeDragPreview>,attempted:bool,last_dock:Option<Instant>}
fn outside_source_strip(windows:&std::collections::BTreeMap<u64,LiveWindow>,source:u64,p:CursorPoint)->bool{
    let Some(w)=windows.get(&source) else{return false;};
    let mut client=p;
    if unsafe{ScreenToClient(w.app.window.hwnd(),&mut client)}==0{return false;}
    let scale=w.app.window.scale_factor();
    let x=client.x as f64/scale;let y=client.y as f64/scale;
    let width=w.app.window.inner_size().width as f64/scale;
    x< -12.0||x>width+12.0||y< -12.0||y>52.0
}
fn drag_matches(drag:&Option<NativeTabDrag>,source:u64,tab:u64)->bool{
    drag.as_ref().map(|d|d.source==source&&d.tab==tab).unwrap_or(false)
}
fn finish_native_drag(windows:&std::collections::BTreeMap<u64,LiveWindow>,drag:&mut Option<NativeTabDrag>){
    if let Some(d)=drag.take(){
        if let Some(w)=windows.get(&d.source){let _=w.app.chrome.evaluate_script("window.finishNativeTabDrag?.()");}
        // Dropping the native preview unregisters the DWM thumbnail and destroys its HWND.
    }
}
#[derive(Deserialize,Default)]
struct DropGeometry{zones:Vec<DropZone>,tabs:Vec<DropBounds>}
#[derive(Deserialize)]
struct DropZone{left:f64,right:f64,top:f64,bottom:f64,append:bool}
#[derive(Deserialize)]
struct DropBounds{id:u64,left:f64,right:f64}
impl DropGeometry{
    // Use the visible, clipped tab rectangles reported by trusted browser UI.
    fn slot(&self,x:f64,y:f64)->Option<Option<u64>>{
        let zone=self.zones.iter().find(|z|x>=z.left&&x<=z.right&&y>=z.top&&y<=z.bottom)?;
        if zone.append{return Some(None);}
        Some(self.tabs.iter().find(|t|x<(t.left+t.right)/2.0).map(|t|t.id))
    }
    fn valid(&self)->bool{
        self.zones.len()<=2&&self.tabs.len()<=80&&
        self.zones.iter().all(|z|[z.left,z.right,z.top,z.bottom].iter().all(|n|n.is_finite()&&n.abs()<100000.0)&&z.left<=z.right&&z.top<=z.bottom)&&
        self.tabs.iter().all(|t|t.id>0&&t.left.is_finite()&&t.right.is_finite()&&t.left<=t.right&&t.left.abs()<100000.0&&t.right.abs()<100000.0)
    }
}
fn drop_target(windows:&std::collections::BTreeMap<u64,LiveWindow>)->Option<(u64,Option<u64>)>{
    let mut p=CursorPoint{x:0,y:0};
    if unsafe{GetCursorPos(&mut p)}==0{return None;}
    // Respect native stacking/occlusion; do not merge into a hidden window.
    let hit=unsafe{WindowFromPoint(p)};
    if hit==0{return None;}
    let root=unsafe{GetAncestor(hit,2)};
    let (&id,w)=windows.iter().find(|(_,w)|w.app.window.hwnd()==root)?;
    if !w.started||w.app.window.is_minimized()||w.app.fullscreen.active(){return None;}
    let mut client=p;
    if unsafe{ScreenToClient(root,&mut client)}==0{return None;}
    let scale=w.app.window.scale_factor();
    let x=client.x as f64/scale;let y=client.y as f64/scale;
    w.drop_geometry.slot(x,y).map(|before|(id,before))
}
fn set_drop_preview(windows:&std::collections::BTreeMap<u64,LiveWindow>,current:&mut Option<(u64,Option<u64>)>,next:Option<(u64,Option<u64>)>){
    if *current==next{return;}
    if let Some((id,_))=*current{if next.map(|(n,_)|n)!=Some(id){if let Some(w)=windows.get(&id){let _=w.app.chrome.evaluate_script("window.clearTabDropPreview?.()");}}}
    if let Some((id,before))=next{if let Some(w)=windows.get(&id){
        let value=before.map(|v|v.to_string()).unwrap_or_else(||"null".into());
        let _=w.app.chrome.evaluate_script(&format!("window.showTabDropPreview?.({value})"));
    }}
    *current=next;
}
fn insert_index<T>(items:&[T],before:Option<u64>,id:impl Fn(&T)->u64)->usize{
    before.and_then(|b|items.iter().position(|t|id(t)==b)).unwrap_or(items.len())
}
fn reorder_tab(w:&mut LiveWindow,tab_id:u64,before:Option<u64>)->bool{
    let Some(index)=w.app.tabs.iter().position(|t|t.id==tab_id) else{return false;};
    if before==Some(tab_id){return false;}
    let target=insert_index(&w.app.tabs,before,|t|t.id);
    let target=if index<target{target-1}else{target};
    if index==target{return false;}
    let tab=w.app.tabs.remove(index);
    w.app.tabs.insert(target,tab);w.app.active=target;w.app.panel=false;
    w.app.last_layout.set(None);w.app.show();w.app.save_due=None;true
}
fn dock_tab(origin:&mut LiveWindow,dest:&mut LiveWindow,tab_id:u64,before:Option<u64>)->bool{
    let Some(index)=origin.app.tabs.iter().position(|t|t.id==tab_id) else{return false;};
    if dest.app.tabs.len()>=80{origin.app.notice="Destination has reached its 80-tab limit.".into();origin.app.sync();return false;}
    let source_hwnd=origin.app.window.hwnd();
    let dest_hwnd=dest.app.window.hwnd();
    let tab=&origin.app.tabs[index];
    if let Some(v)=tab.view.as_ref(){
        let _=v.set_visible(false);tab.shown.set(None);
        if let Err(e)=v.reparent(dest_hwnd){
            let _=v.reparent(source_hwnd);
            origin.app.notice=format!("Could not dock tab: {e}");
            origin.app.last_layout.set(None);origin.app.layout();origin.app.sync();return false;
        }
    }
    let tab=origin.app.tabs.remove(index);
    tab.shown.set(None);tab.low.set(None);tab.hidden_since.set(None);
    origin.app.active=active_after_remove(origin.app.active,index,origin.app.tabs.len());
    if !origin.app.tabs.is_empty(){origin.app.last_layout.set(None);origin.app.show();}
    origin.app.save_due=None;
    let target=insert_index(&dest.app.tabs,before,|t|t.id);
    dest.app.tabs.insert(target,tab);dest.app.active=target;dest.app.panel=false;
    dest.app.last_layout.set(None);dest.app.show();dest.app.save_due=None;
    true
}
fn position_at_drop(window:&Window){
    let mut cursor=CursorPoint{x:0,y:0};
    if unsafe{GetCursorPos(&mut cursor)}!=0{
        if window.is_maximized(){window.set_maximized(false);}
        let scale=window.scale_factor();
        let size=window.outer_size();
        let (x,y)=work_area(cursor).map(|a|bounded_window_origin(cursor,size.width.min(i32::MAX as u32) as i32,size.height.min(i32::MAX as u32) as i32,a)).unwrap_or((cursor.x.saturating_sub((80.0*scale) as i32),cursor.y.saturating_sub((17.0*scale) as i32)));
        window.set_outer_position(tao::dpi::PhysicalPosition::new(x,y));
    }
}
fn build_window(target:&EventLoopWindowTarget<Msg>,proxy:ScopedProxy,base:&Path,saved:Saved,session:WindowSession,tx:mpsc::Sender<Saved>,template:Option<&WebView>,visible:bool)->Result<LiveWindow,Box<dyn std::error::Error>>{
    let app_icon=Icon::from_rgba(include_bytes!("app.rgba").to_vec(),64,64)?;
    let task_icon=Icon::from_rgba(include_bytes!("app.rgba").to_vec(),64,64)?;
    let shell_requested=native_chrome::requested();
    let native_frame=shell_requested||saved.native_frame||std::env::var_os("HWIGOAT_NATIVE_FRAME").is_some();
    let window=WindowBuilder::new().with_decorations(native_frame).with_undecorated_shadow(true).with_title(PRODUCT_NAME).with_window_icon(Some(app_icon)).with_taskbar_icon(Some(task_icon)).with_inner_size(LogicalSize::new(1280,820)) .with_min_inner_size(LogicalSize::new(620,400)).with_visible(visible).build(target)?;
    trace("Native window created; creating UI WebView");
    // Retain the existing browsing user-data folder; isolate the trusted UI in a named profile.
    let mut shared_ctx=WebContext::new(Some(base.join("web-profile")));
    let chrome=build_trusted_chrome(&window,&mut shared_ctx,template,proxy.clone())?;
    register_fullscreen_handlers(&chrome,0,proxy.clone(),false);
    trace("UI WebView created");
    let native=if shell_requested {native_chrome::NativeChrome::create(window.hwnd() as _,proxy.clone())}else{None};
    if shell_requested {
        trace(if native.is_some(){"Native browser controls created"}else{"Native browser controls unavailable; using compatibility UI"});
    }
    let entries=session.tabs;let selected=session.active;
    let save_tx=Some(tx);let save_thread=None;
    let mut app=App{future:None,future_epoch:0,panel_page:"appearance",download_preview:false,chrome_visible:Cell::new(None),last_download_count:Cell::new(0),native,upgrade:UpgradeState::default(),upgrade_banner:false,suggest_height:0,fullscreen:FullscreenState::default(),fullscreen_applied:false,window,chrome,ctx:shared_ctx,tabs:vec![],active:0,next:proxy.id*4294967296+1,saved,closed:vec![],panel:false,proxy,notice:String::new(),last_ui:RefCell::new(String::new()),save_due:None,save_tx,save_thread,last_layout:Cell::new(None)};
    for e in entries.into_iter().filter(|e|allowed(&e.url)).take(80){app.add(e,false);}
    app.active=selected.min(app.tabs.len().saturating_sub(1));

    if app.tabs.is_empty(){app.add(Entry{url:HOME.into(),title:"New tab".into()},false);}
    Ok(LiveWindow{app,ready:false,started:false,created:Instant::now(),drop_geometry:DropGeometry::default()})
}
fn window_session(app:&App)->WindowSession{
    persist_window(app.tabs.iter().map(|t| (&t.entry,t.private)), app.active)
}
fn snapshot_windows(global:&Saved,windows:&std::collections::BTreeMap<u64,LiveWindow>)->Saved{
    let mut out=global.clone();
    out.windows=windows.values().map(|w|window_session(&w.app)).filter(|s|!s.tabs.is_empty()).collect();
    out.tabs=out.windows.first().map(|w|w.tabs.clone()).unwrap_or_default();
    out.active=out.windows.first().map(|w|w.active).unwrap_or(0);
    out
}
fn run_multi()->Result<(),Box<dyn std::error::Error>>{
    use std::collections::BTreeMap;
    #[cfg(feature = "next-webview2")]
    let _managed_lease=next_launcher::hold_managed_launch()?;
    #[cfg(feature = "next-webview2")]
    if std::env::args_os().any(|arg| arg == "--next-import-cef-standalone" || arg == "--next-import-cef-installed") {
        if _managed_lease.is_none() { return Err("Use the installed launcher to import CEF metadata".into()); }
        let data=PathBuf::from(std::env::var("LOCALAPPDATA")?);
        if std::env::args_os().any(|arg| arg == "--next-import-cef-installed") {
            return beta_metadata::import_installed_for_setup(&data, &data.join(NEXT_PROFILE));
        }
        return beta_metadata::import_standalone_for_setup(&data, &data.join(NEXT_PROFILE));
    }
    #[cfg(feature = "next-webview2")]
    let mut next_ticket=next_launcher::take_ticket()?;
    #[cfg(feature = "next-webview2")]
    let show_launch_window=next_ticket.is_none();
    #[cfg(not(feature = "next-webview2"))]
    let show_launch_window=true;
    let use_release_profile=release_build() && std::env::var_os("HWIGOAT_130_TEST_PROFILE").is_none();
    if use_release_profile {wait_upgrade_install()?;}
    // Never share the stable browser's profile or update root with the CEF OTA preview.
    let isolated=(!cef_ota_preview()).then(||std::env::var_os("HWIGOAT_130_TEST_PROFILE")).flatten().map(PathBuf::from);
    let base=match isolated {Some(path)=>path,None=>PathBuf::from(std::env::var("LOCALAPPDATA")?).join(if NEXT_WEBVIEW2 {
        NEXT_PROFILE
    }else if use_release_profile{
        "HwigoatRust"
    }else if cef_ota_preview(){"HwigoatRust130CefUpdatePreviewProfile"}else{"HwigoatRust130Preview"})};
    let updates_enabled=use_release_profile||cef_ota_preview();
    fs::create_dir_all(&base)?;
    // Create the auto-reset event before acquiring the mutex to avoid a startup race.
    let signal=open_window_signal(&base)?;
    let launch_mark=std::env::var_os("HWIGOAT_LAUNCH_MARK").filter(|s|!s.is_empty()).map(PathBuf::from);
    let instance=match lock_instance(&base){
        Ok(g)=>g,
        Err(e) if e.to_string()=="Hwigoat Rust is already open for this profile"&&launch_mark.is_none()=>{
            if unsafe{SetEvent(signal.0)}==0{return Err(std::io::Error::last_os_error().into());}
            return Ok(());
        }
        Err(e)=>return Err(e),
    };
    let path=base.join("session.json");
    #[cfg(feature = "next-webview2")]
    if std::env::args_os().any(|arg| arg == "--import-130-beta-profile") {
        let data=PathBuf::from(std::env::var("LOCALAPPDATA")?);
        if base != data.join(NEXT_PROFILE) { return Err("Import requires the standard Next profile".into()); }
        beta_metadata::import_manual_once(&data,&path)?;
    }
    let mut global:Saved=load_session(&path)?;
    sanitize_saved(&mut global);
    let mut sessions=std::mem::take(&mut global.windows);
    if sessions.is_empty(){sessions.push(WindowSession{tabs:std::mem::take(&mut global.tabs),active:global.active});}
    global.tabs.clear();global.active=0;
    #[cfg(feature = "next-webview2")]
    let identity_ready=set_app_identity();
    #[cfg(not(feature = "next-webview2"))]
    set_app_identity();
    let ev=EventLoopBuilder::<Msg>::with_user_event().build();
    let raw_proxy=ev.create_proxy();
    let (tx,worker)=start_writer(path.clone());
    let mut writer=Some((tx,worker));
    let mut windows:BTreeMap<u64,LiveWindow>=BTreeMap::new();
    let mut next_id=1u64;
    for session in sessions.into_iter().take(WINDOW_LIMIT){
        let template=windows.values().next().map(|w|&w.app.chrome);
        let w=build_window(&ev,ScopedProxy{inner:raw_proxy.clone(),id:next_id},&base,global.clone(),session,writer.as_ref().unwrap().0.clone(),template,show_launch_window)?;
        windows.insert(next_id,w);next_id+=1;
    }
    // A second desktop/start-menu launch asks the existing process for another
    // native window instead of opening a second session writer.
    let listener=raw_proxy.clone();
    thread::spawn(move||{
        let handle=signal;
        loop{
            if unsafe{WaitForSingleObject(handle.0,0xffffffff)}!=0{break;}
            if listener.send_event(Msg::OpenWindow).is_err(){break;}
        }
    });
    // Exactly one startup lookup per real browser process. Reading local
    // status files is not another network check. No periodic update timer.
    let request=upgrade_request();
    let mut startup_agent=if updates_enabled&&global.auto_update{spawn_upgrade("--upgrade-start",&request,None)}else{None};
    let mut upgrade=UpgradeState{request:request.clone(),phase:(if startup_agent.is_some(){"checking"}else if global.auto_update{"unavailable"}else{"disabled"}).into(),..UpgradeState::default()};
    let mut upgrade_dismissed=false;
    let mut next_upgrade_poll=Instant::now();
    let mut next_status=Instant::now();
    let mut next_memory=Instant::now()+Duration::from_secs(30);
    let mut next_download_tick=Instant::now();
    let mut dirty_due:Option<Instant>=None;
    let mut launch_reported=false;
    let mut hovered_drop:Option<(u64,Option<u64>)>=None;
    let mut active_drag:Option<NativeTabDrag>=None;
    let mut next_drag_tick=Instant::now();
    ev.run(move|event,target,flow|{
        let _keep=&instance;
        #[cfg(feature = "next-webview2")]
        let _keep_managed=&_managed_lease;
        let mut close:Option<(u64,bool)>=None;
        let mut new_window=false;
        let mut restart_upgrade:Option<u64>=None;
        let mut detach:Option<(u64,u64,bool)>=None;
        let mut begin_drag:Option<(u64,u64)>=None;
        let mut cancel_drag:Option<(u64,u64)>=None;
        let mut changed=false;
        let mut settings_changed=false;
        let mut refresh_downloads=false;
        match event{
            Event::WindowEvent{window_id,event:WindowEvent::CloseRequested,..}=>{
                close=windows.iter().find(|(_,w)|w.app.window.id()==window_id).map(|(id,_)|(*id,false));
            }
            Event::WindowEvent{window_id,event:WindowEvent::Resized(_)|WindowEvent::ScaleFactorChanged{..},..}=>{
                if let Some(w)=windows.values_mut().find(|w|w.app.window.id()==window_id){w.app.layout();w.app.sync();}
            }
            Event::UserEvent(Msg::OpenWindow)=>{new_window=true;}
            Event::UserEvent(Msg::DownloadRefresh)=>{refresh_downloads=true;}
            Event::UserEvent(Msg::Routed(id,msg))=>{
                // A moved WebView keeps its original callbacks. Resolve the
                // current owner even after the original window has closed.
                let owner=if let Some(tab)=content_tab(&msg){
                    windows.iter().find(|(_,w)|w.app.tabs.iter().any(|t|t.id==tab)).map(|(id,_)|*id)
                }else{Some(id)};
                if let Some(w)=owner.and_then(|id|windows.get_mut(&id)){
                    let id=w.app.proxy.id;
                    let app=&mut w.app;
                    // Route native accelerator commands through the same close/new
                    // window policy as UI buttons, and discard stale hidden-tab keys.
                    let event=match *msg{
                        Msg::FutureCommand(epoch,raw) if app.future.as_ref().is_some_and(|f|f.epoch==epoch)=>{
                            match serde_json::from_str::<Command>(&raw){
                                Ok(c) if c.action=="ready"=>{app.future_loaded();Msg::Noop}
                                Ok(c) if app.future_active()=>{
                                    if app.future_action(&c){Msg::Noop}
                                    else if matches!(c.action.as_str(),"navigate"|"open_url_tab"|"new"|"select"|"close"|"private"|"back"|"forward"|"reload"|"new_window"|"restore"|"bookmark"|"mute_tab"|"panel"|"open_settings"|"open_history"|"open_bookmarks"|"open_downloads"|"open_update_center"|"window_minimize"|"window_maximize"|"window_close"|"window_drag"|"fullscreen"){
                                        if matches!(c.action.as_str(),"navigate"|"open_url_tab"|"new"|"select"|"private"){app.close_future_overlay();}
                                        Msg::Command(raw)
                                    }else{Msg::Noop}
                                },
                                _=>Msg::Noop,
                            }
                        },
                        Msg::FutureFiles(epoch)=>{
                            if !app.panel&&!app.fullscreen.active(){if let Some(f)=app.future.as_mut().filter(|f|f.epoch==epoch){f.render_files();}}
                            Msg::Noop
                        },
                        Msg::BrowserKey(tab,action,arg) if w.started&&app.active_id()==Some(tab)&&!app.panel=>{
                            Msg::Command(serde_json::json!({"action":action,"id":tab,"value":arg.to_string()}).to_string())
                        },
                        other=>other,
                    };
                    match event{
                        Msg::UiLoaded(_)=>{app.invalidate_ui();app.sync();}
                        Msg::AudioChanged(tab)=>{app.refresh_audio(tab);}
                        Msg::PageFullscreen(tab)=>{app.page_fullscreen_event(tab);}
                        Msg::FullscreenKey(tab,escape)=>{if w.started{app.fullscreen_key(tab,escape);}}
                        Msg::Command(s)=>{
                            if let Ok(c)=serde_json::from_str::<Command>(&s){
                                if c.action=="tab_geometry"{
                                    if c.value.len()<16000{
                                        if let Ok(g)=serde_json::from_str::<DropGeometry>(&c.value){if g.valid(){w.drop_geometry=g;}}
                                    }
                                }else if c.action=="ready"{
                                    w.ready=true;let _=app.chrome.evaluate_script("window.__hwigoatReadyAck=true");
                                    app.invalidate_ui();if !w.started{w.started=true;app.show();}else{app.sync();}
                                }else if w.started{
                                    match c.action.as_str(){
                                        "new_window"=>new_window=true,
                                        "upgrade_later"=>{upgrade_dismissed=true;},
                                        "upgrade_now"=>{if updates_enabled&&global.auto_update&&upgrade.phase=="ready"{restart_upgrade=Some(id);}},
                                        "drag_hover"=>{
                                            if active_drag.is_none()&&!app.fullscreen.active()&&mouse_held(){
                                                if let Some(i)=app.tabs.iter().position(|t|t.id==c.id){
                                                    // Make the live source visible before DWM starts mirroring.
                                                    app.active=i;app.panel=false;app.show();app.save();begin_drag=Some((id,c.id));
                                                }
                                            }
                                        },
                                        "drag_cancel"=>cancel_drag=Some((id,c.id)),
                                        "detach_tab"=>{
                                            // Ignore late or duplicate release IPC after native release handling.
                                            if drag_matches(&active_drag,id,c.id){detach=Some((id,c.id,c.value=="outside"));}
                                        },
                                        "close" if busy_count(c.id)>0=>{
                                            app.notice="다운로드 진행 중입니다. 완료하거나 다운로드 화면에서 취소해 주세요.".into();app.sync();
                                        },
                                        "window_close"=>close=Some((id,false)),
                                        "close" if is_last_close(app.tabs.len(),app.tabs.first().map(|t|t.id),c.id)=>close=Some((id,true)),
                                        "window_minimize"=>app.window.set_minimized(true),
                                        "window_maximize"=>{app.window.set_maximized(!app.window.is_maximized());app.sync();}
                                        "window_drag"=>{let _=app.window.drag_window();}
                                        _=>app.command(c),
                                    }
                                }
                            }
                        }
                        Msg::Popup(tab,u)=>{if let Some(private)=app.tabs.iter().find(|t|t.id==tab).map(|t|t.private){app.add(Entry{url:u,title:"New tab".into()},private);app.show();app.save();}}
                        Msg::DownloadStart(tab)=>{if let Some(t)=app.tabs.iter_mut().find(|t|t.id==tab){t.downloads=t.downloads.saturating_add(1);}app.layout();app.sync();}
                        Msg::Download(tab,ok)=>{if let Some(t)=app.tabs.iter_mut().find(|t|t.id==tab){t.downloads=t.downloads.saturating_sub(1);app.notice=if ok{"Download completed".into()}else{"Download failed or cancelled".into()};}app.layout();app.sync();}
                        Msg::Title(tab,s)=>{if let Some(t)=app.tabs.iter_mut().find(|t|t.id==tab){if t.entry.title!=s{t.entry.title=s;if !t.private{if let Some(h)=app.saved.history.iter_mut().find(|h|h.url==t.entry.url){h.title=t.entry.title.clone();}app.save();}app.sync();}}}
                        Msg::Loaded(tab,u)=>{if allowed(&u){if let Some(t)=app.tabs.iter_mut().find(|t|t.id==tab){t.entry.url=u;if !t.private&&!sensitive_url(&t.entry.url){let e=t.entry.clone();app.saved.history.retain(|x|x.url!=e.url);app.saved.history.insert(0,e);app.saved.history.truncate(500);}}app.sync();app.save();}}
                        _=>{}
                    }
                    // Every window starts from the shared settings snapshot. Only
                    // one central writer persists updates, so windows cannot race.
                    if app.save_due.take().is_some(){
                        app.saved.tabs.clear();app.saved.windows.clear();app.saved.active=0;
                        if app.saved!=global{global=app.saved.clone();settings_changed=true;}
                        changed=true;
                    }
                }
            }
            _=>{}
        }
        if refresh_downloads||(polling_needed()&&Instant::now()>=next_download_tick){
            let changed_download=poll_downloads();
            next_download_tick=Instant::now()+Duration::from_millis(if windows.values().any(|w|(w.app.panel&&w.app.panel_page=="downloads")||w.app.download_preview){300}else{1000});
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
            for w in windows.values_mut(){
                let frame=global.native_frame||std::env::var_os("HWIGOAT_NATIVE_FRAME").is_some();
                let layout_changed=w.app.saved.memory_saver!=global.memory_saver||w.app.saved.shortcuts.is_empty()!=global.shortcuts.is_empty()||w.app.saved.native_frame!=global.native_frame;
                if w.app.saved!=global{w.app.saved=global.clone();}
                if w.app.native.is_none()&&!w.app.fullscreen.active()&&w.app.window.is_decorated()!=frame{w.app.window.set_decorations(frame);}
                if layout_changed {w.app.layout();} w.app.sync();
            }
        }
        if let Some(id)=restart_upgrade{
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
        if let Some((source,tab))=begin_drag{
            if active_drag.is_none(){active_drag=Some(NativeTabDrag{source,tab,started:Instant::now(),preview:None,attempted:false,last_dock:None});next_drag_tick=Instant::now();}
        }
        let invalid_drag=active_drag.as_ref().map(|d|!windows.get(&d.source).map(|w|!w.app.fullscreen.active()&&w.app.tabs.iter().any(|t|t.id==d.tab)).unwrap_or(false)).unwrap_or(false);
        let cancelled=close.is_some()||invalid_drag||cancel_drag.map(|(source,tab)|drag_matches(&active_drag,source,tab)).unwrap_or(false)||active_drag.as_ref().map(|d|d.started.elapsed()>Duration::from_secs(120)).unwrap_or(false)||active_drag.is_some()&&escape_held();
        if cancelled{
            detach=None;
            finish_native_drag(&windows,&mut active_drag);set_drop_preview(&windows,&mut hovered_drop,None);
        }else if active_drag.is_some(){
            let now=Instant::now();
            if now>=next_drag_tick||detach.is_some(){
                next_drag_tick=now+Duration::from_millis(8);
                if let Some(p)=cursor_point(){
                    let d=active_drag.as_mut().unwrap();
                    // Reposition before hit-testing so the preview never covers the pointer.
                    if let Some(v)=d.preview.as_mut(){v.position(p);}
                    let hit=drop_target(&windows);
                    let outside=outside_source_strip(&windows,d.source,p);
                    if detach.is_some()||!mouse_held(){
                        detach=Some((d.source,d.tab,outside));
                    }else{
                        // Hide immediately when a dock target is entered; only
                        // re-show after a brief stable exit to avoid edge flicker.
                        if hit.is_some(){d.last_dock=Some(now);}
                        let free=hit.is_none()&&outside;
                        let reveal=free&&(!d.attempted||d.last_dock.map(|t|now.saturating_duration_since(t)>=Duration::from_millis(36)).unwrap_or(true));
                        if free&&!d.attempted{
                            d.attempted=true;
                            d.preview=windows.get(&d.source).and_then(|w|NativeDragPreview::create(w.app.window.hwnd(),p));
                        }
                        if let Some(v)=d.preview.as_mut(){v.position(p);v.visible(reveal);}
                        set_drop_preview(&windows,&mut hovered_drop,hit);
                    }
                }else{detach=None;finish_native_drag(&windows,&mut active_drag);set_drop_preview(&windows,&mut hovered_drop,None);}
            }
        }
        if detach.is_some(){
            finish_native_drag(&windows,&mut active_drag);set_drop_preview(&windows,&mut hovered_drop,None);
        }
        if let Some((id,last_tab))=close{
            if windows.len()==1{
                #[cfg(feature = "next-webview2")]
                if let Some(t)=next_ticket.as_mut(){t.closing_phase("close-request");}
                let apply=use_release_profile&&global.auto_update&&windows.values().all(|w|w.app.tabs.iter().all(|t|t.downloads==0));
                let mut snapshot=snapshot_windows(&global,&windows);
                if last_tab{snapshot.tabs.clear();snapshot.windows.clear();snapshot.active=0;}
                // Do not destroy tabs before a durable write succeeds.
                for w in windows.values_mut(){w.app.save_tx.take();}
                if let Some((tx,worker))=writer.take(){drop(tx);let _=worker.join();}
                #[cfg(feature = "next-webview2")]
                if let Some(t)=next_ticket.as_mut(){t.closing_phase("writer-drained");}
                if write_session(&path,&snapshot).is_ok(){
                    #[cfg(feature = "next-webview2")]
                    if let Some(t)=next_ticket.as_mut(){t.closing_phase("profile-saved");}
                    windows.clear();if apply{let _=spawn_upgrade("--upgrade-exit",&request,None);}
                    #[cfg(feature = "next-webview2")]
                    if let Some(t)=next_ticket.as_mut(){t.closing_phase("window-dropped");}
                    *flow=ControlFlow::Exit;return;
                }
                #[cfg(feature = "next-webview2")]
                if let Some(t)=next_ticket.as_mut(){t.closing_phase("profile-save-failed");}
                let (tx,worker)=start_writer(path.clone());
                for w in windows.values_mut(){w.app.save_tx=Some(tx.clone());}
                writer=Some((tx,worker));
                let _=fs::write(path.with_extension("error.log"),"Final session save failed; browser retained.");
                if let Some(w)=windows.get_mut(&id){w.app.notice="Session save failed. Free disk space or check folder access, then retry closing.".into();w.app.sync();}
            }else{windows.remove(&id);changed=true;}
        }
        if let Some((source_id,tab_id,outside))=detach{
            if let Some((target_id,before))=drop_target(&windows){
                if target_id==source_id{
                    if let Some(w)=windows.get_mut(&source_id){if reorder_tab(w,tab_id,before){changed=true;}}
                }else if let Some(mut source)=windows.remove(&source_id){
                    let success=windows.get_mut(&target_id).map(|dest|dock_tab(&mut source,dest,tab_id,before)).unwrap_or(false);
                    // Only close an empty source after successful transfer. The
                    // destination retains the live content and global event IDs.
                    if !success||!source.app.tabs.is_empty(){windows.insert(source_id,source);}
                    if success{changed=true;}
                }
            }else if outside{
            let candidate=windows.get(&source_id).and_then(|w|w.app.tabs.iter().position(|t|t.id==tab_id).map(|i|(i,w.app.tabs.len())));
            if let Some((index,count))=candidate{
                if count==1{
                    // A single remaining tab is already an independent window.
                    if let Some(w)=windows.get(&source_id){position_at_drop(&w.app.window);}
                }else if windows.len()>=WINDOW_LIMIT{
                    if let Some(w)=windows.get_mut(&source_id){w.app.notice="Window limit reached (12).".into();w.app.sync();}
                }else{
                    // Create the destination chrome first. Do not mutate the
                    // source until the live controller is successfully moved.
                    let template=windows.get(&source_id).map(|w|&w.app.chrome);
                    let session=WindowSession{tabs:vec![],active:0};
                    match build_window(target,ScopedProxy{inner:raw_proxy.clone(),id:next_id},&base,global.clone(),session,writer.as_ref().unwrap().0.clone(),template,show_launch_window){
                        Ok(mut dest)=>{
                            position_at_drop(&dest.app.window);
                            let dest_hwnd=dest.app.window.hwnd();
                            let origin=windows.get_mut(&source_id).unwrap();
                            let origin_hwnd=origin.app.window.hwnd();
                            let tab=&origin.app.tabs[index];
                            let moved=if let Some(v)=tab.view.as_ref(){
                                // Reparent, do not reload or create a second
                                // content WebView. Preserve history and DOM.
                                let _=v.set_visible(false);
                                tab.shown.set(None);
                                match v.reparent(dest_hwnd){
                                    Ok(())=>true,
                                    Err(e)=>{
                                        let _=v.reparent(origin_hwnd);
                                        origin.app.notice=format!("Could not move tab: {e}");
                                        false
                                    }
                                }
                            }else{true}; // A sleeping tab has no live controller.
                            if moved{
                                let tab=origin.app.tabs.remove(index);
                                tab.shown.set(None);tab.low.set(None);tab.hidden_since.set(None);
                                origin.app.active=active_after_remove(origin.app.active,index,origin.app.tabs.len());
                                origin.app.last_layout.set(None);
                                origin.app.show();
                                origin.app.save_due=None;
                                dest.app.tabs.clear();
                                dest.app.tabs.push(tab);
                                dest.app.active=0;
                                dest.app.last_layout.set(None);
                                dest.app.sync();
                                windows.insert(next_id,dest);
                                next_id+=1;
                                changed=true;
                            }else{
                                origin.app.last_layout.set(None);origin.app.layout();origin.app.sync();
                            }
                        }
                        Err(e)=>{if let Some(w)=windows.get_mut(&source_id){w.app.notice=format!("Could not create detached window: {e}");w.app.sync();}}
                    }
                }
            }
        }
        }
        if new_window{
            if windows.len()<WINDOW_LIMIT{
                let template=windows.values().next().map(|w|&w.app.chrome);
                let session=WindowSession{tabs:vec![],active:0};
                match build_window(target,ScopedProxy{inner:raw_proxy.clone(),id:next_id},&base,global.clone(),session,writer.as_ref().unwrap().0.clone(),template,show_launch_window){
                    Ok(w)=>{windows.insert(next_id,w);next_id+=1;changed=true;}
                    Err(e)=>{show_error(&format!("Could not open another window: {e}"));}
                }
            }else{show_error("Window limit reached (12). Close another window first.");}
        }
        if changed{
            let live:std::collections::HashSet<u64>=windows.values().flat_map(|w|w.app.tabs.iter().map(|t|t.id)).collect();
            prune_downloads(&live);
        }
        let now=Instant::now();
        for w in windows.values_mut(){
            if !w.started&&w.created.elapsed()>=Duration::from_secs(3){w.started=true;w.app.show();}
        }
        #[cfg(feature = "next-webview2")]
        if identity_ready {
            if let (Some(ticket), Some(w)) = (next_ticket.as_mut().filter(|t|!t.ready_sent),
                windows.values().find(|w|w.ready&&w.started&&w.app.tabs.get(w.app.active).and_then(|t|t.view.as_ref()).is_some())) {
                let _=ticket.report_ready(RELEASE_DISPLAY,NEXT_APP_ID,w.app.window.hwnd() as usize);
            }
        }
        if !launch_reported&&windows.values().any(|w|w.ready&&w.started&&w.app.tabs.get(w.app.active).and_then(|t|t.view.as_ref()).is_some()){
            if let Some(ref mark)=launch_mark{launch_reported=fs::write(mark,concat!("version=",env!("CARGO_PKG_VERSION"),"\nnormal profile UI IPC and content controller ready\n")).is_ok();}
        }
        if changed&&dirty_due.is_none(){dirty_due=Some(now+Duration::from_millis(350));}
        if dirty_due.map(|d|now>=d).unwrap_or(false){
            if let Some((tx,_))=&writer{let _=tx.send(snapshot_windows(&global,&windows));}
            dirty_due=None;
        }
        if startup_agent.is_some()&&now>=next_upgrade_poll{
            next_upgrade_poll=now+Duration::from_millis(500);
            if let Some(s)=read_upgrade(&request){upgrade=s;}
            let finished=match startup_agent.as_mut().unwrap().try_wait(){Ok(None)=>false,_=>true};
            if finished{
                startup_agent=None;
                if let Some(s)=read_upgrade(&request){upgrade=s;}
                if !matches!(upgrade.phase.as_str(),"ready"|"current"|"error"){
                    upgrade.phase="error".into();upgrade.message="Update agent stopped before confirmation.".into();
                    upgrade.received=None;upgrade.total=None;
                }
            }
        }
        let offer=if updates_enabled&&global.auto_update&&!upgrade_dismissed&&upgrade.phase=="ready"&&startup_agent.is_none(){
            windows.iter().find(|(_,w)|w.started&&!w.app.window.is_minimized()&&!w.app.fullscreen.active()).map(|(id,_)|*id)
        }else{None};
        for (id,w) in windows.iter_mut(){
            let banner=offer==Some(*id);
            let banner_changed=w.app.upgrade_banner!=banner;
            if w.app.upgrade!=upgrade||banner_changed{
                w.app.upgrade=upgrade.clone();
                w.app.upgrade_banner=banner;
                // Byte counters do not change window bounds, and offscreen
                // update cards do not need a render on every progress tick.
                if banner_changed {w.app.layout();}
                if banner_changed||banner||w.app.download_preview||(w.app.panel&&w.app.panel_page=="about"){
                    w.app.sync();
                }
            }
        }
        if now>=next_status{
            for w in windows.values(){if w.app.panel&&w.app.panel_page=="about"{w.app.sync();}}
            next_status=now+Duration::from_secs(10);
        }
        let memory_due=automatic_release_ready() && windows.values().any(|w|w.app.saved.memory_saver&&w.app.saved.auto_release&&w.app.tabs.iter().enumerate().any(|(i,t)|i!=w.app.active&&!t.private&&t.view.is_some()));
        if memory_due&&now>=next_memory{
            if active_drag.is_none(){for w in windows.values_mut(){let app=&mut w.app;if app.saved.memory_saver&&app.saved.auto_release{app.release_background(true);}}}
            next_memory=now+Duration::from_secs(30);
        }
        let mut due=if memory_due{Some(next_memory)}else{None};
        let mut schedule=|t:Instant|{due=Some(due.map(|d|d.min(t)).unwrap_or(t));};
        if startup_agent.is_some(){schedule(next_upgrade_poll);}
        if windows.values().any(|w|w.app.panel&&w.app.panel_page=="about"){schedule(next_status);}
        for w in windows.values(){if !w.started{schedule(w.created+Duration::from_secs(3));}}
        if let Some(d)=dirty_due{schedule(d);}
        if active_drag.is_some(){schedule(next_drag_tick);}
        if polling_needed(){schedule(next_download_tick);}
        *flow=due.map(ControlFlow::WaitUntil).unwrap_or(ControlFlow::Wait);
    });
}

#[cfg(test)]
mod tests {
    #[test] fn upgrade_progress_is_backward_compatible(){
        let legacy:super::UpgradeState=serde_json::from_str(r#"{"request":"1-2","phase":"downloading","version":"1.3.1","message":""}"#).unwrap();
        assert_eq!((legacy.received,legacy.total),(None,None));
        let streaming:super::UpgradeState=serde_json::from_str(r#"{"request":"1-2","phase":"downloading","version":"1.3.1","message":"","received":0,"total":2147483648}"#).unwrap();
        assert_eq!((streaming.received,streaming.total),(Some(0),Some(2_147_483_648)));
        assert_ne!(legacy.phase,"ready");
    }
    #[test] fn security_and_session_redaction(){
        use super::{safe_address,sensitive_url,durable_entry,sanitize_saved};
        assert!(safe_address("https://user:pass@example.com/").is_none());
        assert!(safe_address("https://hwigoat.localhost/").is_none());
        assert!(safe_address("javascript:alert(1)").is_none());
        assert!(safe_address("https://example.com/\nhello").is_none());
        assert!(safe_address("hello world").unwrap().contains("hello+world"));
        assert!(sensitive_url("https://example.com/callback?code=secret&state=x"));
        assert!(sensitive_url("https://example.com/#access_token=secret"));
        assert!(!sensitive_url("https://example.com/?code=example"));
        let e=Entry{url:"https://example.com/callback?code=secret&state=x".into(),title:"secret".into()};
        let clean=durable_entry(&e).unwrap();assert_eq!(clean.url,"https://example.com/");assert_eq!(clean.title,"example.com");
        let mut saved=Saved::default();saved.history.push(e.clone());saved.tabs.push(e);sanitize_saved(&mut saved);
        assert!(saved.history.is_empty());assert_eq!(saved.tabs[0].url,"https://example.com/");
    }
    #[test] fn audio_event_routes_by_tab_identity(){
        use super::{Msg,content_tab,TabAudio};
        assert_eq!(content_tab(&Msg::AudioChanged(4294967298)),Some(4294967298));
        let mut a=TabAudio::default();let b=TabAudio::default();
        a.muted=true;a.playing=true;
        assert!(a.muted&&a.playing);assert!(!b.muted&&!b.playing);
    }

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
    }
    #[test] fn drag_anchor_is_stable_across_screen_edges(){
        use super::{NativeRect,CursorPoint,preview_anchor,anchored_position};
        let a=NativeRect{left:-1920,top:0,right:0,bottom:1080};
        let first=CursorPoint{x:-900,y:200};let offset=preview_anchor(first,640,400,a);
        assert_eq!(offset,(-80,12));
        assert_eq!(anchored_position(first,offset),(-980,212));
        let edge=CursorPoint{x:2,y:1078};
        assert_eq!(anchored_position(edge,offset),(-78,1090));
        let offset=preview_anchor(edge,640,400,a);assert_eq!(offset,(-80,-412));
        assert!(anchored_position(edge,offset).1+400<edge.y);
    }

    #[test] fn preview_avoids_pointer_and_negative_monitor_edges(){
        use super::{NativeRect,CursorPoint,preview_origin,bounded_window_origin};
        let area=NativeRect{left:-1920,top:0,right:0,bottom:1040};
        let p=CursorPoint{x:-10,y:1030};
        let (x,y)=preview_origin(p,640,400,area);
        assert!(x+640<p.x&&y+400<p.y);
        assert_eq!(bounded_window_origin(p,800,500,area),(-800,540));
        let p=CursorPoint{x:-1915,y:5};
        let (x,y)=preview_origin(p,640,400,area);assert!(x>p.x&&y>p.y);
    }

    #[test] fn tab_drop_slots_and_bounds(){
        use super::{DropGeometry,insert_index};
        let g:DropGeometry=serde_json::from_str(r#"{"zones":[{"left":8,"right":200,"top":4,"bottom":39,"append":false},{"left":300,"right":500,"top":4,"bottom":39,"append":true}],"tabs":[{"id":7,"left":8,"right":100},{"id":9,"left":100,"right":200}]}"#).unwrap();
        assert!(g.valid());assert_eq!(g.slot(20.,15.),Some(Some(7)));assert_eq!(g.slot(120.,15.),Some(Some(9)));
        assert_eq!(g.slot(180.,15.),Some(None));assert_eq!(g.slot(350.,15.),Some(None));
        assert_eq!(g.slot(250.,15.),None);assert_eq!(g.slot(20.,50.),None);
        assert_eq!(insert_index(&[7u64,9],Some(9),|v|*v),1);assert_eq!(insert_index(&[7u64,9],None,|v|*v),2);
    }

    #[test] fn moved_tab_routes_by_content_identity(){
        use super::{Msg,content_tab,active_after_remove};
        assert_eq!(content_tab(&Msg::Title(4294967297,"moved".into())),Some(4294967297));
        assert_eq!(content_tab(&Msg::DownloadStart(4294967297)),Some(4294967297));
        assert_eq!(content_tab(&Msg::Command("{}".into())),None);
        assert_eq!(active_after_remove(2,0,2),1);
        assert_eq!(active_after_remove(1,1,1),0);
        assert_eq!(active_after_remove(0,1,1),0);
    }

    #[test] fn multi_session_legacy_and_roundtrip(){
        let mut saved:Saved=serde_json::from_str(r#"{"tabs":[{"url":"https://example.com/","title":"old"}],"active":0}"#).unwrap();
        assert!(saved.windows.is_empty());
        saved.windows=vec![super::WindowSession{tabs:saved.tabs.clone(),active:0},super::WindowSession{tabs:vec![Entry{url:"https://example.org/".into(),title:"other".into()}],active:0}];
        let out:Saved=serde_json::from_slice(&serde_json::to_vec(&saved).unwrap()).unwrap();
        assert_eq!(out.windows.len(),2);assert_eq!(out.windows[1].tabs[0].url,"https://example.org/");
    }

    #[test] fn last_tab_close_policy(){assert!(super::is_last_close(1,Some(42),42));assert!(!super::is_last_close(2,Some(42),42));assert!(!super::is_last_close(1,Some(42),43));assert!(!super::is_last_close(0,None,42));}

    #[test] fn auth_domains_are_exact(){assert!(super::auth_url("https://claude.ai/login"));assert!(super::auth_url("https://accounts.google.com/"));assert!(!super::auth_url("https://claude.ai.evil.example/"));assert!(!super::auth_url("http://claude.ai/"));assert!(!super::auth_url("https://claude.ai@evil.example/"));}

    use super::*;
    #[test]
    fn session_writer_flushes_latest() {
        let dir=std::env::temp_dir().join(format!("hwigoat-session-test-{}",std::process::id()));
        fs::create_dir_all(&dir).unwrap();
        let path=dir.join("session.json");
        let (tx,worker)=start_writer(path.clone());
        let mut first=Saved::default();
        first.light=false;tx.send(first).unwrap();
        let mut last=Saved::default();last.light=true;tx.send(last).unwrap();
        drop(tx);worker.join().unwrap();
        let saved:Saved=serde_json::from_slice(&fs::read(&path).unwrap()).unwrap();
        assert!(saved.light);
        fs::remove_dir_all(dir).unwrap();
    }
    #[test]
    fn legacy_session_defaults() {
        let old:Saved=serde_json::from_str(r#"{"tabs":[],"bookmarks":[{"url":"https://example.com/","title":"Example"}],"light":true}"#).unwrap();
        assert!(old.memory_saver);assert!(!old.auto_release);assert_eq!(old.release_minutes,10);assert!(!old.native_frame);assert!(old.shortcuts.is_empty());assert_eq!(old.bookmarks.len(),1);assert!(old.light);
        let mut s=Saved::default();s.memory_saver=false;s.shortcuts.push(Entry{url:"https://example.com/".into(),title:"Example".into()});
        let restored:Saved=serde_json::from_str(&serde_json::to_string(&s).unwrap()).unwrap();assert!(!restored.memory_saver);assert_eq!(restored.shortcuts.len(),1);
    }
    #[test]
    fn public_beta_defaults_and_delay(){
        assert_eq!(release_delay(3),Duration::from_secs(180));
        assert_eq!(release_delay(30),Duration::from_secs(1800));
        assert_eq!(release_delay(0),Duration::from_secs(600));
        assert!(!Saved::default().auto_release);
    }
    #[test]
    fn urls() {
        assert!(allowed("https://example.com"));
        assert!(!allowed("javascript:alert(1)"));
        assert!(!allowed("file:///secret"));
        assert!(!allowed("https://a:b@example.com"));
        assert_eq!(address("example.com"), "https://example.com/");
        assert!(address("hello world").contains("hello+world"));
    }
    #[test]
    fn normalized_addresses() {
        assert_eq!(address("https://example.com"), "https://example.com/");
        assert_eq!(address("  EXAMPLE.COM  "), "https://example.com/");
        assert_eq!(address("http://example.com:80"), "http://example.com/");
        assert_eq!(address("example.com/path?q=1#part"), "https://example.com/path?q=1#part");
        assert_eq!(address("https://example.com/"), "https://example.com/");
    }
    #[test]
    fn search_and_scheme_safety() {
        for input in ["javascript:alert(1)", "file:///secret", "https://a:b@example.com", "hello world"] {
            let result = url::Url::parse(&address(input)).unwrap();
            assert_eq!(result.host_str(), Some("www.google.com"));
            assert_eq!(result.query_pairs().find(|(key, _)| key == "q").unwrap().1.as_ref(), input);
        }
    }
}
