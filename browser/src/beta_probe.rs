use std::fs::{self, File};
use std::io::{self, Read, Write};
use std::os::windows::io::AsRawHandle;
use std::time::{Duration, Instant};
use std::os::windows::{fs::MetadataExt, io::FromRawHandle};
use std::path::{Path, PathBuf};

const PREFIX: &str = "--next-beta-readiness";
const ROOT: &str = "HwigoatTheNextBetaUpdater";
const TAG: &str = "1.3.2_pb";

#[link(name = "kernel32")]
extern "system" {
    fn GetFileType(handle: isize) -> u32;
    fn SetHandleInformation(handle: isize, mask: u32, flags: u32) -> i32;
    fn PeekNamedPipe(handle: isize, buffer: *mut std::ffi::c_void, size: u32, read: *mut u32, available: *mut u32, left: *mut u32) -> i32;
}

#[link(name = "user32")]
extern "system" {
    fn IsWindow(hwnd: isize) -> i32;
    fn IsWindowVisible(hwnd: isize) -> i32;
}

fn invalid() -> io::Error {
    io::Error::new(io::ErrorKind::InvalidInput, "Invalid managed beta readiness request")
}

pub(crate) fn requested() -> bool {
    std::env::args_os().skip(1).any(|a| a.to_string_lossy().starts_with(PREFIX))
}

pub(crate) struct Ticket {
    nonce: String,
    pipe: File,
    ack: Option<File>,
}

impl Ticket {
    pub(crate) fn take() -> io::Result<Self> {
        let (mut nonce, mut handle, mut ack_handle) = (None, None, None);
        for arg in std::env::args_os().skip(1) {
            let arg = arg.to_str().ok_or_else(invalid)?;
            if let Some(value) = arg.strip_prefix("--next-beta-readiness-ticket=") {
                if nonce.is_some() || value.len() != 32 || !value.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)) {
                    return Err(invalid());
                }
                nonce = Some(value.to_owned());
            } else if let Some(value) = arg.strip_prefix("--next-beta-readiness-pipe=") {
                if handle.is_some() { return Err(invalid()); }
                handle = Some(parse_handle(value)?);
            } else if let Some(value) = arg.strip_prefix("--next-beta-readiness-ack=") {
                if ack_handle.is_some() { return Err(invalid()); }
                ack_handle = Some(parse_handle(value)?);
            } else {
                return Err(invalid());
            }
        }
        let (nonce, handle) = (nonce.ok_or_else(invalid)?, handle.ok_or_else(invalid)?);
        if ack_handle == Some(handle) { return Err(invalid()); }
        let pipe = inherited_pipe(handle)?;
        let ack = ack_handle.map(inherited_pipe).transpose()?;
        Ok(Self { nonce, pipe, ack })
    }

    pub(crate) fn prepare_smoke(&self) -> io::Result<()> {
        let local = std::env::var_os("LOCALAPPDATA").map(PathBuf::from).ok_or_else(invalid)?;
        if !local.is_absolute() || local.components().any(|c| matches!(c, std::path::Component::ParentDir | std::path::Component::CurDir)) {
            return Err(invalid());
        }
        let probes = local.join(ROOT).join("probes");
        for p in probes.ancestors() {
            require_directory(p)?;
        }
        let scratch = probes.join(&self.nonce);
        fs::create_dir(&scratch)?; // Existing challenge directory is never reused or inspected.
        require_directory(&scratch)?;
        // Use only the built-in offline WebView2 smoke document. The caller
        // owns the trusted probes root and cleans the new challenge directory
        // after the process and its WebView2 helpers have exited.
        let remove: Vec<_> = std::env::vars_os().map(|(name, _)| name).filter(|name| {
            let upper = name.to_string_lossy().to_ascii_uppercase();
            upper.starts_with("HWIGOAT_") || upper.starts_with("WEBVIEW2_")
        }).collect();
        for name in remove {
            std::env::remove_var(name);
        }
        std::env::set_var("HWIGOAT_SMOKE_FILE", scratch.join("ready.marker"));
        std::env::set_var("HWIGOAT_AUTOMATIC", "1");
        Ok(())
    }

    pub(crate) fn report(mut self, app_id: &str, hwnd: usize) -> io::Result<()> {
        if hwnd == 0 || unsafe { IsWindow(hwnd as isize) } == 0 ||
            unsafe { IsWindowVisible(hwnd as isize) } != 0 {
            return Err(invalid());
        }
        writeln!(self.pipe, "HWIGOAT-NEXT-BETA-READY/1 {} {TAG} {app_id} {hwnd}", self.nonce)?;
        self.pipe.flush()?;
        if let Some(ref mut ack) = self.ack {
            wait_for_ack(ack, &self.nonce)?;
        }
        Ok(())
    }
}

fn parse_handle(value: &str) -> io::Result<usize> {
    if value.is_empty() || value.len() > 20 || !value.bytes().all(|b| b.is_ascii_digit()) {
        return Err(invalid());
    }
    value.parse::<usize>().map_err(|_| invalid())
}

fn inherited_pipe(handle: usize) -> io::Result<File> {
    // Inherited kernel pipes only; never interpret a value as a path or
    // leak the raw handles into the renderer process.
    if handle == 0 || handle == usize::MAX || unsafe { GetFileType(handle as isize) } != 3 {
        return Err(invalid());
    }
    let pipe = unsafe { File::from_raw_handle(handle as _) };
    if unsafe { SetHandleInformation(handle as isize, 1, 0) } == 0 {
        return Err(io::Error::last_os_error());
    }
    Ok(pipe)
}

fn wait_for_ack(pipe: &mut File, nonce: &str) -> io::Result<()> {
    let expected = format!("HWIGOAT-NEXT-BETA-ACK/1 {nonce}\n");
    let mut received = Vec::new();
    let deadline = Instant::now() + Duration::from_secs(10);
    while Instant::now() < deadline {
        let mut available = 0;
        let ok = unsafe { PeekNamedPipe(pipe.as_raw_handle() as isize, std::ptr::null_mut(), 0,
            std::ptr::null_mut(), &mut available, std::ptr::null_mut()) };
        if ok == 0 { return Err(io::Error::last_os_error()); }
        if available as usize > expected.len() - received.len() { return Err(invalid()); }
        if available != 0 {
            let mut buf = [0u8; 64];
            pipe.read_exact(&mut buf[..available as usize])?;
            received.extend_from_slice(&buf[..available as usize]);
            if !expected.as_bytes().starts_with(&received) { return Err(invalid()); }
            if received.len() == expected.len() { return Ok(()); }
        }
        std::thread::sleep(Duration::from_millis(10));
    }
    Err(io::Error::new(io::ErrorKind::TimedOut, "Beta readiness caller did not acknowledge the owned hidden window"))
}

fn require_directory(path: &Path) -> io::Result<()> {
    let meta = fs::symlink_metadata(path)?;
    if !meta.is_dir() || meta.file_attributes() & 0x400 != 0 {
        return Err(invalid());
    }
    Ok(())
}
