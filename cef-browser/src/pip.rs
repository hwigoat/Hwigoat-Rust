use super::preview::{State as PreviewState, WindowId};
use crate::{Hold, TabId};
use cef::*;
use serde_json::Value as Json;
use std::{
    cell::{Cell, RefCell},
    rc::{Rc as Shared, Weak},
};

const SCRIPT: &str = include_str!("pip_action.js");

#[derive(Clone, Copy, PartialEq, Eq)]
enum Phase {
    Frame,
    World,
    Toggle,
}

#[derive(Clone, Copy)]
struct Pending {
    id: i32,
    phase: Phase,
    source_window: WindowId,
}

pub(super) struct Controller {
    _registration: Registration,
    browser_id: i32,
    pending: Shared<Cell<Option<Pending>>>,
    cleanup: Shared<RefCell<Option<Shared<()>>>>,
}

impl Controller {
    pub(super) fn new(state: Weak<PreviewState>, tab: TabId, host: &BrowserHost, browser_id: i32) -> Option<Self> {
        let pending = Shared::new(Cell::new(None));
        let cleanup = Shared::new(RefCell::new(None));
        let mut observer = ResultObserver::new(state, tab, pending.clone(), cleanup.clone());
        let registration = host.add_dev_tools_message_observer(Some(&mut observer))?;
        Some(Self {
            pending,
            cleanup,
            _registration: registration,
            browser_id,
        })
    }

    pub(super) fn cancel(&self) {
        self.cleanup.borrow_mut().take();
        self.pending.set(None);
    }

    pub(super) fn can_release(&self, ticket: &Shared<()>) -> bool {
        self.pending.get().is_none() && self.cleanup.borrow().as_ref().is_some_and(|current| Shared::ptr_eq(current, ticket))
    }

    pub(super) fn start(&self, host: &BrowserHost, source_window: WindowId, browser_id: i32) -> bool {
        if self.browser_id != browser_id { return false; }
        self.cleanup.borrow_mut().take();
        self.pending.get().is_none()
            && send(host, &self.pending, Phase::Frame, source_window, "Page.getFrameTree", None)
    }
}

fn send(
    host: &BrowserHost,
    pending: &Cell<Option<Pending>>,
    phase: Phase,
    source_window: WindowId,
    method: &str,
    params: Option<&mut DictionaryValue>,
) -> bool {
    let id = host.execute_dev_tools_method(0, Some(&CefString::from(method)), params);
    let accepted = id > 0;
    pending.set(accepted.then_some(Pending { id, phase, source_window }));
    accepted
}

fn prepare_world(host: &BrowserHost, pending: &Cell<Option<Pending>>, body: &Json, source_window: WindowId) -> bool {
    let Some(frame) = body.pointer("/frameTree/frame/id").and_then(Json::as_str) else {
        return false;
    };
    let Some(mut params) = dictionary_value_create() else {
        return false;
    };
    params.set_string(
        Some(&CefString::from("frameId")),
        Some(&CefString::from(frame)),
    );
    params.set_string(
        Some(&CefString::from("worldName")),
        Some(&CefString::from("hwigoat-video-pip")),
    );
    send(
        host,
        pending,
        Phase::World,
        source_window,
        "Page.createIsolatedWorld",
        Some(&mut params),
    )
}

fn toggle_pip(host: &BrowserHost, pending: &Cell<Option<Pending>>, body: &Json, source_window: WindowId) -> bool {
    let Some(id) = body
        .get("executionContextId")
        .and_then(Json::as_i64)
        .and_then(|id| i32::try_from(id).ok())
        .filter(|id| *id > 0)
    else {
        return false;
    };
    let Some(mut params) = dictionary_value_create() else {
        return false;
    };
    params.set_int(Some(&CefString::from("contextId")), id);
    params.set_string(
        Some(&CefString::from("expression")),
        Some(&CefString::from(SCRIPT)),
    );
    for (name, value) in [
        ("userGesture", 1),
        ("awaitPromise", 1),
        ("returnByValue", 1),
        ("allowUnsafeEvalBlockedByCSP", 0),
    ] {
        params.set_bool(Some(&CefString::from(name)), value);
    }
    send(
        host,
        pending,
        Phase::Toggle,
        source_window,
        "Runtime.evaluate",
        Some(&mut params),
    )
}

fn status(body: &Json) -> (&'static str, Option<bool>) {
    match body.pointer("/result/value").and_then(Json::as_str) {
        Some("opened") => ("PIP on", Some(true)),
        Some("closed") => ("PIP off", Some(false)),
        Some("no-video") => ("No ready video on this page", None),
        Some("blocked") => ("This page did not allow video PIP", None),
        _ => ("Video PIP unavailable", None),
    }
}

wrap_dev_tools_message_observer! {
    struct ResultObserver {
        state: Weak<PreviewState>,
        tab: TabId,
        pending: Shared<Cell<Option<Pending>>>,
        cleanup: Shared<RefCell<Option<Shared<()>>>>,
    }
    impl DevToolsMessageObserver {
        fn on_dev_tools_method_result(&self, browser: Option<&mut Browser>, id: i32, success: i32, result: Option<&[u8]>) {
            let Some(work) = self.pending.get().filter(|work| work.id == id) else { return };
            self.pending.set(None);
            let Some(state) = self.state.upgrade() else { return };
            let Some(host) = browser.and_then(|b| b.host()) else {
                state.pip_status(work.source_window, self.tab, "Video PIP unavailable", None);
                return;
            };
            if work.phase != Phase::Toggle && !state.pip_source_active(work.source_window, self.tab) {
                state.pip_status(work.source_window, self.tab, "Video PIP canceled after tab switch", None);
                return;
            }
            let Some(body) = result.filter(|_| success != 0)
                .and_then(|bytes| serde_json::from_slice::<Json>(bytes).ok()) else {
                state.pip_status(work.source_window, self.tab, "Video PIP unavailable", None);
                return;
            };
            match work.phase {
                Phase::Frame if prepare_world(&host, &self.pending, &body, work.source_window) => {}
                Phase::World if toggle_pip(&host, &self.pending, &body, work.source_window) => {}
                Phase::Toggle => {
                    let (message, opened) = status(&body);
                    state.pip_status(work.source_window, self.tab, message, opened);
                    if opened == Some(false) && self.pending.get().is_none() {
                        let ticket = Shared::new(());
                        self.cleanup.replace(Some(ticket.clone()));
                        let mut task = ReleaseClosedPip::new(self.state.clone(), self.tab, ticket);
                        let _ = post_task(ThreadId::UI, Some(&mut task));
                    }
                },
                _ => state.pip_status(work.source_window, self.tab, "Video PIP unavailable", None),
            }
        }
        fn on_dev_tools_agent_detached(&self, _browser: Option<&mut Browser>) {
            self.cleanup.borrow_mut().take();
            if let Some(work) = self.pending.take() && let Some(state) = self.state.upgrade() {
                state.pip_status(work.source_window, self.tab, "Video PIP unavailable", None);
            }
        }
    }
}

wrap_task! {
    struct ReleaseClosedPip { state: Weak<PreviewState>, tab: TabId, ticket: Shared<()> }
    impl Task {
        fn execute(&self) {
            if let Some(state) = self.state.upgrade() {
                state.release_closed_pip(self.tab, &self.ticket);
            }
        }
    }
}

pub(super) const HOLD: Hold = Hold::PictureInPicture;
pub(super) const PENDING_HOLD: Hold = Hold::PictureInPicturePending;

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn maps_only_fixed_browser_messages() {
        for (value, expected) in [
            ("opened", Some(true)),
            ("closed", Some(false)),
            ("blocked", None),
            ("arbitrary web content", None),
        ] {
            assert_eq!(
                status(&serde_json::json!({"result":{"value":value}})).1,
                expected
            );
        }
    }
}
