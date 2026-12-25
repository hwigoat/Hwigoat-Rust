// Used only by the disposable Windows ANGLE acceptance harness.
use std::ffi::c_void;
use std::num::NonZeroIsize;

type Hwnd = isize;
const ADDRESS: usize = 310;
const BACK: usize = 311;
const GO: usize = 312;
const FORWARD: usize = 313;
const RELOAD: usize = 314;
const DEV_STATUS: usize = 315;
const DEV_IDLE: &str = "격리된 Servo 개발자 실험 · 일반 WebView2는 변경되지 않습니다.";
const DEV_REJECTED: &str = "지원하지 않는 주소입니다. 일반 WebView2에서 직접 새 탭을 여세요. 자동 전환 없음.";
const WM_CHAR: u32 = 0x102;
const WM_KEYDOWN: u32 = 0x100;
const WM_COMMAND: u32 = 0x111;
const WM_SETFONT: u32 = 0x30;
const WM_KILLFOCUS: u32 = 0x08;
const WM_IME_STARTCOMPOSITION: u32 = 0x010d;
const WM_IME_ENDCOMPOSITION: u32 = 0x010e;
const EM_SETSEL: u32 = 0x00b1;
const EM_SETCUEBANNER: u32 = 0x1501;

#[link(name = "user32")]
unsafe extern "system" {
    fn CreateWindowExW(ex: u32, class: *const u16, text: *const u16, style: u32,
        x: i32, y: i32, w: i32, h: i32, parent: Hwnd, id: isize, instance: isize, param: *mut c_void) -> Hwnd;
    fn MoveWindow(h: Hwnd, x: i32, y: i32, w: i32, height: i32, repaint: i32) -> i32;
    fn SendMessageW(h: Hwnd, msg: u32, wp: usize, lp: isize) -> isize;
    fn GetWindowTextW(h: Hwnd, value: *mut u16, cap: i32) -> i32;
    fn SetWindowTextW(h: Hwnd, value: *const u16) -> i32;
    fn EnableWindow(h: Hwnd, enabled: i32) -> i32;
    fn DestroyWindow(h: Hwnd) -> i32;
    fn SetFocus(h: Hwnd) -> Hwnd;
    fn GetKeyState(key: i32) -> i16;
    fn MessageBoxW(h: Hwnd, text: *const u16, caption: *const u16, kind: u32) -> i32;
}
#[link(name = "gdi32")]
unsafe extern "system" { fn GetStockObject(kind: i32) -> isize; }
type Proc = unsafe extern "system" fn(Hwnd, u32, usize, isize, usize, usize) -> isize;
#[link(name = "comctl32")]
unsafe extern "system" {
    fn SetWindowSubclass(h: Hwnd, f: Proc, id: usize, data: usize) -> i32;
    fn RemoveWindowSubclass(h: Hwnd, f: Proc, id: usize) -> i32;
    fn DefSubclassProc(h: Hwnd, msg: u32, wp: usize, lp: isize) -> isize;
}

fn wide(s: &str) -> Vec<u16> { s.encode_utf16().chain(Some(0)).collect() }


const DEVELOPER_WINDOW_TITLE: &str = "Hwigoat The Next / Servo Lab - Isolated developer test";

fn developer_launch_mode() -> bool {
    std::env::args_os().any(|arg| arg == "--developer-launch-ux-proof")
}

fn developer_launch_confirm() -> bool {
    if !developer_launch_mode() { return true; }
    // This dialog precedes engine initialization. The default button is No.
    let text = wide("독립 Servo 실험 창을 실행할까요? 전용 테스트 프로필을 사용하고 허용된 HTTPS 테스트 주소만 열 수 있습니다. 일반 WebView2 브라우저와 저장 정보는 변경하지 않습니다. 실제 서비스용 엔진이 아닙니다.");
    let caption = wide("Hwigoat Servo Lab - Developer consent");
    println!("HWIGOAT_DEVELOPER_UX CONSENT_REQUESTED");
    let answer = unsafe { MessageBoxW(0, text.as_ptr(), caption.as_ptr(), 0x00000004 | 0x00000030 | 0x00000100 | 0x00002000) };
    if answer != 6 {
        println!("HWIGOAT_DEVELOPER_UX CANCELLED_BEFORE_ENGINE");
        return false;
    }
    println!("HWIGOAT_DEVELOPER_UX CONSENT_ACCEPTED");
    true
}

fn hwnd(window: &Window) -> Hwnd {
    let winit::raw_window_handle::RawWindowHandle::Win32(win) = window.window_handle().unwrap().as_raw() else {
        unreachable!("Windows-only acceptance");
    };
    win.hwnd.get()
}

#[derive(Debug)]
enum Command { Go(String), Back, Forward, Reload }

struct Route {
    edit: Hwnd,
    composing: std::cell::Cell<bool>,
    proxy: winit::event_loop::EventLoopProxy<WakerEvent>,
}

impl Route {
    fn submit(&self) {
        if self.composing.get() {
            println!("HWIGOAT_TYPED_DIAG NATIVE_SUBMIT_DEFERRED");
            return;
        }
        let mut buf = [0u16; 1025];
        let n = unsafe { GetWindowTextW(self.edit, buf.as_mut_ptr(), buf.len() as i32) };
        if n > 0 && n < 1024 {
            self.send(Command::Go(String::from_utf16_lossy(&buf[..n as usize])));
        } else {
            println!("HWIGOAT_TYPED_DIAG NATIVE_INPUT_EMPTY_OR_TOO_LONG");
        }
    }
    fn send(&self, cmd: Command) { let _ = self.proxy.send_event(WakerEvent::Command(cmd)); }
}

unsafe extern "system" fn address_proc(h: Hwnd, msg: u32, wp: usize, lp: isize, _: usize, data: usize) -> isize {
    let route = unsafe { &*(data as *const Route) };
    match msg {
        WM_IME_STARTCOMPOSITION => route.composing.set(true),
        WM_IME_ENDCOMPOSITION | WM_KILLFOCUS => route.composing.set(false),
        WM_KEYDOWN if wp == 0x4c && !route.composing.get() && unsafe { GetKeyState(0x11) } < 0 => {
            unsafe { SendMessageW(h, EM_SETSEL, 0, -1); }
            return 0;
        }
        WM_KEYDOWN if wp == 13 && route.composing.get() => {
            println!("HWIGOAT_TYPED_IME ENTER_LEFT_TO_COMPOSITION");
        }
        WM_CHAR | WM_KEYDOWN if wp == 13 && !route.composing.get() => {
            if msg == WM_KEYDOWN && (lp & (1 << 30)) == 0 {
                route.submit();
            }
            return 0;
        }
        _ => (),
    }
    unsafe { DefSubclassProc(h, msg, wp, lp) }
}

unsafe extern "system" fn chrome_proc(h: Hwnd, msg: u32, wp: usize, lp: isize, _: usize, data: usize) -> isize {
    if msg == WM_COMMAND && wp >> 16 == 0 && lp != 0 {
        let route = unsafe { &*(data as *const Route) };
        match wp & 0xffff {
            GO => route.submit(),
            BACK => route.send(Command::Back),
            FORWARD => route.send(Command::Forward),
            RELOAD => route.send(Command::Reload),
            _ => return unsafe { DefSubclassProc(h, msg, wp, lp) },
        }
        return 0;
    }
    unsafe { DefSubclassProc(h, msg, wp, lp) }
}

struct Chrome {
    host: Hwnd,
    edit: Hwnd,
    back: Hwnd,
    forward: Hwnd,
    reload: Hwnd,
    go: Hwnd,
    dev_status: Hwnd,
    _route: Box<Route>,
}

impl Chrome {
    fn new(host: &Window, waker: &Waker) -> Self {
        let host = hwnd(host);
        let control = |ex: u32, class: &str, text: &str, style: u32, id: usize| {
            let h = unsafe { CreateWindowExW(ex, wide(class).as_ptr(), wide(text).as_ptr(),
                0x50000000_u32 | style, 0, 0, 0, 0, host, id as isize, 0, std::ptr::null_mut()) };
            assert_ne!(h, 0, "create trusted native toolbar");
            unsafe { SendMessageW(h, WM_SETFONT, GetStockObject(17) as usize, 1); }
            h
        };
        let back = control(0, "BUTTON", "←", 0, BACK);
        let forward = control(0, "BUTTON", "→", 0, FORWARD);
        let reload = control(0, "BUTTON", "↻", 0, RELOAD);
        let edit = control(0x200, "EDIT", "", 0x80, ADDRESS);
        let go = control(0, "BUTTON", "이동", 0, GO);
        let dev_status = if developer_launch_mode() {
            control(0, "STATIC", DEV_IDLE, 0, DEV_STATUS)
        } else { 0 };
        let route = Box::new(Route { edit, composing: Default::default(), proxy: waker.0.clone() });
        let context = (&*route as *const Route) as usize;
        unsafe {
            SendMessageW(edit, 0x00c5, 1024, 0); // EM_LIMITTEXT
            SendMessageW(edit, EM_SETCUEBANNER, 1, wide("테스트 주소 또는 검색어").as_ptr() as isize);
            assert_ne!(SetWindowSubclass(edit, address_proc, ADDRESS, context), 0);
            if SetWindowSubclass(host, chrome_proc, ADDRESS, context) == 0 {
                RemoveWindowSubclass(edit, address_proc, ADDRESS);
                panic!("install trusted toolbar handler");
            }
        }
        let this = Self { host, edit, back, forward, reload, go, dev_status, _route: route };
        this.history(false, false);
        this
    }

    fn layout(&self, window: &Window, renderer: &Window) {
        let width = window.inner_size().width.min(i32::MAX as u32) as i32;
        let height = window.inner_size().height.min(i32::MAX as u32) as i32;
        let px = |n: i32| (f64::from(n) * window.scale_factor()).round() as i32;
        let gutter = px(8);
        let address_x = px(132);
        let go_x = (width - px(66)).max(address_x + px(20));
        let y = px(7);
        let button_h = px(28);
        let layout = |h: Hwnd, x: i32, w: i32| unsafe { MoveWindow(h, x, y, w.max(1), button_h, 1) };
        layout(self.back, gutter, px(35));
        layout(self.forward, px(48), px(35));
        layout(self.reload, px(88), px(35));
        layout(self.edit, address_x, go_x - address_x - gutter);
        layout(self.go, go_x, px(58));
        // Trusted status occupies its own row; the Servo child cannot paint over it.
        let top = if self.dev_status != 0 {
            unsafe { MoveWindow(self.dev_status, gutter, px(40), (width - gutter * 2).max(1), px(28), 1); }
            px(72)
        } else { px(44) };
        unsafe { MoveWindow(hwnd(renderer), 0, top, width.max(1), (height - top).max(1), 1); }
    }

    fn developer_navigation_rejected(&self) {
        if self.dev_status != 0 {
            // Nonblocking, persistently visible native chrome, not page content or
            // a nested modal event loop. Never launch another engine here.
            let ok = unsafe { SetWindowTextW(self.dev_status, wide(DEV_REJECTED).as_ptr()) };
            assert_ne!(ok, 0, "set trusted developer status");
            println!("HWIGOAT_DEVELOPER_UX EXPLICIT_NORMAL_TAB_ONLY");
        }
    }

    fn developer_navigation_submitted(&self) {
        if self.dev_status != 0 {
            let ok = unsafe { SetWindowTextW(self.dev_status, wide(DEV_IDLE).as_ptr()) };
            assert_ne!(ok, 0, "reset trusted developer status");
        }
    }

    fn focus_address(&self) {
        unsafe { SetFocus(self.edit); SendMessageW(self.edit, EM_SETSEL, 0, -1); }
    }

    fn show_url(&self, url: &Url) {
        unsafe { SetWindowTextW(self.edit, wide(url.as_str()).as_ptr()); }
    }
    fn history(&self, back: bool, forward: bool) {
        unsafe { EnableWindow(self.back, i32::from(back)); EnableWindow(self.forward, i32::from(forward)); }
    }
}

impl Drop for Chrome {
    fn drop(&mut self) {
        unsafe {
            RemoveWindowSubclass(self.edit, address_proc, ADDRESS);
            RemoveWindowSubclass(self.host, chrome_proc, ADDRESS);
            for h in [self.edit, self.back, self.forward, self.reload, self.go, self.dev_status] {
                if h != 0 { DestroyWindow(h); }
            }
        }
    }
}

fn typed_destination(raw: &str) -> Option<Url> {
    lab_navigation::typed_destination(raw, allowed_document)
}

fn parent_handle(window: &Window) -> winit::raw_window_handle::RawWindowHandle {
    let nonzero = NonZeroIsize::new(hwnd(window)).expect("nonzero native handle");
    winit::raw_window_handle::RawWindowHandle::Win32(
        winit::raw_window_handle::Win32WindowHandle::new(nonzero),
    )
}
