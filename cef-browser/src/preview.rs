use crate::{
    BLANK_TAB, Pressure, TabId, Tabs, content_address, launch::Launch, metrics::Ledger, pip,
    typed_address, web_address,
};
use cef::*;
use std::{
    cell::{Cell, RefCell},
    collections::BTreeMap,
    fs::{File, OpenOptions},
    io::Write,
    path::{Path, PathBuf},
    rc::Rc as Shared,
    time::Instant,
};

const MAX_TABS: usize = 20;
const TITLE: &str = "Hwigoat Rust 1.3.0 | Integrated CEF";

#[derive(Clone, Copy)]
enum Action {
    Add,
    Close,
    Pip,
    TrimFixtures,
    Back,
    Forward,
    Reload,
    Navigate,
    FocusAddress,
    NextTab,
    Select(TabId),
}

pub(super) struct State {
    tabs: RefCell<Tabs>,
    views: RefCell<BTreeMap<TabId, BrowserView>>,
    captions: RefCell<BTreeMap<TabId, String>>,
    initial_pending: Cell<bool>,
    content: RefCell<Option<Panel>>,
    strip: RefCell<Option<Panel>>,
    address: RefCell<Option<Textfield>>,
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
    pub(super) fn active_tab(&self) -> Option<TabId> {
        self.tabs.borrow().active()
    }

    pub(super) fn pip_status(&self, id: TabId, status: &str, active: Option<bool>) {
        self.tabs
            .borrow_mut()
            .set_hold(id, pip::PENDING_HOLD, false);
        if let Some(active) = active {
            self.tabs.borrow_mut().set_hold(id, pip::HOLD, active);
        }
        if id == self.active_tab().unwrap_or_default()
            && let Some(window) = self.window.borrow().as_ref()
        {
            window.set_title(Some(&CefString::from(
                format!("{TITLE} | {status}").as_str(),
            )));
        }
    }

    fn toggle_pip(self: &Shared<Self>) {
        let Some(id) = self.active_tab() else { return };
        let Some(host) = self.active_browser().and_then(|b| b.host()) else {
            return;
        };
        let mut sessions = self.pip_controllers.borrow_mut();
        if let std::collections::btree_map::Entry::Vacant(slot) = sessions.entry(id) {
            let Some(controller) = pip::Controller::new(Shared::downgrade(self), id, &host) else {
                self.pip_status(id, "Video PIP unavailable", None);
                return;
            };
            slot.insert(controller);
        }
        if let Some(controller) = sessions.get(&id)
            && controller.start(&host)
        {
            // Keep the source tab while a UI-triggered request is pending.
            self.pip_status(id, "Changing video PIP...", None);
            self.tabs.borrow_mut().set_hold(id, pip::PENDING_HOLD, true);
        }
    }

    fn active_browser(&self) -> Option<Browser> {
        let id = self.tabs.borrow().active()?;
        self.views.borrow().get(&id)?.browser()
    }

    fn url_input(&self) -> Option<Textfield> {
        self.address.borrow().clone()
    }

    fn set_address(&self, value: &str) {
        if let Some(input) = self.url_input() {
            input.set_text(Some(&CefString::from(value)));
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
        if self.tabs.borrow().iter().count() >= MAX_TABS {
            if let Some(window) = self.window.borrow().as_ref() {
                window.set_title(Some(&CefString::from("Hwigoat Rust | Tab limit (20)")));
            }
            return;
        }
        let id = self.tabs.borrow_mut().create(url);
        self.select(id);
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

    fn select(self: &Shared<Self>, id: TabId) {
        let already_active = self.active_tab() == Some(id);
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
        if need_view && let Some(content) = content.as_ref() {
            let url = self
                .tabs
                .borrow()
                .get(id)
                .map(|tab| CefString::from(tab.url.as_str()));
            let mut client = LabClient::new(self.clone(), id);
            let mut delegate = ContentDelegate::new();
            let settings = BrowserSettings::default();
            if let Some(view) = browser_view_create(
                Some(&mut client),
                url.as_ref(),
                Some(&settings),
                None,
                None,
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
                return;
            }
        }
        let views: Vec<_> = self
            .views
            .borrow()
            .iter()
            .map(|(&id, v)| (id, v.clone()))
            .collect();
        // Hide the outgoing pane first; switching never creates a new window
        // and does not unload or reload an already resident CEF view.
        for (key, view) in &views {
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
    }

    fn close_active(self: &Shared<Self>) {
        let Some(id) = self.tabs.borrow().active() else {
            return;
        };
        let next = self.tabs.borrow().adjacent_to(id);
        self.tabs.borrow_mut().close(id);
        self.captions.borrow_mut().remove(&id);
        self.release_view(id);
        if let Some(next) = next {
            self.select(next);
        } else {
            self.add();
        }
    }

    fn release_view(&self, id: TabId) {
        self.with_metrics(|ledger| ledger.stop_if_tab(id, "closed"));
        self.pip_controllers.borrow_mut().remove(&id);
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
        let Some(strip) = self.strip.borrow().clone() else {
            return;
        };
        let buttons: Vec<_> = {
            let tabs = self.tabs.borrow();
            let captions = self.captions.borrow();
            let count = tabs.iter().count();
            tabs.iter()
                .map(|(id, tab)| {
                    let fallback = tab.url.host_str().unwrap_or("New tab");
                    let title = captions.get(&id).map_or(fallback, String::as_str);
                    let compact: String = if count > 8 {
                        String::new()
                    } else {
                        title.chars().take(12).collect()
                    };
                    let label = match (tabs.active() == Some(id), tab.resident) {
                        (true, _) => format!("[{id} {compact}]"),
                        (false, true) => format!("{id} {compact}"),
                        (false, false) => format!("{id} {compact} Z"),
                    };
                    (id, label, title.to_owned())
                })
                .collect()
        };
        strip.remove_all_child_views();
        for (id, label, title) in buttons {
            let mut delegate = ToolbarButton::new(self.clone(), Action::Select(id));
            if let Some(button) =
                label_button_create(Some(&mut delegate), Some(&CefString::from(label.as_str())))
            {
                button.set_tooltip_text(Some(&CefString::from(title.as_str())));
                button.set_maximum_size(Some(&Size {
                    width: 112,
                    height: 36,
                }));
                strip.add_child_view(Some(&mut View::from(&button)));
            }
        }
    }

    fn clear(&self) {
        self.with_metrics(|ledger| {
            ledger.stop("closed")?;
            ledger.flush()
        });
        self.pip_controllers.borrow_mut().clear();
        self.window.borrow_mut().take();
        self.address.borrow_mut().take();
        self.content.borrow_mut().take();
        self.strip.borrow_mut().take();
        self.views.borrow_mut().clear();
    }

    fn act(self: &Shared<Self>, a: Action) {
        match a {
            Action::Add => self.add(),
            Action::Select(id) => self.select(id),
            Action::Close => self.close_active(),
            Action::Pip => self.toggle_pip(),
            Action::TrimFixtures => self.trim_fixtures(),
            Action::FocusAddress => {
                if let Some(input) = self.url_input() {
                    input.request_focus();
                    input.select_all(0);
                }
            }
            Action::NextTab => {
                let next = self.tabs.borrow().active().and_then(|id| {
                    let tabs = self.tabs.borrow();
                    tabs.iter()
                        .find(|(key, _)| *key > id)
                        .or_else(|| tabs.iter().next())
                        .map(|(key, _)| key)
                });
                if let Some(id) = next {
                    self.select(id);
                }
            }
            Action::Navigate => {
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
                if let Some(frame) = self
                    .active_browser()
                    .and_then(|browser| browser.main_frame())
                {
                    frame.load_url(Some(&CefString::from(url.as_str())));
                }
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
    if let Some(button) = label_button_create(Some(&mut delegate), Some(&CefString::from(label))) {
        panel.add_child_view(Some(&mut View::from(&button)));
    }
}

wrap_textfield_delegate! {
    struct AddressDelegate { state: Shared<State> }
    impl ViewDelegate {}
    impl TextfieldDelegate {
        fn on_key_event(&self, _field: Option<&mut Textfield>, event: Option<&KeyEvent>) -> i32 {
            if event.is_some_and(|e| e.windows_key_code == 13 && e.type_ == KeyEventType::RAWKEYDOWN) {
                self.state.act(Action::Navigate);
                return 1;
            }
            0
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

wrap_request_handler! {
    struct WebOnly { fixture_origin: Option<url::Origin> }
    impl RequestHandler {
        fn on_before_browse(&self, _browser: Option<&mut Browser>, frame: Option<&mut Frame>, request: Option<&mut Request>, _user_gesture: i32, _redirect: i32) -> i32 {
            if frame.is_some_and(|f| f.is_main() != 0) {
                let target = request.and_then(|r| content_address(&CefString::from(&r.url()).to_string()));
                return i32::from(target.is_none_or(|url| self.fixture_origin.as_ref().is_some_and(|o| url.origin() != *o || url.path() != "/fixture")));

            }
            0
        }
    }
}

wrap_life_span_handler! {
    struct InAppLinks { state: std::rc::Weak<State> }
    impl LifeSpanHandler {
        fn on_before_popup(&self, _browser: Option<&mut Browser>, _frame: Option<&mut Frame>, _popup_id: i32, target_url: Option<&CefString>, _target_frame_name: Option<&CefString>, _target_disposition: WindowOpenDisposition, user_gesture: i32, _popup_features: Option<&PopupFeatures>, _window_info: Option<&mut WindowInfo>, _client: Option<&mut Option<Client>>, _settings: Option<&mut BrowserSettings>, _extra_info: Option<&mut Option<DictionaryValue>>, _no_js: Option<&mut i32>) -> i32 {
            // Cancel popup creation (and its window.opener). Explicit link
            // clicks can become tabs in our existing browser window.
            if user_gesture != 0
                && let Some(state) = self.state.upgrade()
                && state.fixture_origin.is_none()
                && let Some(url) = target_url.and_then(|url| web_address(&url.to_string()))
            {
                let mut task = DeferredTab::new(self.state.clone(), url.into());
                post_task(ThreadId::UI, Some(&mut task));
            }
            1
        }
    }
}

wrap_download_handler! {
    struct NoDownloads;
    impl DownloadHandler {
        fn on_before_download(&self, _browser: Option<&mut Browser>, _item: Option<&mut DownloadItem>, _name: Option<&CefString>, _callback: Option<&mut BeforeDownloadCallback>) -> i32 {
            1 // handled without calling Continue
        }
    }
}

wrap_display_handler! {
    struct Location { state: Shared<State>, id: TabId }
    impl DisplayHandler {
        fn on_address_change(&self, _browser: Option<&mut Browser>, frame: Option<&mut Frame>, url: Option<&CefString>) {
            if !frame.is_some_and(|f| f.is_main() != 0) { return; }
            let Some(url) = url.and_then(|s| content_address(&s.to_string())) else { return };
            let active = self.state.tabs.borrow().active() == Some(self.id);
            if active { self.state.set_address(if url.as_str() == BLANK_TAB { "" } else { url.as_str() }); }
            let changed = self.state.tabs.borrow().get(self.id).is_some_and(|tab| tab.url != url);
            self.state.tabs.borrow_mut().update_url(self.id, url);
            if changed && let Ok(sessions) = self.state.pip_controllers.try_borrow()
                && let Some(controller) = sessions.get(&self.id)
            {
                controller.cancel();
                self.state.tabs.borrow_mut().set_hold(self.id, pip::PENDING_HOLD, false);
            }
        }
        fn on_title_change(&self, browser: Option<&mut Browser>, title: Option<&CefString>) {
            if let Some(title) = title {
                let text: String = title.to_string().chars().filter(|c| !c.is_control())
                    .take(160).collect();
                if !text.is_empty() && self.state.fixture_origin.is_none() {
                    self.state.captions.borrow_mut().insert(self.id, text);
                    self.state.redraw_strip();
                }
            }
            let Some(origin) = self.state.fixture_origin.as_ref() else { return; };
            let Some(text) = title.map(ToString::to_string) else { return; };
            let Some(frame) = browser.and_then(|b| b.main_frame()) else { return; };
            let address = CefString::from(&frame.url()).to_string();
            if !self.state.is_fixture(&address) { return; }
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

wrap_client! {
    struct LabClient { state: Shared<State>, id: TabId }
    impl Client {
        fn display_handler(&self) -> Option<DisplayHandler> { Some(Location::new(self.state.clone(), self.id)) }
        fn request_handler(&self) -> Option<RequestHandler> { Some(WebOnly::new(self.state.fixture_origin.clone())) }
        fn life_span_handler(&self) -> Option<LifeSpanHandler> { Some(InAppLinks::new(Shared::downgrade(&self.state))) }
        fn download_handler(&self) -> Option<DownloadHandler> { Some(NoDownloads::new()) }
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
        fn on_window_created(&self, window: Option<&mut Window>) {
            let Some(window) = window else { return };
            let (Some(strip),Some(toolbar),Some(content)) = (panel_create(None),panel_create(None),panel_create(None)) else { return };
            let Some(layout) = window.set_to_box_layout(Some(&BoxLayoutSettings { cross_axis_alignment: AxisAlignment::STRETCH, ..Default::default() })) else { return };
            let row = BoxLayoutSettings { horizontal: 1, between_child_spacing: 4, inside_border_horizontal_spacing: 8, inside_border_vertical_spacing: 4, ..Default::default() };
            strip.set_to_box_layout(Some(&row));
            let Some(toolbar_layout) = toolbar.set_to_box_layout(Some(&row)) else { return };
            if content.set_to_box_layout(Some(&BoxLayoutSettings {
                cross_axis_alignment: AxisAlignment::STRETCH, ..Default::default()
            })).is_none() { return; }
            let mut addr_delegate = AddressDelegate::new(self.state.clone());
            let Some(address) = textfield_create(Some(&mut addr_delegate)) else { return };
            address.set_placeholder_text(Some(&CefString::from("https://")));
            for (name,action) in [("Back", Action::Back), ("Forward", Action::Forward), ("Reload", Action::Reload), ("+ Tab", Action::Add), ("Close tab", Action::Close), ("Video PIP", Action::Pip)] {
                append_button(&self.state, &toolbar, name, action);
            }
            if self.state.fixture_origin.is_some() {
                append_button(&self.state, &toolbar, "Reclaim fixture tabs", Action::TrimFixtures);
                address.set_read_only(1);
            }
            let mut address_view = View::from(&address);
            toolbar.add_child_view(Some(&mut address_view));
            toolbar_layout.set_flex_for_view(Some(&mut address_view),1);
            append_button(&self.state, &toolbar, "Go", Action::Navigate);
            window.add_child_view(Some(&mut View::from(&strip)));
            self.state.strip.replace(Some(strip));
            window.add_child_view(Some(&mut View::from(&toolbar)));
            let mut content_view = View::from(&content);
            window.add_child_view(Some(&mut content_view));
            layout.set_flex_for_view(Some(&mut content_view),1);
            window.set_title(Some(&CefString::from(TITLE)));
            self.state.window.replace(Some(window.clone()));
            self.state.address.replace(Some(address));
            self.state.content.replace(Some(content));
            window.set_accelerator(101, b'L' as i32, 0, 1, 0, 1);
            window.set_accelerator(102, b'T' as i32, 0, 1, 0, 1);
            window.set_accelerator(103, b'W' as i32, 0, 1, 0, 1);
            window.set_accelerator(104, 9, 0, 1, 0, 1); // Ctrl+Tab
            self.state.add();
            window.show();
        }
        fn on_accelerator(&self, _window: Option<&mut Window>, command_id: i32) -> i32 {
            let action = match command_id {
                101 => Action::FocusAddress,
                102 => Action::Add,
                103 => Action::Close,
                104 => Action::NextTab,
                _ => return 0,
            };
            self.state.act(action);
            1
        }
        fn can_close(&self, _window: Option<&mut Window>) -> i32 {
            let views: Vec<_> = self.state.views.borrow().values().cloned().collect();
            let mut ready = true;
            for view in views {
                if let Some(host) = view.browser().and_then(|b| b.host()) {
                    ready &= host.try_close_browser() != 0;
                }
            }
            i32::from(ready)
        }
        fn on_window_destroyed(&self, _window: Option<&mut Window>) {
            self.state.clear();
            quit_message_loop();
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
    let dir = match LabDirectory::create(&std::env::temp_dir()) {
        Ok(dir) => dir,
        Err(e) => {
            eprintln!("Lab profile: {e}");
            return 1;
        }
    };
    let state = Shared::new(State {
        tabs: RefCell::default(),
        views: RefCell::default(),
        captions: RefCell::default(),
        initial_pending: Cell::new(true),
        content: RefCell::default(),
        strip: RefCell::default(),
        address: RefCell::default(),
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
        root_cache_path: CefString::from(dir.0.to_string_lossy().as_ref()),
        // Avoid writing debug.log beside the installed browser.
        log_file: CefString::from(dir.0.join("cef.log").to_string_lossy().as_ref()),
        // Empty cache_path keeps web content storage in memory.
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
