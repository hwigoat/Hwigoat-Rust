#[path = "chrome_bridge.rs"]
mod chrome_bridge;
#[path = "chrome_shell.rs"]
mod chrome_shell;
#[path = "native_caption.rs"]
mod native_caption;
#[path = "recent_downloads.rs"]
mod recent_downloads;
#[path = "tab_visual.rs"]
mod tab_visual;
#[path = "beta_downloads.rs"]
mod beta_downloads;
#[path = "beta_panel.rs"]
mod beta_panel;
#[path = "beta_profile.rs"]
mod beta_profile;
#[path = "beta_update.rs"]
mod beta_update;
#[path = "omnibox_view.rs"]
mod omnibox_view;
use crate::{
    BLANK_TAB, Pressure, TabId, Tabs, content_address, launch::Launch, metrics::Ledger, pip,
    typed_address, web_address,
};
use beta_downloads::{Downloads, Operation as DownloadOperation, SiteDownloads};
use beta_panel::{NativePanel, Section};
use beta_profile::Profile;
use beta_update::UpdateController;
use cef::*;
use hwigoat_browser_core::profile::{Entry, WindowSession};
use std::{
    cell::{Cell, RefCell},
    collections::BTreeMap,
    fs::{File, OpenOptions},
    io::Write,
    path::{Path, PathBuf},
    rc::Rc as Shared,
    time::Instant,
};

// Match the 1.2.4 logical capacity. Restored tabs acquire a CEF view
// only when selected, independently of this metadata limit.
const MAX_TABS: usize = 80;
// Runtime-only identities; never serialize these into the shared profile Entry.
#[derive(Clone, Copy, PartialEq, Eq)]
struct ClosedTabId(u64);

#[derive(Default)]
struct ClosedTabs {
    next_id: u64,
    entries: Vec<(ClosedTabId, Entry)>,
}

impl ClosedTabs {
    fn push(&mut self, entry: Entry) {
        let Some(next) = self.next_id.checked_add(1) else { return; };
        self.next_id = next;
        if self.entries.len() == 32 { self.entries.remove(0); }
        self.entries.push((ClosedTabId(next), entry));
    }

    fn peek_latest(&self, open_count: usize) -> Option<(ClosedTabId, url::Url)> {
        if open_count >= MAX_TABS { return None; }
        let (id, entry) = self.entries.last()?;
        if !beta_profile::durable_site(&entry.url) { return None; }
        Some((*id, web_address(&entry.url)?))
    }

    fn consume(&mut self, id: ClosedTabId) -> Option<Entry> {
        let index = self.entries.iter().position(|(key, _)| *key == id)?;
        Some(self.entries.remove(index).1)
    }
}

// Preserve the existing immediate-consumption behavior until restore is transactional.
fn take_closed_url(closed: &mut ClosedTabs, open_count: usize) -> Option<url::Url> {
    let (id, url) = closed.peek_latest(open_count)?;
    closed.consume(id)?;
    Some(url)
}

const TITLE: &str = "Hwigoat Rust 1.3.0 | CEF";

#[derive(Clone, Copy)]
enum Action {
    Add,
    RestoreClosed,
    DuplicateNativeTab,
    OpenNativeTabs,
    SelectNativeSearch(TabId, bool),
    RestoreNativeClosed(ClosedTabId),
    OpenWork(usize),
    ToggleRecentDownloads,
    Close,
    Pip,
    TrimFixtures,
    Back,
    Forward,
    Reload,
    Navigate,
    FocusAddress,
    BrowserFullscreen,
    ExitPageFullscreen,
    NextTab,
    PreviousTab,
    AddPrivate,
    Home,
    Panel(Section),
    ClosePanel,
    BookmarkActive,
    OpenBookmark(usize),
    RemoveBookmark(usize),
    OpenHistory(usize),
    ArmHistoryClear,
    ClearHistory,
    SetHome,
    ClearHome,
    ToggleTheme,
    ToggleRestore,
    ToggleAutoUpdate,
    Download(u32, DownloadOperation),
    NativeDownload(u32, DownloadOperation),
    ClearNativeFinishedDownloads,
    RevealNativeDownload(u32),
    CheckUpdate,
    RestartUpdate,
    Select(TabId),
    CloseTab(TabId),
}

pub(super) type WindowId = u64;
const MAIN_WINDOW: WindowId = 1;
struct WindowRoute {
    tabs: Vec<TabId>,
    strip: Panel,
    close_notice: Panel,
    close_notice_text: LabelButton,
    close_notice_target: Option<TabId>,
    active: TabId,
    body: Panel,
    address: Textfield,
}
pub(super) struct State {
    chrome: RefCell<Option<Shared<chrome_shell::Chrome>>>,
    recent_panel: RefCell<Option<recent_downloads::RecentDownloads>>,
    recent_tab: Cell<Option<TabId>>,
    tabs: RefCell<Tabs>,
    views: RefCell<BTreeMap<TabId, BrowserView>>,
    detached: RefCell<BTreeMap<TabId, Window>>,
    window_routes: RefCell<BTreeMap<WindowId, WindowRoute>>,
    next_window_id: Cell<WindowId>,
    live_windows: RefCell<std::collections::BTreeSet<WindowId>>,
    captions: RefCell<BTreeMap<TabId, String>>,
    closed_tabs: RefCell<ClosedTabs>,
    visuals: RefCell<tab_visual::Visuals>,
    initial_pending: Cell<bool>,
    session_restore_guard: Cell<bool>,
    work_tabs: RefCell<std::collections::BTreeSet<TabId>>,
    work_ready: Cell<bool>,
    work_failed: Cell<bool>,
    work_notice: RefCell<String>,
    work_choices: RefCell<Vec<String>>,
    last_tab_committed: Cell<bool>,
    profile: RefCell<Option<Profile>>,
    private: RefCell<std::collections::BTreeSet<TabId>>,
    panel: NativePanel,
    downloads: RefCell<Downloads>,
    update: RefCell<UpdateController>,
    update_timer: Cell<bool>,
    content: RefCell<Option<Panel>>,
    strip: RefCell<Option<Panel>>,
    native_tabs: RefCell<BTreeMap<TabId,(LabelButton,LabelButton)>>,
    native_toolbar_buttons: RefCell<Vec<LabelButton>>,
    address: RefCell<Option<Textfield>>,
    fullscreen_chrome: RefCell<Vec<Panel>>,
    fullscreen_notice: RefCell<Option<Panel>>,
    manual_fullscreen: Cell<bool>,
    page_fullscreen: Cell<Option<TabId>>,
    fixture_fullscreen_dom: Cell<Option<(TabId, &'static str)>>,
    omnibox: omnibox_view::OmniboxView,
    window: RefCell<Option<Window>>,
    pip_controllers: RefCell<BTreeMap<TabId, pip::Controller>>,
    started: Instant,
    home: String,
    fixture_origin: Option<url::Origin>,
    metrics: RefCell<Option<Ledger>>,
    smoke_marker: RefCell<Option<File>>,
    smoke_first_tab: Cell<Option<TabId>>,
    failed: Cell<bool>,
}

impl State {
    fn hide_recent(&self)->bool {
        let was=self.recent_tab.take().is_some();
        if let Some(panel)=self.recent_panel.borrow().as_ref(){panel.hide();}
        was
    }
    fn dismiss_recent_downloads(&self)->bool{
        let was=self.hide_recent();
        if was {self.sync_chrome();}
        was
    }
    fn toggle_recent(self:&Shared<Self>){
        if self.hide_recent(){return;}
        let Some(tab)=self.window_active(MAIN_WINDOW) else{return;};
        if self.panel.section.get().is_some() || self.manual_fullscreen.get() || self.page_fullscreen.get().is_some(){return;}
        let Some(window)=self.window.borrow().clone() else{return;};
        if self.recent_panel.borrow().is_none(){
            self.recent_panel.replace(recent_downloads::RecentDownloads::install(self,&window));
        }
        if self.recent_panel.borrow().is_some(){self.recent_tab.set(Some(tab));}
        self.refresh_recent();
    }
    fn refresh_recent(&self){
        let Some(tab)=self.recent_tab.get() else{return;};
        if self.window_active(MAIN_WINDOW)!=Some(tab)||self.panel.section.get().is_some()||self.manual_fullscreen.get()||self.page_fullscreen.get().is_some(){self.hide_recent();return;}
        let Some(window)=self.window.borrow().clone() else{self.hide_recent();return;};
        let light=self.profile.borrow().as_ref().is_some_and(|p|p.saved.light);
        let anchor=if self.chrome.borrow().is_some(){Some((None,88))}else{self.panel.download_anchor()};
        let shown=anchor.is_some_and(|(x,y)|self.recent_panel.borrow().as_ref().is_some_and(|panel|panel.show(self,&window,tab,light,y,x)));
        if !shown{self.hide_recent();}
    }
    fn recent_action(self:&Shared<Self>,tab:TabId,id:u32,action:&str){
        if self.recent_tab.get()!=Some(tab)||self.window_active(MAIN_WINDOW)!=Some(tab){return;}
        match action{
            "download_preview_close"=>{self.dismiss_recent_downloads();},
            "open_downloads"=>{self.hide_recent();self.page_panel(Some(Section::Downloads));},
            _ if self.policy_private(tab)=>{},
            "download_pause"|"download_resume"|"download_cancel"=>{
                let op=match action{"download_pause"=>DownloadOperation::Pause,"download_resume"=>DownloadOperation::Resume,_=>DownloadOperation::Cancel};
                self.act(Action::Download(id,op));
            },
            "download_reveal"=>{
                let path=self.downloads.borrow().entries.get(&id).and_then(|d|d.completed_path.clone());
                if let Some(path)=path{if beta_downloads::reveal_completed_download(&path).is_err(){chrome_bridge::trace("recent-native: reveal failed");}}
            },
            _=>{}
        }
    }
    fn sync_chrome(&self){self.refresh_recent();let c=self.chrome.borrow().clone();if let Some(c)=c{c.sync(self);}self.show_work_status();}
    pub(super) fn active_tab(&self) -> Option<TabId> {
        self.tabs.borrow().active()
    }

    pub(super) fn pip_source_active(&self, window: WindowId, id: TabId) -> bool {
        if window == MAIN_WINDOW {
            return self.active_tab() == Some(id);
        }
        self.window_active(window) == Some(id)
            && self.tabs.borrow().get(id).is_some()
            && self.window_routes.borrow().get(&window).is_some_and(|r| r.tabs.contains(&id))
    }

    pub(super) fn pip_status(&self, source_window: WindowId, id: TabId, status: &str, active: Option<bool>) {
        self.tabs
            .borrow_mut()
            .set_hold(id, pip::PENDING_HOLD, false);
        if let Some(active) = active {
            self.tabs.borrow_mut().set_hold(id, pip::HOLD, active);
        }
        let window = if source_window == MAIN_WINDOW {
            if id == self.active_tab().unwrap_or_default() {
                self.window.borrow().clone()
            } else { None }
        } else if self.pip_source_active(source_window, id) {
            self.detached.borrow().get(&id).cloned()
        } else { None };
        if let Some(window) = window {
            window.set_title(Some(&CefString::from(
                format!("{TITLE} | {status}").as_str(),
            )));
        }
    }

    pub(super) fn release_closed_pip(&self, id: TabId, ticket: &Shared<()>) {
        let removed = {
            let mut sessions = self.pip_controllers.borrow_mut();
            if sessions.get(&id).is_some_and(|controller| controller.can_release(ticket)) {
                sessions.remove(&id)
            } else {
                None
            }
        };
        // Release the CEF registration outside the map borrow and observer callback.
        drop(removed);
    }

    fn toggle_pip(self: &Shared<Self>) {
        let Some(id) = self.active_tab() else { return };
        let Some(browser) = self.active_browser() else { return; };
        let Some(host) = browser.host() else { return; };
        self.start_pip(MAIN_WINDOW, id, &host, browser.identifier());
    }

    fn start_pip(self: &Shared<Self>, source_window: WindowId, id: TabId, host: &BrowserHost, browser_id: i32) {
        let mut sessions = self.pip_controllers.borrow_mut();
        if let std::collections::btree_map::Entry::Vacant(slot) = sessions.entry(id) {
            let Some(controller) = pip::Controller::new(Shared::downgrade(self), id, host, browser_id) else {
                drop(sessions);
                self.pip_status(source_window, id, "Video PIP unavailable", None);
                return;
            };
            slot.insert(controller);
        }
        if let Some(controller) = sessions.get(&id)
            && controller.start(host, source_window, browser_id)
        {
            // Keep the source tab while a UI-triggered request is pending.
            drop(sessions);
            self.pip_status(source_window, id, "Changing video PIP...", None);
            self.tabs.borrow_mut().set_hold(id, pip::PENDING_HOLD, true);
        }
    }

    fn active_browser(&self) -> Option<Browser> {
        let id = self.tabs.borrow().active()?;
        self.views.borrow().get(&id)?.browser()
    }

    fn sync_fullscreen(&self) {
        let page = self.page_fullscreen.get().is_some();
        let fullscreen = self.manual_fullscreen.get() || page;
        self.omnibox.dismiss();
        let chrome = self.fullscreen_chrome.borrow().clone();
        for row in chrome {
            row.set_visible(i32::from(!fullscreen));
        }
        let notice = self.fullscreen_notice.borrow().clone();
        if let Some(notice) = notice {
            notice.set_visible(i32::from(page));
        }
        let window = self.window.borrow().clone();
        if let Some(window) = window {
            if fullscreen { window.set_draggable_regions(Some(&[])); }
            if (window.is_fullscreen() != 0) != fullscreen {
                // Let Views preserve the window's normal/maximized placement and monitor.
                window.set_fullscreen(i32::from(fullscreen));
            }
            window.layout();
        }
        self.report_fixture_fullscreen();
        self.sync_chrome();
    }

    fn report_fixture_fullscreen(&self) {
        if let Some((id, event)) = self.fixture_fullscreen_dom.get()
            && self.active_tab() == Some(id)
        {
            let visible = self
                .fullscreen_chrome
                .borrow()
                .iter()
                .filter(|row| row.is_visible() != 0)
                .count();
            let exit_visible = self
                .fullscreen_notice
                .borrow()
                .as_ref()
                .is_some_and(|row| row.is_visible() != 0);
            if let Some(window) = self.window.borrow().clone() {
                window.set_title(Some(&CefString::from(
                    format!(
                        "{TITLE} | {event}:chrome={visible}:exit={}",
                        u8::from(exit_visible)
                    )
                    .as_str(),
                )));
            }
        }
    }

    fn exit_page_fullscreen(&self) {
        let Some(id) = self.page_fullscreen.take() else {
            return;
        };
        let host = self
            .views
            .borrow()
            .get(&id)
            .and_then(|v| v.browser())
            .and_then(|b| b.host());
        if let Some(host) = host {
            host.exit_fullscreen(i32::from(!self.manual_fullscreen.get()));
        }
        self.sync_fullscreen();
    }

    fn page_fullscreen_changed(&self, id: TabId, browser: Option<&mut Browser>, entering: bool) {
        if !entering {
            if self.page_fullscreen.get() == Some(id) {
                self.page_fullscreen.set(None);
                self.sync_fullscreen();
            }
            return;
        }
        if self.active_tab() != Some(id)
            || self.panel.section.get().is_some()
            || self.window.borrow().is_none()
        {
            if let Some(host) = browser.and_then(|b| b.host()) {
                host.exit_fullscreen(0);
            }
            return;
        }
        self.page_fullscreen.set(Some(id));
        self.sync_fullscreen();
    }

    fn url_input(&self) -> Option<Textfield> {
        self.address.borrow().clone()
    }

    fn set_address(&self, value: &str) {
        self.omnibox.reset();
        if let Some(input) = self.url_input()
            && CefString::from(&input.text()).to_string() != value
        {
            input.set_text(Some(&CefString::from(value)));
        }
    }

    fn restore_address(&self) {
        let address = self.active_tab().and_then(|id| {
            self.tabs
                .borrow()
                .get(id)
                .map(|tab| tab.url.as_str().to_owned())
        });
        self.set_address(address.as_deref().filter(|s| *s != BLANK_TAB).unwrap_or(""));
    }

    fn address_edited(self: &Shared<Self>, input: &Textfield) {
        let Some(tab) = self.active_tab() else { return };
        if self.fixture_origin.is_some() || input.has_focus() == 0 {
            return;
        }
        let text = CefString::from(&input.text()).to_string();
        let is_live_address = self.tabs.borrow().get(tab).is_some_and(|active| {
            let url = active.url.as_str();
            text == if url == BLANK_TAB { "" } else { url }
        });
        if is_live_address && !self.omnibox.editing.get() {
            return;
        }
        self.omnibox.editing.set(true);
        if !self.omnibox.changed(&text) {
            return;
        }
        let results = if self.policy_private(tab) {
            Vec::new()
        } else {
            let profile = self.profile.borrow();
            crate::omnibox::suggestions(
                &text,
                profile
                    .as_ref()
                    .map(|p| (p.saved.bookmarks.as_slice(), p.saved.history.as_slice())),
            )
        };
        self.omnibox.show(self, tab, results, input);
    }

    fn open_suggestion(self: &Shared<Self>, index: usize) {
        let Some(tab) = self.active_tab() else { return };
        if self.policy_private(tab) {
            self.omnibox.dismiss();
            return;
        }
        if let Some(target) = self.omnibox.result(tab, index)
            && let Some(url) = web_address(&target)
        {
            self.navigate_committed(url);
        }
    }

    fn navigate_committed(self: &Shared<Self>, url: url::Url) {
        if let Some(id) = self.active_tab() && self.defer_empty_content(id) {
            let chrome = self.chrome.borrow().clone();
            if let Some(chrome) = chrome { chrome.begin_navigation(self, url); return; }
            // Native chrome: supply the first URL at creation, not through a
            // frame that may not exist yet. Never reload a resident view.
            let old=self.tabs.borrow().get(id).map(|t|t.url.clone());
            self.tabs.borrow_mut().update_url(id,url.clone());
            if !self.ensure_content_view(id) {
                if let Some(old)=old {self.tabs.borrow_mut().update_url(id,old);}
                return;
            }
            self.page_panel(None);
            self.select(id);
            self.set_address(url.as_str());
            return;
        }
        let Some(browser) = self.active_browser() else {
            return;
        };
        if let Some(frame) = browser.main_frame() {
            self.set_address(url.as_str());
            self.page_panel(None);
            if let Some(id) = self.active_tab()
                && let Some(view) = self.views.borrow().get(&id)
            {
                view.request_focus();
            }
            frame.load_url(Some(&CefString::from(url.as_str())));
        }
    }

    fn add(self: &Shared<Self>) {
        let url = if self.initial_pending.replace(false) || self.fixture_origin.is_some() {
            content_address(&self.home).expect("validated start URL")
        } else {
            content_address(BLANK_TAB).expect("static blank URL")
        };
        let open_blank = url.as_str() == BLANK_TAB;
        self.add_url(url);
        if open_blank {
            self.act(Action::FocusAddress);
        }
    }

    fn add_url(self: &Shared<Self>, url: url::Url) {
        self.create_tab(url, false);
    }

    fn create_tab(self: &Shared<Self>, url: url::Url, private: bool) {
        if self.tabs.borrow().iter().count() >= MAX_TABS {
            if let Some(window) = self.window.borrow().as_ref() {
                window.set_title(Some(&CefString::from(format!("Hwigoat Rust | Tab limit ({MAX_TABS})").as_str())));
            }
            return;
        }
        self.last_tab_committed.set(false);
        let id = self.tabs.borrow_mut().create(url);
        if private {
            self.private.borrow_mut().insert(id);
        } else if self.session_restore_guard.get() && self.work_ready.get(){self.work_tabs.borrow_mut().insert(id);}
        self.select(id);
    }

    fn policy_private(&self, id: TabId) -> bool {
        self.fixture_origin.is_some() || self.private.borrow().contains(&id)
    }

    fn initial_tabs(self: &Shared<Self>) {
        if self.home!=BLANK_TAB {
            // Explicit launch URL is not a failed restoration; retain the old session.
            let has_restored=self.profile.borrow().as_ref().is_some_and(|p|p.restore_enabled()&&!p.saved.windows.is_empty());
            self.session_restore_guard.set(has_restored);
            self.work_ready.set(true);
            self.add();return;
        }
        let restored=self.profile.borrow().as_ref().map(Profile::restore_windows).unwrap_or_default();
        if !restored.is_empty(){
            self.session_restore_guard.set(true);
            let total_tabs=restored.iter().map(|w|w.tabs.len()).sum::<usize>();
            let supported=self.home==BLANK_TAB && total_tabs<=MAX_TABS
                && !restored[0].tabs.is_empty()
                && restored.iter().all(|w|w.active<w.tabs.len() && w.tabs.iter().all(|e|beta_profile::durable_site(&e.url)&&web_address(&e.url).is_some()));
            if supported {
                let mut selected=None;
                let mut secondary=Vec::new();
                for (wi,w) in restored.into_iter().enumerate(){
                    let mut group=Vec::new();
                    for (i,item) in w.tabs.into_iter().enumerate(){
                        let Some(url)=web_address(&item.url) else{return;};
                        let id=self.tabs.borrow_mut().create(url);
                        self.captions.borrow_mut().insert(id,item.title);
                        if wi==0 && i==w.active{selected=Some(id);}
                        if wi!=0{group.push(id);}
                    }
                    if wi!=0{secondary.push((group,w.active));}
                }
                if let Some(id)=selected{
                    self.initial_pending.set(false);
                    self.select(id);
                    let mut complete=self.views.borrow().contains_key(&id);
                    for (group,active) in secondary{
                        if !complete{break;}
                        let id=group[active];
                        if !self.detach_tab(id){complete=false;break;}
                        let route=self.window_routes.borrow().iter().find(|(_,r)|r.active==id).map(|(wid,_)|*wid);
                        let Some(wid)=route else{complete=false;break;};
                        let window=self.detached.borrow().get(&id).cloned();
                        let Some(window)=window else{complete=false;break;};
                        // Only metadata is attached for nonselected restored tabs.
                        for &member in &group{
                            self.detached.borrow_mut().insert(member,window.clone());
                        }
                        if let Some(r)=self.window_routes.borrow_mut().get_mut(&wid){r.tabs=group;}
                        self.redraw_window_tabs(wid);
                        if !self.select_window_tab(wid,id){complete=false;break;}
                    }
                    if complete{self.session_restore_guard.set(false);self.persist_session();}
                    else{self.work_ready.set(true);self.report_session_preserved();}
                    return;
                }
            }
            self.report_session_preserved();
            if total_tabs>MAX_TABS {
                self.work_notice.replace(format!("세션 자동 복원 보류 - 전체 {total_tabs}탭, 상한 {MAX_TABS}탭 초과 · 원본 보존"));
            }
        }
        self.add();
        self.work_ready.set(true);
        if self.session_restore_guard.get(){if let Some(id)=self.active_tab(){if !self.policy_private(id){self.work_tabs.borrow_mut().insert(id);}}}
    }

    fn work_status(&self)->String{
        let original=if self.session_restore_guard.get(){if self.home==BLANK_TAB{"기존 저장본 보존"}else{"지정 URL 시작 · 기존 저장본 보존"}}else{"기존 세션"};
        format!("{original} · {} · {}",if self.work_failed.get(){"별도 작업본 저장 실패"}else{"별도 작업본"},self.work_notice.borrow())
    }
    fn show_work_status(&self){}
    fn work_names(&self)->Vec<String>{self.profile.borrow().as_ref().map(Profile::work_names).unwrap_or_default()}
    fn open_work(self:&Shared<Self>,name:&str){
        let result=(||->Result<Vec<(url::Url,String)>,String>{
            if self.active_tab().is_some_and(|id|self.policy_private(id)){return Err("일반 탭에서 복구하세요".into());}
            let windows=self.profile.borrow().as_ref().ok_or("프로필 없음")?.read_work(name)?;
            let count=windows.iter().map(|w|w.tabs.len()).sum::<usize>();
            if self.tabs.borrow().iter().count()+count>MAX_TABS{return Err("기존 탭을 포함하여 80탭 한도 초과".into());}
            windows.into_iter().flat_map(|w|w.tabs).map(|e|web_address(&e.url).map(|u|(u,e.title)).ok_or("URL 형식 오류".into())).collect()
        })();
        match result{
            Err(e)=>{self.work_notice.replace(e);self.repaint_panel();},
            Ok(entries)=>{
                // Opening a recovery copy must not replace either saved source.
                self.session_restore_guard.set(true);
                let mut last=None;
                for (url,title) in entries{
                    let id=self.tabs.borrow_mut().create(url);
                    self.captions.borrow_mut().insert(id,title);
                    last=Some(id);
                }
                self.work_notice.replace("작업본을 일반 탭으로 추가했습니다. 원본 유지.".into());
                if let Some(id)=last{self.select(id);}
                self.sync_chrome();
            }
        }
    }
    fn report_session_preserved(&self){
        eprintln!("Session restore incomplete; original window snapshot retained");
        chrome_bridge::trace("session: original snapshot retained");
        self.work_notice.replace("세션 복원 보류 - 원본 보존".into());
    }

    fn session_snapshot(&self) -> Vec<WindowSession> {self.session_snapshot_filtered(false)}
    fn session_snapshot_filtered(&self,work_only:bool) -> Vec<WindowSession> {
        let tabs=self.tabs.borrow();
        let captions=self.captions.borrow();
        let routes=self.window_routes.borrow();
        let detached=self.detached.borrow();
        let mut windows:BTreeMap<WindowId,WindowSession>=BTreeMap::new();
        for (id,tab) in tabs.iter(){
            if work_only && !self.work_tabs.borrow().contains(&id){continue;}
            if self.policy_private(id)||!beta_profile::durable_site(tab.url.as_str()){continue;}
            let wid=if detached.contains_key(&id){
                let Some(wid)=routes.iter().find(|(_,r)|r.tabs.contains(&id)).map(|(wid,_)|*wid) else{continue;};
                wid
            }else{MAIN_WINDOW};
            let session=windows.entry(wid).or_insert_with(||WindowSession{tabs:vec![],active:0});
            if (wid==MAIN_WINDOW && tabs.active()==Some(id)) || routes.get(&wid).is_some_and(|r|r.active==id){session.active=session.tabs.len();}
            session.tabs.push(Entry{url:tab.url.as_str().to_owned(),title:captions.get(&id).cloned().unwrap_or_default()});
        }
        windows.into_values().collect()
    }

    fn persist_session(&self) {
        if self.session_restore_guard.get(){
            if !self.work_ready.get(){return;}
            let snapshot=self.session_snapshot_filtered(true);
            if snapshot.is_empty(){return;}
            let result=self.profile.borrow_mut().as_mut().map(|p|p.checkpoint_work(snapshot));
            self.work_failed.set(matches!(result,Some(Err(_))));
            self.show_work_status();
            return;
        }
        let snapshot=self.session_snapshot();
        if let Some(profile)=self.profile.borrow_mut().as_mut(){profile.set_windows(snapshot);}
    }

    fn commit_before_close(&self, session: Vec<WindowSession>) -> bool {
        if self.session_restore_guard.get(){self.persist_session();return !self.work_failed.get();}
        let result = {
            let mut profile = self.profile.borrow_mut();
            profile.as_mut().map(|p| p.commit_windows(session))
        };
        if let Some(Err(e)) = result {
            eprintln!("Could not save session before closing: {e}");
            chrome_bridge::trace("close blocked: profile save failed");
            if let Some(chrome) = self.chrome.borrow().as_ref() {
                chrome.show_save_failure(self);
            } else if let Some(window) = self.window.borrow().as_ref() {
                window.set_title(Some(&CefString::from("Hwigoat Rust | 세션 저장 실패")));
            }
            return false;
        }
        true
    }

    fn refresh_download_label(self: &Shared<Self>) {
        self.panel.refresh_downloads(self);
        self.sync_chrome();
    }

    fn schedule_update(self: &Shared<Self>) {
        if self.window.borrow().is_some()
            && self.update.borrow().is_checking()
            && !self.update_timer.replace(true)
        {
            let mut task = UpdateTick::new(Shared::downgrade(self));
            if post_delayed_task(ThreadId::UI, Some(&mut task), 500) == 0 {
                self.update_timer.set(false);
            }
        }
    }

    fn page_panel(self: &Shared<Self>, section: Option<Section>) {
        self.hide_recent();
        self.omnibox.dismiss();
        if section.is_some() {
            self.exit_page_fullscreen();
        }
        let chrome=self.chrome.borrow().clone();
        if let Some(c)=chrome{c.set_panel(self,section);return;}
        self.panel.section.set(section);
        self.panel.arm_clear(false);
        if let Some(content) = self.content.borrow().as_ref() {
            content.set_visible(i32::from(section.is_none()));
        }
        if let Some(panel) = self.panel.root.borrow().as_ref() {
            panel.set_visible(i32::from(section.is_some()));
        }
        if let Some(section) = section {
            self.panel.paint(self, section);
        } else {
            // The close button may still be executing its CEF delegate.
            let mut task=ReleaseClosedPanel::new(Shared::downgrade(self));
            let _=post_task(ThreadId::UI,Some(&mut task));
        }
        if let Some(window) = self.window.borrow().as_ref() {
            window.layout();
        }
    }

    fn repaint_panel(self: &Shared<Self>) {
        self.refresh_recent();
        if self.chrome.borrow().is_some(){self.sync_chrome();return;}
        if let Some(section) = self.panel.section.get() {
            self.panel.paint(self, section);
        }
    }

    fn native_light(&self)->bool {
        self.profile.borrow().as_ref().is_none_or(|p|p.saved.light)
    }
    fn native_theme_enabled(&self)->bool {
        self.fixture_origin.is_none() && self.chrome.borrow().is_none()
    }
    fn style_native_button(&self,button:&LabelButton,tab:Option<bool>){
        if !self.native_theme_enabled(){return;}
        let light=self.native_light();
        let (bg,fg)=match (light,tab){
            (true,Some(true))=>(0xffffffff,0xff111111),
            (true,Some(false))=>(0xffe7e7e7,0xff343434),
            (true,None)=>(0xffffffff,0xff111111),
            (false,Some(true))=>(0xff202020,0xfffafafa),
            (false,Some(false))=>(0xff090909,0xffd7d7d7),
            (false,None)=>(0xff0a0a0a,0xfffafafa),
        };
        button.set_background_color(bg);
        button.set_enabled_text_colors(fg);
        button.set_text_color(ButtonState::DISABLED,if light{0xff62676f}else{0xffc4c4c4});
    }
    fn apply_chrome_theme(&self) {
        if !self.native_theme_enabled(){return;}
        let light=self.native_light();
        let (frame,toolbar,field,fg,panel)=if light{
            (0xffe7e7e7,0xffffffff,0xffeff1f3,0xff111111,0xfff7f8fa)
        }else{(0xff000000,0xff0a0a0a,0xff121212,0xfffafafa,0xff101010)};
        if let Some(window)=self.window.borrow().as_ref(){window.set_background_color(frame);}
        for (i,row) in self.fullscreen_chrome.borrow().iter().enumerate(){
            row.set_background_color(if i==0{frame}else{toolbar});
        }
        if let Some(root)=self.panel.root.borrow().as_ref(){root.set_background_color(panel);}
        if let Some(input)=self.url_input(){input.set_background_color(field);input.apply_text_color(fg,None);}
        for (id,(button,close)) in self.native_tabs.borrow().iter(){
            let active=self.active_tab()==Some(*id);
            self.style_native_button(button,Some(active));
            self.style_native_button(close,Some(active));
        }
        for button in self.native_toolbar_buttons.borrow().iter(){self.style_native_button(button,None);}
        self.panel.style_download_button(self);
    }

    fn active_entry(&self) -> Option<Entry> {
        let tabs = self.tabs.borrow();
        let id = tabs.active()?;
        if self.policy_private(id) {
            return None;
        }
        let tab = tabs.get(id)?;
        if !beta_profile::durable_site(tab.url.as_str()) {
            return None;
        }
        Some(Entry {
            url: tab.url.as_str().to_owned(),
            title: self.captions.borrow().get(&id).cloned().unwrap_or_default(),
        })
    }

    // Read-only prerequisite for a future detached-window bookmark command.
    // Captions are tab-scoped, not document-scoped: never reuse them here.
    #[allow(dead_code)]
    fn detached_bookmark_candidate(&self, wid: WindowId) -> Option<Entry> {
        if wid == MAIN_WINDOW || self.fixture_origin.is_some() { return None; }
        let id = self.window_active(wid)?;
        let (body, address) = {
            let routes = self.window_routes.borrow();
            let route = routes.get(&wid)?;
            if !route.tabs.contains(&id) { return None; }
            (route.body.clone(), route.address.clone())
        };
        if address.has_focus() != 0 || self.policy_private(id) { return None; }
        let committed = self.tabs.borrow().get(id)?.url.as_str().to_owned();
        if committed == BLANK_TAB || !beta_profile::durable_site(&committed) { return None; }
        let view = self.views.borrow().get(&id)?.clone();
        let mut parent = View::from(&body);
        if view.is_visible() == 0
            || view.parent_view().is_none_or(|p| p.is_same(Some(&mut parent)) == 0)
        { return None; }
        let browser = view.browser()?;
        if browser.is_loading() != 0 { return None; }
        let frame = browser.main_frame()?;
        let url = CefString::from(&frame.url()).to_string();
        if url != committed || !beta_profile::durable_site(&url) { return None; }
        // A retained address draft must not be mistaken for the committed page.
        if CefString::from(&address.text()).to_string() != url { return None; }
        if self.window_active(wid) != Some(id) || address.has_focus() != 0
            || view.parent_view().is_none_or(|p| p.is_same(Some(&mut parent)) == 0)
        { return None; }
        Some(Entry { url, title: String::new() })
    }

    fn history_open(self: &Shared<Self>, idx: usize, bookmark: bool) {
        let _ = bookmark;
        if let Some(address) = self.panel.link_at(idx)
            && beta_profile::durable_site(&address)
            && let Some(url) = web_address(&address)
        {
            self.add_url(url);
        }
    }

    fn report_smoke_rendered(self: &Shared<Self>, id: TabId) {
        if self.smoke_marker.borrow().is_none() {
            return;
        }
        if let Some(first) = self.smoke_first_tab.get() {
            let views = self.views.borrow();
            let panel = self.content.borrow();
            let (Some(first_view), Some(next_view), Some(panel)) =
                (views.get(&first), views.get(&id), panel.as_ref())
            else {
                return;
            };
            let mut body = View::from(panel);
            if first == id
                || panel.child_view_count() != 2
                || first_view.is_visible() != 0
                || next_view.is_visible() == 0
                || next_view
                    .parent_view()
                    .is_none_or(|view| view.is_same(Some(&mut body)) == 0)
                || first_view
                    .parent_view()
                    .is_none_or(|view| view.is_same(Some(&mut body)) == 0)
            {
                return;
            }
            let Some(mut marker) = self.smoke_marker.borrow_mut().take() else {
                return;
            };
            if let Err(e) = marker
                .write_all(b"integrated-cef-two-tabs\n")
                .and_then(|_| marker.sync_all())
            {
                eprintln!("CEF smoke marker write failed: {e}");
                self.failed.set(true);
            }
        } else {
            self.smoke_first_tab.set(Some(id));
            let mut task = DeferredTab::new(Shared::downgrade(self), self.home.clone());
            if post_task(ThreadId::UI, Some(&mut task)) == 0 {
                self.failed.set(true);
            }
        }
    }

    fn is_fixture(&self, address: &str) -> bool {
        let Some(allowed) = self.fixture_origin.as_ref() else {
            return false;
        };
        web_address(address).is_some_and(|url| {
            url.origin() == *allowed
                && url.path() == "/fixture"
                && url.query().is_none()
                && url.fragment().is_none()
        })
    }

    fn with_metrics(&self, apply: impl FnOnce(&mut Ledger) -> std::io::Result<()>) {
        if let Some(metrics) = self.metrics.borrow_mut().as_mut()
            && let Err(e) = apply(metrics)
        {
            eprintln!("Fixture metrics write failed: {e}");
            self.failed.set(true);
        }
    }

    fn request_probe(&self, id: TabId, frame: &Frame) {
        let Some(seq) = self
            .metrics
            .borrow()
            .as_ref()
            .and_then(|ledger| ledger.token(id))
        else {
            return;
        };
        let address = CefString::from(&frame.url()).to_string();
        if self.active_tab() != Some(id) || !self.is_fixture(&address) {
            return;
        }
        let script = CefString::from(format!("window.hwigoatFixtureProbe?.({seq});").as_str());
        frame.execute_java_script(Some(&script), None, 0);
    }

    fn ensure_content_view(self: &Shared<Self>, id: TabId) -> bool {
        if self.views.borrow().contains_key(&id) {
            return true;
        }
        let Some(content) = self.content.borrow().clone() else { return false; };
        {
            let url = self
                .tabs
                .borrow()
                .get(id)
                .map(|tab| CefString::from(tab.url.as_str()));
            let mut client = LabClient::new(self.clone(), id);
            let mut delegate = ContentDelegate::new();
            let settings = BrowserSettings::default();
            let mut private_context = if self.private.borrow().contains(&id) {
                let context =
                    request_context_create_context(Some(&RequestContextSettings::default()), None);
                if context.is_none() {
                    self.set_address("Could not create private site context");
                    return false;
                }
                context
            } else {
                None
            };
            if let Some(view) = browser_view_create(
                Some(&mut client),
                url.as_ref(),
                Some(&settings),
                None,
                private_context.as_mut(),
                Some(&mut delegate),
            ) {
                let mut base = View::from(&view);
                view.set_visible(0);
                content.add_child_view(Some(&mut base));
                if let Some(layout) = content
                    .get_layout()
                    .and_then(|layout| layout.as_box_layout())
                {
                    layout.set_flex_for_view(Some(&mut base), 1);
                }
                self.views.borrow_mut().insert(id, view);
                self.tabs.borrow_mut().mark_resident(id, true);
            } else {
                self.failed.set(true);
                self.set_address("CEF view creation failed");
                self.with_metrics(|ledger| ledger.stop_if_tab(id, "view_failed"));
                return false;
            }
        }
        true
    }

    fn defer_empty_content(&self, id: TabId) -> bool {
        (self.chrome.borrow().is_some() || (self.fixture_origin.is_none() && self.strip.borrow().is_some()))
            && !self.policy_private(id)
            && self.smoke_marker.borrow().is_none()
            && self.metrics.borrow().is_none()
            && self.tabs.borrow().get(id).is_some_and(|tab| tab.url.as_str() == BLANK_TAB)
            && !self.views.borrow().contains_key(&id)
    }

    fn select(self: &Shared<Self>, id: TabId) {
        if self.detached.borrow().contains_key(&id) { return; }
        if self.active_tab()!=Some(id){
            self.hide_recent();
            if self.native_theme_enabled() && self.recent_panel.borrow().is_some(){
                let mut task=ReleaseHiddenRecent::new(Shared::downgrade(self));
                let _=post_task(ThreadId::UI,Some(&mut task));
            }
        }
        if self.panel.section.get().is_some() {
            self.page_panel(None);
        }
        let already_active = self.active_tab() == Some(id);
        if !already_active {
            self.exit_page_fullscreen();
        }
        let Some(need_view) = self
            .tabs
            .borrow_mut()
            .activate(id, self.started.elapsed().as_millis() as u64)
        else {
            return;
        };
        if !already_active {
            self.with_metrics(|ledger| ledger.start(id, need_view));
        }
        let content = self.content.borrow().clone();
        if need_view && !self.defer_empty_content(id) && !self.ensure_content_view(id) { return; }
        let views: Vec<_> = self
            .views
            .borrow()
            .iter()
            .map(|(&id, v)| (id, v.clone()))
            .collect();
        // Hide the outgoing pane first; switching never creates a new window
        // and does not unload or reload an already resident CEF view.
        for (key, view) in &views {
            if self.detached.borrow().contains_key(key) { continue; }
            if !hwigoat_browser_core::tabs::display_content(*key == id, false)
                && view.is_visible() != 0
            {
                view.set_visible(0);
            }
        }
        if let Some((_, view)) = views.iter().find(|(key, _)| *key == id) {
            if view.is_visible() == 0 {
                view.set_visible(1);
            }
            if let Some(panel) = content.as_ref() {
                panel.layout();
            }
            view.request_focus();
        }
        if self.defer_empty_content(id) {
            if let Some(chrome)=self.chrome.borrow().as_ref(){chrome.focus();}
            else if let Some(input)=self.url_input(){input.request_focus();}
        }
        if !already_active
            && !need_view
            && let Some(frame) = self.active_browser().and_then(|b| b.main_frame())
        {
            self.request_probe(id, &frame);
        }
        let url = self
            .tabs
            .borrow()
            .get(id)
            .map(|t| t.url.as_str().to_owned());
        if let Some(url) = url {
            self.set_address(if url == BLANK_TAB { "" } else { &url });
        }
        self.redraw_strip();
        self.persist_session();
        tab_visual::check_workflow(self,id);
    }

    // Keep the original client, tab ID and request context. The secondary
    // window borrows the live view; closing it returns the tab to the strip.
    fn window_active(&self, window: WindowId) -> Option<TabId> {
        if !self.live_windows.borrow().contains(&window) { return None; }
        if window == MAIN_WINDOW {
            return self.active_tab().filter(|id| !self.detached.borrow().contains_key(id));
        }
        let id=self.window_routes.borrow().get(&window)?.active;
        if self.detached.borrow().contains_key(&id) && !self.policy_private(id) { Some(id) } else { None }
    }

    // Window destruction is distinct from tab return and from process shutdown.
    fn window_destroyed(&self, wid: WindowId) {
        let last = {
            let mut live = self.live_windows.borrow_mut();
            if !live.remove(&wid) { return; }
            live.is_empty()
        };
        if last {
            self.clear();
            quit_message_loop();
        }
    }

    fn main_close_allowed(&self) -> bool {
        // Until primary chrome and session ownership are independent, refuse
        // primary teardown with a secondary owner. Never close its browsers.
        self.live_windows.borrow().iter().all(|id| *id == MAIN_WINDOW)
            && self.detached.borrow().is_empty()
            && !self.has_active_downloads()
    }

    fn detached_close_allowed(self:&Shared<Self>,wid:WindowId,_id:TabId)->bool{
        let members=self.window_routes.borrow().get(&wid).map(|r|r.tabs.clone()).unwrap_or_default();
        // Never close a window containing a live or dormant owned tab through X.
        // Explicit return is the non-destructive escape path.
        if members.iter().any(|id|self.detached.borrow().contains_key(id)){return false;}
        if self.has_active_downloads(){return false;}
        self.window_routes.borrow_mut().remove(&wid);
        true
    }

    fn request_return(self:&Shared<Self>,wid:WindowId){
        let Some(id)=self.window_active(wid)else{return;};
        let window=self.detached.borrow().get(&id).cloned();
        if let Some(window)=window{
            if self.return_detached(id,wid){
                let empty=self.window_routes.borrow().get(&wid).is_none_or(|r|r.tabs.is_empty());
                if empty{window.close();}
            }
        }
    }

    fn close_window_tab(self:&Shared<Self>,wid:WindowId,id:TabId){
        if wid==MAIN_WINDOW || !self.live_windows.borrow().contains(&wid) || self.policy_private(id){return;}
        let Some((members,active))=self.window_routes.borrow().get(&wid).map(|r|(r.tabs.clone(),r.active))else{return;};
        let Some(index)=members.iter().position(|&member|member==id)else{return;};
        let Some(window)=self.detached.borrow().get(&id).cloned()else{return;};
        // No pending close state or CEF close request until cancellation is observable.
        if self.views.borrow().contains_key(&id) || self.tabs.borrow().get(id).is_none_or(|t|t.resident){
            self.show_secondary_close_notice(wid,id);
            window.set_title(Some(&CefString::from("Hwigoat Rust | 라이브 탭 닫기 보호 중")));
            return;
        }
        if self.downloads.borrow().active_for(id) || self.pip_controllers.borrow().contains_key(&id){return;}
        // Keep the existing window-X protection and a valid active owner.
        if members.len()==1{
            window.set_title(Some(&CefString::from("Hwigoat Rust | 마지막 탭은 원래 창으로 반환하세요")));
            return;
        }
        if active==id{
            let next=members.get(index+1).or_else(||index.checked_sub(1).and_then(|i|members.get(i))).copied();
            let Some(next)=next else{return;};
            // Select first: if the next view cannot be created, keep the old tab.
            if !self.select_window_tab(wid,next){return;}
        }
        // Logical-only close is synchronous; no browser callback is outstanding.
        self.detached.borrow_mut().remove(&id);
        if let Some(route)=self.window_routes.borrow_mut().get_mut(&wid){route.tabs.retain(|&member|member!=id);}
        self.downloads.borrow_mut().close_owner(id);
        self.visuals.borrow_mut().remove(id);
        self.tabs.borrow_mut().close(id);
        self.captions.borrow_mut().remove(&id);
        self.work_tabs.borrow_mut().remove(&id);
        self.redraw_window_tabs(wid);
        self.persist_session();
        self.sync_chrome();
        window.set_title(Some(&CefString::from("Hwigoat Rust | 분리된 탭")));
    }

    // Window-local result presentation for a future acknowledged bookmark write.
    // Do not route through main chrome or reuse the live-tab close notice.
    #[allow(dead_code)]
    fn show_detached_bookmark_result(&self, wid: WindowId, id: TabId, result: Result<bool, ()>) {
        if wid == MAIN_WINDOW || self.fixture_origin.is_some()
            || self.window_active(wid) != Some(id) || self.policy_private(id)
        { return; }
        let body = {
            let routes = self.window_routes.borrow();
            let Some(route) = routes.get(&wid) else { return; };
            if !route.tabs.contains(&id) { return; }
            route.body.clone()
        };
        let Some(window) = self.detached.borrow().get(&id).cloned() else { return; };
        let Some(view) = self.views.borrow().get(&id).cloned() else { return; };
        let mut parent = View::from(&body);
        if view.is_visible() == 0
            || view.parent_view().is_none_or(|p| p.is_same(Some(&mut parent)) == 0)
        { return; }
        let message = match result {
            Ok(true) => "Hwigoat Rust | 즐겨찾기 저장 완료",
            Ok(false) => "Hwigoat Rust | 즐겨찾기 삭제 완료",
            Err(()) => "Hwigoat Rust | 즐겨찾기 저장 실패",
        };
        window.set_title(Some(&CefString::from(message)));
    }

    fn show_secondary_close_notice(&self,wid:WindowId,id:TabId){
        let controls={
            let mut routes=self.window_routes.borrow_mut();
            let Some(r)=routes.get_mut(&wid)else{return;};
            if !r.tabs.contains(&id){return;}
            r.close_notice_target=Some(id);
            (r.close_notice.clone(),r.close_notice_text.clone())
        };
        let title=self.captions.borrow().get(&id).map(|s|s.chars().take(24).collect::<String>()).unwrap_or_else(||"탭".into());
        controls.1.set_text(Some(&CefString::from(format!("‘{title}’ 닫기 보호: 페이지를 유지합니다.").as_str())));
        controls.0.set_visible(1);
        if let Some(window)=self.detached.borrow().get(&id).cloned(){window.layout();}
    }

    fn dismiss_secondary_close_notice(&self,wid:WindowId){
        let panel={
            let mut routes=self.window_routes.borrow_mut();
            let Some(r)=routes.get_mut(&wid)else{return;};
            r.close_notice_target=None;
            r.close_notice.clone()
        };
        panel.set_visible(0);
    }

    fn return_notice_tab(self:&Shared<Self>,wid:WindowId){
        let target=self.window_routes.borrow().get(&wid).and_then(|r|r.close_notice_target);
        let Some(id)=target else{return;};
        // Never silently return a different tab after a selection change.
        if !self.select_window_tab(wid,id){return;}
        self.request_return(wid);
        if !self.detached.borrow().contains_key(&id){self.dismiss_secondary_close_notice(wid);}
    }

    fn audio_host(&self,wid:WindowId,id:TabId)->Option<BrowserHost>{
        if !self.live_windows.borrow().contains(&wid)||self.tabs.borrow().get(id).is_none(){return None;}
        let owned=if wid==MAIN_WINDOW{!self.detached.borrow().contains_key(&id)}
        else{self.detached.borrow().contains_key(&id)&&self.window_routes.borrow().get(&wid).is_some_and(|r|r.tabs.contains(&id))&&!self.policy_private(id)};
        if !owned{return None;}
        self.views.borrow().get(&id).and_then(|v|v.browser()).and_then(|b|b.host())
    }
    fn tab_muted(&self,wid:WindowId,id:TabId)->Option<bool>{
        self.audio_host(wid,id).map(|h|h.is_audio_muted()!=0)
    }
    fn toggle_tab_mute(&self,wid:WindowId,id:TabId){
        if let Some(host)=self.audio_host(wid,id){host.set_audio_muted(i32::from(host.is_audio_muted()==0));}
        self.sync_chrome();
    }
    // Native-only temporary keyboard access; never activate or create a view.
    fn mute_active_window_tab(&self,wid:WindowId){
        if self.fixture_origin.is_some() || (wid==MAIN_WINDOW && self.chrome.borrow().is_some()){return;}
        let Some(id)=self.window_active(wid)else{return;};
        let Some(host)=self.audio_host(wid,id)else{return;};
        let muted=host.is_audio_muted()!=0;
        if self.window_active(wid)!=Some(id){return;}
        // Resolve the current owner and host again before issuing the command.
        let Some(current)=self.audio_host(wid,id)else{return;};
        current.set_audio_muted(i32::from(!muted));
    }
    fn redraw_window_tabs(self:&Shared<Self>,wid:WindowId){
        let Some((strip,members,active))=self.window_routes.borrow().get(&wid).map(|r|(r.strip.clone(),r.tabs.clone(),r.active))else{return;};
        strip.remove_all_child_views();
        for id in members{
            let title=self.captions.borrow().get(&id).cloned().filter(|t|!t.is_empty()).unwrap_or_else(||"탭".into());
            let label=if id==active{format!("[{title}]")}else{title};
            let mut d=WindowCommand::new(self.clone(),wid,Action::Select(id));
            if let Some(button)=label_button_create(Some(&mut d),Some(&CefString::from(label.as_str()))){
                button.set_accessible_name(Some(&CefString::from(label.as_str())));
                strip.add_child_view(Some(&mut View::from(&button)));
            }
            let mut close=WindowCommand::new(self.clone(),wid,Action::CloseTab(id));
            if let Some(button)=label_button_create(Some(&mut close),Some(&CefString::from("×"))){
                button.set_accessible_name(Some(&CefString::from(format!("탭 닫기: {label}").as_str())));
                button.set_tooltip_text(Some(&CefString::from("탭 닫기 (Ctrl+W)")));
                strip.add_child_view(Some(&mut View::from(&button)));
            }
        }
        strip.layout();
    }

    fn select_window_tab(self:&Shared<Self>,wid:WindowId,id:TabId)->bool{
        let Some((body,address,members))=self.window_routes.borrow().get(&wid).map(|r|(r.body.clone(),r.address.clone(),r.tabs.clone()))else{return false;};
        if !members.contains(&id)||!self.detached.borrow().contains_key(&id)||self.policy_private(id){return false;}
        let Some(url)=self.tabs.borrow().get(id).map(|t|t.url.clone())else{return false;};
        if !self.views.borrow().contains_key(&id)&&url.as_str()!=BLANK_TAB{
            let mut client=LabClient::new(self.clone(),id);
            let mut delegate=ContentDelegate::new();
            let Some(view)=browser_view_create(Some(&mut client),Some(&CefString::from(url.as_str())),Some(&BrowserSettings::default()),None,None,Some(&mut delegate))else{return false;};
            view.set_visible(0);
            let mut child=View::from(&view);
            body.add_child_view(Some(&mut child));
            if let Some(layout)=body.get_layout().and_then(|l|l.as_box_layout()){layout.set_flex_for_view(Some(&mut child),1);}
            self.views.borrow_mut().insert(id,view);
            self.tabs.borrow_mut().mark_resident(id,true);
        }
        if let Some(r)=self.window_routes.borrow_mut().get_mut(&wid){r.active=id;}
        for member in members{
            let view=self.views.borrow().get(&member).cloned();
            if let Some(view)=view{view.set_visible(i32::from(member==id));}
        }
        address.set_text(Some(&CefString::from(if url.as_str()==BLANK_TAB{""}else{url.as_str()})));
        body.layout();
        self.redraw_window_tabs(wid);
        self.persist_session();
        true
    }

    fn add_window_tab(self:&Shared<Self>,wid:WindowId){
        if wid==MAIN_WINDOW || self.fixture_origin.is_some(){return;}
        let Some(active)=self.window_active(wid)else{return;};
        if self.policy_private(active){return;}
        let Some(window)=self.detached.borrow().get(&active).cloned()else{return;};
        let Some(address)=self.window_routes.borrow().get(&wid).map(|r|r.address.clone())else{return;};
        if self.tabs.borrow().iter().count()>=MAX_TABS{
            window.set_title(Some(&CefString::from(format!("Hwigoat Rust | 탭 한도 ({MAX_TABS})").as_str())));
            return;
        }
        let id=self.tabs.borrow_mut().create(content_address(BLANK_TAB).expect("static blank URL"));
        self.last_tab_committed.set(false);
        self.captions.borrow_mut().insert(id,"새 탭".into());
        self.detached.borrow_mut().insert(id,window.clone());
        if let Some(route)=self.window_routes.borrow_mut().get_mut(&wid){route.tabs.push(id);}
        if self.session_restore_guard.get() && self.work_ready.get(){self.work_tabs.borrow_mut().insert(id);}
        // The existing selection path does not create a BrowserView for BLANK_TAB.
        if self.select_window_tab(wid,id){
            window.set_title(Some(&CefString::from("Hwigoat Rust | 분리된 탭")));
            address.request_focus();
            self.sync_chrome();
        }
    }

    fn route_window(self: &Shared<Self>, window: WindowId, action: Action) {
        let Some(id)=self.window_active(window) else{return;};
        if window==MAIN_WINDOW {self.act(action);return;}
        if matches!(action, Action::Pip) {
            if self.fixture_origin.is_some() || !self.pip_source_active(window, id) { return; }
            let view = self.views.borrow().get(&id).cloned();
            let Some(browser) = view.and_then(|v| v.browser()) else { return; };
            let Some(host) = browser.host() else { return; };
            let browser_id = browser.identifier();
            if !self.pip_source_active(window, id) { return; }
            self.start_pip(window, id, &host, browser_id);
            return;
        }
        if matches!(action,Action::FocusAddress){
            let address=self.window_routes.borrow().get(&window).map(|r|r.address.clone());
            if let Some(address)=address{
                address.request_focus();
                address.select_all(0);
            }
            return;
        }
        if matches!(action,Action::Add){self.add_window_tab(window);return;}
        if matches!(action,Action::Close){self.close_window_tab(window,id);return;}
        if let Action::CloseTab(target)=action{self.close_window_tab(window,target);return;}
        if let Action::Select(id)=action{self.select_window_tab(window,id);return;}
        if matches!(action,Action::NextTab|Action::PreviousTab){
            let target={
                let routes=self.window_routes.borrow();
                let Some(route)=routes.get(&window)else{return;};
                let Some(index)=route.tabs.iter().position(|&tab|tab==id)else{return;};
                let len=route.tabs.len();
                if len<2{return;}
                let next=if matches!(action,Action::PreviousTab){(index+len-1)%len}else{(index+1)%len};
                route.tabs[next]
            };
            self.select_window_tab(window,target);
            return;
        }
        let Some((body,address))=self.window_routes.borrow().get(&window).map(|r|(r.body.clone(),r.address.clone())) else{return;};
        if matches!(action,Action::Navigate) {
            let typed=CefString::from(&address.text()).to_string();
            let Some(url)=typed_address(&typed) else{return;};
            if !self.views.borrow().contains_key(&id) {
                // First explicit navigation creates the view directly in its owner.
                let mut client=LabClient::new(self.clone(),id);
                let mut delegate=ContentDelegate::new();
                let Some(view)=browser_view_create(Some(&mut client),Some(&CefString::from(url.as_str())),Some(&BrowserSettings::default()),None,None,Some(&mut delegate)) else{return;};
                self.views.borrow_mut().insert(id,view.clone());
                let mut child=View::from(&view);
                body.add_child_view(Some(&mut child));
                if let Some(layout)=body.get_layout().and_then(|l|l.as_box_layout()){layout.set_flex_for_view(Some(&mut child),1);}
                self.tabs.borrow_mut().mark_resident(id,true);
                view.set_visible(1);
                body.layout();
                view.request_focus();
                return;
            }
            let frame=self.views.borrow().get(&id).and_then(|v|v.browser()).and_then(|b|b.main_frame());
            if let Some(frame)=frame {
                frame.load_url(Some(&CefString::from(url.as_str())));
            }
            return;
        }
        let browser=self.views.borrow().get(&id).and_then(|v|v.browser());
        if let Some(browser)=browser {
            match action {Action::Back=>browser.go_back(),Action::Forward=>browser.go_forward(),Action::Reload=>browser.reload(),_=>{}}
        }
    }

    fn detach_tab(self: &Shared<Self>, id: TabId) -> bool {
        if self.fixture_origin.is_some() || self.policy_private(id)
            || self.page_fullscreen.get().is_some() || self.manual_fullscreen.get()
            || self.detached.borrow().contains_key(&id) { return false; }
        if self.tabs.borrow().get(id).is_none() { return false; }
        let view = self.views.borrow().get(&id).cloned();
        if view.as_ref().is_some_and(|v|v.browser().is_none()) { return false; }
        let Some(next) = self.tabs.borrow().iter().map(|(key,_)|key)
            .find(|key|*key!=id && !self.detached.borrow().contains_key(key)) else { return false; };
        let wid=self.next_window_id.get();
        let Some(next_wid)=wid.checked_add(1) else{return false;};
        self.next_window_id.set(next_wid);
        let mut delegate = DetachedWindow::new(self.clone(), id, wid);
        let Some(window) = window_create_top_level(Some(&mut delegate)) else { return false; };
        let Some(body)=self.window_routes.borrow().get(&wid).map(|r|r.body.clone()) else {window.close();return false;};
        let Some(source) = self.content.borrow().clone() else { window.close(); return false; };
        if let Some(view)=view.as_ref() {
        let mut child = View::from(view);
        let mut source_view = View::from(&source);
        if view.parent_view().is_none_or(|p|p.is_same(Some(&mut source_view))==0) {
            window.close(); return false;
        }
        self.detached.borrow_mut().insert(id,window.clone());
        source.remove_child_view(Some(&mut child));
        body.add_child_view(Some(&mut child));
        if let Some(layout)=body.get_layout().and_then(|l|l.as_box_layout()){layout.set_flex_for_view(Some(&mut child),1);}
        let mut target = View::from(&body);
        if view.parent_view().is_none_or(|p|p.is_same(Some(&mut target))==0) {
            if self.return_detached(id,wid) {window.close();}
            return false;
        }
        } else {
            self.detached.borrow_mut().insert(id,window.clone());
            // Logical-only tab: retain URL and residency, without creating a renderer.
            let label=self.tabs.borrow().get(id).map(|t|if t.url.as_str()==BLANK_TAB {"새 탭".to_owned()}else{t.url.as_str().to_owned()}).unwrap_or_default();
            window.set_title(Some(&CefString::from(label.as_str())));
        }
        if self.active_tab()==Some(id) { self.select(next); } else { self.sync_chrome(); }
        if let Some(view)=view.as_ref(){view.set_visible(1);}
        self.redraw_window_tabs(wid);
        window.show();
        window.layout();
        if let Some(view)=view.as_ref(){view.request_focus();}
        self.persist_session();
        true
    }

    fn remove_window_member(&self,wid:WindowId,id:TabId){
        if self.window_routes.borrow().get(&wid).is_some_and(|r|r.close_notice_target==Some(id)){self.dismiss_secondary_close_notice(wid);}
        if let Some(r)=self.window_routes.borrow_mut().get_mut(&wid){
            r.tabs.retain(|&member|member!=id);
            if let Some(&next)=r.tabs.first(){r.active=next;}
        }
    }
    fn select_remaining_window(self:&Shared<Self>,wid:WindowId){
        let next=self.window_routes.borrow().get(&wid).and_then(|r|r.tabs.first().copied());
        if let Some(next)=next{self.select_window_tab(wid,next);}
    }

    fn return_detached(self: &Shared<Self>, id: TabId, wid: WindowId) -> bool {
        if !self.detached.borrow().contains_key(&id) { return false; }
        if self.window_active(wid)!=Some(id){return false;}
        let Some(body)=self.window_routes.borrow().get(&wid).map(|r|r.body.clone()) else{return false;};
        let Some(source)=self.content.borrow().clone() else { return false; };
        let view=self.views.borrow().get(&id).cloned();
        let Some(view)=view else {
            self.detached.borrow_mut().remove(&id);
        self.remove_window_member(wid,id);
            // Returning a dormant tab must not activate it or load its URL.
            self.select_remaining_window(wid);
            self.sync_chrome();
            self.persist_session();
            return true;
        };
        let mut child=View::from(&view);
        let mut target=View::from(&body);
        if view.parent_view().is_some_and(|p|p.is_same(Some(&mut target))!=0) {
            body.remove_child_view(Some(&mut child));
        }
        let mut parent=View::from(&source);
        if view.parent_view().is_none() { source.add_child_view(Some(&mut child)); }
        if view.parent_view().is_none_or(|p|p.is_same(Some(&mut parent))==0) {
            if view.parent_view().is_none() { body.add_child_view(Some(&mut child)); }
            return false;
        }
        if let Some(layout)=source.get_layout().and_then(|l|l.as_box_layout()) {
            layout.set_flex_for_view(Some(&mut child),1);
        }
        view.set_visible(0);
        self.detached.borrow_mut().remove(&id);
        self.remove_window_member(wid,id);
        self.select_remaining_window(wid);
        self.select(id);
        true
    }

    fn close_active(self: &Shared<Self>) {
        if let Some(id)=self.active_tab(){self.close_tab(id);}
    }
    fn close_tab(self: &Shared<Self>, id: TabId) {
        if self.detached.borrow().contains_key(&id) { return; }
        let active = self.active_tab();
        let next = if active == Some(id) {
            self.tabs.borrow().iter().map(|(key,_)|key).find(|key|*key!=id && !self.detached.borrow().contains_key(key))
        } else {
            active
        };
        let window = self.window.borrow().clone();
        if (next.is_none() && !self.detached.borrow().is_empty()) || self.downloads.borrow().active_for(id)
            || (next.is_none() && self.has_active_downloads())
        {
            return;
        }
        let entry = self.tabs.borrow().get(id).map(|t| Entry {
            url: t.url.to_string(),
            title: self.captions.borrow().get(&id).cloned().unwrap_or_default(),
        });
        let Some(entry) = entry else { return };
        if next.is_none() {
            let empty = WindowSession { tabs: Vec::new(), active: 0 };
            if !self.commit_before_close(vec![empty]) {
                return;
            }
            self.last_tab_committed.set(true);
        }
        self.downloads.borrow_mut().close_owner(id);
        if !self.policy_private(id) && beta_profile::durable_site(&entry.url) {
            let mut closed=self.closed_tabs.borrow_mut();
            closed.push(entry);
        }
        if active == Some(id) {
            self.exit_page_fullscreen();
        }
        self.tabs.borrow_mut().close(id);
        self.captions.borrow_mut().remove(&id);
        self.private.borrow_mut().remove(&id);
        self.release_view(id);
        if let Some(next) = next {
            self.select(next);
        } else if let Some(window) = window {
            // The empty session was committed before removing the last view.
            window.close();
        }
    }

    fn has_active_downloads(&self) -> bool {
        self.downloads.borrow().entries.values().any(|item| item.active)
    }

    fn release_view(&self, id: TabId) {
        self.with_metrics(|ledger| ledger.stop_if_tab(id, "closed"));
        self.pip_controllers.borrow_mut().remove(&id);
        self.visuals.borrow_mut().remove(id);
        let view = self.views.borrow_mut().remove(&id);
        if let Some(view) = view {
            let host = view.browser().and_then(|browser| browser.host());
            if let Some(content) = self.content.borrow().clone() {
                content.remove_child_view(Some(&mut View::from(&view)));
            }
            if let Some(host) = host {
                host.close_browser(1);
            }
        }
        self.tabs.borrow_mut().mark_resident(id, false);
    }

    fn trim_fixtures(self: &Shared<Self>) {
        if self.fixture_origin.is_none() {
            return;
        }
        let plan = self.tabs.borrow().candidates(
            Pressure::Critical,
            self.started.elapsed().as_millis() as u64,
        );
        for &id in &plan {
            self.release_view(id);
        }
        self.redraw_strip();
        println!("HWIGOAT_FIXTURE_RECLAIM count={}", plan.len());
    }

    fn redraw_strip(self: &Shared<Self>) {
        if self.chrome.borrow().is_some(){self.sync_chrome();return;}
        let Some(strip) = self.strip.borrow().clone() else {
            return;
        };
        let buttons: Vec<_> = {
            let tabs = self.tabs.borrow();
            let captions = self.captions.borrow();
            let count = tabs.iter().count();
            tabs.iter()
                .filter(|(id,_)| !self.detached.borrow().contains_key(id))
                .map(|(id, tab)| {
                    let fallback = tab.url.host_str().unwrap_or("새 탭");
                    let title = captions.get(&id).map_or(fallback, String::as_str);
                    let compact: String = if count > 8 {
                        String::new()
                    } else {
                        title.chars().take(12).collect()
                    };
                    let label = match (tabs.active() == Some(id), tab.resident || tab.url.as_str()==BLANK_TAB) {
                        (true, _) => format!("[{id} {compact}]"),
                        (false, true) => format!("{id} {compact}"),
                        (false, false) => format!("{id} {compact} Z"),
                    };
                    let label = if self.private.borrow().contains(&id) {
                        format!("P {label}")
                    } else {
                        label
                    };
                    (id, label, title.to_owned())
                })
                .collect()
        };
        let stale:Vec<_>=self.native_tabs.borrow().keys().copied().filter(|id|!buttons.iter().any(|(key,_,_)|key==id)).collect();
        for id in stale {
            if let Some((button,close))=self.native_tabs.borrow_mut().remove(&id){
                strip.remove_child_view(Some(&mut View::from(&button)));
                strip.remove_child_view(Some(&mut View::from(&close)));
            }
        }
        for (id,label,title) in buttons {
            if !self.native_tabs.borrow().contains_key(&id) {
                let mut delegate=ToolbarButton::new(self.clone(),Action::Select(id));
                let mut closer=ToolbarButton::new(self.clone(),Action::CloseTab(id));
                let Some(button)=label_button_create(Some(&mut delegate),Some(&CefString::from(label.as_str()))) else{continue;};
                let Some(close)=label_button_create(Some(&mut closer),Some(&CefString::from("×"))) else{continue;};
                button.set_maximum_size(Some(&Size{width:112,height:36}));
                strip.add_child_view(Some(&mut View::from(&button)));
                if self.fixture_origin.is_none(){strip.add_child_view(Some(&mut View::from(&close)));}
                self.native_tabs.borrow_mut().insert(id,(button,close));
            }
            if let Some((button,close))=self.native_tabs.borrow().get(&id){
                button.set_text(Some(&CefString::from(label.as_str())));
                button.set_tooltip_text(Some(&CefString::from(title.as_str())));
                close.set_accessible_name(Some(&CefString::from(format!("{title} 닫기").as_str())));
            }
            if let Some((button,close))=self.native_tabs.borrow().get(&id){
                let active=self.active_tab()==Some(id);
                self.style_native_button(button,Some(active));self.style_native_button(close,Some(active));
            }
            self.sync_tab_visual(id);
        }
    }

    fn sync_tab_visual(&self,id:TabId){
        if self.chrome.borrow().is_some(){self.sync_chrome();return;}
        let Some((button,_))=self.native_tabs.borrow().get(&id).cloned() else{return;};
        let visuals=self.visuals.borrow();
        let visual=visuals.get(id);
        let mut image=visual.and_then(|v|v.native_image.clone());
        button.set_image(ButtonState::NORMAL,image.as_mut());
        let status=match visual.map(|v|v.workflow){Some("success")=>(" ✓","GitHub Actions 성공"),Some("failure")=>(" ×","GitHub Actions 실패"),_=>("","")};
        let label=CefString::from(&button.text()).to_string();
        let base=label.trim_end_matches(" ✓").trim_end_matches(" ×");
        button.set_text(Some(&CefString::from(format!("{base}{}",status.0).as_str())));
        let title=self.captions.borrow().get(&id).cloned().or_else(||self.tabs.borrow().get(id).map(|t|t.url.host_str().unwrap_or("새 탭").to_owned())).unwrap_or_default();
        button.set_accessible_name(Some(&CefString::from(format!("{title} {base} {}",status.1).as_str())));
    }

    fn install_chrome(self:&Shared<Self>,window:&Window){
        let Some(layout)=window.set_to_box_layout(Some(&BoxLayoutSettings{cross_axis_alignment:AxisAlignment::STRETCH,..Default::default()}))else{self.failed.set(true);quit_message_loop();return;};
        let Some(content)=panel_create(None)else{self.failed.set(true);quit_message_loop();return;};
        if content.set_to_box_layout(Some(&BoxLayoutSettings{cross_axis_alignment:AxisAlignment::STRETCH,..Default::default()})).is_none(){self.failed.set(true);quit_message_loop();return;}
        let Some(chrome)=chrome_shell::Chrome::install(self,window,&layout)else{self.failed.set(true);quit_message_loop();return;};
        self.fullscreen_chrome.replace(vec![chrome.row()]);
        self.chrome.replace(Some(Shared::new(chrome)));
        let Some(notice)=panel_create(None)else{self.failed.set(true);quit_message_loop();return;};
        notice.set_to_box_layout(Some(&BoxLayoutSettings{horizontal:1,..Default::default()}));
        append_button(self,&notice,"페이지 전체 화면 종료 (Esc)",Action::ExitPageFullscreen);
        notice.set_visible(0);
        window.add_child_view(Some(&mut View::from(&notice)));
        self.fullscreen_notice.replace(Some(notice));
        let mut view=View::from(&content);
        window.add_child_view(Some(&mut view));layout.set_flex_for_view(Some(&mut view),1);
        self.window.replace(Some(window.clone()));self.content.replace(Some(content));
        // Add native caption after the other BrowserViews so it owns input.
        let chrome=self.chrome.borrow().clone();
        if !chrome.is_some_and(|c|c.install_caption(self,window)){
            chrome_bridge::trace("caption-native: overlay creation failed");
            self.failed.set(true);quit_message_loop();return;
        }
        window.set_title(Some(&CefString::from(TITLE)));
        window.set_accelerator(101,b'L' as i32,0,1,0,1);
        window.set_accelerator(102,b'T' as i32,0,1,0,1);
        window.set_accelerator(103,b'W' as i32,0,1,0,1);
        window.set_accelerator(104,9,0,1,0,1);
        window.set_accelerator(114,9,1,1,0,1);
        window.set_accelerator(105,b'P' as i32,1,1,0,1);
        window.set_accelerator(106,b'J' as i32,0,1,0,1);
        window.set_accelerator(107,b'H' as i32,0,1,0,1);
        window.set_accelerator(108,b'D' as i32,0,1,0,1);
        window.set_accelerator(109,b'N' as i32,1,1,0,1);
        window.set_accelerator(110,0x7a,0,0,0,1);
        window.set_accelerator(111,0x1b,0,0,0,1);
        self.initial_tabs();
        window.show();self.sync_chrome();
        if self.active_tab().is_some_and(|id|self.tabs.borrow().get(id).is_some_and(|t|t.url.as_str()==BLANK_TAB)){if let Some(c)=self.chrome.borrow().as_ref(){c.focus();}}
    }

    fn clear(&self) {
        // Close admission already checked the final snapshot.
        self.hide_recent();
        self.recent_panel.borrow_mut().take();
        self.native_toolbar_buttons.borrow_mut().clear();
        self.panel.clear();
        self.profile.borrow_mut().take();
        self.with_metrics(|ledger| {
            ledger.stop("closed")?;
            ledger.flush()
        });
        self.pip_controllers.borrow_mut().clear();
        self.omnibox.destroy();
        self.chrome.borrow_mut().take();
        self.window.borrow_mut().take();
        self.address.borrow_mut().take();
        self.content.borrow_mut().take();
        self.native_tabs.borrow_mut().clear();
        self.strip.borrow_mut().take();
        self.fullscreen_chrome.borrow_mut().clear();
        self.fullscreen_notice.borrow_mut().take();
        self.views.borrow_mut().clear();
    }

    fn act(self: &Shared<Self>, a: Action) {
        match a {
            Action::Add => self.add(),
            Action::OpenWork(index)=>{let name=self.work_choices.borrow().get(index).cloned();if let Some(name)=name{self.open_work(&name);}},
            Action::ToggleRecentDownloads=>{self.toggle_recent();self.sync_chrome();},
            Action::OpenNativeTabs => {
                if !self.native_theme_enabled() || self.manual_fullscreen.get() || self.page_fullscreen.get().is_some() {return;}
                let Some(id)=self.window_active(MAIN_WINDOW) else{return;};
                let Some(url)=self.tabs.borrow().get(id).map(|t|t.url.clone()) else{return;};
                let Some(input)=self.url_input() else{return;};
                let expected=if url.as_str()==BLANK_TAB {""}else{url.as_str()};
                if input.has_focus()!=0 || CefString::from(&input.text()).to_string()!=expected {return;}
                self.page_panel(Some(Section::Tabs));
                self.panel.focus_tab_search();
            }
            Action::SelectNativeSearch(id, private) => {
                if !self.native_theme_enabled() || self.panel.section.get()!=Some(Section::Tabs)
                    || self.window_active(MAIN_WINDOW).is_none_or(|active|self.policy_private(active)!=private)
                    || self.policy_private(id)!=private || self.detached.borrow().contains_key(&id)
                    || self.tabs.borrow().get(id).is_none() {return;}
                self.select(id);
            }
            Action::DuplicateNativeTab => {
                if !self.native_theme_enabled() || self.panel.section.get().is_some()
                    || self.page_fullscreen.get().is_some() || self.manual_fullscreen.get() { return; }
                let Some(id)=self.window_active(MAIN_WINDOW) else{return;};
                let Some(url)=self.tabs.borrow().get(id).map(|t|t.url.clone()) else{return;};
                let Some(input)=self.url_input() else{return;};
                let expected=if url.as_str()==BLANK_TAB {""}else{url.as_str()};
                if input.has_focus()!=0 || CefString::from(&input.text()).to_string()!=expected {return;}
                self.create_tab(url,self.policy_private(id));
            }
            Action::RestoreNativeClosed(key) => {
                if !self.native_theme_enabled() || self.panel.section.get()!=Some(Section::Tabs)
                    || self.window_active(MAIN_WINDOW).is_none_or(|id|self.policy_private(id))
                    || self.tabs.borrow().iter().count()>=MAX_TABS {return;}
                let url={
                    let closed=self.closed_tabs.borrow();
                    closed.entries.iter().find(|(id,_)|*id==key)
                        .and_then(|(_,entry)|beta_profile::durable_site(&entry.url).then(||web_address(&entry.url)).flatten())
                };
                let Some(url)=url else{return;};
                let before=self.tabs.borrow().iter().count();
                self.create_tab(url,false);
                if self.tabs.borrow().iter().count()>before {
                    self.closed_tabs.borrow_mut().consume(key);
                }
            }
            Action::RestoreClosed => {
                let Some(id) = self.active_tab() else { return };
                if self.policy_private(id) { return; }
                let count = self.tabs.borrow().iter().count();
                let url=take_closed_url(&mut self.closed_tabs.borrow_mut(),count);
                if let Some(url) = url {
                    self.create_tab(url, false);
                }
            }
            Action::BrowserFullscreen => {
                if self.page_fullscreen.get().is_some(){self.exit_page_fullscreen();return;}
                self.manual_fullscreen.set(!self.manual_fullscreen.get());
                self.sync_fullscreen();
                if let Some(view) = self
                    .active_tab()
                    .and_then(|id| self.views.borrow().get(&id).cloned())
                {
                    view.request_focus();
                }
            }
            Action::ExitPageFullscreen => self.exit_page_fullscreen(),
            Action::AddPrivate => {
                if self.fixture_origin.is_none() {
                    self.create_tab(content_address(BLANK_TAB).expect("static blank URL"), true);
                    self.act(Action::FocusAddress);
                }
            }
            Action::Home => {
                if self.fixture_origin.is_none() {
                    let home = self
                        .profile
                        .borrow()
                        .as_ref()
                        .and_then(Profile::home)
                        .map(str::to_owned);
                    let safe = home.as_deref().unwrap_or(BLANK_TAB);
                    if let Some(id)=self.active_tab() && self.defer_empty_content(id) {
                        if let Some(url)=web_address(safe){self.navigate_committed(url);}else{self.page_panel(None);}
                        return;
                    }
                    if let Some(frame) = self.active_browser().and_then(|b| b.main_frame()) {
                        self.page_panel(None);
                        frame.load_url(Some(&CefString::from(safe)));
                    }
                }
            }
            Action::Panel(section) => {
                if self.fixture_origin.is_none() || section == Section::Downloads {
                    if section == Section::Settings {
                        self.update.borrow_mut().poll();
                    }
                    let next = (self.panel.section.get() != Some(section)).then_some(section);
                    self.page_panel(next);
                    if next == Some(Section::Settings) {
                        chrome_bridge::trace("settings: opened");
                    }
                }
            }
            Action::Back if self.panel.section.get().is_some() => {
                // The panel is app chrome, not an entry in the site's history.
                chrome_bridge::trace("navigation: back dismissed panel");
                self.act(Action::ClosePanel);
            }
            Action::ClosePanel => {
                let was_open = self.panel.section.get().is_some();
                self.page_panel(None);
                if was_open {
                    let view = self.active_tab().and_then(|id| self.views.borrow().get(&id).cloned());
                    if let Some(view) = view {
                        view.request_focus();
                    }
                }
            }
            Action::OpenBookmark(i) => self.history_open(i, true),
            Action::OpenHistory(i) => self.history_open(i, false),
            Action::RemoveBookmark(i) => {
                if let Some(p) = self.profile.borrow_mut().as_mut()
                    && let Some(url) = self.panel.link_at(i)
                {
                    p.remove_bookmark(&url);
                }
                self.repaint_panel();
            }
            Action::BookmarkActive => {
                if let Some(entry) = self.active_entry()
                    && let Some(p) = self.profile.borrow_mut().as_mut()
                {
                    p.toggle_bookmark(&entry.url, &entry.title);
                }
                self.repaint_panel();
            }
            Action::ArmHistoryClear => {
                self.panel.arm_clear(true);
                self.repaint_panel();
            }
            Action::ClearHistory => {
                if let Some(p) = self.profile.borrow_mut().as_mut() {
                    p.saved.history.clear();
                    p.save();
                }
                self.panel.arm_clear(false);
                self.repaint_panel();
            }
            Action::SetHome | Action::ClearHome => {
                let url = self.active_entry().map(|entry| entry.url);
                if let Some(p) = self.profile.borrow_mut().as_mut() {
                    if matches!(a, Action::ClearHome) {
                        p.set_home(None);
                    } else if let Some(url) = url.as_deref() {
                        p.set_home(Some(url));
                    }
                    p.save();
                }
                self.repaint_panel();
            }
            Action::ToggleTheme | Action::ToggleRestore | Action::ToggleAutoUpdate => {
                if let Some(p) = self.profile.borrow_mut().as_mut() {
                    match a {
                        Action::ToggleTheme => p.saved.light = !p.saved.light,
                        Action::ToggleRestore => {p.toggle_restore();if !p.restore_enabled(){self.session_restore_guard.set(false);p.set_windows(vec![]);}},
                        Action::ToggleAutoUpdate => p.toggle_installed_auto_update(),
                        _ => {}
                    }
                    p.save();
                }
                self.apply_chrome_theme();
                self.persist_session();
                self.repaint_panel();
            }
            Action::RevealNativeDownload(id) => {
                if self.chrome.borrow().is_some() || self.panel.section.get()!=Some(Section::Downloads)
                    || self.window_active(MAIN_WINDOW).is_none_or(|tab| self.policy_private(tab)) { return; }
                let path=self.downloads.borrow().entries.get(&id).filter(|d|d.revealable()).and_then(|d|d.completed_path.clone());
                if let Some(path)=path { if beta_downloads::reveal_completed_download(&path).is_err(){chrome_bridge::trace("native-download: reveal failed");} }
                else { self.panel.disable_reveal(id); }
            }
            Action::ClearNativeFinishedDownloads => {
                if !self.native_theme_enabled() || self.panel.section.get()!=Some(Section::Downloads)
                    || self.window_active(MAIN_WINDOW).is_none_or(|tab|self.policy_private(tab)) {return;}
                self.downloads.borrow_mut().clear_finished();
                self.refresh_download_label();
            }
            Action::NativeDownload(id, op) => {
                if self.chrome.borrow().is_some() || self.panel.section.get()!=Some(Section::Downloads)
                    || self.window_active(MAIN_WINDOW).is_none_or(|tab| self.policy_private(tab)) { return; }
                self.act(Action::Download(id, op));
            }
            Action::Download(id, op) => {
                let callback = self.downloads.borrow().control(id, op);
                if let Some(callback) = callback {
                    match op {
                        DownloadOperation::Pause => callback.pause(),
                        DownloadOperation::Resume => callback.resume(),
                        DownloadOperation::Cancel => callback.cancel(),
                    }
                }
            }
            Action::CheckUpdate => {
                if self.fixture_origin.is_none()
                    && self.chrome.borrow().is_none()
                    && self.profile.borrow().as_ref().is_some_and(Profile::is_preview)
                {
                    self.update.borrow_mut().start();
                    self.panel.refresh_update(self);
                    self.schedule_update();
                }
            }
            Action::RestartUpdate => {
                if self.fixture_origin.is_none()
                    && self.chrome.borrow().is_none()
                    && self.profile.borrow().as_ref().is_some_and(Profile::is_preview)
                {
                    let restart = self.update.borrow_mut().request_restart();
                    self.panel.refresh_update(self);
                    self.schedule_update();
                    if restart && let Some(window) = self.window.borrow().clone() {
                        window.close();
                    }
                }
            }
            Action::Select(id) => self.select(id),
            Action::CloseTab(id) => self.close_tab(id),
            Action::Close => self.close_active(),
            Action::Pip => self.toggle_pip(),
            Action::TrimFixtures => self.trim_fixtures(),
            Action::FocusAddress => {
                self.exit_page_fullscreen();
                if self.manual_fullscreen.replace(false) {
                    self.sync_fullscreen();
                }
                let chrome=self.chrome.borrow().clone();
                if let Some(c)=chrome{self.page_panel(None);c.focus();return;}
                if let Some(input) = self.url_input() {
                    self.omnibox.dismiss();
                    input.request_focus();
                    input.select_all(0);
                }
            }
            Action::NextTab | Action::PreviousTab => {
                let next = {let tabs=self.tabs.borrow();let ids:Vec<_>=tabs.iter().map(|(id,_)|id).filter(|id|!self.detached.borrow().contains_key(id)).collect();
                    if ids.len()<2{return;}
                    tabs.active().and_then(|id|ids.iter().position(|&i|i==id)).and_then(|i|ids.get(if matches!(a,Action::PreviousTab){(i+ids.len()-1)%ids.len()}else{(i+1)%ids.len()}).copied())
                };
                if let Some(id) = next {
                    self.select(id);
                }
            }
            Action::Navigate => {
                if let Some(index) = self.omnibox.selected() {
                    self.open_suggestion(index);
                    return;
                }
                let Some(input) = self.url_input() else {
                    return;
                };
                let typed = CefString::from(&input.text()).to_string();
                let Some(url) = (if self.fixture_origin.is_some() {
                    web_address(&typed)
                } else {
                    typed_address(&typed)
                }) else {
                    input.select_all(0);
                    return;
                };
                self.navigate_committed(url);
            }
            action => {
                if let Some(browser) = self.active_browser() {
                    match action {
                        Action::Back => browser.go_back(),
                        Action::Forward => browser.go_forward(),
                        Action::Reload => browser.reload(),
                        _ => {}
                    }
                }
            }
        }
    }
}

wrap_button_delegate! {
    struct ToolbarButton { state: Shared<State>, action: Action }
    impl ViewDelegate {}
    impl ButtonDelegate {
        fn on_button_pressed(&self, _button: Option<&mut Button>) { self.state.act(self.action); }
    }
}

fn append_button(state: &Shared<State>, panel: &Panel, label: &str, action: Action) {
    let mut delegate = ToolbarButton::new(state.clone(), action);
    let (glyph,name)=if state.native_theme_enabled(){match label{
        "Back"=>("←","뒤로"),"Forward"=>("→","앞으로"),"Reload"=>("↻","새로고침"),
        "Close tab"=>("×","현재 탭 닫기"),"+ Tab"=>("+","새 탭"),"Video PIP"=>("PiP","화면 속 화면"),
        _=>(label,label),
    }}else{(label,label)};
    if let Some(button) = label_button_create(Some(&mut delegate), Some(&CefString::from(glyph))) {
        if state.native_theme_enabled(){
            button.set_accessible_name(Some(&CefString::from(name)));
            button.set_tooltip_text(Some(&CefString::from(name)));
            state.style_native_button(&button,None);
            if state.panel.section.get().is_none(){state.native_toolbar_buttons.borrow_mut().push(button.clone());}
        }
        if matches!(action, Action::Navigate) {
            // Mouse Go should preserve address focus until it reads the draft;
            // keyboard users already submit with Enter from the textfield.
            button.set_focusable(0);
        }
        panel.add_child_view(Some(&mut View::from(&button)));
    }
}

wrap_textfield_delegate! {
    struct AddressDelegate { state: Shared<State> }
    impl ViewDelegate {
        fn on_blur(&self, _view: Option<&mut View>) {
            if self.state.omnibox.editing.get() {
                self.state.restore_address();
            } else {
                self.state.omnibox.dismiss();
            }
        }
        fn on_layout_changed(&self, _view: Option<&mut View>, _bounds: Option<&Rect>) {
            if let Some(input) = self.state.url_input() {
                self.state.omnibox.place(&input);
            }
        }
    }
    impl TextfieldDelegate {
        fn on_keyboard_event(&self, _field: Option<&mut Textfield>, event: Option<&KeyboardInputEvent>) -> i32 {
            i32::from(event.is_some_and(|e| self.state.omnibox.keyboard(&self.state, e)))
        }
        fn on_after_user_action(&self, field: Option<&mut Textfield>) {
            if let Some(field) = field {
                self.state.address_edited(field);
            }
        }
    }
}

wrap_browser_view_delegate! {
    struct ContentDelegate {}
    impl ViewDelegate {}
    impl BrowserViewDelegate {
        fn browser_runtime_style(&self) -> RuntimeStyle { RuntimeStyle::ALLOY }
    }
}

wrap_task! {
    struct DeferredTab { state: std::rc::Weak<State>, url: String }
    impl Task {
        fn execute(&self) {
            if let (Some(state), Some(url)) = (self.state.upgrade(), web_address(&self.url)) {
                state.add_url(url);
            }
        }
    }
}

wrap_task! {
    struct UpdateTick { state: std::rc::Weak<State> }
    impl Task {
        fn execute(&self) {
            if let Some(state) = self.state.upgrade() {
                state.update_timer.set(false);
                if state.window.borrow().is_some() {
                    let changed = state.update.borrow_mut().poll();
                    if changed { state.panel.refresh_update(&state); }
                    state.schedule_update();
                }
            }
        }
    }
}

wrap_request_handler! {
    struct WebOnly { fixture_origin: Option<url::Origin> }
    impl RequestHandler {
        fn on_before_browse(&self, _browser: Option<&mut Browser>, frame: Option<&mut Frame>, request: Option<&mut Request>, _user_gesture: i32, _redirect: i32) -> i32 {
            if request.as_ref().is_some_and(|r|url::Url::parse(&CefString::from(&r.url()).to_string()).ok().is_some_and(|u|u.host_str()==Some("hwigoat.localhost"))){return 1;}
            if frame.is_some_and(|f| f.is_main() != 0) {
                let target = request.and_then(|r| content_address(&CefString::from(&r.url()).to_string()));
                return i32::from(target.is_none_or(|url| self.fixture_origin.as_ref().is_some_and(|o| {
                    url.origin() != *o || url.query().is_some() || url.fragment().is_some()
                        || !(url.path() == "/fixture" || (_user_gesture != 0 && url.path() == "/fixture-download.txt"))
                })));

            }
            0
        }
    }
}

wrap_life_span_handler! {
    struct InAppLinks { state: std::rc::Weak<State>, id: TabId }
    impl LifeSpanHandler {
        fn on_before_popup(&self, _browser: Option<&mut Browser>, _frame: Option<&mut Frame>, _popup_id: i32, target_url: Option<&CefString>, _target_frame_name: Option<&CefString>, _target_disposition: WindowOpenDisposition, user_gesture: i32, _popup_features: Option<&PopupFeatures>, _window_info: Option<&mut WindowInfo>, _client: Option<&mut Option<Client>>, _settings: Option<&mut BrowserSettings>, _extra_info: Option<&mut Option<DictionaryValue>>, _no_js: Option<&mut i32>) -> i32 {
            // Cancel popup creation (and its window.opener). Explicit link
            // clicks can become tabs in our existing browser window.
            if user_gesture != 0
                && let Some(state) = self.state.upgrade()
                && !state.policy_private(self.id)
                && let Some(url) = target_url.and_then(|url| web_address(&url.to_string()))
            {
                let mut task = DeferredTab::new(self.state.clone(), url.into());
                post_task(ThreadId::UI, Some(&mut task));
            }
            1
        }
    }
}

wrap_load_handler! {
    struct CompletePage { state: std::rc::Weak<State>, id: TabId }
    impl LoadHandler {
        fn on_load_start(&self,_browser:Option<&mut Browser>,frame:Option<&mut Frame>,_transition:TransitionType){
            if let Some(state)=self.state.upgrade()&&frame.is_some_and(|f|f.is_main()!=0){
                if state.tabs.borrow().get(self.id).is_some(){
                    state.visuals.borrow_mut().navigate(self.id);
                    state.sync_tab_visual(self.id);
                }
            }
        }
        fn on_load_error(&self,_browser:Option<&mut Browser>,frame:Option<&mut Frame>,_error_code:Errorcode,_error_text:Option<&CefString>,_failed_url:Option<&CefString>){
            if let Some(state)=self.state.upgrade()&&frame.is_some_and(|f|f.is_main()!=0){
                if let Some(c)=state.chrome.borrow().as_ref(){c.load_failed(self.id);}
                state.sync_chrome();
            }
        }
        fn on_load_end(&self, _browser: Option<&mut Browser>, frame: Option<&mut Frame>, status_code: i32) {
            let Some(state) = self.state.upgrade() else { return; };
            if (200..400).contains(&status_code) && frame.as_ref().is_some_and(|f|f.is_main()!=0) {tab_visual::check_workflow(&state,self.id);}
            if !(200..400).contains(&status_code) || state.policy_private(self.id)
                || state.tabs.borrow().get(self.id).is_none() { return; }
            let Some(frame) = frame.filter(|frame| frame.is_main() != 0) else { return; };
            let address = CefString::from(&frame.url()).to_string();
            let title = state.captions.borrow().get(&self.id).cloned().unwrap_or_default();
            if let Some(profile) = state.profile.borrow_mut().as_mut() {
                profile.visit(&address, &title);
            }
            state.persist_session();
            state.sync_chrome();
        }
    }
}

wrap_display_handler! {
    struct Location { state: Shared<State>, id: TabId }
    impl DisplayHandler {
        fn on_favicon_urlchange(&self,browser:Option<&mut Browser>,urls:Option<&mut CefStringList>){
            if let (Some(browser),Some(urls))=(browser,urls){tab_visual::receive(&self.state,self.id,browser,urls);}
        }
        fn on_address_change(&self, _browser: Option<&mut Browser>, frame: Option<&mut Frame>, url: Option<&CefString>) {
            if !frame.is_some_and(|f| f.is_main() != 0) { return; }
            let Some(url) = url.and_then(|s| content_address(&s.to_string())) else { return };
            let active = self.state.tabs.borrow().active() == Some(self.id);
            if active && !self.state.omnibox.editing.get() { self.state.set_address(if url.as_str() == BLANK_TAB { "" } else { url.as_str() }); }
            let detached_address=self.state.window_routes.borrow().values().find(|r|r.active==self.id).map(|r|r.address.clone());
            if let Some(address)=detached_address {
                if address.has_focus()==0 {address.set_text(Some(&CefString::from(if url.as_str()==BLANK_TAB {""}else{url.as_str()})));}
            }
            let changed = self.state.tabs.borrow().get(self.id).is_some_and(|tab| tab.url != url);
            if changed { self.state.visuals.borrow_mut().clear_workflow(self.id); }
            let blank=url.as_str()==BLANK_TAB;
            self.state.tabs.borrow_mut().update_url(self.id, url);
            if let Some(c)=self.state.chrome.borrow().as_ref(){c.committed(self.id,blank);}
            self.state.sync_tab_visual(self.id);
            if changed {tab_visual::check_workflow(&self.state,self.id);}
            if changed && let Ok(sessions) = self.state.pip_controllers.try_borrow()
                && let Some(controller) = sessions.get(&self.id)
            {
                controller.cancel();
                self.state.tabs.borrow_mut().set_hold(self.id, pip::PENDING_HOLD, false);
            }
        }
        fn on_fullscreen_mode_change(&self, browser: Option<&mut Browser>, fullscreen: i32) {
            self.state.page_fullscreen_changed(self.id, browser, fullscreen != 0);
        }
        fn on_title_change(&self, browser: Option<&mut Browser>, title: Option<&CefString>) {
            if let Some(title) = title {
                let text: String = title.to_string().chars().filter(|c| !c.is_control())
                    .take(160).collect();
                if !text.is_empty() && self.state.fixture_origin.is_none()
                    && self.state.tabs.borrow().get(self.id).is_some() {
                    self.state.captions.borrow_mut().insert(self.id, text);
                    self.state.redraw_strip();
                }
            }
            let Some(origin) = self.state.fixture_origin.as_ref() else { return; };
            let Some(text) = title.map(ToString::to_string) else { return; };
            let Some(frame) = browser.and_then(|b| b.main_frame()) else { return; };
            let address = CefString::from(&frame.url()).to_string();
            if !self.state.is_fixture(&address) { return; }
            let event = match text.as_str() {
                "HWIGOAT_FIXTURE_FS_VIDEO" => Some("HWIGOAT_FIXTURE_FS_VIDEO"),
                "HWIGOAT_FIXTURE_FS_OFF" => Some("HWIGOAT_FIXTURE_FS_OFF"),
                "HWIGOAT_FIXTURE_FS_ERROR" => Some("HWIGOAT_FIXTURE_FS_ERROR"),
                _ => None,
            };
            if let Some(event) = event && self.state.active_tab() == Some(self.id) {
                self.state.fixture_fullscreen_dom.set(Some((self.id, event)));
                self.state.report_fixture_fullscreen();
            }
            if text == "HWIGOAT_FIXTURE_VIDEO_READY" && self.state.active_tab() == Some(self.id) {
                self.state.report_smoke_rendered(self.id);
            }
            if text == "HWIGOAT_FIXTURE_READY" {
                {
                    let mut tabs = self.state.tabs.borrow_mut();
                    if let Some(holds) = tabs.get(self.id)
                        .filter(|t| t.url.origin() == *origin && t.url.path() == "/fixture")
                        .map(|t| t.holds.clone())
                    {
                        tabs.set_observation(self.id, true, holds);
                        println!("HWIGOAT_FIXTURE_READY tab={}", self.id);
                    }
                }
                self.state.request_probe(self.id, &frame);
            }
            if self.state.active_tab() == Some(self.id) {
                self.state.with_metrics(|ledger| ledger.acknowledge(self.id, &text));
            }
        }
    }
}

wrap_focus_handler! {
    struct RecentSiteFocus { state: std::rc::Weak<State>, id: TabId }
    impl FocusHandler {
        fn on_got_focus(&self, _browser:Option<&mut Browser>) {
            if let Some(state)=self.state.upgrade().filter(|s|s.active_tab()==Some(self.id)) {
                state.dismiss_recent_downloads();
            }
        }
    }
}

#[cfg(target_os = "windows")]
wrap_task! {
    struct RestoreFromSite { state: std::rc::Weak<State>, id: TabId }
    impl Task {
        fn execute(&self) {
            if let Some(state)=self.state.upgrade() && state.active_tab()==Some(self.id) {
                state.act(Action::RestoreClosed);
            }
        }
    }
}

#[cfg(target_os = "windows")]
wrap_keyboard_handler! {
    struct SiteKeyboard { state: std::rc::Weak<State>, id: TabId }
    impl KeyboardHandler {
        fn on_pre_key_event(&self, _browser: Option<&mut Browser>, event: Option<&KeyEvent>,
            _os_event: Option<&mut cef::sys::MSG>, _keyboard_shortcut: Option<&mut i32>) -> i32 {
            let Some(event)=event else{return 0;};
            use cef::sys::cef_event_flags_t as F;
            const REQUIRED:u32=(F::CEF_EVENTFLAG_CONTROL_DOWN.0|F::CEF_EVENTFLAG_SHIFT_DOWN.0) as u32;
            const FORBIDDEN:u32=(F::CEF_EVENTFLAG_ALT_DOWN.0|F::CEF_EVENTFLAG_COMMAND_DOWN.0|F::CEF_EVENTFLAG_ALTGR_DOWN.0) as u32;
            if event.type_!=KeyEventType::RAWKEYDOWN || event.is_system_key!=0 ||
                event.windows_key_code!=b'T' as i32 || event.modifiers&REQUIRED!=REQUIRED ||
                event.modifiers&FORBIDDEN!=0 {return 0;}
            let Some(state)=self.state.upgrade()else{return 0;};
            if state.active_tab()!=Some(self.id){return 0;}
            // The rendered page does not share the trusted chrome accelerator.
            // Consume exactly this browser shortcut and defer view creation.
            if !state.policy_private(self.id) && event.modifiers&(F::CEF_EVENTFLAG_IS_REPEAT.0 as u32)==0 {
                chrome_bridge::trace("restore: site shortcut");
                let mut task=RestoreFromSite::new(self.state.clone(),self.id);
                let _=post_task(ThreadId::UI,Some(&mut task));
            }
            1
        }
    }
}

wrap_client! {
    struct LabClient { state: Shared<State>, id: TabId }
    impl Client {
        #[cfg(target_os = "windows")]
        fn keyboard_handler(&self) -> Option<KeyboardHandler> {
            Some(SiteKeyboard::new(Shared::downgrade(&self.state),self.id))
        }
        fn focus_handler(&self) -> Option<FocusHandler> {
            Some(RecentSiteFocus::new(Shared::downgrade(&self.state),self.id))
        }
        fn display_handler(&self) -> Option<DisplayHandler> { Some(Location::new(self.state.clone(), self.id)) }
        fn request_handler(&self) -> Option<RequestHandler> { Some(WebOnly::new(self.state.fixture_origin.clone())) }
        fn life_span_handler(&self) -> Option<LifeSpanHandler> { Some(InAppLinks::new(Shared::downgrade(&self.state), self.id)) }
        fn load_handler(&self) -> Option<LoadHandler> { Some(CompletePage::new(Shared::downgrade(&self.state), self.id)) }
        fn download_handler(&self) -> Option<DownloadHandler> {
            Some(SiteDownloads::new(Shared::downgrade(&self.state), self.id,
                !self.state.private.borrow().contains(&self.id)))
        }
    }
}

wrap_button_delegate! {
    struct SecondaryCloseNoticeButton { state: Shared<State>, wid: WindowId, return_tab: bool }
    impl ViewDelegate {}
    impl ButtonDelegate {
        fn on_button_pressed(&self,_button:Option<&mut Button>){
            if self.return_tab{self.state.return_notice_tab(self.wid);}
            else{self.state.dismiss_secondary_close_notice(self.wid);}
        }
    }
}
wrap_button_delegate! {
    struct WindowCommand { state: Shared<State>, wid: WindowId, action: Action }
    impl ViewDelegate {}
    impl ButtonDelegate {
        fn on_button_pressed(&self,_button:Option<&mut Button>){self.state.route_window(self.wid,self.action);}
    }
}
wrap_textfield_delegate! {
    struct WindowAddress { state: Shared<State>, wid: WindowId }
    impl ViewDelegate {}
    impl TextfieldDelegate {
        fn on_keyboard_event(&self,_field:Option<&mut Textfield>,event:Option<&KeyboardInputEvent>)->i32 {
            let Some(e)=event else{return 0;};
            let enter:cef::sys::cef_dom_key_t=DomKey::ENTER.into();
            if e.type_==KeyEventType::RAWKEYDOWN && e.is_system_key==0 && e.windows_key_code==13 && e.dom_key==enter as u32 && e.modifiers==0 {
                self.state.route_window(self.wid,Action::Navigate);return 1;
            }
            0
        }
    }
}
wrap_button_delegate! {
    struct ReturnWindowButton { state: Shared<State>, wid: WindowId }
    impl ViewDelegate {}
    impl ButtonDelegate {
        fn on_button_pressed(&self,_button:Option<&mut Button>){self.state.request_return(self.wid);}
    }
}
wrap_window_delegate! {
    struct DetachedWindow { state: Shared<State>, id: TabId, wid: WindowId }
    impl ViewDelegate {
        fn preferred_size(&self, _view: Option<&mut View>) -> Size { Size { width: 1000, height: 700 } }
    }
    impl PanelDelegate {}
    impl WindowDelegate {
        fn window_runtime_style(&self) -> RuntimeStyle { RuntimeStyle::ALLOY }
        fn on_window_created(&self, window: Option<&mut Window>) {
            if let Some(window)=window {
                let Some(layout)=window.set_to_box_layout(Some(&BoxLayoutSettings{cross_axis_alignment:AxisAlignment::STRETCH,..Default::default()})) else{return;};
                let (Some(bar),Some(body),Some(strip))=(panel_create(None),panel_create(None),panel_create(None)) else{return;};
                strip.set_to_box_layout(Some(&BoxLayoutSettings{horizontal:1,..Default::default()}));
                let Some(row)=bar.set_to_box_layout(Some(&BoxLayoutSettings{horizontal:1,between_child_spacing:4,..Default::default()})) else{return;};
                body.set_to_box_layout(Some(&BoxLayoutSettings{cross_axis_alignment:AxisAlignment::STRETCH,..Default::default()}));
                let mut delegate=WindowAddress::new(self.state.clone(),self.wid);
                let Some(address)=textfield_create(Some(&mut delegate)) else{return;};
                address.set_placeholder_text(Some(&CefString::from("주소 입력 또는 검색")));
                if let Some(tab)=self.state.tabs.borrow().get(self.id) {
                    if tab.url.as_str()!=BLANK_TAB {address.set_text(Some(&CefString::from(tab.url.as_str())));}
                }
                for (label,action) in [("Back",Action::Back),("Forward",Action::Forward),("Reload",Action::Reload)] {
                    let mut d=WindowCommand::new(self.state.clone(),self.wid,action);
                    let Some(b)=label_button_create(Some(&mut d),Some(&CefString::from(label))) else{return;};
                    bar.add_child_view(Some(&mut View::from(&b)));
                }
                let mut av=View::from(&address);
                bar.add_child_view(Some(&mut av));row.set_flex_for_view(Some(&mut av),1);
                let mut d=WindowCommand::new(self.state.clone(),self.wid,Action::Navigate);
                let Some(go)=label_button_create(Some(&mut d),Some(&CefString::from("이동"))) else{return;};
                bar.add_child_view(Some(&mut View::from(&go)));
                let mut add=WindowCommand::new(self.state.clone(),self.wid,Action::Add);
                let Some(plus)=label_button_create(Some(&mut add),Some(&CefString::from("＋")))else{return;};
                plus.set_accessible_name(Some(&CefString::from("새 탭")));
                plus.set_tooltip_text(Some(&CefString::from("새 탭 (Ctrl+T)")));
                bar.add_child_view(Some(&mut View::from(&plus)));
                window.set_accelerator(101,b'L' as i32,0,1,0,1);
                window.set_accelerator(102,b'T' as i32,0,1,0,1);
                window.set_accelerator(103,b'W' as i32,0,1,0,1);
                window.set_accelerator(104,9,0,1,0,1);
                window.set_accelerator(114,9,1,1,0,1);
                window.set_accelerator(105,b'P' as i32,1,1,0,1); // Ctrl+Shift+P
                window.set_accelerator(113,b'M' as i32,1,1,0,1); // Ctrl+Shift+M
                let mut back=ReturnWindowButton::new(self.state.clone(),self.wid);
                let Some(return_button)=label_button_create(Some(&mut back),Some(&CefString::from("원래 창으로 돌아가기"))) else{return;};
                bar.add_child_view(Some(&mut View::from(&return_button)));
                let Some(close_notice)=panel_create(None)else{return;};
                close_notice.set_to_box_layout(Some(&BoxLayoutSettings{horizontal:1,between_child_spacing:8,..Default::default()}));
                let Some(close_notice_text)=label_button_create(None,Some(&CefString::from("라이브 탭 닫기 보호")))else{return;};
                close_notice_text.set_focusable(0);
                close_notice.add_child_view(Some(&mut View::from(&close_notice_text)));
                for (label,return_tab) in [("이 탭을 원래 창으로 반환",true),("안내 닫기",false)]{
                    let mut d=SecondaryCloseNoticeButton::new(self.state.clone(),self.wid,return_tab);
                    let Some(button)=label_button_create(Some(&mut d),Some(&CefString::from(label)))else{return;};
                    close_notice.add_child_view(Some(&mut View::from(&button)));
                }
                close_notice.set_visible(0);
                window.add_child_view(Some(&mut View::from(&strip)));
                window.add_child_view(Some(&mut View::from(&bar)));
                window.add_child_view(Some(&mut View::from(&close_notice)));
                let mut bv=View::from(&body);
                window.add_child_view(Some(&mut bv));layout.set_flex_for_view(Some(&mut bv),1);
                self.state.window_routes.borrow_mut().insert(self.wid,WindowRoute{tabs:vec![self.id],strip,close_notice,close_notice_text,close_notice_target:None,active:self.id,body,address});
                self.state.live_windows.borrow_mut().insert(self.wid);
                window.set_title(Some(&CefString::from("Hwigoat Rust | 분리된 탭")));
            }
        }
        fn on_accelerator(&self,_window:Option<&mut Window>,command_id:i32)->i32{
            if command_id==113{if _window.is_some(){self.state.mute_active_window_tab(self.wid);}return 1;}
            if command_id==105{if _window.is_some(){self.state.route_window(self.wid,Action::Pip);}return 1;}
            let action=match command_id{101=>Action::FocusAddress,102=>Action::Add,103=>Action::Close,104=>Action::NextTab,114=>Action::PreviousTab,_=>return 0};
            self.state.route_window(self.wid,action);
            1
        }
        fn can_close(&self, window: Option<&mut Window>) -> i32 {
            if window.is_none(){return 0;}
            i32::from(self.state.detached_close_allowed(self.wid,self.id))
        }
        fn on_window_destroyed(&self,_window:Option<&mut Window>){
            self.state.window_destroyed(self.wid);
        }
    }
}

wrap_task! {
    struct ReleaseHiddenRecent { state:std::rc::Weak<State> }
    impl Task {
        fn execute(&self){
            let Some(state)=self.state.upgrade()else{return;};
            if state.native_theme_enabled() && state.recent_tab.get().is_none(){
                let panel=state.recent_panel.borrow_mut().take();
                if let Some(panel)=panel { panel.destroy(); }
            }
        }
    }
}

wrap_task! {
    struct ReleaseClosedPanel { state:std::rc::Weak<State> }
    impl Task {
        fn execute(&self){
            let Some(state)=self.state.upgrade()else{return;};
            if state.chrome.borrow().is_none() && state.panel.section.get().is_none(){
                state.panel.release_details();
            }
        }
    }
}
wrap_task! {
    struct ChromeWindowSync { state:std::rc::Weak<State> }
    impl Task {
        fn execute(&self){if let Some(state)=self.state.upgrade(){state.sync_chrome();}}
    }
}
wrap_window_delegate! {
    struct LabWindow { state: Shared<State> }
    impl ViewDelegate {
        fn preferred_size(&self, _view: Option<&mut View>) -> Size {
            Size { width: 1100, height: 720 }
        }
    }
    impl PanelDelegate {}
    impl WindowDelegate {
        fn window_runtime_style(&self) -> RuntimeStyle { RuntimeStyle::ALLOY }
        // Normal browser: one integrated tab/title bar. Isolated fixtures
        // keep their existing native frame and benchmark controls.
        fn is_frameless(&self,_window:Option<&mut Window>)->i32{i32::from(self.state.fixture_origin.is_none() && !std::env::var_os("HWIGOAT_DEV_NATIVE_CHROME").is_some_and(|v| v == "1"))}
        fn can_resize(&self,_window:Option<&mut Window>)->i32{1}
        fn can_maximize(&self,_window:Option<&mut Window>)->i32{1}
        fn can_minimize(&self,_window:Option<&mut Window>)->i32{1}
        fn on_window_bounds_changed(&self,_window:Option<&mut Window>,_bounds:Option<&Rect>){
            if self.state.fixture_origin.is_none(){
                let mut task=ChromeWindowSync::new(Shared::downgrade(&self.state));
                let _=post_task(ThreadId::UI,Some(&mut task));
            }
        }
        fn on_window_activation_changed(&self,_window:Option<&mut Window>,active:i32){
            if active==0 {self.state.dismiss_recent_downloads();}
            if active!=0&&self.state.fixture_origin.is_none(){
                if let Some(id)=self.state.active_tab(){tab_visual::check_workflow(&self.state,id);}
                let mut task=ChromeWindowSync::new(Shared::downgrade(&self.state));
                let _=post_task(ThreadId::UI,Some(&mut task));
            }
        }
        fn on_window_fullscreen_transition(&self,_window:Option<&mut Window>,completed:i32){
            if completed!=0&&self.state.fixture_origin.is_none(){
                let mut task=ChromeWindowSync::new(Shared::downgrade(&self.state));
                let _=post_task(ThreadId::UI,Some(&mut task));
            }
        }
        fn on_window_created(&self, window: Option<&mut Window>) {
            let Some(window) = window else { return };
            self.state.live_windows.borrow_mut().insert(MAIN_WINDOW);
            // Developer-only, process-local comparison path. Default HTML chrome
            // and its isolated context remain unchanged. Never enable for fixtures.
            let native_chrome = self.state.fixture_origin.is_none()
                && std::env::var_os("HWIGOAT_DEV_NATIVE_CHROME").is_some_and(|v| v == "1");
            if self.state.fixture_origin.is_none() && !native_chrome {
                self.state.install_chrome(window);return;
            }
            if native_chrome {
                chrome_bridge::trace("dev native chrome: skipping dedicated chrome BrowserView/context");
            }
            let (Some(strip),Some(toolbar),Some(content),Some(management)) = (panel_create(None),panel_create(None),panel_create(None),panel_create(None)) else { return };
            let Some(layout) = window.set_to_box_layout(Some(&BoxLayoutSettings { cross_axis_alignment: AxisAlignment::STRETCH, ..Default::default() })) else { return };
            let row = BoxLayoutSettings { horizontal: 1, between_child_spacing: 4, inside_border_horizontal_spacing: 8, inside_border_vertical_spacing: 4, ..Default::default() };
            strip.set_to_box_layout(Some(&row));
            if toolbar.set_to_box_layout(Some(&row)).is_none() { return; }
            let Some(address_bar) = panel_create(None) else { return };
            let Some(address_layout) = address_bar.set_to_box_layout(Some(&row)) else { return };
            if content.set_to_box_layout(Some(&BoxLayoutSettings {
                cross_axis_alignment: AxisAlignment::STRETCH, ..Default::default()
            })).is_none() { return; }
            management.set_to_fill_layout();
            management.set_visible(0);
            let mut addr_delegate = AddressDelegate::new(self.state.clone());
            let Some(address) = textfield_create(Some(&mut addr_delegate)) else { return };
            address.set_placeholder_text(Some(&CefString::from("주소 입력 또는 Google 검색")));
            address.set_accessible_name(Some(&CefString::from("주소 입력 또는 Google 검색")));
            for (name,action) in [("Back", Action::Back), ("Forward", Action::Forward), ("Reload", Action::Reload), ("홈", Action::Home), ("+ Tab", Action::Add), ("Close tab", Action::Close), ("Video PIP", Action::Pip)] {
                append_button(&self.state, &toolbar, name, action);
            }
            if self.state.fixture_origin.is_some() {
                append_button(&self.state, &toolbar, "Reclaim fixture tabs", Action::TrimFixtures);
                address.set_read_only(1);
            }
            if native_chrome {
                append_button(&self.state,&toolbar,"탭 복제",Action::DuplicateNativeTab);
                append_button(&self.state,&toolbar,"탭 검색",Action::OpenNativeTabs);
            }
            self.state.panel.install_buttons(&self.state, &toolbar, self.state.fixture_origin.is_some());
            let mut address_view = View::from(&address);
            address_bar.add_child_view(Some(&mut address_view));
            address_layout.set_flex_for_view(Some(&mut address_view),1);
            append_button(&self.state, &address_bar, "이동", Action::Navigate);
            window.add_child_view(Some(&mut View::from(&strip)));
            self.state.strip.replace(Some(strip.clone()));
            self.state.fullscreen_chrome.replace(vec![strip, toolbar.clone(), address_bar.clone()]);
            window.add_child_view(Some(&mut View::from(&toolbar)));
            window.add_child_view(Some(&mut View::from(&address_bar)));
            // Keep a trusted exit control outside the renderer in page-owned fullscreen.
            let Some(notice) = panel_create(None) else { return };
            notice.set_to_box_layout(Some(&row));
            append_button(&self.state, &notice, "페이지 전체 화면 종료 (Esc)", Action::ExitPageFullscreen);
            notice.set_visible(0);
            window.add_child_view(Some(&mut View::from(&notice)));
            self.state.fullscreen_notice.replace(Some(notice));
            let mut content_view = View::from(&content);
            window.add_child_view(Some(&mut content_view));
            layout.set_flex_for_view(Some(&mut content_view),1);
            let mut management_view = View::from(&management);
            window.add_child_view(Some(&mut management_view));
            layout.set_flex_for_view(Some(&mut management_view),1);
            self.state.panel.root.replace(Some(management));
            window.set_title(Some(&CefString::from(TITLE)));
            self.state.window.replace(Some(window.clone()));
            self.state.address.replace(Some(address));
            self.state.content.replace(Some(content));
            window.set_accelerator(101, b'L' as i32, 0, 1, 0, 1);
            window.set_accelerator(102, b'T' as i32, 0, 1, 0, 1);
            window.set_accelerator(103, b'W' as i32, 0, 1, 0, 1);
            window.set_accelerator(104, 9, 0, 1, 0, 1); // Ctrl+Tab
            window.set_accelerator(114, 9, 1, 1, 0, 1); // Ctrl+Shift+Tab
            window.set_accelerator(105, b'P' as i32, 1, 1, 0, 1); // Ctrl+Shift+P
            window.set_accelerator(106, b'J' as i32, 0, 1, 0, 1); // Ctrl+J
            window.set_accelerator(107, b'H' as i32, 0, 1, 0, 1);
            window.set_accelerator(108, b'D' as i32, 0, 1, 0, 1);
            window.set_accelerator(109, b'N' as i32, 1, 1, 0, 1);
            window.set_accelerator(110, 0x7a, 0, 0, 0, 1); // F11
            window.set_accelerator(111, 0x1b, 0, 0, 0, 1); // Esc
            window.set_accelerator(112, b'T' as i32, 1, 1, 0, 1); // Ctrl+Shift+T
            if native_chrome {window.set_accelerator(115,b'A' as i32,1,1,0,1);window.set_accelerator(113,b'M' as i32,1,1,0,1);} // Ctrl+Shift+M
            self.state.initial_tabs();
            self.state.apply_chrome_theme();
            window.show();
            if self.state.profile.borrow().as_ref().is_some_and(|p| p.is_preview() && p.saved.auto_update) {
                self.state.act(Action::CheckUpdate);
            }
        }
        fn on_accelerator(&self, _window: Option<&mut Window>, command_id: i32) -> i32 {
            if command_id==113{
                if _window.is_some() && self.state.fixture_origin.is_none() && self.state.chrome.borrow().is_none(){self.state.mute_active_window_tab(MAIN_WINDOW);return 1;}
                return 0;
            }
            if command_id==111 && self.state.dismiss_recent_downloads() {return 1;}
            let action = match command_id {
                115 if self.state.native_theme_enabled() => Action::OpenNativeTabs,
                101 => Action::FocusAddress,
                102 => Action::Add,
                103 => Action::Close,
                104 => Action::NextTab,
                114 => Action::PreviousTab,
                105 => Action::Pip,
                106 => Action::Panel(Section::Downloads),
                107 => Action::Panel(Section::History),
                108 => Action::BookmarkActive,
                109 => Action::AddPrivate,
                110 => Action::BrowserFullscreen,
                112 => { chrome_bridge::trace("restore: window accelerator"); Action::RestoreClosed },
                111 if self.state.page_fullscreen.get().is_some() => Action::ExitPageFullscreen,
                111 if self.state.panel.section.get().is_some()=>Action::ClosePanel,
                111 if self.state.manual_fullscreen.get()=>Action::BrowserFullscreen,
                _ => return 0,
            };
            self.state.act(action);
            1
        }
        fn can_close(&self, _window: Option<&mut Window>) -> i32 {
            if !self.state.main_close_allowed(){return 0;}
            if !self.state.last_tab_committed.get()
                && !self.state.commit_before_close(self.state.session_snapshot())
            {
                return 0;
            }
            let views: Vec<_> = self.state.views.borrow().values().cloned().collect();
            let mut ready = true;
            for view in views {
                if let Some(host) = view.browser().and_then(|b| b.host()) {
                    ready &= host.try_close_browser() != 0;
                }
            }
            if ready{if let Some(c)=self.state.chrome.borrow().as_ref(){if let Some(h)=c.view.browser().and_then(|b|b.host()){ready=h.try_close_browser()!=0;}}}
            i32::from(ready)
        }
        fn on_window_destroyed(&self, _window: Option<&mut Window>) {
            self.state.window_destroyed(MAIN_WINDOW);
        }
    }
}

wrap_browser_process_handler! {
    struct Start { state: Shared<State> }
    impl BrowserProcessHandler {
        fn on_context_initialized(&self) {
            let mut delegate = LabWindow::new(self.state.clone());
            if window_create_top_level(Some(&mut delegate)).is_none() {
                self.state.failed.set(true);
                quit_message_loop();
            }
        }
    }
}

wrap_app! {
    struct LabApp { state: Shared<State> }
    impl App {
        fn browser_process_handler(&self) -> Option<BrowserProcessHandler> {
            Some(Start::new(self.state.clone()))
        }
    }
}

struct LabDirectory(PathBuf);

impl LabDirectory {
    fn create(base: &Path) -> std::io::Result<Self> {
        // Atomic create, no reuse / no deletion of an existing user's directory.
        for attempt in 0..64 {
            let path = base.join(format!("hwigoat-rust-cef-{}-{attempt}", std::process::id()));
            let builder = std::fs::DirBuilder::new();
            #[cfg(unix)]
            let builder = {
                use std::os::unix::fs::DirBuilderExt;
                let mut builder = builder;
                builder.mode(0o700);
                builder
            };
            match builder.create(&path) {
                Ok(()) => return Ok(Self(path)),
                Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => continue,
                Err(e) => return Err(e),
            }
        }
        Err(std::io::Error::new(
            std::io::ErrorKind::AlreadyExists,
            "video profile directory unavailable",
        ))
    }
}

impl Drop for LabDirectory {
    fn drop(&mut self) {
        let _ = std::fs::remove_dir_all(&self.0);
    }
}

#[cfg(target_os = "windows")]
#[unsafe(no_mangle)]
unsafe extern "C" fn RunWinMain(
    instance: sys::HINSTANCE,
    _command_line: *mut u16,
    _show: i32,
    sandbox_info: *mut u8,
    // Opaque cef_version_info_t*, matching the pinned CEF bootstrap ABI.
    _version_info: *mut std::ffi::c_void,
) -> i32 {
    run(&MainArgs { instance }, sandbox_info)
}

// CEF owns the sandbox info from its bootstrap. NULL is allowed only on Linux.
#[allow(clippy::not_unsafe_ptr_arg_deref)]
pub fn run(main: &MainArgs, sandbox_info: *mut u8) -> i32 {
    let _ = api_hash(sys::CEF_API_VERSION_LAST, 0);
    #[cfg(target_os = "windows")]
    if sandbox_info.is_null() {
        eprintln!("Run inside the official CEF sandbox bootstrap.");
        return 1;
    }
    let result = execute_process(Some(main), None, sandbox_info);
    if result >= 0 {
        return result;
    }

    let launch = match Launch::parse(
        std::env::args_os()
            .skip(1)
            .map(|arg| arg.into_string().unwrap_or_default()),
    ) {
        Ok(launch) => launch,
        Err(e) => {
            eprintln!("CEF browser launch rejected: {e}");
            return 2;
        }
    };
    let metrics = if let Some(path) = launch.metrics {
        match Ledger::open(&path) {
            Ok(metrics) => Some(metrics),
            Err(e) => {
                eprintln!("Could not create new fixture metrics file: {e}");
                return 1;
            }
        }
    } else {
        None
    };
    let smoke_marker = if let Some(path) = launch.smoke_marker {
        match OpenOptions::new().write(true).create_new(true).open(path) {
            Ok(file) => Some(file),
            Err(e) => {
                eprintln!("Could not create new video smoke marker: {e}");
                return 1;
            }
        }
    } else {
        None
    };
    let profile = if launch.fixture_origin.is_none() {
        match Profile::open() {
            Ok(profile) => Some(profile),
            Err(e) => {
                eprintln!("Cannot load the isolated CEF Beta 3 profile: {e}");
                return 1;
            }
        }
    } else {
        None
    };
    let dir = match LabDirectory::create(&std::env::temp_dir()) {
        Ok(dir) => dir,
        Err(e) => {
            eprintln!("Lab profile: {e}");
            return 1;
        }
    };
    let root_path = profile.as_ref().map_or(dir.0.clone(), |p| p.root.clone());
    let cache_path = profile.as_ref().map_or_else(CefString::default, |p| {
        CefString::from(p.site_cache().to_string_lossy().as_ref())
    });
    let state = Shared::new(State {
        chrome: RefCell::default(),
        recent_panel: RefCell::default(),
        recent_tab: Cell::new(None),
        tabs: RefCell::default(),
        views: RefCell::default(),
        detached: RefCell::default(),
        window_routes: RefCell::default(),
        next_window_id: Cell::new(2),
        live_windows: RefCell::default(),
        captions: RefCell::default(),
        closed_tabs: RefCell::default(),
        visuals: RefCell::default(),
        initial_pending: Cell::new(true),
        session_restore_guard: Cell::new(false),
        work_tabs: RefCell::default(),
        work_ready: Cell::new(false),
        work_failed: Cell::new(false),
        work_notice: RefCell::default(),
        work_choices: RefCell::default(),
        last_tab_committed: Cell::new(false),
        profile: RefCell::new(profile),
        private: RefCell::default(),
        panel: NativePanel::default(),
        downloads: RefCell::default(),
        update: RefCell::new(UpdateController::new()),
        update_timer: Cell::new(false),
        content: RefCell::default(),
        strip: RefCell::default(),
        native_tabs: RefCell::default(),
        native_toolbar_buttons: RefCell::default(),
        address: RefCell::default(),
        fullscreen_chrome: RefCell::default(),
        fullscreen_notice: RefCell::default(),
        manual_fullscreen: Cell::new(false),
        page_fullscreen: Cell::new(None),
        fixture_fullscreen_dom: Cell::new(None),
        omnibox: omnibox_view::OmniboxView::default(),
        window: RefCell::default(),
        pip_controllers: RefCell::default(),
        started: Instant::now(),
        home: launch.home.to_string(),
        fixture_origin: launch.fixture_origin,
        metrics: RefCell::new(metrics),
        smoke_marker: RefCell::new(smoke_marker),
        smoke_first_tab: Cell::new(None),
        failed: Cell::new(false),
    });
    let mut app = LabApp::new(state.clone());
    let settings = Settings {
        no_sandbox: 0,
        command_line_args_disabled: 1,
        root_cache_path: CefString::from(root_path.to_string_lossy().as_ref()),
        cache_path,
        // Avoid writing debug.log beside the installed browser.
        log_file: CefString::from(dir.0.join("cef.log").to_string_lossy().as_ref()),
        // Private views get a separate in-memory RequestContext; fixtures use the temp root.
        ..Default::default()
    };
    if initialize(Some(main), Some(&settings), Some(&mut app), sandbox_info) != 1 {
        eprintln!(
            "CEF initialization failed; sandbox and required runtime files must be available."
        );
        return 1;
    }
    run_message_loop();
    shutdown();
    i32::from(state.failed.get())
}
