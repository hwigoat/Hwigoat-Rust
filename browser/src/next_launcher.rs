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

pub(crate) fn take_ticket() -> io::Result<Option<String>> {
    let mut out = None;
    for a in std::env::args_os() {
        let Some(a) = a.to_str() else { continue };
        let Some(ticket) = a.strip_prefix("--next-launch-ticket=") else { continue };
        if out.is_some() || ticket.len() != 32
            || !ticket.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b))
        {
            return Err(io::Error::new(io::ErrorKind::InvalidInput, "Invalid launcher readiness ticket"));
        }
        out = Some(ticket.to_owned());
    }
    Ok(out)
}

pub(crate) fn report_ready(ticket: &str, release: &str, app_id: &str) -> io::Result<()> {
    // The launcher creates the pipe, validates the nonce and version, and
    // checks this trusted host transition only after the UI/controller starts.
    let mut child_pipe = io::stdout().lock();
    writeln!(child_pipe, "HWIGOAT-NEXT-READY/1 {ticket} {release} {app_id}")?;
    child_pipe.flush()
}
