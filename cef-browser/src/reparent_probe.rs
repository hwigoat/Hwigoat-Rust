//! Verification-branch-only experiment: same-process CEF Views reparenting.
//! Invoked only with the explicit loopback fixture and marker.
use cef::*;
use std::{cell::{Cell, RefCell}, fs::File, io::Write, rc::Rc, time::{Duration, Instant}};

struct Probe {
    url: String,
    origin: url::Origin,
    windows: RefCell<[Option<Window>; 2]>,
    view: RefCell<Option<BrowserView>>,
    title: RefCell<String>,
    marker: RefCell<File>,
    phase: Cell<u8>,
    browser_id: Cell<i32>,
    start: Instant,
    finished: Cell<bool>,
    app: Rc<super::State>,
}

pub(super) fn start(app: &Rc<super::State>) {
    let (Some(origin), Some(marker)) = (app.fixture_origin.clone(), app.smoke_marker.borrow_mut().take()) else {
        app.failed.set(true);
        quit_message_loop();
        return;
    };
    let probe = Rc::new(Probe {
        url: app.home.clone(), origin, windows: RefCell::default(), view: RefCell::default(),
        title: RefCell::default(), marker: RefCell::new(marker), phase: Cell::new(0),
        browser_id: Cell::new(-1), start: Instant::now(), finished: Cell::new(false), app: app.clone(),
    });
    let mut source = ProbeWindow::new(probe.clone(), 0);
    let mut target = ProbeWindow::new(probe.clone(), 1);
    if window_create_top_level(Some(&mut source)).is_none()
        || window_create_top_level(Some(&mut target)).is_none()
    {
        probe.finish(Some("could not create both Alloy windows"));
    } else {
        probe.schedule();
    }
}

impl Probe {
    fn finish(&self, failure: Option<&str>) {
        if self.finished.replace(true) { return; }
        let message = if let Some(failure) = failure {
            self.app.failed.set(true);
            format!("FAIL phase {}: {failure}", self.phase.get())
        } else { "PASS same CEF browser, same document and unsaved form after source close".into() };
        if writeln!(self.marker.borrow_mut(), "{message}").is_err() { self.app.failed.set(true); }
        let windows = self.windows.borrow().clone();
        for window in windows.into_iter().flatten() { window.close(); }
        if self.windows.borrow().iter().all(Option::is_none) { quit_message_loop(); }
    }
    fn schedule(self: &Rc<Self>) {
        let mut task = ProbeTick::new(self.clone());
        if post_delayed_task(ThreadId::UI, Some(&mut task), 150) == 0 {
            self.finish(Some("could not schedule UI verification"));
        }
    }
    fn tick(self: &Rc<Self>) -> Result<bool, &'static str> {
        if self.start.elapsed() > Duration::from_secs(28) { return Err("deadline elapsed"); }
        let window = self.windows.borrow().clone();
        let view = self.view.borrow().clone().ok_or("source has no browser view")?;
        let Some(browser) = view.browser() else { return Ok(false); };
        let phase = self.phase.get();
        if phase != 0 && browser.identifier() != self.browser_id.get() { return Err("CEF browser id changed"); }
        let Some(frame) = browser.main_frame() else { return Ok(false); };
        if CefString::from(&frame.url()).to_string() != self.url { return Ok(false); }
        let phase_title = self.title.borrow().clone();
        match phase {
            0 if phase_title == "reparent-fixture" && browser.is_loading() == 0 => {
                self.browser_id.set(browser.identifier());
                self.phase.set(1);
                frame.execute_java_script(Some(&CefString::from(
                    "window.hwigoatProbeNonce=crypto.randomUUID(); document.querySelector('input').value='unsaved probe input'; document.title='armed-'+window.hwigoatProbeNonce;"
                )), None, 0);
            }
            1 if phase_title.starts_with("armed-") => {
                let source = window[0].as_ref().ok_or("source window disappeared")?;
                let target = window[1].as_ref().ok_or("destination window disappeared")?;
                let mut child = View::from(&view);
                self.phase.set(2);
                source.remove_child_view(Some(&mut child));
                target.add_child_view(Some(&mut child));
                if source.child_view_count() != 0 || target.child_view_count() != 1 {
                    return Err("view was not reparented between the two windows");
                }
                target.show();
                target.layout();
                view.request_focus();
                let nonce = phase_title.strip_prefix("armed-").ok_or("no nonce")?;
                let check = format!("document.title=(window.hwigoatProbeNonce==={nonce} && document.querySelector('input').value==='unsaved probe input')?'moved-ok':'moved-lost'",
                    nonce=serde_json::to_string(nonce).map_err(|_| "cannot encode fixture nonce")?);
                frame.execute_java_script(Some(&CefString::from(check.as_str())), None, 0);
            }
            2 if phase_title == "moved-ok" => {
                let target = window[1].as_ref().ok_or("destination window missing before close")?;
                let mut target_view = View::from(target);
                if view.window().is_none_or(|host| host.is_same(Some(&mut target_view)) == 0) {
                    return Err("the view did not adopt the destination window");
                }
                self.phase.set(3);
                window[0].as_ref().ok_or("source window missing before close")?.close();
            }
            2 if phase_title == "moved-lost" => return Err("document or form changed after moving"),
            3 if window[0].is_none() && window[1].is_some() => {
                self.phase.set(4);
                frame.execute_java_script(Some(&CefString::from(
                    "document.title=(window.hwigoatProbeNonce && document.querySelector('input').value==='unsaved probe input')?'after-close-ok':'after-close-lost'"
                )), None, 0);
            }
            4 if phase_title == "after-close-ok" => return Ok(true),
            4 if phase_title == "after-close-lost" => return Err("document or form changed after source close"),
            _ => {}
        }
        Ok(false)
    }
}

wrap_task! {
    struct ProbeTick { probe: Rc<Probe> }
    impl Task {
        fn execute(&self) {
            if self.probe.finished.get() { return; }
            match self.probe.tick() {
                Ok(true) => self.probe.finish(None),
                Ok(false) => self.probe.schedule(),
                Err(message) => self.probe.finish(Some(message)),
            }
        }
    }
}

wrap_display_handler! {
    struct ProbeDisplay { probe: Rc<Probe> }
    impl DisplayHandler {
        fn on_title_change(&self, _browser: Option<&mut Browser>, title: Option<&CefString>) {
            if let Some(title) = title { self.probe.title.replace(title.to_string()); }
        }
    }
}
wrap_client! {
    struct ProbeClient { probe: Rc<Probe> }
    impl Client {
        fn display_handler(&self) -> Option<DisplayHandler> { Some(ProbeDisplay::new(self.probe.clone())) }
        fn request_handler(&self) -> Option<RequestHandler> {
            Some(super::WebOnly::new(Some(self.probe.origin.clone())))
        }
    }
}

wrap_window_delegate! {
    struct ProbeWindow { probe: Rc<Probe>, index: usize }
    impl ViewDelegate {
        fn preferred_size(&self, _view: Option<&mut View>) -> Size { Size { width: 700, height: 500 } }
    }
    impl PanelDelegate {}
    impl WindowDelegate {
        fn window_runtime_style(&self) -> RuntimeStyle { RuntimeStyle::ALLOY }
        fn can_close(&self, _window: Option<&mut Window>) -> i32 { 1 }
        fn on_window_created(&self, window: Option<&mut Window>) {
            let Some(window) = window else { return; };
            self.probe.windows.borrow_mut()[self.index] = Some(window.clone());
            window.set_to_fill_layout();
            window.set_title(Some(&CefString::from(if self.index == 0 {"Probe source"} else {"Probe destination"})));
            if self.index == 0 {
                let mut client = ProbeClient::new(self.probe.clone());
                let mut delegate = super::ContentDelegate::new();
                let Some(view) = browser_view_create(Some(&mut client), Some(&CefString::from(self.probe.url.as_str())),
                    Some(&BrowserSettings::default()), None, None, Some(&mut delegate)) else { return; };
                self.probe.view.replace(Some(view.clone()));
                window.add_child_view(Some(&mut View::from(&view)));
                window.show();
            }
        }
        fn on_window_destroyed(&self, _window: Option<&mut Window>) {
            self.probe.windows.borrow_mut()[self.index].take();
            if self.probe.finished.get() && self.probe.windows.borrow().iter().all(Option::is_none) {
                self.probe.view.borrow_mut().take();
                quit_message_loop();
            }
        }
    }
}
