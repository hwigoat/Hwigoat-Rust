// Native launcher handshake and second shared Windows servicing lease.
// Neither action is available via browser UI IPC or a website.
use std::io::{self, Write};
use std::os::windows::fs::OpenOptionsExt;
use std::path::PathBuf;

const ROOT: &str = "HwigoatTheNextUpdater";
const LOCK: &str = ".next-servicing-lock";

pub(crate) fn hold_managed_launch() -> io::Result<Option<std::fs::File>> {
    if !std::env::args_os().any(|arg| arg == "--next-managed-launch") {
        return Ok(None);
    }
    let root = std::env::var_os("LOCALAPPDATA")
        .map(PathBuf::from)
        .filter(|p| p.is_absolute())
        .ok_or_else(|| io::Error::new(io::ErrorKind::InvalidInput, "Missing per-user install root"))?
        .join(ROOT);
    let info = std::fs::symlink_metadata(&root)?;
    use std::os::windows::fs::MetadataExt;
    const REPARSE: u32 = 0x400;
    if !info.is_dir() || info.file_attributes() & REPARSE != 0 {
        return Err(io::Error::new(io::ErrorKind::InvalidData, "Invalid per-user install root"));
    }
    let file = std::fs::OpenOptions::new()
        .read(true)
        .share_mode(1) // FILE_SHARE_READ: matches the Go launcher lease.
        .custom_flags(0x00200000) // FILE_FLAG_OPEN_REPARSE_POINT
        .open(root.join(LOCK))?;
    let info = file.metadata()?;
    if !info.is_file() || info.file_attributes() & REPARSE != 0 {
        return Err(io::Error::new(io::ErrorKind::InvalidData, "Invalid launcher lease"));
    }
    Ok(Some(file))
}

#[link(name = "kernel32")]
extern "system" {
    fn GetFileType(handle: isize) -> u32;
    fn SetHandleInformation(handle: isize, mask: u32, flags: u32) -> i32;
}

pub(crate) struct ReadyTicket {
    nonce: String,
    pipe: std::fs::File,
    pub(crate) ready_sent: bool,
}

pub(crate) fn take_ticket() -> io::Result<Option<ReadyTicket>> {
    let invalid = || io::Error::new(io::ErrorKind::InvalidInput, "Invalid launcher readiness channel");
    let (mut nonce, mut handle) = (None, None);
    for a in std::env::args_os() {
        let Some(a) = a.to_str() else { continue };
        if let Some(ticket) = a.strip_prefix("--next-launch-ticket=") {
            if nonce.is_some() || ticket.len() != 32
                || !ticket.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
            {
                return Err(invalid());
            }
            nonce = Some(ticket.to_owned());
        } else if let Some(value) = a.strip_prefix("--next-launch-pipe=") {
            if handle.is_some() || value.is_empty() || !value.bytes().all(|b| b.is_ascii_digit()) {
                return Err(invalid());
            }
            handle = Some(value.parse::<usize>().map_err(|_| invalid())?);
        }
    }
    match (nonce, handle) {
        (None, None) => Ok(None),
        (Some(nonce), Some(handle)) => {
            // Only an already inherited kernel pipe handle is accepted. This
            // path cannot open files named by a command or a web document.
            if handle == 0 || handle == usize::MAX || unsafe { GetFileType(handle as isize) } != 3 {
                return Err(invalid());
            }
            use std::os::windows::io::FromRawHandle;
            let pipe = unsafe { std::fs::File::from_raw_handle(handle as _) };
            // Do not leak the write handle to WebView2/other subprocesses.
            if unsafe { SetHandleInformation(handle as isize, 1, 0) } == 0 {
                return Err(io::Error::last_os_error());
            }
            Ok(Some(ReadyTicket { nonce, pipe, ready_sent: false }))
        }
        _ => Err(invalid()),
    }
}

impl ReadyTicket {
    pub(crate) fn report_ready(&mut self, release: &str, app_id: &str, hwnd: usize) -> io::Result<()> {
        writeln!(self.pipe, "HWIGOAT-NEXT-READY/1 {} {release} {app_id} {hwnd}", self.nonce)?;
        self.pipe.flush()?;
        self.ready_sent = true;
        Ok(())
    }

    pub(crate) fn closing_phase(&mut self, phase: &str) {
        if self.ready_sent {
            let _ = writeln!(self.pipe, "HWIGOAT-NEXT-CLOSE/1 {} {phase}", self.nonce);
        }
    }
}
