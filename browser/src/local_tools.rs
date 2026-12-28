//! Local-only experimental action broker. No listener, arbitrary shell, renderer bridge,
//! file access, model-driven automatic action, or system-wide window enumeration exposed.
//! The trusted native GUI must call review()/execute_review() on a user gesture.
use std::collections::HashMap;
use std::process::Child;
use std::sync::atomic::{AtomicU64, Ordering};
use std::time::{Duration, Instant};

const REVIEW_TTL: Duration = Duration::from_secs(60);
const MAX_OWNED_APPS: usize = 8;
static BROKER_ID: AtomicU64 = AtomicU64::new(1);

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum App { Notepad, Calculator }
impl App {
    fn title(self) -> &'static str {
        match self { App::Notepad => "메모장", App::Calculator => "계산기" }
    }
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Placement { Left, Center, Right }
impl Placement {
    fn title(self) -> &'static str {
        match self { Self::Left => "화면 왼쪽", Self::Center => "화면 중앙", Self::Right => "화면 오른쪽" }
    }
}
#[derive(Clone, Copy, Debug, PartialEq, Eq, Hash)]
pub struct WindowToken { broker: u64, id: u64 }
#[derive(Debug)]
pub enum Proposal {
    OpenHttps(String),
    SearchWeb(String),
    Launch(App),
    Focus(WindowToken),
    Move(WindowToken, Placement),
    Close(WindowToken),
}
#[derive(Debug, PartialEq, Eq)]
pub enum Outcome {
    Declined,
    BrowserOpened,
    AppStarted(WindowToken),
    WindowChanged,
    CloseRequested,
}
#[derive(Debug, Clone, PartialEq, Eq)]
pub enum ToolError {
    ForbiddenUrl,
    InvalidSearch,
    ForeignWindow,
    ExpiredReview,
    InvalidReview,
    OwnedAppLimit,
    UnsupportedPlatform,
    OsCallFailed(&'static str),
    WindowUnavailable,
}
#[derive(Debug)]
enum Action {
    Browser(String, bool),
    Launch(App),
    Focus(WindowToken),
    Move(WindowToken, Placement),
    Close(WindowToken),
}
/// Non-cloneable, immutable review. A second review invalidates the first.
/// No public constructor or raw command representation.
pub struct Review {
    broker: u64,
    generation: u64,
    issued: Instant,
    description: String,
    action: Action,
}
impl Review {
    pub fn description(&self) -> &str { &self.description }
}
struct OwnedApp { app: App, child: Child }
pub struct LocalTools {
    id: u64,
    generation: u64,
    current_review: Option<u64>,
    next_owned: u64,
    owned: HashMap<WindowToken, OwnedApp>,
}
impl Default for LocalTools { fn default() -> Self { Self::new() } }

// Finite first-version policy. General browsing needs a separate URL-policy review.
// No userinfo, IP literals, ports, fragments, raw query strings, private/loopback origins,
// backslashes, URL-encoded path tricks or non-ASCII lookalikes are supported.
pub fn validate_https(raw: &str) -> Result<String, ToolError> {
    if raw.len() > 512 || !raw.is_ascii() || raw.bytes().any(|b| b.is_ascii_control() || b.is_ascii_whitespace()) {
        return Err(ToolError::ForbiddenUrl);
    }
    let rest = raw.strip_prefix("https://").ok_or(ToolError::ForbiddenUrl)?;
    let (host, path) = rest.split_once('/').unwrap_or((rest, ""));
    const HOSTS: &[&str] = &["example.com", "www.google.com", "www.naver.com",
        "search.naver.com", "duckduckgo.com", "www.wikipedia.org", "ko.wikipedia.org",
        "en.wikipedia.org", "www.mozilla.org"];
    if !HOSTS.contains(&host) || path.bytes().any(|b| !b.is_ascii_alphanumeric() && !b"-._~/".contains(&b)) ||
        path.split('/').any(|s| s == "." || s == "..") || path.starts_with('/') || path.contains("//") {
        return Err(ToolError::ForbiddenUrl);
    }
    Ok(raw.to_owned())
}
pub fn search_url(query: &str) -> Result<String, ToolError> {
    if query.trim().is_empty() || query.chars().count() > 160 || query.len() > 640 ||
        query.chars().any(|c| c.is_control() || matches!(c, '\u{061c}' | '\u{2028}'..='\u{202e}' | '\u{2060}'..='\u{206f}' | '\u{200b}'..='\u{200f}' | '\u{feff}')) {
        return Err(ToolError::InvalidSearch);
    }
    let mut out = String::from("https://www.google.com/search?q=");
    const HEX: &[u8] = b"0123456789ABCDEF";
    for b in query.bytes() {
        if b.is_ascii_alphanumeric() || b"-._~".contains(&b) { out.push(b as char); }
        else { out.push('%'); out.push(HEX[(b >> 4) as usize] as char); out.push(HEX[(b & 15) as usize] as char); }
    }
    Ok(out)
}
impl LocalTools {
    pub fn new() -> Self {
        Self { id: BROKER_ID.fetch_add(1, Ordering::Relaxed), generation: 0,
            current_review: None, next_owned: 0, owned: HashMap::new() }
    }
    fn reap_exited(&mut self) {
        self.owned.retain(|_, o| matches!(o.child.try_wait(), Ok(None)));
    }
    fn app(&mut self, token: WindowToken) -> Result<App, ToolError> {
        if token.broker != self.id { return Err(ToolError::ForeignWindow); }
        self.reap_exited();
        self.owned.get(&token).map(|o| o.app).ok_or(ToolError::ForeignWindow)
    }
    pub fn review(&mut self, p: Proposal) -> Result<Review, ToolError> {
        // Any new request clears stale outstanding approval, even if invalid.
        self.current_review = None;
        let (action, description) = match p {
            Proposal::OpenHttps(raw) => {
                let url = validate_https(&raw)?;
                let d = format!("기본 브라우저에서 다음 주소 열기:\n{url}\n\n사이트에는 일반 브라우저 네트워크 요청이 전송됩니다.");
                (Action::Browser(url, false), d)
            }
            Proposal::SearchWeb(query) => {
                let url = search_url(&query)?;
                let d = format!("기본 브라우저에서 Google 검색:\n{query}\n\n실제 요청 주소: {url}\n\n동의하면 검색어가 외부 검색 서비스에 전송됩니다. AI 추론은 별도 로컬입니다.");
                (Action::Browser(url, true), d)
            }
            Proposal::Launch(app) => {
                self.reap_exited();
                if self.owned.len() >= MAX_OWNED_APPS { return Err(ToolError::OwnedAppLimit); }
                (Action::Launch(app), format!("Windows 기본 앱 {} 새로 실행 (파일·추가 명령 없음)", app.title()))
            }
            Proposal::Focus(t) => {
                let app = self.app(t)?;
                (Action::Focus(t), format!("이 세션에서 실행한 {} 창 {}을(를) 앞으로 가져오기", app.title(), t.id))
            }
            Proposal::Move(t, pos) => {
                let app = self.app(t)?;
                (Action::Move(t, pos), format!("이 세션에서 실행한 {} 창 {}을(를) {}으로 이동", app.title(), t.id, pos.title()))
            }
            Proposal::Close(t) => {
                let app = self.app(t)?;
                (Action::Close(t), format!("이 세션에서 실행한 {} 창 {}에 일반 종료 요청\n저장 여부는 해당 앱에서 직접 결정합니다. 강제 종료하지 않습니다.", app.title(), t.id))
            }
        };
        self.generation = self.generation.checked_add(1).ok_or(ToolError::InvalidReview)?;
        self.current_review = Some(self.generation);
        Ok(Review { broker: self.id, generation: self.generation, issued: Instant::now(), description, action })
    }
    fn consume(&mut self, review: &Review) -> Result<(), ToolError> {
        if review.broker != self.id || self.current_review != Some(review.generation) {
            return Err(ToolError::InvalidReview);
        }
        self.current_review = None;
        if review.issued.elapsed() > REVIEW_TTL { return Err(ToolError::ExpiredReview); }
        Ok(())
    }
    /// Must be invoked by trusted native host from a deliberate user gesture.
    /// Native confirmation is displayed every time; No is default. No public confirm bypass.
    pub fn execute_review(&mut self, review: Review) -> Result<Outcome, ToolError> {
        self.consume(&review)?;
        if !platform::confirm(review.description())? { return Ok(Outcome::Declined); }
        if review.issued.elapsed() > REVIEW_TTL { return Err(ToolError::ExpiredReview); }
        self.execute_action(review.action)
    }
    fn execute_action(&mut self, action: Action) -> Result<Outcome, ToolError> {
        match action {
            Action::Browser(url, search) => {
                if search {
                    if !url.starts_with("https://www.google.com/search?q=") {
                        return Err(ToolError::ForbiddenUrl);
                    }
                } else { validate_https(&url)?; }
                platform::open_browser(&url)?;
                Ok(Outcome::BrowserOpened)
            }
            Action::Launch(app) => {
                self.reap_exited();
                if self.owned.len() >= MAX_OWNED_APPS { return Err(ToolError::OwnedAppLimit); }
                let id = self.next_owned.checked_add(1).ok_or(ToolError::OwnedAppLimit)?;
                let child = platform::launch(app)?;
                self.next_owned = id;
                let token = WindowToken { broker: self.id, id };
                self.owned.insert(token, OwnedApp { app, child });
                Ok(Outcome::AppStarted(token))
            }
            Action::Focus(t) => { self.app(t)?; platform::focus(&mut self.owned.get_mut(&t).ok_or(ToolError::ForeignWindow)?.child)?; Ok(Outcome::WindowChanged) }
            Action::Move(t, pos) => { self.app(t)?; platform::move_window(&mut self.owned.get_mut(&t).ok_or(ToolError::ForeignWindow)?.child, pos)?; Ok(Outcome::WindowChanged) }
            Action::Close(t) => { self.app(t)?; platform::close_window(&mut self.owned.get_mut(&t).ok_or(ToolError::ForeignWindow)?.child)?; Ok(Outcome::CloseRequested) }
        }
    }
}
#[cfg(not(windows))]
mod platform {
    use super::*;
    pub fn confirm(_: &str) -> Result<bool, ToolError> { Err(ToolError::UnsupportedPlatform) }
    pub fn open_browser(_: &str) -> Result<(), ToolError> { Err(ToolError::UnsupportedPlatform) }
    pub fn launch(_: App) -> Result<Child, ToolError> { Err(ToolError::UnsupportedPlatform) }
    pub fn focus(_: &mut Child) -> Result<(), ToolError> { Err(ToolError::UnsupportedPlatform) }
    pub fn move_window(_: &mut Child, _: Placement) -> Result<(), ToolError> { Err(ToolError::UnsupportedPlatform) }
    pub fn close_window(_: &mut Child) -> Result<(), ToolError> { Err(ToolError::UnsupportedPlatform) }
}
#[cfg(windows)]
mod platform {
    use super::*;
    use std::ffi::{c_void, OsString};
    use std::os::windows::ffi::OsStringExt;
    use std::path::PathBuf;
    use std::process::Command;
    use std::ptr::{null, null_mut};
    type Hwnd = *mut c_void;
    type Bool = i32;
    #[repr(C)]
    #[derive(Default, Debug, PartialEq, Eq)]
    pub(super) struct Rect { pub left: i32, pub top: i32, pub right: i32, pub bottom: i32 }
    #[link(name = "user32")]
    extern "system" {
        fn MessageBoxW(hwnd: Hwnd, text: *const u16, caption: *const u16, kind: u32) -> i32;
        fn EnumWindows(callback: extern "system" fn(Hwnd, isize) -> Bool, data: isize) -> Bool;
        fn GetWindowThreadProcessId(hwnd: Hwnd, pid: *mut u32) -> u32;
        fn IsWindowVisible(hwnd: Hwnd) -> Bool;
        fn GetAncestor(hwnd: Hwnd, flags: u32) -> Hwnd;
        fn GetWindow(hwnd: Hwnd, command: u32) -> Hwnd;
        fn GetWindowRect(hwnd: Hwnd, rect: *mut Rect) -> Bool;
        fn SetWindowPos(hwnd: Hwnd, after: Hwnd, x: i32, y: i32, cx: i32, cy: i32, flags: u32) -> Bool;
        fn SystemParametersInfoW(action: u32, param: u32, data: *mut c_void, flags: u32) -> Bool;
        fn SetForegroundWindow(hwnd: Hwnd) -> Bool;
        fn GetForegroundWindow() -> Hwnd;
        fn PostMessageW(hwnd: Hwnd, msg: u32, wparam: usize, lparam: isize) -> Bool;
        #[cfg(test)]
        fn GetWindowTextW(hwnd: Hwnd, text: *mut u16, count: i32) -> i32;
    }
    #[link(name = "shell32")]
    extern "system" {
        fn ShellExecuteW(hwnd: Hwnd, operation: *const u16, file: *const u16, args: *const u16, dir: *const u16, show: i32) -> Hwnd;
    }
    #[link(name = "kernel32")]
    extern "system" {
        fn GetSystemDirectoryW(buffer: *mut u16, len: u32) -> u32;
    }
    fn wide(s: &str) -> Vec<u16> { s.encode_utf16().chain(std::iter::once(0)).collect() }
    const CONFIRM_TITLE: &str = "휘고트 AI · 로컬 작업 승인";
    pub fn confirm(description: &str) -> Result<bool, ToolError> {
        let text = wide(&format!("{description}\n\n이 작업 한 건만 승인하시겠습니까?"));
        let title = wide(CONFIRM_TITLE);
        // MB_YESNO | MB_ICONQUESTION | MB_DEFBUTTON2 | MB_TASKMODAL | MB_SETFOREGROUND.
        let result = unsafe { MessageBoxW(null_mut(), text.as_ptr(), title.as_ptr(), 0x4 | 0x20 | 0x100 | 0x2000 | 0x10000) };
        match result { 6 => Ok(true), 7 => Ok(false), _ => Err(ToolError::OsCallFailed("approval dialog")) }
    }
    pub fn open_browser(url: &str) -> Result<(), ToolError> {
        // Only validated https or a broker-generated fixed search URL reaches this call.
        let op = wide("open"); let target = wide(url);
        let result = unsafe { ShellExecuteW(null_mut(), op.as_ptr(), target.as_ptr(), null(), null(), 1) } as isize;
        if result > 32 { Ok(()) } else { Err(ToolError::OsCallFailed("open default browser")) }
    }
    pub fn launch(app: App) -> Result<Child, ToolError> {
        let mut buf = [0_u16; 1024];
        let n = unsafe { GetSystemDirectoryW(buf.as_mut_ptr(), buf.len() as u32) } as usize;
        if n == 0 || n >= buf.len() { return Err(ToolError::OsCallFailed("system directory")); }
        let mut path = PathBuf::from(OsString::from_wide(&buf[..n]));
        path.push(match app { App::Notepad => "notepad.exe", App::Calculator => "calc.exe" });
        Command::new(path).spawn().map_err(|_| ToolError::OsCallFailed("launch fixed system app"))
    }
    struct Find { pid: u32, matches: Vec<Hwnd> }
    extern "system" fn collect(hwnd: Hwnd, data: isize) -> Bool {
        let ctx = unsafe { &mut *(data as *mut Find) };
        let mut pid = 0_u32;
        unsafe { GetWindowThreadProcessId(hwnd, &mut pid); }
        // No title or data access to unrelated windows; do not target a child or owned popup.
        if pid == ctx.pid && unsafe { IsWindowVisible(hwnd) != 0 && GetAncestor(hwnd, 2) == hwnd && GetWindow(hwnd, 4).is_null() } {
            ctx.matches.push(hwnd);
        }
        1
    }
    fn unique_window(child: &mut Child) -> Result<Hwnd, ToolError> {
        if !matches!(child.try_wait(), Ok(None)) { return Err(ToolError::WindowUnavailable); }
        let mut ctx = Find { pid: child.id(), matches: Vec::new() };
        let ok = unsafe { EnumWindows(collect, &mut ctx as *mut _ as isize) };
        if ok == 0 || ctx.matches.len() != 1 { return Err(ToolError::WindowUnavailable); }
        let hwnd = ctx.matches[0]; let mut owner = 0_u32;
        unsafe { GetWindowThreadProcessId(hwnd, &mut owner); }
        if owner != child.id() || !matches!(child.try_wait(), Ok(None)) ||
            unsafe { IsWindowVisible(hwnd) == 0 || GetAncestor(hwnd, 2) != hwnd || !GetWindow(hwnd, 4).is_null() } {
            return Err(ToolError::WindowUnavailable);
        }
        Ok(hwnd)
    }
    pub fn focus(child: &mut Child) -> Result<(), ToolError> {
        let hwnd = unique_window(child)?;
        // Respect foreground policy; never synthesize keys or attach foreign threads.
        if unsafe { GetForegroundWindow() == hwnd || SetForegroundWindow(hwnd) != 0 } &&
            unsafe { GetForegroundWindow() == hwnd } { Ok(()) } else { Err(ToolError::OsCallFailed("foreground request denied")) }
    }
    pub fn move_window(child: &mut Child, p: Placement) -> Result<(), ToolError> {
        let hwnd = unique_window(child)?;
        let mut window = Rect::default(); let mut work = Rect::default();
        if unsafe { GetWindowRect(hwnd, &mut window) == 0 ||
            SystemParametersInfoW(0x30, 0, &mut work as *mut _ as *mut c_void, 0) == 0 } {
            return Err(ToolError::OsCallFailed("window rectangle"));
        }
        let width = window.right.checked_sub(window.left).ok_or(ToolError::WindowUnavailable)?;
        let height = window.bottom.checked_sub(window.top).ok_or(ToolError::WindowUnavailable)?;
        let ww = work.right.checked_sub(work.left).ok_or(ToolError::WindowUnavailable)?;
        let wh = work.bottom.checked_sub(work.top).ok_or(ToolError::WindowUnavailable)?;
        if width <= 0 || height <= 0 || width > ww || height > wh { return Err(ToolError::WindowUnavailable); }
        let spare = ww - width;
        let x = work.left + match p { Placement::Left => 0, Placement::Center => spare / 2, Placement::Right => spare };
        let y = work.top + (wh - height) / 2;
        // Revalidate exact child window immediately before acting.
        if unique_window(child)? != hwnd { return Err(ToolError::WindowUnavailable); }
        if unsafe { SetWindowPos(hwnd, null_mut(), x, y, 0, 0, 0x1 | 0x4 | 0x10) } != 0 {
            let mut actual = Rect::default();
            if unsafe { GetWindowRect(hwnd, &mut actual) } != 0 && actual.left == x && actual.top == y {
                return Ok(());
            }
        }
        Err(ToolError::OsCallFailed("move owned window"))
    }
    pub fn close_window(child: &mut Child) -> Result<(), ToolError> {
        let hwnd = unique_window(child)?;
        if unsafe { PostMessageW(hwnd, 0x0010, 0, 0) } != 0 { Ok(()) }
        else { Err(ToolError::OsCallFailed("request normal close")) }
    }
    #[cfg(test)]
    pub(super) fn wait_owned_window(child: &mut Child) -> Result<(), ToolError> {
        let end = Instant::now() + Duration::from_secs(15);
        while Instant::now() < end {
            if unique_window(child).is_ok() { return Ok(()); }
            if !matches!(child.try_wait(), Ok(None)) { break; }
            std::thread::sleep(Duration::from_millis(100));
        }
        Err(ToolError::WindowUnavailable)
    }
    #[cfg(test)]
    pub(super) fn respond_own_confirmation(yes: bool) {
        // Disposable CI test only. Never interact with any other process or dialog.
        use std::thread::sleep;
        let end = Instant::now() + Duration::from_secs(10);
        while Instant::now() < end {
            let mut ctx = Find { pid: std::process::id(), matches: Vec::new() };
            unsafe { EnumWindows(collect, &mut ctx as *mut _ as isize); }
            for h in ctx.matches {
                let mut name = [0u16; 128];
                let len = unsafe { GetWindowTextW(h, name.as_mut_ptr(), name.len() as i32) };
                if len > 0 && String::from_utf16_lossy(&name[..len as usize]) == CONFIRM_TITLE {
                    assert_ne!(unsafe { PostMessageW(h, 0x0111, if yes { 6 } else { 7 }, 0) }, 0);
                    return;
                }
            }
            sleep(Duration::from_millis(50));
        }
        panic!("own approval dialog did not appear");
    }
}
#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn https_rejects_unsafe_or_unreviewed_targets() {
        assert_eq!(validate_https("https://example.com/docs/a").unwrap(), "https://example.com/docs/a");
        for url in ["http://example.com", "file:///C:/Windows", "javascript:alert(1)",
            "https://localhost/", "https://127.0.0.1/", "https://[::1]/", "https://192.168.1.1/",
            "https://example.com.evil.tld/", "https://example.com@evil.tld/", "https://example.com:443/",
            "https://example.com\\evil.tld/", "https://example.com//evil.tld", "https://example.com/../a",
            "https://example.com/%2e%2e/", "https://example.com/?redirect=x", "https://example.com/#x",
            "https://example.com/\n", "https://unreviewed.example/", "https://ｅxample.com/"] {
            assert_eq!(validate_https(url), Err(ToolError::ForbiddenUrl), "unexpected {url}");
        }
    }
    #[test]
    fn search_is_fixed_host_and_encoded_not_executable() {
        assert_eq!(search_url("한글 & /?").unwrap(), "https://www.google.com/search?q=%ED%95%9C%EA%B8%80%20%26%20%2F%3F");
        assert_eq!(search_url("x\ny"), Err(ToolError::InvalidSearch));
        assert_eq!(search_url(""), Err(ToolError::InvalidSearch));
        assert_eq!(search_url(&"a".repeat(161)), Err(ToolError::InvalidSearch));
        assert_eq!(search_url("hello\u{202e}evil"), Err(ToolError::InvalidSearch));
    }
    #[test]
    fn review_single_use_exact_target_and_expiry() {
        let mut a = LocalTools::new(); let mut b = LocalTools::new();
        let one = a.review(Proposal::OpenHttps("https://example.com/".into())).unwrap();
        assert!(one.description().contains("https://example.com/"));
        assert_eq!(b.consume(&one), Err(ToolError::InvalidReview));
        let two = a.review(Proposal::SearchWeb("한글".into())).unwrap();
        assert_eq!(a.consume(&one), Err(ToolError::InvalidReview));
        assert!(two.description().contains("한글") && two.description().contains("외부 검색 서비스"));
        assert_eq!(a.consume(&two), Ok(()));
        assert_eq!(a.consume(&two), Err(ToolError::InvalidReview));
        let mut stale = a.review(Proposal::Launch(App::Notepad)).unwrap();
        stale.issued = Instant::now() - Duration::from_secs(61);
        assert_eq!(a.consume(&stale), Err(ToolError::ExpiredReview));
        assert_eq!(a.consume(&stale), Err(ToolError::InvalidReview));
        let invalidated = a.review(Proposal::Launch(App::Calculator)).unwrap();
        assert!(a.review(Proposal::OpenHttps("file:///foo".into())).is_err());
        assert_eq!(a.consume(&invalidated), Err(ToolError::InvalidReview));
    }
    #[test]
    fn foreign_or_untracked_window_rejected_before_review() {
        let mut a = LocalTools::new(); let b = LocalTools::new();
        for token in [WindowToken { broker: b.id, id: 1 }, WindowToken { broker: a.id, id: 1 }] {
            assert!(matches!(a.review(Proposal::Focus(token)), Err(ToolError::ForeignWindow)));
            assert!(matches!(a.review(Proposal::Move(token, Placement::Center)), Err(ToolError::ForeignWindow)));
            assert!(matches!(a.review(Proposal::Close(token)), Err(ToolError::ForeignWindow)));
        }
    }
    #[cfg(not(windows))]
    #[test]
    fn unusable_platform_has_no_effect() {
        let mut a = LocalTools::new();
        let r = a.review(Proposal::Launch(App::Notepad)).unwrap();
        assert_eq!(a.execute_review(r), Err(ToolError::UnsupportedPlatform));
        assert!(a.owned.is_empty());
    }
    #[cfg(windows)]
    #[test]
    fn native_windows_ci_smoke() {
        if std::env::var("GITHUB_ACTIONS").ok().as_deref() != Some("true") ||
            std::env::var("HWIGOAT_LOCAL_TOOLS_CI_SMOKE").ok().as_deref() != Some("1") {
            eprintln!("native Windows smoke not enabled");
            return;
        }
        fn approved(b: &mut LocalTools, p: Proposal, yes: bool) -> Result<Outcome, ToolError> {
            let r = b.review(p)?;
            let t = std::thread::spawn(move || platform::respond_own_confirmation(yes));
            let result = b.execute_review(r);
            t.join().unwrap();
            result
        }
        let mut b = LocalTools::new();
        assert_eq!(approved(&mut b, Proposal::Launch(App::Notepad), false), Ok(Outcome::Declined));
        assert!(b.owned.is_empty());
        println!("LOCAL_TOOLS_RESULT native_exact_dialog_decline_no_launch=pass");
        let token = match approved(&mut b, Proposal::Launch(App::Notepad), true).unwrap() {
            Outcome::AppStarted(t) => t, other => panic!("unexpected {other:?}")
        };
        let result = (|| {
            platform::wait_owned_window(&mut b.owned.get_mut(&token).unwrap().child).unwrap();
            println!("LOCAL_TOOLS_RESULT native_explicit_launch_owned_notepad=pass");
            match approved(&mut b, Proposal::Focus(token), true) {
                Ok(Outcome::WindowChanged) => println!("LOCAL_TOOLS_RESULT native_focus=pass"),
                Err(ToolError::OsCallFailed("foreground request denied")) => println!("LOCAL_TOOLS_RESULT native_focus=windows_foreground_policy_denied"),
                other => panic!("unexpected focus result {other:?}")
            }
            assert_eq!(approved(&mut b, Proposal::Move(token, Placement::Center), true), Ok(Outcome::WindowChanged));
            println!("LOCAL_TOOLS_RESULT native_move_owned_window=pass");
            assert_eq!(approved(&mut b, Proposal::Close(token), true), Ok(Outcome::CloseRequested));
            let deadline = Instant::now() + Duration::from_secs(12);
            while Instant::now() < deadline {
                if b.owned.get_mut(&token).unwrap().child.try_wait().unwrap().is_some() { return true; }
                std::thread::sleep(Duration::from_millis(100));
            }
            false
        })();
        if !result {
            // Disposable runner cleanup only, no production kill API.
            if let Some(o) = b.owned.get_mut(&token) { let _ = o.child.kill(); let _ = o.child.wait(); }
        }
        assert!(result, "approved normal close did not exit fresh empty Notepad");
        b.reap_exited();
        assert!(matches!(b.review(Proposal::Focus(token)), Err(ToolError::ForeignWindow)));
        println!("LOCAL_TOOLS_RESULT native_normal_close_and_stale_token_rejected=pass");
        println!("LOCAL_TOOLS_RESULT network_browser_open=not_executed_no_external_requests");
    }
}
