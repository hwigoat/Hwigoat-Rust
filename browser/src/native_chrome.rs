//! Native top strip for the 1.3 development branch. Settings retain the compatible
//! trusted WebView overlay. HWNDs and data below are owned by one UI thread.
use super::{Msg, ScopedProxy, Suggestion};
use std::{
    cell::{Cell, RefCell},
    ptr::{null, null_mut},
};
use windows_sys::Win32::{
    Foundation::{HWND, LPARAM, LRESULT, WPARAM},
    Graphics::Gdi::{GetStockObject, DEFAULT_GUI_FONT},
    System::LibraryLoader::GetModuleHandleW,
    UI::{
        Controls::*,
        Input::KeyboardAndMouse::{GetFocus, SetFocus},
        Shell::{DefSubclassProc, RemoveWindowSubclass, SetWindowSubclass},
        WindowsAndMessaging::*,
    },
};

pub const HEIGHT: u32 = 72;
const SUGGESTION_HEIGHT: u32 = 142;
const BACK: usize = 2001;
const FORWARD: usize = 2002;
const RELOAD: usize = 2003;
const NEW: usize = 2004;
const CLOSE: usize = 2005;
const ADDRESS: usize = 2006;
const GO: usize = 2007;
const SETTINGS: usize = 2008;
const DOWNLOADS: usize = 2009;
const STRIP: usize = 2010;
const VIDEO: usize = 2011;
const SUGGESTIONS: usize = 2012;
const SUBCLASS: usize = 130;

#[derive(PartialEq, Eq)]
pub struct Row {
    pub id: u64,
    pub title: String,
}

struct Route {
    proxy: ScopedProxy,
    address: HWND,
    tabs: HWND,
    suggestions: HWND,
    suggestion_rows: RefCell<Vec<Suggestion>>,
    updating_address: Cell<bool>,
    composing: Cell<bool>,
    ids: RefCell<Vec<u64>>,
    selected: Cell<Option<u64>>,
}

pub struct NativeChrome {
    host: HWND,
    buttons: [HWND; 9],
    route: Box<Route>,
    rows: RefCell<Vec<Row>>,
    loaded_url: RefCell<String>,
}

fn wide(s: &str) -> Vec<u16> {
    s.encode_utf16()
        .map(|ch| if ch == 0 { 0xfffd } else { ch })
        .chain(Some(0))
        .collect()
}

fn send(route: &Route, action: &str, id: u64, value: &str) {
    let raw = serde_json::json!({"action":action,"id":id,"value":value}).to_string();
    let _ = route.proxy.send_event(Msg::Command(raw));
}

fn input(route: &Route) -> String {
    let mut buf = [0u16; 8193];
    let n = unsafe { GetWindowTextW(route.address, buf.as_mut_ptr(), buf.len() as i32) }.max(0)
        as usize;
    String::from_utf16_lossy(&buf[..n])
}

fn query(route: &Route) {
    if !route.updating_address.get()
        && !route.composing.get()
        && unsafe { GetFocus() } == route.address
    {
        let text = input(route);
        send(
            route,
            "native_suggest",
            route.selected.get().unwrap_or(0),
            &text,
        );
    }
}

fn navigate(route: &Route, use_suggestion: bool) {
    let selected = if use_suggestion {
        let i = unsafe { SendMessageW(route.suggestions, LB_GETCURSEL, 0, 0) };
        route.suggestion_rows.try_borrow().ok().and_then(|rows| {
            usize::try_from(i)
                .ok()
                .and_then(|index| rows.get(index).map(|item| item.url.clone()))
        })
    } else {
        None
    };
    let text = selected.unwrap_or_else(|| input(route));
    if !text.is_empty() {
        send(route, "navigate", route.selected.get().unwrap_or(0), &text);
    }
}

unsafe extern "system" fn toolbar_hook(
    hwnd: HWND,
    msg: u32,
    w: WPARAM,
    l: LPARAM,
    _sub: usize,
    data: usize,
) -> LRESULT {
    // SAFETY: The owning NativeChrome unregisters both subclasses before dropping
    // Route. Hooks only run synchronously on the window's UI thread.
    let route = unsafe { &*(data as *const Route) };
    if msg == WM_COMMAND {
        let id = w & 0xffff;
        let notification = (w >> 16) & 0xffff;
        if id == ADDRESS && notification == EN_CHANGE as usize {
            query(route);
        }
        if id == SUGGESTIONS && notification == LBN_SELCHANGE as usize {
            navigate(route, true);
            return 0;
        }
        if notification == 0 {
            let selected = route.selected.get().unwrap_or(0);
            if id == GO {
                navigate(route, true);
                return 0;
            }
            let action = match id {
                BACK => "back",
                FORWARD => "forward",
                RELOAD => "reload",
                NEW => "new",
                CLOSE => "close",
                SETTINGS => "open_settings",
                DOWNLOADS => "download_preview",
                VIDEO => "open_video_engine",
                _ => "",
            };
            if !action.is_empty() {
                send(route, action, selected, "");
                return 0;
            }
        }
    } else if msg == WM_NOTIFY && l != 0 {
        // WM_NOTIFY points to an NMHDR valid for the duration of this message.
        let header = unsafe { &*(l as *const NMHDR) };
        if header.hwndFrom == route.tabs && header.code == TCN_SELCHANGE {
            let idx = unsafe { SendMessageW(route.tabs, TCM_GETCURSEL, 0, 0) };
            if let Ok(ids) = route.ids.try_borrow() {
                if let Some(&id) = usize::try_from(idx).ok().and_then(|idx| ids.get(idx)) {
                    send(route, "select", id, "");
                }
            }
            return 0;
        }
    }
    unsafe { DefSubclassProc(hwnd, msg, w, l) }
}

unsafe extern "system" fn edit_hook(
    hwnd: HWND,
    msg: u32,
    w: WPARAM,
    l: LPARAM,
    _sub: usize,
    data: usize,
) -> LRESULT {
    let route = unsafe { &*(data as *const Route) };
    if msg == WM_IME_STARTCOMPOSITION {
        route.composing.set(true);
    }
    if msg == WM_IME_ENDCOMPOSITION {
        route.composing.set(false);
        let result = unsafe { DefSubclassProc(hwnd, msg, w, l) };
        query(route);
        return result;
    }
    if !route.composing.get() && msg == WM_KEYDOWN && w == 13 {
        navigate(route, true);
        return 0;
    }
    if !route.composing.get() && msg == WM_KEYDOWN && (w == 40 || w == 38) {
        let count = route.suggestion_rows.borrow().len() as isize;
        if count > 0 {
            let old = unsafe { SendMessageW(route.suggestions, LB_GETCURSEL, 0, 0) };
            let next = (old + if w == 40 { 1 } else { -1 }).clamp(0, count - 1);
            unsafe {
                SendMessageW(route.suggestions, LB_SETCURSEL, next as usize, 0);
            }
            return 0;
        }
    }
    if !route.composing.get() && msg == WM_KEYDOWN && w == 27 {
        send(route, "native_suggest_close", 0, "");
        return 0;
    }
    if !route.composing.get() && msg == WM_CHAR && (w == 13 || w == 27) {
        return 0;
    }
    if msg == WM_KILLFOCUS && w as HWND != route.suggestions {
        send(route, "native_address_blur", 0, "");
    }
    unsafe { DefSubclassProc(hwnd, msg, w, l) }
}

fn child(parent: HWND, id: usize, class: &str, title: &str, extra: u32) -> HWND {
    unsafe {
        CreateWindowExW(
            0,
            wide(class).as_ptr(),
            wide(title).as_ptr(),
            WS_CHILD | WS_VISIBLE | extra,
            0,
            0,
            1,
            1,
            parent,
            id as _,
            GetModuleHandleW(null()),
            null(),
        )
    }
}

pub fn requested() -> bool {
    std::env::args_os().any(|arg| arg == "--native-shell")
        || std::env::var_os("HWIGOAT_NATIVE_SHELL").is_some()
}

impl NativeChrome {
    pub fn create(parent: HWND, proxy: ScopedProxy) -> Option<Self> {
        let common = INITCOMMONCONTROLSEX {
            dwSize: std::mem::size_of::<INITCOMMONCONTROLSEX>() as u32,
            dwICC: ICC_TAB_CLASSES,
        };
        if unsafe { InitCommonControlsEx(&common) } == 0 {
            return None;
        }
        let host = child(parent, 0, "STATIC", "", WS_CLIPCHILDREN | WS_CLIPSIBLINGS);
        if host.is_null() {
            return None;
        }
        unsafe { ShowWindow(host, SW_HIDE) };
        let tabs = child(
            host,
            STRIP,
            "SysTabControl32",
            "",
            WS_TABSTOP | WS_CLIPSIBLINGS | TCS_BUTTONS,
        );
        let address = child(
            host,
            ADDRESS,
            "EDIT",
            "",
            WS_TABSTOP | WS_BORDER | ES_AUTOHSCROLL as u32,
        );
        let buttons = [
            (BACK, "Back"),
            (FORWARD, "Next"),
            (RELOAD, "Reload"),
            (NEW, "+"),
            (CLOSE, "Close"),
            (GO, "Go"),
            (DOWNLOADS, "Downloads"),
            (VIDEO, "Video PIP"),
            (SETTINGS, "Settings"),
        ]
        .map(|(id, label)| child(host, id, "BUTTON", label, WS_TABSTOP));
        let suggestions = child(
            host,
            SUGGESTIONS,
            "LISTBOX",
            "",
            WS_BORDER | LBS_NOTIFY as u32 | WS_VSCROLL,
        );
        if !suggestions.is_null() {
            unsafe { ShowWindow(suggestions, SW_HIDE) };
        }
        if address.is_null()
            || tabs.is_null()
            || suggestions.is_null()
            || buttons.iter().any(|h| h.is_null())
        {
            unsafe { DestroyWindow(host) };
            return None;
        }
        let route = Box::new(Route {
            proxy,
            address,
            tabs,
            suggestions,
            suggestion_rows: RefCell::new(Vec::new()),
            updating_address: Cell::new(false),
            composing: Cell::new(false),
            ids: RefCell::new(Vec::new()),
            selected: Cell::new(None),
        });
        let data = (&*route as *const Route) as usize;
        if unsafe { SetWindowSubclass(host, Some(toolbar_hook), SUBCLASS, data) } == 0 {
            unsafe { DestroyWindow(host) };
            return None;
        }
        if unsafe { SetWindowSubclass(address, Some(edit_hook), SUBCLASS, data) } == 0 {
            unsafe {
                RemoveWindowSubclass(host, Some(toolbar_hook), SUBCLASS);
                DestroyWindow(host);
            }
            return None;
        }
        let font = unsafe { GetStockObject(DEFAULT_GUI_FONT) };
        for hwnd in buttons.iter().copied().chain([address, tabs, suggestions]) {
            unsafe {
                SendMessageW(hwnd, WM_SETFONT, font as usize, 0);
            }
        }
        unsafe {
            SendMessageW(address, EM_SETLIMITTEXT, 8192, 0);
        }
        Some(Self {
            host,
            buttons,
            route,
            rows: RefCell::new(Vec::new()),
            loaded_url: RefCell::new(String::new()),
        })
    }

    pub fn show(&self, width: u32, scale: f64, visible: bool) {
        if !visible {
            unsafe { ShowWindow(self.host, SW_HIDE) };
            return;
        }
        let px = |value: i32| (value as f64 * scale).round() as i32;
        let width = width.min(i32::MAX as u32) as i32;
        let place = |hwnd, x, y, w, h| unsafe {
            SetWindowPos(hwnd, null_mut(), x, y, w, h, SWP_NOACTIVATE | SWP_NOZORDER)
        };
        place(
            self.route.tabs,
            px(6),
            px(2),
            (width - px(12)).max(1),
            px(31),
        );
        let left_widths = [49, 45, 58, 34, 48];
        let mut x = px(6);
        for (&b, w) in self.buttons[..5].iter().zip(left_widths) {
            place(b, x, px(37), px(w), px(28));
            x += px(w + 4);
        }
        let y = px(37);
        let end = (width - px(6)).max(x + px(30));
        let widths = [36, 78, 65, 60];
        let extra = widths.iter().sum::<i32>() + 4 * widths.len() as i32;
        let address_width = (end - x - px(extra)).max(px(30));
        place(self.route.address, x, y, address_width, px(28));
        if self.suggestion_height() > 0 {
            place(
                self.route.suggestions,
                x,
                px(68),
                (end - x).max(1),
                px(SUGGESTION_HEIGHT as i32),
            );
        }
        x += address_width + px(4);
        for (&b, w) in self.buttons[5..].iter().zip(widths) {
            place(b, x, y, px(w), px(28));
            x += px(w + 4);
        }
        unsafe {
            SetWindowPos(
                self.host,
                HWND_TOP,
                0,
                0,
                width,
                px((HEIGHT + self.suggestion_height()) as i32),
                SWP_SHOWWINDOW | SWP_NOACTIVATE,
            );
        }
    }

    pub fn suggestion_height(&self) -> u32 {
        if self.route.suggestion_rows.borrow().is_empty() {
            0
        } else {
            SUGGESTION_HEIGHT
        }
    }

    pub fn clear_suggestions(&self) -> bool {
        let mut rows = self.route.suggestion_rows.borrow_mut();
        if rows.is_empty() {
            return false;
        }
        rows.clear();
        unsafe {
            ShowWindow(self.route.suggestions, SW_HIDE);
            SendMessageW(self.route.suggestions, LB_RESETCONTENT, 0, 0);
        }
        true
    }

    pub fn set_suggestions(&self, typed: &str, new: Vec<Suggestion>) -> bool {
        if unsafe { GetFocus() } != self.route.address
            || input(&self.route) != typed
            || self.route.composing.get()
        {
            return false;
        }
        let before = self.suggestion_height();
        let mut current = self.route.suggestion_rows.borrow_mut();
        if *current == new {
            return false;
        }
        unsafe {
            SendMessageW(self.route.suggestions, WM_SETREDRAW, 0, 0);
            SendMessageW(self.route.suggestions, LB_RESETCONTENT, 0, 0);
        }
        for row in &new {
            let label = wide(&format!("{}  ·  {}", row.title, row.url));
            unsafe {
                SendMessageW(
                    self.route.suggestions,
                    LB_ADDSTRING,
                    0,
                    label.as_ptr() as LPARAM,
                );
            }
        }
        let after = if new.is_empty() { 0 } else { SUGGESTION_HEIGHT };
        *current = new;
        unsafe {
            SendMessageW(self.route.suggestions, WM_SETREDRAW, 1, 0);
            if before != after {
                ShowWindow(
                    self.route.suggestions,
                    if after == 0 { SW_HIDE } else { SW_SHOWNA },
                );
            }
        }
        before != after
    }

    pub fn status(&self, message: &str) {
        let title = wide(&format!("Hwigoat Rust | {message}"));
        unsafe {
            SetWindowTextW(GetParent(self.host), title.as_ptr());
        }
    }

    pub fn smoke_ready(&self) -> bool {
        unsafe {
            IsWindowVisible(self.host) != 0
                && SendMessageW(self.route.tabs, TCM_GETITEMCOUNT, 0, 0) > 0
                && GetWindowTextLengthW(self.route.address) > 0
        }
    }

    pub fn focus_address(&self) {
        unsafe {
            SetFocus(self.route.address);
            SendMessageW(self.route.address, EM_SETSEL, 0, -1);
        }
    }

    pub fn blur_to_site(&self) {
        self.loaded_url.borrow_mut().clear();
    }

    pub fn render(&self, new: Vec<Row>, selected: Option<u64>, url: &str) {
        let mut old = self.rows.borrow_mut();
        let structural =
            new.len() != old.len() || new.iter().zip(old.iter()).any(|(a, b)| a.id != b.id);
        if structural {
            unsafe {
                SendMessageW(self.route.tabs, TCM_DELETEALLITEMS, 0, 0);
            }
            *self.route.ids.borrow_mut() = new.iter().map(|row| row.id).collect();
        }
        for (index, row) in new.iter().enumerate() {
            if structural || old.get(index) != Some(row) {
                let mut title = wide(&row.title);
                let mut item = TCITEMW {
                    mask: TCIF_TEXT,
                    pszText: title.as_mut_ptr(),
                    ..Default::default()
                };
                let msg = if structural {
                    TCM_INSERTITEMW
                } else {
                    TCM_SETITEMW
                };
                unsafe {
                    SendMessageW(
                        self.route.tabs,
                        msg,
                        index,
                        (&mut item as *mut TCITEMW) as LPARAM,
                    );
                }
            }
        }
        if selected != self.route.selected.get() || structural {
            self.route.selected.set(selected);
            if let Some(index) = new.iter().position(|row| Some(row.id) == selected) {
                unsafe {
                    SendMessageW(self.route.tabs, TCM_SETCURSEL, index, 0);
                }
            }
        }
        if unsafe { GetFocus() } != self.route.address && self.loaded_url.borrow().as_str() != url {
            self.route.updating_address.set(true);
            let ok = unsafe { SetWindowTextW(self.route.address, wide(url).as_ptr()) } != 0;
            self.route.updating_address.set(false);
            if ok {
                *self.loaded_url.borrow_mut() = url.to_owned();
            }
        }
        *old = new;
    }
}

impl Drop for NativeChrome {
    fn drop(&mut self) {
        unsafe {
            if IsWindow(self.host) != 0 {
                RemoveWindowSubclass(self.route.address, Some(edit_hook), SUBCLASS);
                RemoveWindowSubclass(self.host, Some(toolbar_hook), SUBCLASS);
                DestroyWindow(self.host);
            }
        }
    }
}
