// The CEF renderer supplies neither an executable nor a path. An installed
// supervisor owns a fresh Win32 event and the separate native confirmation.
pub fn available() -> bool {
    cfg!(windows) && cfg!(feature = "public-beta") && token().is_some()
}
fn token() -> Option<String> {
    std::env::var("HWIGOAT_RETURN_EVENT")
        .ok()
        .filter(|s| s.len() == 32 && s.bytes().all(|b| b.is_ascii_hexdigit()))
}
#[cfg(windows)]
pub fn request() -> bool {
    use std::ffi::c_void;
    #[link(name = "kernel32")]
    unsafe extern "system" {
        fn OpenEventW(access: u32, inherit: i32, name: *const u16) -> *mut c_void;
        fn SetEvent(event: *mut c_void) -> i32;
        fn CloseHandle(handle: *mut c_void) -> i32;
    }
    let Some(t) = token() else { return false };
    let name: Vec<u16> = format!("Local\\HwigoatReturn-{t}")
        .encode_utf16()
        .chain(Some(0))
        .collect();
    // SAFETY: valid terminated UTF-16, modify-only access, handle closed once.
    unsafe {
        let event = OpenEventW(2, 0, name.as_ptr());
        if event.is_null() {
            return false;
        }
        let sent = SetEvent(event) != 0;
        CloseHandle(event);
        sent
    }
}
#[cfg(not(windows))]
pub fn request() -> bool {
    false
}
