use std::fs::{self, File};
use std::io::{self, Write};
use std::os::windows::{fs::MetadataExt, io::FromRawHandle};
use std::path::{Path, PathBuf};

const PREFIX: &str = "--next-beta-readiness";
const ROOT: &str = "HwigoatTheNextBetaUpdater";
const TAG: &str = "1.3.2_pb";

#[link(name = "kernel32")]
extern "system" {
    fn GetFileType(handle: isize) -> u32;
    fn SetHandleInformation(handle: isize, mask: u32, flags: u32) -> i32;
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
}

impl Ticket {
    pub(crate) fn take() -> io::Result<Self> {
        let (mut nonce, mut handle) = (None, None);
        for arg in std::env::args_os().skip(1) {
            let arg = arg.to_str().ok_or_else(invalid)?;
            if let Some(value) = arg.strip_prefix("--next-beta-readiness-ticket=") {
                if nonce.is_some() || value.len() != 32 || !value.bytes().all(|b| b.is_ascii_digit() || (b'a'..=b'f').contains(&b)) {
                    return Err(invalid());
                }
                nonce = Some(value.to_owned());
            } else if let Some(value) = arg.strip_prefix("--next-beta-readiness-pipe=") {
                if handle.is_some() || value.is_empty() || value.len() > 20 || !value.bytes().all(|b| b.is_ascii_digit()) {
                    return Err(invalid());
                }
                handle = Some(value.parse::<usize>().map_err(|_| invalid())?);
            } else {
                return Err(invalid());
            }
        }
        let (nonce, handle) = (nonce.ok_or_else(invalid)?, handle.ok_or_else(invalid)?);
        // An inherited kernel pipe only; no caller-selected path or handle inheritance to WebView2.
        if handle == 0 || handle == usize::MAX || unsafe { GetFileType(handle as isize) } != 3 {
            return Err(invalid());
        }
        let pipe = unsafe { File::from_raw_handle(handle as _) };
        if unsafe { SetHandleInformation(handle as isize, 1, 0) } == 0 {
            return Err(io::Error::last_os_error());
        }
        Ok(Self { nonce, pipe })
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
        for name in [
            "HWIGOAT_SMOKE_MEDIA_DIR", "HWIGOAT_SMOKE_FUTURE", "HWIGOAT_LAUNCH_MARK",
            "HWIGOAT_130_TEST_PROFILE", "WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS",
            "WEBVIEW2_USER_DATA_FOLDER", "WEBVIEW2_BROWSER_EXECUTABLE_FOLDER",
            "WEBVIEW2_RELEASE_CHANNEL_PREFERENCE", "WEBVIEW2_CHANNEL_SEARCH_KIND",
            "WEBVIEW2_RELEASE_CHANNELS",
        ] {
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
        self.pipe.flush()
    }
}

fn require_directory(path: &Path) -> io::Result<()> {
    let meta = fs::symlink_metadata(path)?;
    if !meta.is_dir() || meta.file_attributes() & 0x400 != 0 {
        return Err(invalid());
    }
    Ok(())
}
