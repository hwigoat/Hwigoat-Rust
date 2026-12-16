//! The optional workspace owns its UI controller and the local file index.
use crate::{future_files::{FileSearch, PollStamp, SearchPoll}, Msg, ScopedProxy, Window, WebView, rect};
use std::{cell::RefCell, ffi::c_void, os::windows::ffi::{OsStrExt, OsStringExt}, path::{Path, PathBuf}, ptr};
use serde_json::{json, Value};
use wry::{NewWindowResponse, WebContext, WebViewBuilder, WebViewBuilderExtWindows, WebViewExtWindows};
use tao::platform::windows::WindowExtWindows;

pub const RAIL: u32 = 236;
pub const HEADER: u32 = 58;

// Wry creates a separate native child as the WebView2 controller's
// ParentWindow. Position visible web content above the trusted surface
// without focusing it or moving either controller.
pub fn raise(view: &WebView) {
    use windows_sys::Win32::UI::WindowsAndMessaging::{SetWindowPos, SWP_NOACTIVATE, SWP_NOMOVE, SWP_NOSIZE};
    let mut container = Default::default();
    unsafe {
        if view.controller().ParentWindow(&mut container).is_ok() {
            let _ = SetWindowPos(container.0 as _, std::ptr::null_mut(), 0, 0, 0, 0, SWP_NOACTIVATE | SWP_NOMOVE | SWP_NOSIZE);
        }
    }
}
const URL: &str = "hwigoat-future://localhost/";
fn origin(s: &str) -> bool {
    matches!(s, URL | "hwigoat-future://localhost" | "https://hwigoat-future.localhost/" | "https://hwigoat-future.localhost")
}

#[derive(Clone, Copy, PartialEq, Eq)]
enum FilesStamp {
    NoSearch { failed: bool },
    Search(PollStamp),
}

pub struct Workspace {
    pub view: WebView,
    pub epoch: u64,
    pub ready: bool,
    pub overlay: bool,
    pub files: bool,
    last_shell_snapshot: RefCell<Option<String>>,
    query: String,
    request: u64,
    folder: Option<usize>,
    root: Option<PathBuf>,
    search: Option<FileSearch>,
    // Reset on any display/scope change not represented by the search stamp.
    last_files_stamp: Option<FilesStamp>,
    picker_error: bool,
    scope_reset: bool,
}

impl Workspace {
    pub fn new(window: &Window, ctx: &mut WebContext, template: &WebView, proxy: ScopedProxy, epoch: u64) -> wry::Result<Self> {
        let view = WebViewBuilder::new_with_web_context(ctx)
            .with_environment(template.environment())
            .with_profile_name("HwigoatFutureWorkspace")
            .with_https_scheme(true)
            .with_custom_protocol("hwigoat-future".into(), |_, _| {
                wry::http::Response::builder()
                    .header("Content-Type", "text/html; charset=utf-8")
                    .header("Content-Security-Policy", "default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data:; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
                    .header("X-Content-Type-Options", "nosniff")
                    .header("Referrer-Policy", "no-referrer")
                    .body(std::borrow::Cow::Borrowed(include_bytes!("future_glass.html").as_slice())).unwrap()
            })
            .with_url(URL)
            .with_bounds(rect(window, 0, None))
            .with_visible(false)
            .with_navigation_handler(|u| origin(&u)||u=="about:blank")
            .with_new_window_req_handler(|_, _| NewWindowResponse::Deny)
            .with_devtools(false)
            .with_ipc_handler(move |r| {
                if origin(&r.uri().to_string()) && r.body().len() < 8192 {
                    let _ = proxy.send_event(Msg::FutureCommand(epoch, r.body().clone()));
                }
            })
            .build_as_child(window)?;
        Ok(Self { view, epoch, ready: false, overlay: true, files: false, query: String::new(),
            last_shell_snapshot: RefCell::new(None), request: 0, folder: None, root: None, search: None, last_files_stamp: None, picker_error: false, scope_reset: false })
    }

    pub(crate) fn invalidate_shell_snapshot(&self) {
        self.last_shell_snapshot.borrow_mut().take();
    }
    /// Returns false for an identical already-dispatched snapshot. Never
    /// cache snapshots containing a private tab's URL or title.
    pub(crate) fn render_shell_snapshot(&self, data: String, private: bool) -> wry::Result<bool> {
        if private {
            self.invalidate_shell_snapshot();
        } else if self.last_shell_snapshot.borrow().as_deref() == Some(data.as_str()) {
            return Ok(false);
        }
        self.view.evaluate_script(&format!("window.renderState?.({data})"))?;
        if !private {
            *self.last_shell_snapshot.borrow_mut() = Some(data);
        }
        Ok(true)
    }
    pub fn open(&mut self, files: bool) {
        self.invalidate_shell_snapshot();
        self.overlay = true;
        self.files = files;
        self.last_files_stamp = None;
    }
    pub fn close_overlay(&mut self) {
        self.invalidate_shell_snapshot();
        self.overlay = false;
        self.files = false;
    }
    pub fn select_folder(&mut self, window: &Window, proxy: ScopedProxy) {
        self.scope_reset = true;
        self.last_files_stamp = None;
        let Some(path) = pick_folder(window) else { return; };
        self.folder = None;
        self.root = Some(path);
        self.refresh(proxy);
    }
    pub fn refresh(&mut self, proxy: ScopedProxy) {
        self.search.take();
        self.scope_reset = true;
        self.folder = None;
        self.query.clear();
        self.last_files_stamp = None;
        self.picker_error = false;
        if let Some(path) = self.root.clone() {
            let epoch = self.epoch;
            let wake = std::sync::Arc::new(move || { let _ = proxy.send_event(Msg::FutureFiles(epoch)); });
            match FileSearch::start_with_wake(path, wake) {
                Ok(s) => {s.query_at(&self.query, self.folder); self.search = Some(s);}
                Err(_) => self.picker_error = true,
            }
        }
    }
    pub fn query(&mut self, text: String, request: u64) {
        // UI searches use monotonically increasing requests, so old replies cannot win.
        if request < self.request || text.len() > 512 { return; }
        self.request = request;
        self.scope_reset = false;
        self.query = text;
        self.last_files_stamp = None;
        if let Some(search) = &self.search { search.query_at(&self.query, self.folder); }
    }
    pub fn navigate_result(&mut self, id: Option<usize>, window: &Window) {
        let Some(search) = &self.search else { return; };
        let SearchPoll::Ready(page) = search.poll() else { return; };
        let folder = if let Some(id) = id {
            match page.rows.iter().find(|r| r.id == id) {
                Some(row) if row.folder => Some(id),
                Some(_) => {
                    let opened = search.reveal_folder(id)
                        .is_ok_and(|dir| reveal_folder(window, dir.as_ref()));
                    if !opened {
                        crate::show_error("폴더를 열 수 없어요. 폴더가 이동되었는지 확인한 뒤 파일 목록을 새로 고쳐 주세요.");
                    }
                    return;
                },
                None => return,
            }
        } else { page.parent };
        self.folder = folder;
        self.scope_reset = true;
        self.query.clear();
        self.last_files_stamp = None;
        search.query_at("", folder);
    }
    pub fn render_files(&mut self) {
        if !self.ready || !self.overlay || !self.files { return; }
        let (stamp, poll) = if let Some(search) = &self.search {
            let previous = match self.last_files_stamp {
                Some(FilesStamp::Search(stamp)) => Some(stamp),
                _ => None,
            };
            let Some((stamp, poll)) = search.poll_changed(previous) else { return; };
            (FilesStamp::Search(stamp), Some(poll))
        } else {
            let stamp = FilesStamp::NoSearch { failed: self.picker_error };
            if self.last_files_stamp == Some(stamp) { return; }
            (stamp, None)
        };
        let root = self.root.as_ref().and_then(|r| r.file_name()).map(|s| s.to_string_lossy());
        let mut data = json!({"request":if self.scope_reset {0} else {self.request},"root":root,"rows":[],"status":"empty","indexed":0,"matches":0,"partial":false,"folder":null,"parent":null,"folder_name":null});
        match poll {
            None if self.picker_error => data["status"] = json!("failed"),
            None => {},
            Some(SearchPoll::Failed) => data["status"] = json!("failed"),
            Some(SearchPoll::Indexing) => data["status"] = json!("indexing"),
            Some(SearchPoll::Pending) => data["status"] = json!("pending"),
            Some(SearchPoll::Ready(page)) => {
                let rows: Vec<Value> = page.rows.into_iter().map(|r|
                    json!({"id":r.id,"name":r.name,"relative":r.relative,"folder":r.folder})).collect();
                data["rows"] = json!(rows);
                data["status"] = json!("ready");
                data["indexed"] = json!(page.indexed);
                data["matches"] = json!(page.matches);
                data["partial"] = json!(page.partial);
                data["folder"] = json!(page.folder);
                data["parent"] = json!(page.parent);
                data["folder_name"] = json!(page.folder_name);
            }
        }
        let data = data.to_string();
        if self.view.evaluate_script(&format!("window.renderFutureFiles?.({data})")).is_ok() {
            self.last_files_stamp = Some(stamp);
        }
    }
}

#[repr(C)]
struct BrowseInfo {
    owner: isize,
    root: *const c_void,
    display: *mut u16,
    title: *const u16,
    flags: u32,
    callback: Option<unsafe extern "system" fn(isize, u32, isize, isize) -> i32>,
    parameter: isize,
    image: i32,
}

#[link(name = "shell32")]
extern "system" {
    fn SHBrowseForFolderW(info: *mut BrowseInfo) -> *mut c_void;
    fn SHGetPathFromIDListW(id: *const c_void, path: *mut u16) -> i32;
    fn ShellExecuteW(owner: isize, verb: *const u16, file: *const u16,
        parameters: *const u16, directory: *const u16, show: i32) -> isize;
}
#[link(name = "ole32")]
extern "system" { fn CoTaskMemFree(mem: *mut c_void); }

fn pick_folder(window: &Window) -> Option<PathBuf> {
    let title: Vec<u16> = "퓨처글래스에서 검색할 로컬 폴더를 선택하세요".encode_utf16().chain(Some(0)).collect();
    let mut display = [0u16; 260];
    let mut info = BrowseInfo { owner: window.hwnd() as isize, root: ptr::null(),
        display: display.as_mut_ptr(), title: title.as_ptr(),
        // Filesystem folders only, no network scope, modern UI, no create button.
        flags: 0x0001 | 0x0040 | 0x0200, callback: None, parameter: 0, image: 0 };
    unsafe {
        let id = SHBrowseForFolderW(&mut info);
        if id.is_null() { return None; }
        let mut path = [0u16; 260];
        let ok = SHGetPathFromIDListW(id, path.as_mut_ptr()) != 0;
        CoTaskMemFree(id);
        let end = path.iter().position(|&c| c == 0)?;
        (ok && end != 0).then(|| PathBuf::from(std::ffi::OsString::from_wide(&path[..end])))
    }
}

fn reveal_folder(window: &Window, path: &Path) -> bool {
    const SW_SHOWNORMAL: i32 = 1;
    let verb: Vec<u16> = "explore".encode_utf16().chain(Some(0)).collect();
    let wide: Vec<u16> = path.as_os_str().encode_wide().chain(Some(0)).collect();
    // The path is a validated containing directory, not a command or a file.
    unsafe {
        ShellExecuteW(window.hwnd() as isize, verb.as_ptr(), wide.as_ptr(),
            ptr::null(), ptr::null(), SW_SHOWNORMAL) > 32
    }
}
