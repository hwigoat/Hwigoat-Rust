//! CEF owns network bytes and the Save As dialog. UI metadata is memory-only.
use std::collections::{BTreeMap, BTreeSet};

use crate::TabId;
use cef::*;

#[derive(Clone, Copy)]
pub(super) enum Operation {
    Pause,
    Resume,
    Cancel,
}

pub(super) struct Download {
    owner: TabId,
    pub(super) name: String,
    pub(super) percent: Option<u32>,
    pub(super) received:i64,
    pub(super) total:i64,
    pub(super) status: &'static str,
    pub(super) active: bool,
    pub(super) paused: bool,
    callback: Option<DownloadItemCallback>,
}

#[derive(Default)]
pub(super) struct Downloads {
    pub(super) entries: BTreeMap<u32, Download>,
    admitted: BTreeSet<u32>,
}

impl Downloads {
    pub(super) fn begin(&mut self, id: u32, owner: TabId, name: &str) {
        let name: String = name.chars().filter(|c| !c.is_control()).take(120).collect();
        self.admitted.insert(id);
        self.entries.insert(
            id,
            Download {
                owner,
                name: if name.is_empty() {
                    "Download".to_owned()
                } else {
                    name
                },
                percent: None,
                received:0,total:-1,
                status: "Choose destination",
                active: true,
                paused: false,
                callback: None,
            },
        );
        while self.entries.len() > 100 {
            let Some(id) = self
                .entries
                .iter()
                .find_map(|(id, entry)| (!entry.active).then_some(*id))
            else {
                break;
            };
            self.entries.remove(&id);
            self.admitted.remove(&id);
        }
    }
    pub(super) fn update(&mut self, item: &DownloadItem, callback: Option<DownloadItemCallback>) {
        let id = item.id();
        if !self.admitted.contains(&id) {
            return;
        }
        let Some(entry) = self.entries.get_mut(&id) else {
            return;
        };
        let complete = item.is_complete() != 0;
        let cancelled = item.is_canceled() != 0;
        let interrupted = item.is_interrupted() != 0;
        let paused = item.is_paused() != 0;
        entry.active = !complete && !cancelled && !interrupted;
        entry.paused = paused && entry.active;
        entry.status = if complete {
            "Complete"
        } else if cancelled {
            "Canceled"
        } else if interrupted {
            "Interrupted"
        } else if paused {
            "Paused"
        } else {
            "Downloading"
        };
        entry.received=item.received_bytes();
        entry.total=item.total_bytes();
        entry.percent = u32::try_from(item.percent_complete())
            .ok()
            .filter(|p| *p <= 100);
        entry.callback = if entry.active { callback } else { None };
    }
    pub(super) fn clear_finished(&mut self){
        self.entries.retain(|_,d|d.active);
        self.admitted.retain(|id|self.entries.contains_key(id));
    }
    pub(super) fn active_for(&self, tab: TabId) -> bool {
        self.entries
            .values()
            .any(|entry| entry.owner == tab && entry.active)
    }
    pub(super) fn allowed(&self, id: u32) -> bool {
        self.admitted.contains(&id)
    }
    pub(super) fn control(&self, id: u32) -> Option<DownloadItemCallback> {
        self.entries.get(&id)?.callback.clone()
    }
}

fn target_is_allowed(state: &super::State, value: &str) -> bool {
    crate::web_address(value).is_some_and(|url| {
        state.fixture_origin.as_ref().is_none_or(|origin| {
            url.origin() == *origin
                && url.path() == "/fixture-download.txt"
                && url.query().is_none()
                && url.fragment().is_none()
        })
    })
}

wrap_download_handler! {
    pub(super) struct SiteDownloads { state: std::rc::Weak<super::State>, tab: TabId, allowed: bool }
    impl DownloadHandler {
        fn can_download(&self, _browser: Option<&mut Browser>, url: Option<&CefString>, method: Option<&CefString>) -> i32 {
            i32::from(self.allowed && self.state.upgrade().is_some_and(|state| url.is_some_and(|url| target_is_allowed(&state, &url.to_string())))
                && method.is_some_and(|method| method.to_string() == "GET"))
        }
        fn on_before_download(&self, _browser: Option<&mut Browser>, item: Option<&mut DownloadItem>, suggested: Option<&CefString>, callback: Option<&mut BeforeDownloadCallback>) -> i32 {
            if self.allowed && let (Some(state), Some(item), Some(callback)) = (self.state.upgrade(), item, callback)
                && target_is_allowed(&state, &CefString::from(&item.url()).to_string())
            {
                state.downloads.borrow_mut().begin(item.id(), self.tab, &suggested.map(ToString::to_string).unwrap_or_default());
                state.tabs.borrow_mut().set_hold(self.tab, crate::Hold::Download, true);
                state.refresh_download_label();
                callback.cont(None, 1); // Yes: native Save As; no fixed target or automatic opening.
            }
            1
        }
        fn on_download_updated(&self, _browser: Option<&mut Browser>, item: Option<&mut DownloadItem>, callback: Option<&mut DownloadItemCallback>) {
            let (Some(state), Some(item)) = (self.state.upgrade(), item) else { return; };
            if !self.allowed {
                if let Some(callback) = callback { callback.cancel(); }
                return;
            }
            let mut downloads = state.downloads.borrow_mut();
            if downloads.allowed(item.id()) {
                downloads.update(item, callback.cloned());
                let active = downloads.active_for(self.tab);
                drop(downloads);
                state.tabs.borrow_mut().set_hold(self.tab, crate::Hold::Download, active);
                state.refresh_download_label();
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn only_explicitly_admitted_ids_appear_and_names_are_bounded() {
        let mut downloads = Downloads::default();
        assert!(!downloads.allowed(27));
        assert!(downloads.control(27).is_none());
        downloads.begin(27, 3, &"a\n".repeat(200));
        assert!(downloads.active_for(3));
        assert!(downloads.allowed(27));
        assert_eq!(downloads.entries[&27].name.len(), 120);
        assert!(!downloads.entries[&27].name.contains('\n'));
    }
}
