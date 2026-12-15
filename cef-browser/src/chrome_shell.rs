//! Trusted, embedded chrome. The ordinary LabClient never handles these messages.
use super::{Action, ContentDelegate, DownloadOperation, Entry, Section, Shared, State, TabId, chrome_bridge, native_caption::NativeCaption};
use cef::*;
use serde_json::{Value,json};
use std::{cell::{Cell,RefCell},rc::Weak};
use crate::{BLANK_TAB,typed_address,web_address};

#[path = "future_glass.rs"]
mod glass;
#[path = "stable_return.rs"]
mod stable_return;
#[path = "compat_media.rs"]
mod compat_media;

pub(super) struct Chrome {
    glass: glass::Glass,
    pub view: BrowserView,
    panel: Panel,
    caption: RefCell<Option<NativeCaption>>,
    height: Shared<Cell<i32>>,
    section: Cell<&'static str>,
    drawer: Cell<i32>,
    ready: Cell<bool>,
    rendered: Cell<bool>,
    focus_pending: Cell<bool>,
    diagnostic_tab_close_point: Cell<Option<(i32,i32)>>,
    loading_tab: Cell<Option<TabId>>,
    nav_epoch: Cell<u64>,
    last: RefCell<String>,
    syncing: Cell<bool>,
    notice: RefCell<String>,
}
impl Chrome {
    pub(super) fn install(state:&Shared<State>, window:&Window, layout:&BoxLayout)->Option<Self>{
        let height=Shared::new(Cell::new(88));
        let mut delegate=ChromePanel::new(height.clone());
        let panel=panel_create(Some(&mut delegate))?;
        panel.set_to_fill_layout();
        let light=state.profile.borrow().as_ref().is_some_and(|p|p.saved.light && !glass::enabled(p));
        let color=if light{0xFFDEE5F0}else{0xFF000000};
        panel.set_background_color(color);
        window.set_background_color(color);
        // A distinct in-memory request context, not a site or private-tab context.
        let mut context=request_context_create_context(Some(&RequestContextSettings::default()),None)?;
        ACTIVE_SHELL.with(|slot|slot.replace(Shared::downgrade(state)));
        chrome_bridge::trace("install: dedicated context created");
        let mut client=ChromeClient::new(Shared::downgrade(state));
        let mut view_delegate=ContentDelegate::new();
        let view=browser_view_create(Some(&mut client),Some(&CefString::from(chrome_bridge::DOCUMENT)),Some(&BrowserSettings{background_color:color,..Default::default()}),None,Some(&mut context),Some(&mut view_delegate))?;
        panel.add_child_view(Some(&mut View::from(&view)));
        let mut base=View::from(&panel);
        window.add_child_view(Some(&mut base));
        layout.set_flex_for_view(Some(&mut base),0);
        Some(Self{glass:glass::Glass::default(),view,panel,caption:RefCell::new(None),height,section:Cell::new("appearance"),drawer:Cell::new(0),ready:Cell::new(false),rendered:Cell::new(false),focus_pending:Cell::new(false),diagnostic_tab_close_point:Cell::new(None),loading_tab:Cell::new(None),nav_epoch:Cell::new(0),last:RefCell::new(String::new()),syncing:Cell::new(false),notice:RefCell::default()})
    }
    pub(super) fn install_caption(&self,state:&Shared<State>,window:&Window)->bool{
        let light=state.profile.borrow().as_ref().is_some_and(|p|p.saved.light && !glass::enabled(p));
        let Some(caption)=NativeCaption::install(state,window,light)else{return false;};
        self.caption.replace(Some(caption));
        true
    }
    fn frame(&self)->Option<Frame>{
        let f=self.view.browser()?.main_frame()?;
        chrome_bridge::trusted(&f).then_some(f)
    }
    fn owns_id(&self,id:i32)->bool{
        self.view.browser().is_some_and(|b|b.identifier()==id)&&self.frame().is_some()
    }
    fn js(&self,source:&str){
        if let Some(f)=self.frame(){f.execute_java_script(Some(&CefString::from(source)),None,0);}
    }
    pub(super) fn focus(&self){
        ACTIVE_SHELL.with(|slot|{if let Some(state)=slot.borrow().upgrade(){state.hide_recent();}});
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
        self.drawer.set(0);state.hide_recent();
        state.panel.section.set(None);
        // A cold tab has no page or history to restore. Set its first URL
        // on creation instead of committing about:blank then issuing LoadURL.
        // The actual address still comes from the normal main-frame callback.
        let cold=state.defer_empty_content(id);
        if !state.ensure_content_view_at(id,cold.then_some(&url)) {
            self.navigation_failed(state,id,epoch);
            return;
        }
        if let Some(view)=state.views.borrow().get(&id).cloned(){view.set_visible(1);}
        self.sync(state);
        if cold {
            if let Some(view)=state.views.borrow().get(&id).cloned(){view.request_focus();}
            return;
        }
        let mut task=NavigateContent::new(Shared::downgrade(state),id,epoch,url.to_string(),0);
        if post_task(ThreadId::UI,Some(&mut task))==0{self.navigation_failed(state,id,epoch);}
    }
    pub(super) fn show_save_failure(&self, state: &State) {
        self.notice.replace("세션을 저장하지 못했어요. 디스크 공간이나 폴더 권한을 확인하고 다시 닫아 주세요.".into());
        self.sync(state);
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
        self.drawer.set(0);state.hide_recent();
        self.section.set(match section{Some(Section::Downloads)=>"downloads",Some(Section::History)|Some(Section::Bookmarks)=>"library",_=>"appearance"});
        state.panel.section.set(section);
        self.sync(state);
        if section.is_some(){self.view.request_focus();}
    }
    fn show_page(&self,state:&State,page:&'static str,id:&str){
        self.drawer.set(0);state.hide_recent();self.section.set(page);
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
        let glass=profile.as_ref().is_some_and(glass::enabled);
        let panel=state.panel.section.get().is_some();
        let full=state.manual_fullscreen.get()||state.page_fullscreen.get().is_some();
        if panel || full || state.recent_tab.get()!=Some(active) { state.hide_recent(); }
        let visuals=state.visuals.borrow();
        let rows:Vec<Value>=tabs.iter().filter(|(id,_)|!state.detached.borrow().contains_key(id)).map(|(id,t)|{
            let host=views.get(&id).and_then(|v|v.browser()).and_then(|b|b.host());
            let muted=host.as_ref().is_some_and(|h|h.is_audio_muted()!=0);
            json!({"id":id,"title":captions.get(&id).map(String::as_str).unwrap_or_else(||if t.url.as_str()==BLANK_TAB{"새 탭"}else{t.url.host_str().unwrap_or("사이트")}),"url":t.url.as_str(),"private":state.policy_private(id),"sleep":!t.resident&&t.url.as_str()!=BLANK_TAB,"muted":muted,"playing":false,"audio_unsupported":host.is_none(),"favicon":visuals.get(id).map(|v|v.favicon.as_str()).unwrap_or(""),"workflow":visuals.get(id).map(|v|v.workflow).unwrap_or("")})
        }).collect();
        let data=profile.as_ref().filter(|_|!private);
        let shortcuts=data.map(|p|p.saved.shortcuts.as_slice()).unwrap_or_default();
        let downloads=state.downloads.borrow();
        let dl:Vec<_>=if private||!(panel&&self.section.get()=="downloads"){vec![]}else{downloads.entries.iter().rev().map(|(&id,d)|{
            let status=match d.status{"Complete"=>"complete","Canceled"=>"cancelled","Interrupted"=>"interrupted","Paused"=>"paused",_=>"downloading"};
            json!({"id":id,"name":d.name,"status":status,"received":d.received,"total":d.total,"can_resume":d.supports(DownloadOperation::Resume),"can_reveal":d.completed_path.is_some()})
        }).collect()};
        let count=if private{0}else{downloads.entries.values().filter(|d|d.active).count()};
        let h=88+if shortcuts.is_empty(){0}else{30}+self.drawer.get();
        let mut snap=json!({"active":active,"url":if raw==BLANK_TAB{""}else{raw},"blank":blank,"light":profile.as_ref().is_some_and(|p|p.saved.light),
            "native_frame":false,"maximized":state.window.borrow().as_ref().is_some_and(|w|w.is_maximized()!=0),"panel":panel,"panel_page":self.section.get(),"private_active":private,"fullscreen":full,
            "download_preview":state.recent_tab.get().is_some(),"native_download_preview":true,"bookmarked":data.is_some_and(|p|p.saved.bookmarks.iter().any(|e|e.url==raw)),
            "shortcuts":shortcuts,"bookmarks":data.filter(|_|panel&&self.section.get()=="library").map(|p|p.saved.bookmarks.as_slice()).unwrap_or_default(),"history":data.filter(|_|panel&&self.section.get()=="library").map(|p|p.saved.history.as_slice()).unwrap_or_default(),
            "download_count":count,"notice":self.notice.borrow().as_str(),"loaded":views.len(),"engine_groups":1,"low_count":0,
            "memory_saver":false,"auto_release":false,"auto_update":false,"upgrade":{"phase":"disabled"}});
        // Move the already-built values into the snapshot. json! would
        // deep-copy every favicon, title, address and download name here.
        snap["tabs"]=Value::Array(rows);
        snap["downloads"]=Value::Array(dl);
        if panel && !private && !full && tabs.get(active).is_some_and(|t|compat_media::allowed(&t.url)){
            snap["media_available"]=json!(true);
        }
        if panel && !private && !full && stable_return::updates(){
            snap["beta_updates"]=json!(true);
        }
        if panel && !private && !full && stable_return::available(){
            snap["return_available"]=json!(true);
        }
        if glass {
            snap["future_glass"]=json!(true);
            snap["light"]=json!(false);
        }
        drop(downloads);drop(visuals);drop(profile);drop(views);drop(captions);drop(tabs);
        // Reading the work directory on every title, favicon, audio and
        // download update is unnecessary. Only the visible panel consumes it.
        if panel && !private && !full {
            snap["work_status"]=json!(state.work_status());
            snap["work_names"]=json!(state.work_names());
        }
        let window=state.window.borrow().clone();
        let content=state.content.borrow().clone();
        if let (Some(window),Some(content))=(window,content){
            let light=snap["light"].as_bool()==Some(true);
            let color=if light{0xFFDEE5F0}else{0xFF000000};
            if self.panel.background_color()!=color{self.panel.set_background_color(color);}
            if window.background_color()!=color{window.set_background_color(color);}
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
            if let Some(caption)=self.caption.borrow().as_ref(){caption.sync(&window,light,full);}
            state.refresh_recent();
            snap["download_preview"]=json!(state.recent_tab.get().is_some());
        }
        if self.ready.get(){
            self.prepare_glass(state,glass,&mut snap);
            let s=snap.to_string();
            if self.last.borrow().as_str()!=s{
                self.js(&format!("window.renderState?.({s})"));
                self.last.replace(s);
            }
        }
    }
    fn message(&self,state:&Shared<State>,raw:&str){
        if raw.len()>32768{return;}
        let Ok(m)=serde_json::from_str::<Value>(raw) else{return;};
        let Some(action)=m.get("action").and_then(Value::as_str) else{return;};
        let value=m.get("value").and_then(Value::as_str).unwrap_or("");
        let id=m.get("id").and_then(Value::as_u64).unwrap_or(0);
        if value.len()>16384{return;}
        let active=state.active_tab().unwrap_or(0);
        if action.starts_with("files_"){
            self.file_action(state,action,value,id);
            return;
        }
        let target=if id==0{active}else{id};
        match action{
            "pb_observe" if std::env::var_os("HWIGOAT_PB_UI_PROBE").is_some()=>{
                // Fixed event names and numeric hit points, never paths or text from the web.
                if let Some((name,point))=value.split_once(':')
                    && ["settings","on","off","glass","picker","folder","child","private","plain","image","failed","closed","home","media","restore","check","pip"].contains(&name)
                    && let Some((x,y))=point.split_once(',')
                    && let (Ok(x),Ok(y))=(x.parse::<i32>(),y.parse::<i32>()) {
                    let mut p=Point{x,y};
                    if self.view.convert_point_to_window(Some(&mut p))!=0{
                        chrome_bridge::trace(&format!("PB {name} {} {}",p.x,p.y));
                    }
                }
            },
            "open_work"=>{state.open_work(value);},
            "ready"=>{self.glass.reset();chrome_bridge::trace("command: ready");self.ready.set(true);self.last.borrow_mut().clear();},
            "ui_rendered" if self.ready.get()=>{
                self.js("window.__hwigoatReadyAck=true;");
                if !self.rendered.replace(true){
                    chrome_bridge::trace("command: ui_rendered");
                    if std::env::var_os("HWIGOAT_PB_UI_PROBE").is_some(){
                        self.js(include_str!("../tools/public-beta/probe.js"));
                    }
                    if std::env::var_os("HWIGOAT_TEST_TAB_CLOSE_POINT").is_some(){
                        // Report just the rendered control position; the driver must
                        // still click it through real OS input.
                        self.js(r#"(()=>{
                            const tabs=document.getElementById('tabs');
                            const emit=()=>requestAnimationFrame(()=>{
                                const b=tabs.querySelector('.tab .close');
                                if(!b)return;
                                const r=b.getBoundingClientRect();
                                if(r.width===0||r.height===0)return;
                                const value=[Math.round(r.x+r.width/2),Math.round(r.y+r.height/2)].join(',');
                                send('diagnostic_tab_close_point',value);
                            });
                            new ResizeObserver(emit).observe(tabs);
                            window.addEventListener('resize',emit);
                            tabs.addEventListener('pointerover',e=>{
                                if(e.target.closest('.tab .close'))send('diagnostic_tab_close_hover');
                            });
                            emit();
                        })()"#);
                    }
                    if std::env::var_os("HWIGOAT_TEST_RECENT_OVERLAY").is_some(){
                        self.js(r#"(()=>{
                            const button=document.getElementById('downloadButton');
                            // Re-entering this native surface can coalesce pointerenter.
                            // Require an actual trusted pointer over the same control.
                            const hovered=e=>{
                              if(e.isTrusted && button.contains(document.elementFromPoint(e.clientX,e.clientY)))
                                send('test_download_hover');
                            };
                            button?.addEventListener('pointerenter',hovered);
                            button?.addEventListener('pointermove',hovered);
                            const emit=()=>{const r=button?.getBoundingClientRect();
                              if(r) send('test_download_point',Math.round(r.x+r.width/2)+','+Math.round(r.y+r.height/2));
                            }; window.addEventListener('resize',emit);emit();
                        })()"#);
                    }
                    if let Some(w)=state.window.borrow().clone(){w.set_title(Some(&CefString::from("Hwigoat The Next 1.3.1 | Public Beta")));}
                }
                if self.focus_pending.get(){self.focus();}
            },
            "navigate"=>if let Some(url)=typed_address(value){chrome_bridge::trace("command: navigate");self.notice.borrow_mut().clear();self.begin_navigation(state,url);},
            "open_url_tab"=>if let Some(url)=web_address(value){state.create_tab(url,state.policy_private(active));},
            "new"=>state.act(Action::Add),"private"=>state.act(Action::AddPrivate),
            "select"=>state.act(Action::Select(target)),
            "close"=>{chrome_bridge::trace("command: close tab");state.close_tab(target);},
            "diagnostic_tab_close_point" if std::env::var_os("HWIGOAT_TEST_TAB_CLOSE_POINT").is_some()=>{
                if let Some((x,y))=value.split_once(',')
                    && let (Ok(x),Ok(y))=(x.parse::<i32>(),y.parse::<i32>())
                    && (0..self.view.size().width).contains(&x)
                    && (0..40).contains(&y)
                {
                    let mut point=Point{x,y};
                    // Keep this window-relative. The Windows driver maps
                    // it with the real HWND only when it is ready to click.
                    if self.view.convert_point_to_window(Some(&mut point))!=0{
                        if self.diagnostic_tab_close_point.replace(Some((point.x,point.y)))!=Some((point.x,point.y)){
                            chrome_bridge::trace(&format!("tab-close-window-dip: x={} y={}",point.x,point.y));
                        }
                    }
                }
            },
            "diagnostic_tab_close_hover" if std::env::var_os("HWIGOAT_TEST_TAB_CLOSE_POINT").is_some()=>{
                chrome_bridge::trace("tab-close-point: hovered");
            },
            "duplicate_tab"=>{let url=state.tabs.borrow().get(target).map(|t|t.url.clone());if let Some(url)=url{state.create_tab(url,state.policy_private(target));}},
            "restore"=>state.act(Action::RestoreClosed),
            "reorder_tab"=>if let Ok(before)=value.parse::<u64>(){state.tabs.borrow_mut().move_before(target,(before!=0).then_some(before));state.persist_session();},
            "next_tab"|"previous_tab"|"tab_number"=>{
                let ids:Vec<_>=state.tabs.borrow().iter().map(|(id,_)|id).collect();
                if !ids.is_empty(){let i=ids.iter().position(|&id|id==active).unwrap_or(0);let next=match action{"next_tab"=>(i+1)%ids.len(),"previous_tab"=>(i+ids.len()-1)%ids.len(),_=>value.parse::<usize>().ok().and_then(|n|if n==9{Some(ids.len()-1)}else{n.checked_sub(1)}).unwrap_or(i)};if let Some(&id)=ids.get(next){state.select(id);}}
            },
            "back" if self.files_open()=>self.js("window.hwGlass?.files?.back()"),
            "back"=>state.act(Action::Back),"forward"=>state.act(Action::Forward),"reload"=>state.act(Action::Reload),"home"=>state.act(Action::Home),
            "focus_address"=>state.act(Action::FocusAddress),
            "fullscreen"=>if state.page_fullscreen.get().is_some(){state.act(Action::ExitPageFullscreen)}else{state.act(Action::BrowserFullscreen)},
            "open_video_engine"=>state.act(Action::Pip),
            "bookmark"=>state.act(Action::BookmarkActive),
            "compat_media" if id==active && active!=0 && value.is_empty() && self.rendered.get()
                && !state.policy_private(active) && state.panel.section.get().is_some() => {
                    let ok=state.tabs.borrow().get(active).is_some_and(|t|compat_media::open(&t.url).is_ok());
                    self.notice.replace(if ok{"별도 호환 창에서 재생하세요."}else{"호환 창을 열 수 없습니다."}.into());
                },
            "check_beta" if active!=0 && id==active && value.is_empty()
                && !state.policy_private(active) && state.panel.section.get().is_some()
                && self.rendered.get() && stable_return::updates() => {
                    let msg=if !state.main_close_allowed(){"진행 중인 다운로드와 분리한 창을 먼저 확인하세요."}
                        else if stable_return::check(){"공개 베타 업데이트를 확인합니다."}
                        else {"베타 실행기를 다시 시작하세요."};
                    self.notice.replace(msg.into());
                },
            "return_stable" if active!=0 && id==active && value.is_empty()
                && !state.policy_private(active) && state.panel.section.get().is_some()
                && self.rendered.get() && stable_return::available() => {
                    let msg=if !state.main_close_allowed() {
                        "진행 중인 다운로드를 마치고 분리한 탭을 합쳐 주세요."
                    } else if stable_return::request() {
                        "Windows 확인 창에서 복귀 여부를 선택하세요."
                    } else {
                        "브라우저를 닫고 시작 메뉴에서 1.2.6 복귀를 실행하세요."
                    };
                    self.notice.replace(msg.into());
                },
            "future_glass" if !state.policy_private(active) && state.panel.section.get().is_some()=>self.toggle_glass(state),
            "theme" if self.glass.enabled() && !state.policy_private(active)=>self.toggle_glass(state),
            "theme" if !self.glass.enabled()=>state.act(Action::ToggleTheme),
            "panel"=>state.act(Action::Panel(Section::Settings)),
            "panel_close"=>state.act(Action::ClosePanel),
            "open_tabs"=>self.show_page(state,"tabs","tabSearchSection"),
            "open_bookmarks"=>self.show_page(state,"library","bookmarkSection"),
            "open_history"=>self.show_page(state,"library","historySection"),
            "open_downloads"=>self.show_page(state,"downloads","downloadSection"),
            "panel_section"=>{if let Some(s)=["appearance","performance","tabs","library","downloads","shortcuts","keyboard","about"].into_iter().find(|s|*s==value){self.section.set(s);}},
            "test_download_hover" if std::env::var_os("HWIGOAT_TEST_RECENT_OVERLAY").is_some()=>{
                chrome_bridge::trace("recent-test: hovered");
            },
            "test_download_point" if std::env::var_os("HWIGOAT_TEST_RECENT_OVERLAY").is_some()=>{
                if let Some((x,y))=value.split_once(',') && let (Ok(x),Ok(y))=(x.parse::<i32>(),y.parse::<i32>()){
                    let mut p=Point{x,y};
                    if self.view.convert_point_to_window(Some(&mut p))!=0 {
                        chrome_bridge::trace(&format!("recent-test: x={} y={}",p.x,p.y));
                    }
                }
            },
            "download_preview"=>{self.drawer.set(0);state.toggle_recent();},
            "download_preview_close"=>{state.hide_recent();},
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
            "download_reveal" if !state.policy_private(active) => {
                let downloaded = u32::try_from(id).ok().and_then(|id| {
                    state.downloads.borrow().entries.get(&id)?.completed_path.clone()
                });
                if let Some(path) = downloaded {
                    if super::beta_downloads::reveal_completed_download(&path).is_err() {
                        self.notice.replace("다운로드 폴더를 열 수 없습니다.".into());
                    }
                }
            },
            "download_clear" if !state.policy_private(active)=>state.downloads.borrow_mut().clear_finished(),
            "suggest_height" if id==active=>{self.drawer.set(if value=="180"{180}else{0});},
            "suggest_query" if id==active&&!state.policy_private(active)=>{
                if let Ok(q)=serde_json::from_str::<Value>(value){
                    if let (Some(seq),Some(query))=(q.get("seq").and_then(Value::as_u64),q.get("query").and_then(Value::as_str)){
                        let p=state.profile.borrow();let rows=crate::omnibox::suggestions(query,p.as_ref().map(|p|(p.saved.bookmarks.as_slice(),p.saved.history.as_slice())));
                        let rows:Vec<_>=rows.into_iter().map(|r|json!({"title":r.title,"url":r.url,"completion":r.completion})).collect();
                        self.js(&format!("window.renderSuggestions?.({seq},{active},{},{})",json!(query),json!(rows)));
                    }
                }
            },
            "window_close"=>{
                chrome_bridge::trace("window: close requested");
                let window=state.window.borrow().clone();
                if let Some(w)=window{w.close();}
                return;
            },
            "window_minimize"=>{
                chrome_bridge::trace("window: minimize requested");
                let window=state.window.borrow().clone();
                if let Some(w)=window{w.minimize();}
            },
            "window_maximize"=>{
                // Release RefCell borrows before calling CEF. Native window
                // transitions can synchronously invoke window-delegate callbacks.
                let window=state.window.borrow().clone();
                if let Some(w)=window{
                    let maximized=w.is_maximized()!=0;
                    chrome_bridge::trace(if maximized{"window: restore requested"}else{"window: maximize requested"});
                    if maximized{w.restore();}else{w.maximize();}
                    chrome_bridge::trace(&format!("window: immediate maximized={}",w.is_maximized()));
                }
            },
            "detach_tab"=>{if state.detach_tab(target){self.notice.borrow_mut().clear();}else{self.notice.replace("현재 탭은 분리할 수 없습니다. 기존 탭을 유지했습니다.".into());}},
            // No external process launch, updater, arbitrary path, script, or network command.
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
// This weak reference is accessed only on CEF's browser UI thread.
// The I/O handler passes immutable integers and strings to a UI task.
thread_local! {
    static ACTIVE_SHELL:RefCell<Weak<State>>=RefCell::new(Weak::new());
}
wrap_request_handler! {
    struct ChromeRequests {}
    impl RequestHandler {
        fn on_before_browse(&self,_b:Option<&mut Browser>,f:Option<&mut Frame>,r:Option<&mut Request>,_g:i32,_redirect:i32)->i32{
            let allowed=f.is_some_and(|f|f.is_main()!=0)&&r.is_some_and(|r|CefString::from(&r.url()).to_string()==chrome_bridge::DOCUMENT);
            chrome_bridge::trace(if allowed{"browse: allowed document"}else{"browse: denied"});
            i32::from(!allowed)
        }
        fn resource_request_handler(&self,b:Option<&mut Browser>,f:Option<&mut Frame>,r:Option<&mut Request>,navigation:i32,download:i32,initiator:Option<&CefString>,disable_default:Option<&mut i32>)->Option<ResourceRequestHandler>{
            // All chrome requests fail closed; no network fallback.
            if let Some(disable)=disable_default{*disable=1;}
            let browser_id=b.map(|b|b.identifier()).unwrap_or(-1);
            let main=f.is_some_and(|f|f.is_main()!=0);
            let address=r.as_ref().map(|r|CefString::from(&r.url()).to_string()).unwrap_or_default();
            let method=r.as_ref().map(|r|CefString::from(&r.method()).to_string()).unwrap_or_default();
            let from=initiator.map(ToString::to_string).unwrap_or_default();
            let document=navigation!=0&&download==0&&address==chrome_bridge::DOCUMENT&&method=="GET";
            let command=main&&browser_id>=0&&navigation==0&&download==0&&method=="GET"&&(from==chrome_bridge::ORIGIN||from==format!("{}/",chrome_bridge::ORIGIN));
            let image=command && address==glass::LANDSCAPE;
            let raw=if command && !image{chrome_bridge::decode_command(&address)}else{None};
            // The dedicated client is the only authority to serve the document.
            // The initial navigation may not yet have an associated frame.
            if document{chrome_bridge::trace("request: embedded document");}
            else if !image && raw.is_none(){chrome_bridge::trace("request: denied");}
            Some(ChromeResources::new(browser_id,document,raw,image))
        }
    }
}
wrap_resource_request_handler! {
    struct ChromeResources { browser_id:i32,document:bool,raw:Option<String>,image:bool }
    impl ResourceRequestHandler {
        // cef-rs defaults this callback to RV_CANCEL, unlike the CEF C++
        // default. Explicitly continue ONLY requests admitted by ChromeRequests.
        // The default network loader remains disabled in all cases.
        fn on_before_resource_load(&self,_b:Option<&mut Browser>,_f:Option<&mut Frame>,_r:Option<&mut Request>,_callback:Option<&mut Callback>)->ReturnValue{
            if self.document||self.image||self.raw.is_some(){
                if self.document{chrome_bridge::trace("resource: admitted document");}
                ReturnValue::CONTINUE
            }else{
                chrome_bridge::trace("resource: canceled untrusted request");
                ReturnValue::CANCEL
            }
        }
        fn resource_handler(&self,_b:Option<&mut Browser>,_f:Option<&mut Frame>,_r:Option<&mut Request>)->Option<ResourceHandler>{
            if self.document{
                let handler=chrome_bridge::document_response();
                chrome_bridge::trace(if handler.is_some(){"resource: document response created"}else{"resource: document response creation failed"});
                return handler;
            }
            if self.image {return glass::landscape();}
            if let Some(raw)=self.raw.as_ref(){
                if let Some(ack)=chrome_bridge::command_ack(){
                    let mut task=ChromeAction::new(self.browser_id,raw.clone());
                    if post_task(ThreadId::UI,Some(&mut task))!=0{return Some(ack);}
                }
            }
            chrome_bridge::status(403)
        }
        fn on_resource_load_complete(&self,_b:Option<&mut Browser>,_f:Option<&mut Frame>,_r:Option<&mut Request>,response:Option<&mut Response>,status:UrlrequestStatus,received:i64){
            if self.document||status!=UrlrequestStatus::SUCCESS{
                let code=response.map(|r|r.status()).unwrap_or(0);
                chrome_bridge::trace(&format!("resource: completed status={status:?} http={code} bytes={received}"));
            }
        }
    }
}
#[cfg(test)]
mod resource_tests{
    use super::*;
    #[test]
    fn recovery_at_capacity_keeps_the_last_closed_tab() {
        let entry = |url: &str| Entry { url: url.into(), title: String::new() };
        let mut closed = vec![entry("https://example.org/first"), entry("https://example.org/last")];
        assert!(super::super::take_closed_url(&mut closed, super::super::MAX_TABS).is_none());
        assert_eq!(closed.len(), 2);
        assert_eq!(super::super::take_closed_url(&mut closed, super::super::MAX_TABS - 1).unwrap().path(), "/last");
        assert_eq!(super::super::take_closed_url(&mut closed, 1).unwrap().path(), "/first");
        assert!(super::super::take_closed_url(&mut closed, 1).is_none());
    }
    #[test]
    fn title_drag_regions_preserve_exclusions_and_never_cover_caption_buttons(){
        let r=|x,y,width,height,draggable|DraggableRegion{bounds:Rect{x,y,width,height},draggable};
        let safe=clip_chrome_drag_regions(&[r(200,0,800,45,1),r(210,5,60,25,0),r(900,0,40,35,1),r(0,50,100,30,1)],1000);
        assert_eq!(safe.len(),2);
        assert_eq!(safe[0].bounds.x,200);
        assert_eq!(safe[0].bounds.width,662);
        assert_eq!(safe[0].bounds.height,40);
        assert_eq!(safe[1].draggable,0);
        assert!(safe.iter().all(|r|r.bounds.x+r.bounds.width<=862));
        assert!(clip_chrome_drag_regions(&[r(0,0,100,40,1)],100).is_empty());
    }
    #[test]
    fn admitted_chrome_requests_continue_and_unknown_requests_fail_closed(){
        // Exercise the actual generated CEF handler callback, not a mock policy.
        let document=ChromeResources::new(-1,true,None,false);
        assert_eq!(document.on_before_resource_load(None,None,None,None),ReturnValue::CONTINUE);
        let command=ChromeResources::new(1,false,Some(r#"{"action":"ready","value":"","id":0}"#.into()),false);
        assert_eq!(command.on_before_resource_load(None,None,None,None),ReturnValue::CONTINUE);
        let denied=ChromeResources::new(1,false,None,false);
        assert_eq!(denied.on_before_resource_load(None,None,None,None),ReturnValue::CANCEL);
    }
}
wrap_load_handler! {
    struct ChromeLoads {}
    impl LoadHandler{
        fn on_load_end(&self,_b:Option<&mut Browser>,f:Option<&mut Frame>,status:i32){
            if f.is_some_and(|f|f.is_main()!=0){chrome_bridge::trace(&format!("load: document status {status}"));}
        }
        fn on_load_error(&self,_b:Option<&mut Browser>,f:Option<&mut Frame>,code:Errorcode,_text:Option<&CefString>,_url:Option<&CefString>){
            if f.is_some_and(|f|f.is_main()!=0){chrome_bridge::trace(&format!("load: main-frame error {code:?}"));}
        }
    }
}
wrap_display_handler! {
    struct ChromeConsole {}
    impl DisplayHandler{
        fn on_console_message(&self,_b:Option<&mut Browser>,_level:LogSeverity,message:Option<&CefString>,_source:Option<&CefString>,line:i32)->i32{
            // Only the test's bundled UI, using synthetic profile/site data.
            if let Some(message)=message{
                let detail:String=message.to_string().chars().filter(|c|!c.is_control()).take(240).collect();
                chrome_bridge::trace(&format!("console:{line}: {detail}"));
            }
            0
        }
    }
}
// Clip draggable and non-draggable rectangles to the title row and the
// space BEFORE the reserved 3 x 46-DIP caption controls. Preserve exclusions.
fn clip_chrome_drag_regions(regions:&[DraggableRegion],width:i32)->Vec<DraggableRegion>{
    let end=width.saturating_sub(138).max(0);
    regions.iter().filter_map(|r|{
        let q=&r.bounds;
        if q.width<=0||q.height<=0{return None;}
        let x=q.x.max(0).min(end);
        let y=q.y.max(0).min(40);
        let right=q.x.saturating_add(q.width).max(0).min(end);
        let bottom=q.y.saturating_add(q.height).max(0).min(40);
        if right<=x||bottom<=y{return None;}
        Some(DraggableRegion{bounds:Rect{x,y,width:right-x,height:bottom-y},draggable:i32::from(r.draggable!=0)})
    }).collect()
}
// Native CEF drag regions are only accepted from the dedicated chrome view.
// Site content never receives this handler and cannot move the outer window.
wrap_drag_handler! {
    struct ChromeDrag { state:Weak<State> }
    impl DragHandler {
        fn on_draggable_regions_changed(&self,b:Option<&mut Browser>,f:Option<&mut Frame>,regions:Option<&[DraggableRegion]>){
            let (Some(s),Some(b),Some(f))=(self.state.upgrade(),b,f) else{return;};
            if !chrome_bridge::trusted(f){return;}
            let chrome=s.chrome.borrow().clone();
            let Some(chrome)=chrome.filter(|c|c.owns_id(b.identifier()))else{return;};
            let Some(window)=s.window.borrow().clone() else{return;};
            if s.manual_fullscreen.get()||s.page_fullscreen.get().is_some(){
                window.set_draggable_regions(Some(&[]));
                return;
            }
            let mut origin=Point{x:0,y:0};
            if chrome.view.convert_point_to_window(Some(&mut origin))==0{
                window.set_draggable_regions(Some(&[]));return;
            }
            let mut safe=clip_chrome_drag_regions(regions.unwrap_or_default(),chrome.view.size().width);
            for region in &mut safe{
                region.bounds.x=region.bounds.x.saturating_add(origin.x);
                region.bounds.y=region.bounds.y.saturating_add(origin.y);
            }
            window.set_draggable_regions(Some(&safe));
            if safe.iter().any(|r|r.draggable!=0){chrome_bridge::trace("window: native drag region ready");}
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
    struct ChromeAction { browser_id:i32,raw:String }
    impl Task {
        fn execute(&self){
            let s=ACTIVE_SHELL.with(|slot|slot.borrow().upgrade());
            if let Some(s)=s{
                let chrome=s.chrome.borrow().clone();
                if let Some(c)=chrome.filter(|c|c.owns_id(self.browser_id)){
                    c.message(&s,&self.raw);
                }else{
                    chrome_bridge::trace("command: rejected browser or frame identity");
                }
            }
        }
    }
}
wrap_client! {
    struct ChromeClient { state:Weak<State> }
    impl Client {
        fn request_handler(&self)->Option<RequestHandler>{Some(ChromeRequests::new())}
        fn life_span_handler(&self)->Option<LifeSpanHandler>{Some(ChromeNoPopups::new())}
        fn load_handler(&self)->Option<LoadHandler>{Some(ChromeLoads::new())}
        fn display_handler(&self)->Option<DisplayHandler>{Some(ChromeConsole::new())}
        fn drag_handler(&self)->Option<DragHandler>{Some(ChromeDrag::new(self.state.clone()))}
    }
}
