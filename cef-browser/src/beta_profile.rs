//! This profile is not compatible with, and never imports, WebView2.
use hwigoat_browser_core::{
    navigation::{allowed, auth_url, sensitive_url},
    profile::{Entry, Saved, WindowSession, load_session, start_writer},
};
use std::{
    fs,
    path::{Path, PathBuf},
    sync::mpsc,
    thread,
};

const MAX_HISTORY: usize = 500;
const MAX_BOOKMARKS: usize = 500;
const PROFILE_NAME: &str = "HwigoatRust-Cef-Beta3";

pub(super) struct Profile {
    pub(super) root: PathBuf,
    pub(super) saved: Saved,
    tx: Option<mpsc::Sender<Saved>>,
    worker: Option<thread::JoinHandle<()>>,
}

pub(super) fn durable_site(value: &str) -> bool {
    allowed(value)
        && !sensitive_url(value)
        && !auth_url(value)
        && url::Url::parse(value)
            .ok()
            .and_then(|url| url.host_str().map(str::to_owned))
            .is_some_and(|host| host != "localhost" && host != "127.0.0.1" && host != "[::1]")
}

fn display_title(value: &str) -> String {
    value
        .chars()
        .filter(|c| !c.is_control())
        .take(180)
        .collect()
}

fn is_link(meta: &fs::Metadata) -> bool {
    #[cfg(windows)]
    {
        use std::os::windows::fs::MetadataExt;
        meta.file_attributes() & 0x400 != 0 // FILE_ATTRIBUTE_REPARSE_POINT (also junctions)
    }
    #[cfg(not(windows))]
    {
        meta.file_type().is_symlink()
    }
}

fn safe_directory(path: &Path) -> std::io::Result<()> {
    match fs::create_dir(path) {
        Ok(()) => {}
        Err(e) if e.kind() == std::io::ErrorKind::AlreadyExists => {}
        Err(e) => return Err(e),
    }
    let meta = fs::symlink_metadata(path)?;
    if is_link(&meta) || !meta.is_dir() {
        return Err(std::io::Error::other(
            "CEF profile path is not a normal directory",
        ));
    }
    Ok(())
}

impl Profile {
    pub(super) fn open() -> Result<Self, Box<dyn std::error::Error>> {
        // No command-line profile path. The stable browser location isn't consulted.
        let data = if cfg!(windows) {
            std::env::var_os("LOCALAPPDATA").map(PathBuf::from)
        } else {
            std::env::var_os("XDG_DATA_HOME")
                .map(PathBuf::from)
                .or_else(|| std::env::var_os("HOME").map(|p| PathBuf::from(p).join(".local/share")))
        }
        .filter(|p| p.is_absolute())
        .ok_or("A normal local application data directory is required")?;
        fs::create_dir_all(&data)?;
        Self::open_in(&data)
    }

    fn open_in(data: &Path) -> Result<Self, Box<dyn std::error::Error>> {
        let root = data.join(PROFILE_NAME);
        safe_directory(&root)?;
        safe_directory(&root.join("site-profile"))?;
        let pref = root.join("browser.json");
        if let Ok(meta) = fs::symlink_metadata(&pref)
            && (is_link(&meta) || !meta.is_file())
        {
            return Err("Invalid CEF profile preferences path".into());
        }
        let mut saved = load_session(&pref)?;
        saved.auto_update=false; // isolated unsigned development build
        saved.history.retain(|entry| durable_site(&entry.url));
        saved.bookmarks.retain(|entry| durable_site(&entry.url));
        saved.history.truncate(MAX_HISTORY);
        saved.bookmarks.truncate(MAX_BOOKMARKS);
        let (tx, worker) = start_writer(pref);
        Ok(Self {
            root,
            saved,
            tx: Some(tx),
            worker: Some(worker),
        })
    }

    pub(super) fn site_cache(&self) -> PathBuf {
        self.root.join("site-profile")
    }
    pub(super) fn restore_enabled(&self) -> bool {
        self.saved
            .extras
            .get("cef_restore_tabs")
            .and_then(serde_json::Value::as_bool)
            .unwrap_or(false)
    }
    pub(super) fn toggle_restore(&mut self) {
        let enabled = !self.restore_enabled();
        self.saved
            .extras
            .insert("cef_restore_tabs".to_owned(), enabled.into());
    }
    pub(super) fn home(&self) -> Option<&str> {
        self.saved
            .extras
            .get("cef_home")
            .and_then(serde_json::Value::as_str)
            .filter(|s| durable_site(s))
    }
    pub(super) fn set_home(&mut self, url: Option<&str>) {
        if let Some(value) = url.filter(|s| durable_site(s)) {
            self.saved
                .extras
                .insert("cef_home".to_owned(), value.into());
        } else {
            self.saved.extras.remove("cef_home");
        }
    }
    pub(super) fn restore(&self) -> Option<WindowSession> {
        if !self.restore_enabled() {
            return None;
        }
        self.saved
            .windows
            .first()
            .cloned()
            .filter(|s| !s.tabs.is_empty())
    }
    pub(super) fn visit(&mut self, url: &str, title: &str) {
        if !durable_site(url) {
            return;
        }
        let title = display_title(title);
        self.saved.history.retain(|entry| entry.url != url);
        self.saved.history.insert(
            0,
            Entry {
                url: url.to_owned(),
                title,
            },
        );
        self.saved.history.truncate(MAX_HISTORY);
        self.save();
    }
    pub(super) fn toggle_bookmark(&mut self, url: &str, title: &str) {
        if !durable_site(url) {
            return;
        }
        let old = self.saved.bookmarks.len();
        self.saved.bookmarks.retain(|entry| entry.url != url);
        if old == self.saved.bookmarks.len() {
            self.saved.bookmarks.insert(
                0,
                Entry {
                    url: url.to_owned(),
                    title: display_title(title),
                },
            );
            self.saved.bookmarks.truncate(MAX_BOOKMARKS);
        }
        self.save();
    }
    pub(super) fn remove_bookmark(&mut self, url: &str) {
        self.saved.bookmarks.retain(|entry| entry.url != url);
        self.save();
    }
    pub(super) fn set_session(&mut self, session: WindowSession) {
        self.saved.windows = if self.restore_enabled() && !session.tabs.is_empty() {
            vec![session]
        } else {
            vec![]
        };
        self.save();
    }
    pub(super) fn save(&self) {
        if let Some(tx) = self.tx.as_ref() {
            let _ = tx.send(self.saved.clone());
        }
    }
}

impl Drop for Profile {
    fn drop(&mut self) {
        self.tx.take();
        if let Some(worker) = self.worker.take() {
            let _ = worker.join();
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn durable_metadata_rejects_internal_fixture_and_auth_addresses() {
        for denied in [
            "about:blank",
            "file:///tmp/foo",
            "http://127.0.0.1:9000/fixture",
            "https://example.org/?code=x&state=y",
            "https://accounts.google.com/login",
            "https://host.example/#id_token=secret",
            "https://hwigoat.localhost/",
        ] {
            assert!(!durable_site(denied), "{denied}");
        }
        assert!(durable_site("https://example.org/article"));
    }
    #[test]
    fn saves_isolated_bookmarks_settings_and_tabs_but_not_sensitive_visits() {
        let dir = std::env::temp_dir().join(format!(
            "hwigoat-ui-test-{}-{}",
            std::process::id(),
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)
                .unwrap()
                .as_nanos()
        ));
        fs::create_dir(&dir).unwrap();
        {
            let mut p = Profile::open_in(&dir).unwrap();
            assert!(p.site_cache().starts_with(dir.join(PROFILE_NAME)));
            p.visit("https://example.org/one", "First");
            p.visit("https://example.org/?code=x&state=y", "Secret");
            p.toggle_bookmark("https://example.org/one", "First");
            p.toggle_restore();
            p.set_session(WindowSession {
                tabs: vec![Entry {
                    url: "https://example.org/one".into(),
                    title: "First".into(),
                }],
                active: 0,
            });
        }
        {
            let p = Profile::open_in(&dir).unwrap();
            assert_eq!(p.saved.history.len(), 1);
            assert_eq!(p.saved.bookmarks.len(), 1);
            assert_eq!(p.restore().unwrap().tabs.len(), 1);
        }
        fs::remove_dir_all(dir).unwrap();
    }
}
