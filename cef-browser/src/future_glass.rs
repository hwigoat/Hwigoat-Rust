//! Optional UI in the existing trusted ChromeClient only. The separate
//! LabClient for sites has neither these resources nor the command route.

use super::super::Profile;
use super::{ACTIVE_SHELL, Chrome, Shared, State, TabId};
use crate::BLANK_TAB;
use crate::local_files::{Poll, Session};
use cef::{wrapper::stream_resource_handler::StreamResourceHandler, *};
use serde_json::{Value, json};
use std::{
    cell::{Cell, RefCell},
    path::PathBuf,
};

const KEY: &str = "cef_future_glass";
pub(super) const LANDSCAPE: &str = "https://hwigoat.localhost/fjord.webp";
pub(super) fn landscape() -> Option<ResourceHandler> {
    let mut bytes = include_bytes!("fjord.webp").to_vec();
    let stream = stream_reader_create_for_data(bytes.as_mut_ptr(), bytes.len())?;
    Some(StreamResourceHandler::new_with_stream(
        "image/webp".into(),
        stream,
    ))
}
pub(super) fn enabled(p: &Profile) -> bool {
    p.saved.extras.get(KEY).and_then(Value::as_bool) == Some(true)
}
#[derive(Default)]
pub(super) struct Glass {
    loaded: Cell<bool>,
    inactive: Cell<bool>,
    counter: Cell<u64>,
    files: RefCell<Option<Box<Session>>>,
}
impl Glass {
    pub(super) fn enabled(&self) -> bool {
        self.loaded.get()
    }
    pub(super) fn reset(&self) {
        self.loaded.set(false);
        self.files.take();
    }
}
impl Chrome {
    pub(super) fn toggle_glass(&self, state: &State) {
        if let Some(p) = state.profile.borrow_mut().as_mut() {
            if enabled(p) {
                p.saved.extras.remove(KEY);
            } else {
                p.saved.extras.insert(KEY.into(), true.into());
            }
            p.save();
        }
    }
    pub(in super::super) fn glass_activity(&self, active: bool) {
        self.glass.inactive.set(!active);
        if self.glass.enabled() {
            self.js(if active {
                "window.hwGlass?.idle(false)"
            } else {
                "window.hwGlass?.idle(true)"
            });
        }
    }
    pub(super) fn prepare_glass(&self, state: &State, on: bool, snap: &mut Value) {
        if !on {
            if self.glass.enabled() {
                self.glass.reset();
            }
            return;
        }
        if !self.glass.loaded.replace(true) {
            self.js(&format!(
                "window.hwGlass?.dispose();window.hwGlass=({})({})",
                include_str!("future_glass.js"),
                json!(include_str!("future_glass.css"))
            ));
        }
        let idle = self.glass.inactive.get()
            || state
                .window
                .borrow()
                .as_ref()
                .is_some_and(|w| w.is_minimized() != 0);
        snap["glass_idle"] = json!(idle);
        let mut slot = self.glass.files.borrow_mut();
        if let Some(s) = slot.as_ref() {
            if self.allowed_owner(state) == Some(s.owner) {
                snap["files_token"] = json!(s.token);
            } else {
                // Revoke on navigation, tab change, private mode, fullscreen
                // or any other panel. No folder is restored from a profile.
                *slot = None;
            }
        }
    }
    fn allowed_owner(&self, state: &State) -> Option<TabId> {
        let active = state.active_tab()?;
        if !self.glass.enabled()
            || !self.rendered.get()
            || state.policy_private(active)
            || state.panel.section.get().is_some()
            || state.recent_tab.get().is_some()
            || state.page_fullscreen.get().is_some()
            || state.manual_fullscreen.get()
            || self.loading_tab.get() == Some(active)
            || !state.profile.borrow().as_ref().is_some_and(enabled)
            || state.tabs.borrow().get(active)?.url.as_str() != BLANK_TAB
        {
            return None;
        }
        Some(active)
    }
    fn reply_files(&self, s: &Session, event: Value) {
        self.js(&format!(
            "window.hwGlass?.files?.receive({},{},{})",
            s.token, s.rev, event
        ));
    }
    fn listing(&self, s: &Session, started: bool) {
        if started {
            self.reply_files(
                s,
                json!({"type":"begin","label":s.label(),"up":s.can_go_up()}),
            );
        } else {
            self.reply_files(s, json!({"type":"error"}));
        }
    }
    pub(super) fn files_open(&self) -> bool {
        self.glass.files.borrow().is_some()
    }
    pub(super) fn file_action(&self, state: &Shared<State>, action: &str, tag: &str, id: u64) {
        let Some(active) = self.allowed_owner(state) else {
            if action == "files_open"
                && state
                    .active_tab()
                    .is_some_and(|id| state.policy_private(id))
            {
                super::chrome_bridge::trace("PB private-denied");
            }
            self.glass.files.take();
            return;
        };
        let mut slot = self.glass.files.borrow_mut();
        if action == "files_open" && slot.is_none() && id == active && tag.is_empty() {
            let token = self.glass.counter.get().wrapping_add(1);
            self.glass.counter.set(token);
            *slot = Some(Box::new(Session::new(active, token)));
            drop(slot);
            self.js(&format!(
                "window.hwGlass.files=({})({},{token})",
                include_str!("file_panel.js"),
                json!(include_str!("file_panel.css"))
            ));
            self.sync(state);
            return;
        }
        // A close may cross a successful navigation reply. Permit revocation
        // across revisions, but never let an old panel close its successor.
        if action == "files_close"
            && slot.as_ref().is_some_and(|s| {
                s.owner == active
                    && tag
                        .split_once(':')
                        .is_some_and(|(t, _)| t == s.token.to_string())
            })
        {
            *slot = None;
            drop(slot);
            self.sync(state);
            return;
        }
        let Some(s) = slot.as_mut().filter(|s| s.matches(active, tag)) else {
            return;
        };
        if s.picking {
            return;
        }
        match action {
            "files_pick" => {
                let Some(browser) = self.view.browser() else {
                    return;
                };
                #[cfg(windows)]
                {
                    let Some(window) = state.window.borrow().clone() else {
                        return;
                    };
                    s.picking = true;
                    let owner = window.window_handle().0 as usize;
                    if !start_picker(owner, browser.identifier(), s.token, s.rev) {
                        s.picking = false;
                        self.listing(s, false);
                    }
                }
                #[cfg(not(windows))]
                {
                    let Some(host) = browser.host() else {
                        return;
                    };
                    s.picking = true;
                    let mut cb = FolderChoice::new(browser.identifier(), s.token, s.rev);
                    drop(slot);
                    host.run_file_dialog(
                        FileDialogMode::OPEN_FOLDER,
                        Some(&CefString::from("탐색할 폴더 선택")),
                        None,
                        None,
                        Some(&mut cb),
                    );
                }
            }
            "files_enter" | "files_up" | "files_reload" => {
                let ok = match action {
                    "files_enter" => s.enter(id),
                    "files_up" => s.up(),
                    _ => s.start(),
                };
                self.listing(s, ok);
            }
            "files_stop" => {
                s.cancel();
                self.reply_files(s, json!({"type":"stopped"}));
            }
            "files_next" => match s.poll() {
                Poll::Pending => self.reply_files(s, json!({"type":"wait"})),
                Poll::Failed => self.reply_files(s, json!({"type":"error"})),
                Poll::Rows(rows, skipped, done) => {
                    // Only display metadata and per-listing IDs cross the bridge.
                    let rows: Vec<_> = rows
                        .into_iter()
                        .map(|r| json!([r.id, r.name, r.folder, r.bytes, r.modified]))
                        .collect();
                    self.reply_files(
                        s,
                        json!({"type":"rows","rows":rows,"done":done,"skipped":skipped}),
                    );
                }
            },
            _ => {}
        }
    }
}
// Read the borrowed CEF list in place (as for favicons). A lossy UTF-16
// conversion must never grant access to a different, similarly named folder.
#[cfg(not(windows))]
fn selected_path(paths: &mut CefStringList) -> Option<PathBuf> {
    let raw: *mut cef::sys::_cef_string_list_t = paths.into();
    // SAFETY: CEF owns raw throughout the callback. The copied string is
    // released once, before returning. No borrowed data escapes the callback.
    unsafe {
        if raw.is_null() || cef::sys::cef_string_list_size(raw) != 1 {
            return None;
        }
        let mut text: cef::sys::_cef_string_utf16_t = std::mem::zeroed();
        let ok = cef::sys::cef_string_list_value(raw, 0, &mut text);
        let path = if ok != 0 && (1..=32767).contains(&text.length) && !text.str_.is_null() {
            String::from_utf16(std::slice::from_raw_parts(text.str_, text.length))
                .ok()
                .filter(|s| !s.contains('\0'))
                .map(PathBuf::from)
        } else {
            None
        };
        cef::sys::cef_string_utf16_clear(&mut text);
        path
    }
}
#[cfg(not(windows))]
wrap_run_file_dialog_callback! {
    struct FolderChoice {browser_id:i32,token:u64,rev:u64}
    impl RunFileDialogCallback {
        fn on_file_dialog_dismissed(&self,paths:Option<&mut CefStringList>){
            let Some(state)=ACTIVE_SHELL.with(|slot|slot.borrow().upgrade()) else{return;};
            let Some(chrome)=state.chrome.borrow().clone().filter(|c|c.owns_id(self.browser_id)) else{return;};
            let Some(owner)=chrome.allowed_owner(&state) else{return;};
            let mut slot=chrome.glass.files.borrow_mut();
            let Some(s)=slot.as_mut().filter(|s|s.owner==owner && s.token==self.token && s.rev==self.rev && s.picking) else{return;};
            s.picking=false;
            if let Some(root)=paths.and_then(selected_path){
                let ok=s.choose(root);
                chrome.listing(s,ok);
            }else{chrome.reply_files(s,json!({"type":"dismiss"}));}
        }
    }
}

#[cfg(windows)]
type Selection = Result<Option<PathBuf>, ()>;

#[cfg(windows)]
fn pick_on_sta(owner: usize) -> Selection {
    unsafe extern "C" {
        fn hwigoat_pick_folder(owner: usize, buffer: *mut u16, capacity: usize) -> i32;
    }
    let mut buf = vec![0u16; 32768];
    // SAFETY: the Windows adapter checks the HWND and the output bound,
    // copies UTF-16 synchronously and retains no pointers on return.
    let n = unsafe { hwigoat_pick_folder(owner, buf.as_mut_ptr(), buf.len()) };
    match n {
        0 => Ok(None),
        1..=32767 => String::from_utf16(&buf[..n as usize])
            .map(|s| Some(PathBuf::from(s)))
            .map_err(|_| ()),
        _ => Err(()),
    }
}

// Neither CEF nor a reference to the browser leaves the UI thread.
// A revoked session drops the receiver even if the picker is still open.
#[cfg(windows)]
fn start_picker(owner: usize, browser: i32, token: u64, rev: u64) -> bool {
    let (tx, rx) = std::sync::mpsc::channel();
    if owner == 0
        || std::thread::Builder::new()
            .name("folder-dialog".into())
            .spawn(move || {
                let _ = tx.send(pick_on_sta(owner));
            })
            .is_err()
    {
        return false;
    }
    let mut poll = PollFolderChoice::new(browser, token, rev, Shared::new(rx));
    post_delayed_task(ThreadId::UI, Some(&mut poll), 70) != 0
}

#[cfg(windows)]
wrap_task! {
    struct PollFolderChoice { browser:i32, token:u64, rev:u64, rx:Shared<std::sync::mpsc::Receiver<Selection>> }
    impl Task {
        fn execute(&self) {
            let Some(state)=ACTIVE_SHELL.with(|slot| slot.borrow().upgrade()) else { return; };
            let Some(chrome)=state.chrome.borrow().clone().filter(|c|c.owns_id(self.browser)) else{return;};
            let mut slot=chrome.glass.files.borrow_mut();
            let Some(s)=slot.as_mut().filter(|s| s.token==self.token && s.rev==self.rev && s.picking) else{return;};
            if chrome.allowed_owner(&state)!=Some(s.owner) {
                *slot=None;
                return;
            }
            let result = match self.rx.try_recv() {
                Ok(value) => value,
                Err(std::sync::mpsc::TryRecvError::Empty) => {
                    let mut next=PollFolderChoice::new(self.browser,self.token,self.rev,self.rx.clone());
                    if post_delayed_task(ThreadId::UI,Some(&mut next),70)!=0 {return;}
                    Err(())
                },
                _ => Err(()),
            };
            s.picking=false;
            match result {
                Ok(Some(root)) => {
                    let ok=s.choose(root);
                    super::chrome_bridge::trace(if ok {"PB selected"}else{"PB rejected"});
                    chrome.listing(s,ok);
                },
                Ok(None) => {
                    super::chrome_bridge::trace("PB cancelled");
                    chrome.reply_files(s,json!({"type":"dismiss"}));
                },
                Err(()) => {
                    super::chrome_bridge::trace("PB picker-error");
                    chrome.listing(s,false);
                },
            }
        }
    }
}
