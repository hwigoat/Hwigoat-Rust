//! CEF owns network bytes and the Save As dialog. UI metadata is memory-only.
use std::{
    collections::{BTreeMap, BTreeSet},
    path::{Path, PathBuf},
};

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
    paused: bool,
    retryable_interruption: bool,
    callback: Option<DownloadItemCallback>,
    pub(super) completed_path: Option<PathBuf>,
}

#[derive(Default)]
pub(super) struct Downloads {
    pub(super) entries: BTreeMap<u32, Download>,
    admitted: BTreeSet<u32>,
}

impl Download {
    pub(super) fn revealable(&self) -> bool {
        self.status == "Complete" && self.completed_path.as_ref().is_some_and(|p| local_drive_path(p) && p.is_file())
    }
    pub(super) fn resume_unavailable_note(&self) -> &'static str {
        if self.status != "Interrupted" || self.supports(Operation::Resume) { return ""; }
        if self.received <= 0 { return "받은 데이터가 없어 재개할 수 없습니다."; }
        if self.retryable_interruption && self.callback.is_none() { return "재개 제어를 사용할 수 없습니다."; }
        ""
    }
    pub(super) fn supports(&self, op: Operation) -> bool {
        self.callback.is_some() && match op {
            Operation::Pause => self.active && !self.paused,
            Operation::Resume => self.paused || self.retryable_interruption,
            Operation::Cancel => self.active || self.retryable_interruption,
        }
    }
}

// CEF exposes a reason and an operation callback, but not CanResume.
// Only offer a user-initiated attempt for transient network errors; the
// Chromium download manager still decides whether a retry is possible.
fn retryable_network_interruption(reason: DownloadInterruptReason) -> bool {
    matches!(reason, DownloadInterruptReason::NETWORK_FAILED
        | DownloadInterruptReason::NETWORK_TIMEOUT
        | DownloadInterruptReason::NETWORK_DISCONNECTED
        | DownloadInterruptReason::NETWORK_SERVER_DOWN)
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
                retryable_interruption: false,
                callback: None,
                completed_path: None,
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
    pub(super) fn update(&mut self, item: &DownloadItem, callback: Option<DownloadItemCallback>, owner_available: bool) {
        if item.is_valid() == 0 { return; }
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
        entry.retryable_interruption = interrupted && !complete && !cancelled
            && owner_available && item.received_bytes() > 0
            && retryable_network_interruption(item.interrupt_reason());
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
        entry.completed_path = complete
            .then(|| PathBuf::from(CefString::from(&item.full_path()).to_string()))
            .filter(|path| local_drive_path(path));
        entry.received=item.received_bytes();
        entry.total=item.total_bytes();
        entry.percent = u32::try_from(item.percent_complete())
            .ok()
            .filter(|p| *p <= 100);
        entry.callback = if entry.active || entry.retryable_interruption { callback } else { None };
    }
    pub(super) fn clear_finished(&mut self){
        // The command says "clear completed/canceled", not "clear inactive".
        // Interrupted transfers are inactive for tab closing but may still own
        // a CEF callback for Resume or Cancel. Keep those rows and admissions.
        self.entries.retain(|_, d| !matches!(d.status, "Complete" | "Canceled"));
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
    pub(super) fn control(&self, id: u32, op: Operation) -> Option<DownloadItemCallback> {
        let entry = self.entries.get(&id)?;
        if !entry.supports(op) { return None; }
        entry.callback.clone()
    }
    pub(super) fn close_owner(&mut self, tab: TabId) {
        for entry in self.entries.values_mut().filter(|entry| entry.owner == tab && entry.retryable_interruption) {
            entry.retryable_interruption = false;
            entry.callback = None;
        }
    }
}

// Save As supplies the actual final target. Never use a URL, suggested file
// name, renderer-supplied path, or open the downloaded executable itself.
fn local_drive_path(path: &Path) -> bool {
    #[cfg(windows)]
    {
        use std::path::{Component, Prefix};
        path.is_absolute()
            && matches!(
                path.components().next(),
                Some(Component::Prefix(p))
                    if matches!(p.kind(), Prefix::Disk(_) | Prefix::VerbatimDisk(_))
            )
            && path.file_name().is_some()
    }
    #[cfg(not(windows))]
    {
        let _ = path;
        false
    }
}

#[cfg(windows)]
pub(super) fn reveal_completed_download(path: &Path) -> std::io::Result<()> {
    use std::{
        ffi::c_void,
        io::{Error, ErrorKind},
        os::windows::ffi::OsStrExt,
        ptr::null,
    };
    #[link(name = "shell32")]
    unsafe extern "system" {
        fn ShellExecuteW(
            hwnd: *mut c_void, verb: *const u16, target: *const u16,
            params: *const u16, directory: *const u16, show: i32,
        ) -> isize;
    }
    #[link(name = "kernel32")]
    unsafe extern "system" {
        fn GetDriveTypeW(root: *const u16) -> u32;
    }
    #[link(name = "ole32")]
    unsafe extern "system" {
        fn CoInitializeEx(reserved: *mut c_void, model: u32) -> i32;
        fn CoUninitialize();
    }
    struct ShellApartment;
    impl Drop for ShellApartment {
        fn drop(&mut self) {
            unsafe { CoUninitialize() };
        }
    }
    fn folder_wide(path: &Path) -> std::io::Result<Vec<u16>> {
        let wide: Vec<u16> = path.as_os_str().encode_wide().collect();
        // Shell verbs expect a normal DOS path. A verbatim prefix is safe
        // to remove only after the canonical path was verified as a drive.
        let prefix = [92u16, 92, 63, 92];
        let dos = wide.strip_prefix(&prefix).unwrap_or(&wide);
        if dos.len() < 3 || dos.len() >= 260 || dos[1..3] != [58, 92] || dos.contains(&0) {
            return Err(Error::new(ErrorKind::InvalidInput, "Not a local Windows folder"));
        }
        let root = [dos[0], 58, 92, 0];
        if !matches!(unsafe { GetDriveTypeW(root.as_ptr()) }, 2 | 3 | 5 | 6) {
            return Err(Error::new(ErrorKind::InvalidInput, "Not a local Windows drive"));
        }
        Ok(dos.iter().copied().chain(Some(0)).collect())
    }
    if !local_drive_path(path) {
        return Err(Error::new(ErrorKind::InvalidInput, "Unsupported download path"));
    }
    let folder = path.parent().ok_or(ErrorKind::InvalidInput)?;
    let _ = folder_wide(folder)?;
    let folder = folder.canonicalize()?;
    if !folder.is_dir() {
        return Err(Error::new(ErrorKind::NotFound, "Download folder is unavailable"));
    }
    let target = folder_wide(&folder)?;
    let verb: Vec<u16> = "explore".encode_utf16().chain(Some(0)).collect();
    // Both S_OK and S_FALSE require a matching CoUninitialize.
    let status = unsafe { CoInitializeEx(std::ptr::null_mut(), 2 | 4) };
    if status < 0 {
        return Err(Error::other("Windows Explorer apartment is unavailable"));
    }
    let _apartment = ShellApartment;
    let result = unsafe {
        ShellExecuteW(std::ptr::null_mut(), verb.as_ptr(), target.as_ptr(), null(), null(), 1)
    };
    if result > 32 {
        Ok(())
    } else {
        Err(Error::other("Windows could not open the download folder"))
    }
}

#[cfg(not(windows))]
pub(super) fn reveal_completed_download(_path: &Path) -> std::io::Result<()> {
    Err(std::io::ErrorKind::Unsupported.into())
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
                && item.is_valid() != 0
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
            if item.is_valid() == 0 { return; }
            if !self.allowed {
                if let Some(callback) = callback { callback.cancel(); }
                return;
            }
            let mut downloads = state.downloads.borrow_mut();
            if downloads.allowed(item.id()) {
                let owner_available = state.tabs.borrow().get(self.tab).is_some();
                downloads.update(item, callback.cloned(), owner_available);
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
    #[cfg(windows)]
    #[test]
    fn local_download_reveal_rejects_relative_network_and_device_paths() {
        assert!(local_drive_path(Path::new(r"C:\Users\Test\file.zip")));
        assert!(local_drive_path(Path::new(r"\\?\C:\Users\Test\file.zip")));
        for path in [r"file.zip", r"C:file.zip", r"\\server\share\file.zip",
                     r"\\.\pipe\name", r"\\?\UNC\server\share\file.zip"] {
            assert!(!local_drive_path(Path::new(path)), "{path}");
        }
    }

    #[test]
    fn only_transient_network_interruptions_are_retry_candidates() {
        for reason in [DownloadInterruptReason::NETWORK_FAILED, DownloadInterruptReason::NETWORK_TIMEOUT,
                       DownloadInterruptReason::NETWORK_DISCONNECTED, DownloadInterruptReason::NETWORK_SERVER_DOWN] {
            assert!(retryable_network_interruption(reason));
        }
        for reason in [DownloadInterruptReason::NONE, DownloadInterruptReason::FILE_ACCESS_DENIED,
                       DownloadInterruptReason::FILE_HASH_MISMATCH, DownloadInterruptReason::NETWORK_INVALID_REQUEST,
                       DownloadInterruptReason::SERVER_NO_RANGE, DownloadInterruptReason::USER_CANCELED] {
            assert!(!retryable_network_interruption(reason));
        }
    }

    #[test]
    fn clear_finished_keeps_interrupted_and_in_progress_downloads() {
        let mut downloads = Downloads::default();
        for (id, status, active, paused, retryable) in [
            (1, "Choose destination", true, false, false),
            (2, "Complete", false, false, false),
            (3, "Canceled", false, false, false),
            (4, "Interrupted", false, false, true),
            (5, "Interrupted", false, false, false),
            (6, "Paused", true, true, false),
            (7, "Downloading", true, false, false),
        ] {
            downloads.begin(id, u64::from(id), "fixture.bin");
            let row = downloads.entries.get_mut(&id).unwrap();
            row.status = status;
            row.active = active;
            row.paused = paused;
            row.retryable_interruption = retryable;
            row.received = if retryable { 4096 } else { 0 };
        }
        downloads.clear_finished();
        assert_eq!(downloads.entries.keys().copied().collect::<Vec<_>>(), [1, 4, 5, 6, 7]);
        for id in [1, 4, 5, 6, 7] {
            assert!(downloads.allowed(id));
        }
        for id in [2, 3] {
            assert!(!downloads.allowed(id));
        }
        assert_eq!(downloads.entries[&4].received, 4096);
        assert!(downloads.entries[&4].retryable_interruption);
        assert!(!downloads.active_for(4));
        assert!(downloads.active_for(6));
        downloads.close_owner(4);
        assert!(!downloads.entries[&4].retryable_interruption);
        assert!(downloads.allowed(4)); // visible history, not a live retry
    }

    #[test]
    fn only_explicitly_admitted_ids_appear_and_names_are_bounded() {
        let mut downloads = Downloads::default();
        assert!(!downloads.allowed(27));
        assert!(downloads.control(27, Operation::Resume).is_none());
        assert!(downloads.control(27, Operation::Pause).is_none());
        downloads.begin(27, 3, &"a\n".repeat(200));
        assert!(downloads.active_for(3));
        assert!(downloads.allowed(27));
        assert_eq!(downloads.entries[&27].name.len(), 120);
        assert!(!downloads.entries[&27].name.contains('\n'));
    }
}
