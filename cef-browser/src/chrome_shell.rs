//! Trusted, embedded chrome. The ordinary LabClient never handles these messages.
use super::{Action, ContentDelegate, DownloadOperation, Entry, Section, Shared, State, TabId, chrome_bridge};
use cef::*;
use serde_json::{Value,json};
use std::{cell::{Cell,RefCell},rc::Weak};
use crate::{BLANK_TAB,typed_address,web_address};

pub(super) struct Chrome {
    pub view: BrowserView,
    panel: Panel,
    height: Shared<Cell<i32>>,
    section: Cell<&'static str>,
    drawer: Cell<i32>,
    recent: Cell<bool>,
    ready: Cell<bool>,
    rendered: Cell<bool>,
    focus_pending: Cell<bool>,
    loading_tab: Cell<Option<TabId>>,
    nav_epoch: Cell<u64>,
    last: RefCell<String>,
    closed: RefCell<Vec<Entry>>,
    syncing: Cell<bool>,
    notice: RefCell<String>,
}
impl Chrome {
    pub(super) fn install(state:&Shared<State>, window:&Window, layout:&BoxLayout)->Option<Self>{
        let height=Shared::new(Cell::new(88));
        let mut delegate=ChromePanel::new(height.clone());
        let panel=panel_create(Some(&mut delegate))?;
        panel.set_to_fill_layout();
        // A distinct in-memory request context, not a site or private-tab context.
        let mut context=request_context_create_context(Some(&RequestContextSettings::default()),None)?;
        if !chrome_bridge::register(&context){return None;}
        let mut role=chrome_bridge::designation()?;
        let mut client=ChromeClient::new(Shared::downgrade(state));
        let mut view_delegate=ContentDelegate::new();
        let view=browser_view_create(Some(&mut client),Some(&CefString::from(chrome_bridge::DOCUMENT)),Some(&BrowserSettings::default()),Some(&mut role),Some(&mut context),Some(&mut view_delegate))?;
        panel.add_child_view(Some(&mut View::from(&view)));
        let mut base=View::from(&panel);
        window.add_child_view(Some(&mut base));
        layout.set_flex_for_view(Some(&mut base),0);
        Some(Self{view,panel,height,section:Cell::new("appearance"),drawer:Cell::new(0),recent:Cell::new(false),ready:Cell::new(false),rendered:Cell::new(false),focus_pending:Cell::new(false),loading_tab:Cell::new(None),nav_epoch:Cell::new(0),last:RefCell::new(String::new()),closed:RefCell::default(),syncing:Cell::new(false),notice:RefCell::default()})
    }
    fn frame(&self)->Option<Frame>{
        let f=self.view.browser()?.main_frame()?;
        chrome_bridge::trusted(&f).then_some(f)
    }
    pub(super) fn owns(&self,b:&Browser,f:&Frame)->bool{
        self.view.browser().is_some_and(|own|own.identifier()==b.identifier())&&chrome_bridge::trusted(f)
    }
    fn js(&self,source:&str){
        if let Some(f)=self.frame(){f.execute_java_script(Some(&CefString::from(source)),None,0);}
    }
    pub(super) fn focus(&self){
        if !self.rendered.get(){self.focus_pending.set(true);return;}
        self.focus_pending.set(false);
        self.view.request_focus();
        if let Some(host)=self.view.browser().and_then(|b|b.host()){host.set_focus(1);}
        self.js("window.focusAddress?.()");
    }
    pub(super) fn begin_navigation(&self,state:&Shared<State>,url:url::Url){
        let Some(id)=state.active_tab() else{return;};
        let epoch=self.nav_epoch.get().wrapping_add(1);
        self.nav_epoch.set(epoch);
        self.loading_tab.set(Some(id));
        self.focus_pending.set(false);
        self.drawer.set(0);self.recent.set(false);
        state.panel.section.set(None);
        self.sync(state); // reveal the actual content BrowserView BEFORE loading
        let mut task=NavigateContent::new(Shared::downgrade(state),id,epoch,url.to_string(),0);
        if post_task(ThreadId::UI,Some(&mut task))==0{self.navigation_failed(state,id,epoch);}
    }
    fn navigation_failed(&self,state:&State,id:TabId,epoch:u64){
        if self.nav_epoch.get()!=epoch||self.loading_tab.get()!=Some(id){return;}
        self.loading_tab.set(None);
        self.notice.replace("페이지 엔진이 준비되지 않았습니다. 다시 시도하세요.".into());
        self.sync(state);
    }
    pub(super) fn committed(&self,id:TabId,blank:bool){
        if !blank&&self.loading_tab.get()==Some(id){self.loading_tab.set(None);}
    }
    pub(super) fn load_failed(&self,id:TabId){
        if self.loading_tab.get()==Some(id){self.loading_tab.set(None);}
    }
    fn attempt(&self,state:&Shared<State>,id:TabId,epoch:u64,url:&str,tries:u8){
        if self.nav_epoch.get()!=epoch||self.loading_tab.get()!=Some(id){return;}
        if state.active_tab()!=Some(id){self.loading_tab.set(None);self.sync(state);return;}
        let view=state.views.borrow().get(&id).cloned();
        if let Some(view)=view
            && let Some(browser)=view.browser()
            && let Some(frame)=browser.main_frame()
            && frame.is_valid()!=0
        {
            view.request_focus();
            if let Some(host)=browser.host(){host.set_focus(1);}
            frame.load_url(Some(&CefString::from(url)));
            return;
        }
        if tries<40 {
            let mut task=NavigateContent::new(Shared::downgrade(state),id,epoch,url.to_owned(),tries+1);
            if post_delayed_task(ThreadId::UI,Some(&mut task),50)!=0{return;}
        }
        self.navigation_failed(state,id,epoch);
    }
    pub(super) fn row(&self)->Panel{self.panel.clone()}
    pub(super) fn set_panel(&self,state:&State,section:Option<Section>){
        self.drawer.set(0);self.recent.set(false);
        self.section.set(match section{Some(Section::Downloads)=>"downloads",Some(Section::History)|Some(Section::Bookmarks)=>"library",_=>"appearance"});
        state.panel.section.set(section);
        self.sync(state);
        if section.is_some(){self.view.request_focus();}
    }
    fn show_page(&self,state:&State,page:&'static str,id:&str){
        self.drawer.set(0);self.recent.set(false);self.section.set(page);
        state.panel.section.set(Some(Section::Settings));
        self.sync(state);
        self.view.request_focus();
        self.js(&format!("window.focusSection?.({})",json!(id)));
    }
    pub(super) fn sync(&self,state:&State){
        if self.syncing.replace(true){return;}
        self.sync_inner(state);
        self.syncing.set(false);
    }
    fn sync_inner(&self,state:&State){
        let tabs=state.tabs.borrow();let captions=state.captions.borrow();let views=state.views.borrow();
        let active=tabs.active().unwrap_or(0);
        let private=state.policy_private(active);
        let raw=tabs.get(active).map(|t|t.url.as_str()).unwrap_or(BLANK_TAB);
        let blank=raw==BLANK_TAB&&self.loading_tab.get()!=Some(active);
        let profile=state.profile.borrow();
        let panel=state.panel.section.get().is_some();
        let full=state.manual_fullscreen.get()||state.page_fullscreen.get().is_some();
        let rows:Vec<Value>=tabs.iter().map(|(id,t)|{
            let host=views.get(&id).and_then(|v|v.browser()).and_then(|b|b.host());
            let muted=host.as_ref().is_some_and(|h|h.is_audio_muted()!=0);
            json!({"id":id,"title":captions.get(&id).map(String::as_str).unwrap_or_else(||if t.url.as_str()==BLANK_TAB{"새 탭"}else{t.url.host_str().unwrap_or("사이트")}),"url":t.url.as_str(),"private":state.policy_private(id),"sleep":!t.resident,"muted":muted,"playing":false,"audio_unsupported":host.is_none()})
        }).collect();
        let data=profile.as_ref().filter(|_|!private);
        let shortcuts=data.map(|p|p.saved.shortcuts.clone()).unwrap_or_default();
        let downloads=state.downloads.borrow();
        let dl:Vec<_>=if private||!(self.recent.get()||panel&&self.section.get()=="downloads"){vec![]}else{downloads.entries.iter().rev().map(|(&id,d)|{
            let status=match d.status{"Complete"=>"complete","Canceled"=>"cancelled","Interrupted"=>"interrupted","Paused"=>"paused",_=>"downloading"};
            json!({"id":id,"name":d.name,"status":status,"received":d.received,"total":d.total,"can_resume":d.paused})
        }).collect()};
        let count=if private{0}else{downloads.entries.values().filter(|d|d.active).count()};
        let h=88+if shortcuts.is_empty(){0}else{30}+if self.recent.get(){340}else{self.drawer.get()};
        let snap=json!({"tabs":rows,"active":active,"url":if raw==BLANK_TAB{""}else{raw},"blank":blank,"light":profile.as_ref().is_some_and(|p|p.saved.light),
            "native_frame":true,"panel":panel,"panel_page":self.section.get(),"private_active":private,"fullscreen":full,
            "download_preview":self.recent.get(),"bookmarked":data.is_some_and(|p|p.saved.bookmarks.iter().any(|e|e.url==raw)),
            "shortcuts":shortcuts,"bookmarks":data.filter(|_|panel&&self.section.get()=="library").map(|p|p.saved.bookmarks.clone()).unwrap_or_default(),"history":data.filter(|_|panel&&self.section.get()=="library").map(|p|p.saved.history.clone()).unwrap_or_default(),
            "downloads":dl,"download_count":count,"notice":self.notice.borrow().as_str(),"loaded":views.len(),"engine_groups":1,"low_count":0,
            "memory_saver":false,"auto_release":false,"auto_update":false,"upgrade":{"phase":"disabled"}});
        drop(downloads);drop(profile);drop(views);drop(captions);drop(tabs);
        if let (Some(window),Some(content))=(state.window.borrow().clone(),state.content.borrow().clone()){
            let chrome_full=(blank||panel)&&!full;
            let change=self.height.get()!=h||(content.is_visible()!=0)==chrome_full||(self.panel.is_visible()!=0)==full;
            self.height.set(h);
            if change{
                self.panel.set_visible(i32::from(!full));
                content.set_visible(i32::from(!chrome_full));
                if let Some(layout)=window.get_layout().and_then(|l|l.as_box_layout()){
                    layout.set_flex_for_view(Some(&mut View::from(&self.panel)),i32::from(chrome_full));
                    layout.set_flex_for_view(Some(&mut View::from(&content)),1);
                }
                self.panel.invalidate_layout();window.layout();
            }
        }
        if self.ready.get(){
            let s=snap.to_string();
            if self.last.borrow().as_str()!=s{
                self.last.replace(s.clone());
                self.js(&format!("window.renderState?.({s})"));
            }
        }
    }
    pub(super) fn remember(&self,e:Entry){
        let mut closed=self.closed.borrow_mut();
        if closed.len()==32{closed.remove(0);}
        closed.push(e);
    }
    fn message(&self,state:&Shared<State>,raw:&str){
        if raw.len()>32768{return;}
        let Ok(m)=serde_json::from_str::<Value>(raw) else{return;};
        let Some(action)=m.get("action").and_then(Value::as_str) else{return;};
        let value=m.get("value").and_then(Value::as_str).unwrap_or("");
        let id=m.get("id").and_then(Value::as_u64).unwrap_or(0);
        if value.len()>16384{return;}
        let active=state.active_tab().unwrap_or(0);
        let target=if id==0{active}else{id};
        match action{
            "ready"=>{self.ready.set(true);self.last.borrow_mut().clear();self.js("window.__hwigoatReadyAck=true;");},
            "ui_rendered" if self.ready.get()=>{
                if !self.rendered.replace(true){
                    eprintln!("HWIGOAT_CHROME_READY");
                    if let Some(w)=state.window.borrow().clone(){w.set_title(Some(&CefString::from("Hwigoat Rust 1.3.0 Beta 3 | CEF UI ready")));}
                }
                if self.focus_pending.get(){self.focus();}
            },
            "navigate"=>if let Some(url)=typed_address(value){self.notice.borrow_mut().clear();self.begin_navigation(state,url);},
            "open_url_tab"=>if let Some(url)=web_address(value){state.create_tab(url,state.policy_private(active));},
            "new"=>state.act(Action::Add),"private"=>state.act(Action::AddPrivate),
            "select"=>state.act(Action::Select(target)),"close"=>state.close_tab(target),
            "duplicate_tab"=>{let url=state.tabs.borrow().get(target).map(|t|t.url.clone());if let Some(url)=url{state.create_tab(url,state.policy_private(target));}},
            "restore" if !state.policy_private(active)=>{let item=self.closed.borrow_mut().pop();if let Some(e)=item.and_then(|e|web_address(&e.url)){state.create_tab(e,false);}},
            "reorder_tab"=>if let Ok(before)=value.parse::<u64>(){state.tabs.borrow_mut().move_before(target,(before!=0).then_some(before));state.persist_session();},
            "next_tab"|"previous_tab"|"tab_number"=>{
                let ids:Vec<_>=state.tabs.borrow().iter().map(|(id,_)|id).collect();
                if !ids.is_empty(){let i=ids.iter().position(|&id|id==active).unwrap_or(0);let next=match action{"next_tab"=>(i+1)%ids.len(),"previous_tab"=>(i+ids.len()-1)%ids.len(),_=>value.parse::<usize>().ok().and_then(|n|if n==9{Some(ids.len()-1)}else{n.checked_sub(1)}).unwrap_or(i)};if let Some(&id)=ids.get(next){state.select(id);}}
            },
            "back"=>state.act(Action::Back),"forward"=>state.act(Action::Forward),"reload"=>state.act(Action::Reload),"home"=>state.act(Action::Home),
            "focus_address"=>state.act(Action::FocusAddress),
            "fullscreen"=>if state.page_fullscreen.get().is_some(){state.act(Action::ExitPageFullscreen)}else{state.act(Action::BrowserFullscreen)},
            "open_video_engine"=>state.act(Action::Pip),
            "bookmark"=>state.act(Action::BookmarkActive),
            "theme"=>state.act(Action::ToggleTheme),
            "panel"=>state.act(Action::Panel(Section::Settings)),
            "panel_close"=>state.act(Action::ClosePanel),
            "open_tabs"=>self.show_page(state,"tabs","tabSearchSection"),
            "open_bookmarks"=>self.show_page(state,"library","bookmarkSection"),
            "open_history"=>self.show_page(state,"library","historySection"),
            "open_downloads"=>self.show_page(state,"downloads","downloadSection"),
            "panel_section"=>{if let Some(s)=["appearance","performance","tabs","library","downloads","shortcuts","keyboard","about"].into_iter().find(|s|*s==value){self.section.set(s);}},
            "download_preview"=>{self.drawer.set(0);self.recent.set(!self.recent.get());},
            "download_preview_close"=>self.recent.set(false),
            "mute_tab"=>if let Some(host)=state.views.borrow().get(&target).and_then(|v|v.browser()).and_then(|b|b.host()){host.set_audio_muted(i32::from(host.is_audio_muted()==0));},
            "zoom_in"|"zoom_out"|"zoom_reset"=>if let Some(host)=state.active_browser().and_then(|b|b.host()){let z=host.zoom_level();host.set_zoom_level(match action{"zoom_in"=>(z+0.5).min(5.0),"zoom_out"=>(z-0.5).max(-5.0),_=>0.0});},
            "delete_bookmark"|"delete_history"|"clear_history"|"delete_shortcut" if !state.policy_private(active)=>{
                if let Some(p)=state.profile.borrow_mut().as_mut(){
                    match action{"delete_bookmark"=>p.saved.bookmarks.retain(|e|e.url!=value),"delete_history"=>p.saved.history.retain(|e|e.url!=value),"clear_history"=>p.saved.history.clear(),_=>p.saved.shortcuts.retain(|e|e.url!=value)};
                    p.save();
                }
            },
            "add_shortcut"|"custom_shortcut" if !state.policy_private(active)=>{
                let item=if action=="add_shortcut"{state.active_entry()}else{serde_json::from_str::<Value>(value).ok().and_then(|v|Some(Entry{title:v.get("title")?.as_str()?.chars().filter(|c|!c.is_control()).take(180).collect(),url:v.get("url")?.as_str()?.to_owned()}))};
                if let Some(e)=item.filter(|e|super::beta_profile::durable_site(&e.url)){
                    if let Some(p)=state.profile.borrow_mut().as_mut(){if p.saved.shortcuts.len()<50&&!p.saved.shortcuts.iter().any(|s|s.url==e.url){p.saved.shortcuts.push(e);p.save();}}
                }
            },
            "download_pause"|"download_resume"|"download_cancel" if !state.policy_private(active)=>{
                if let Ok(id)=u32::try_from(id){let op=match action{"download_pause"=>DownloadOperation::Pause,"download_resume"=>DownloadOperation::Resume,_=>DownloadOperation::Cancel};state.act(Action::Download(id,op));}
            },
            "download_clear" if !state.policy_private(active)=>state.downloads.borrow_mut().clear_finished(),
            "suggest_height" if id==active=>{self.drawer.set(if value=="180"{180}else{0});},
            "suggest_query" if id==active&&!state.policy_private(active)=>{
                if let Ok(q)=serde_json::from_str::<Value>(value){
                    if let (Some(seq),Some(query))=(q.get("seq").and_then(Value::as_u64),q.get("query").and_then(Value::as_str)){
                        let p=state.profile.borrow();let rows=crate::omnibox::suggestions(query,p.as_ref().map(|p|(p.saved.bookmarks.as_slice(),p.saved.history.as_slice())));
                        let rows:Vec<_>=rows.into_iter().map(|r|{let completion=r.url.split_once("://").map_or(r.url.as_str(),|(_,x)|x);let completion=completion.strip_prefix("www.").unwrap_or(completion);let completion=if completion.to_lowercase().starts_with(&query.to_lowercase()){completion}else if r.url.to_lowercase().starts_with(&query.to_lowercase()){r.url.as_str()}else{""};json!({"title":r.title,"url":r.url,"completion":completion})}).collect();
                        self.js(&format!("window.renderSuggestions?.({seq},{active},{},{})",json!(query),json!(rows)));
                    }
                }
            },
            "window_close"=>if let Some(w)=state.window.borrow().clone(){w.close();},
            "window_minimize"=>if let Some(w)=state.window.borrow().clone(){w.minimize();},
            "window_maximize"=>if let Some(w)=state.window.borrow().clone(){if w.is_maximized()!=0{w.restore();}else{w.maximize();}},
            "detach_tab"=>{self.notice.replace("창 분리는 검증 전입니다. 탭을 유지했습니다.".into());},
            // No external process launch, updater, filesystem, arbitrary script, or network command.
            _=>{}
        }
        self.sync(state);
    }
}
wrap_panel_delegate! {
    struct ChromePanel { height:Shared<Cell<i32>> }
    impl ViewDelegate {fn preferred_size(&self,_view:Option<&mut View>)->Size{Size{width:1,height:self.height.get()}}}
    impl PanelDelegate {}
}
wrap_request_handler! {
    struct ChromeRequests {}
    impl RequestHandler {
        fn on_before_browse(&self,_b:Option<&mut Browser>,f:Option<&mut Frame>,r:Option<&mut Request>,_g:i32,_redirect:i32)->i32{
            i32::from(!f.is_some_and(|f|f.is_main()!=0)||!r.is_some_and(|r|CefString::from(&r.url()).to_string()==chrome_bridge::DOCUMENT))
        }
    }
}
wrap_life_span_handler! {
    struct ChromeNoPopups {}
    impl LifeSpanHandler {
        fn on_before_popup(&self,_browser:Option<&mut Browser>,_frame:Option<&mut Frame>,_popup_id:i32,_target_url:Option<&CefString>,_target_frame_name:Option<&CefString>,_target_disposition:WindowOpenDisposition,_user_gesture:i32,_popup_features:Option<&PopupFeatures>,_window_info:Option<&mut WindowInfo>,_client:Option<&mut Option<Client>>,_settings:Option<&mut BrowserSettings>,_extra_info:Option<&mut Option<DictionaryValue>>,_no_js:Option<&mut i32>)->i32{1}
    }
}
wrap_task! {
    struct NavigateContent {state:Weak<State>,id:TabId,epoch:u64,url:String,tries:u8}
    impl Task {
        fn execute(&self){if let Some(s)=self.state.upgrade(){let c=s.chrome.borrow().clone();if let Some(c)=c{c.attempt(&s,self.id,self.epoch,&self.url,self.tries);}}}
    }
}
wrap_task! {
    struct ChromeAction { state:Weak<State>, raw:String }
    impl Task {
        fn execute(&self){if let Some(s)=self.state.upgrade(){let chrome=s.chrome.borrow().clone();if let Some(c)=chrome{c.message(&s,&self.raw);}}}
    }
}
wrap_client! {
    struct ChromeClient { state:Weak<State> }
    impl Client {
        fn request_handler(&self)->Option<RequestHandler>{Some(ChromeRequests::new())}
        fn life_span_handler(&self)->Option<LifeSpanHandler>{Some(ChromeNoPopups::new())}
        fn on_process_message_received(&self,b:Option<&mut Browser>,f:Option<&mut Frame>,source:ProcessId,m:Option<&mut ProcessMessage>)->i32{
            let (Some(s),Some(b),Some(f),Some(m))=(self.state.upgrade(),b,f,m) else{return 0;};
            if source!=ProcessId::RENDERER||CefString::from(&m.name()).to_string()!=chrome_bridge::MESSAGE||!s.chrome.borrow().as_ref().is_some_and(|c|c.owns(b,f)){return 0;}
            let Some(args)=m.argument_list().filter(|a|a.size()==1) else{return 0;};
            let raw=CefString::from(&args.string(0)).to_string();
            if raw.len()>32768{return 0;}
            let mut task=ChromeAction::new(self.state.clone(),raw);
            post_task(ThreadId::UI,Some(&mut task))
        }
    }
}
