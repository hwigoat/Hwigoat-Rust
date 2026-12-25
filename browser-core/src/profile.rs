use super::navigation::{allowed, sensitive_url};
use serde::{Deserialize, Serialize};
use std::{
    fs,
    io::Write,
    path::{Path, PathBuf},
    sync::mpsc,
    thread,
};
const SESSION_LIMIT: u64 = 32 * 1024 * 1024;

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
pub struct Entry {
    pub url: String,
    pub title: String,
}
// The WebView2 beta shares these non-private browser-owned metadata lists
// between its global/window/async-writer snapshots. Mutations still have
// exclusive Vec semantics; the on-disk JSON remains a plain array. The
// existing CEF/legacy consumers retain their original Vec type.
#[cfg(not(feature = "shared-profile-snapshots"))]
pub type EntryList = Vec<Entry>;

#[cfg(feature = "shared-profile-snapshots")]
#[derive(Clone, Debug, Default)]
pub struct EntryList(std::sync::Arc<Vec<Entry>>);

#[cfg(feature = "shared-profile-snapshots")]
impl std::ops::Deref for EntryList {
    type Target = Vec<Entry>;
    fn deref(&self) -> &Self::Target { self.0.as_ref() }
}
#[cfg(feature = "shared-profile-snapshots")]
impl std::ops::DerefMut for EntryList {
    fn deref_mut(&mut self) -> &mut Self::Target { std::sync::Arc::make_mut(&mut self.0) }
}
#[cfg(feature = "shared-profile-snapshots")]
impl PartialEq for EntryList {
    fn eq(&self, other: &Self) -> bool {
        std::sync::Arc::ptr_eq(&self.0, &other.0) || self.0.as_ref() == other.0.as_ref()
    }
}
#[cfg(feature = "shared-profile-snapshots")]
impl Eq for EntryList {}
#[cfg(feature = "shared-profile-snapshots")]
impl From<Vec<Entry>> for EntryList {
    fn from(value: Vec<Entry>) -> Self { Self(std::sync::Arc::new(value)) }
}
#[cfg(feature = "shared-profile-snapshots")]
impl FromIterator<Entry> for EntryList {
    fn from_iter<T: IntoIterator<Item = Entry>>(iter: T) -> Self {
        Vec::from_iter(iter).into()
    }
}
#[cfg(feature = "shared-profile-snapshots")]
impl Serialize for EntryList {
    fn serialize<S: serde::Serializer>(&self, serializer: S) -> Result<S::Ok, S::Error> {
        self.0.as_ref().serialize(serializer)
    }
}
#[cfg(feature = "shared-profile-snapshots")]
impl<'de> Deserialize<'de> for EntryList {
    fn deserialize<D: serde::Deserializer<'de>>(deserializer: D) -> Result<Self, D::Error> {
        Vec::<Entry>::deserialize(deserializer).map(Into::into)
    }
}
#[cfg(feature = "shared-profile-snapshots")]
impl EntryList {
    // Clearing an explicitly user-cleared history need not duplicate it first.
    pub fn clear(&mut self) {
        if self.is_empty() { return; }
        if let Some(entries) = std::sync::Arc::get_mut(&mut self.0) { entries.clear(); }
        else { self.0 = Default::default(); }
    }
}

#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
#[serde(default)]
pub struct Saved {
    pub windows: Vec<WindowSession>,
    pub tabs: Vec<Entry>,
    pub active: usize,
    pub bookmarks: EntryList,
    pub history: EntryList,
    pub light: bool,
    pub shortcuts: EntryList,
    pub memory_saver: bool,
    pub auto_release: bool,
    pub release_minutes: u64,
    pub native_frame: bool,
    pub auto_update: bool,
    #[serde(flatten)]
    pub extras: std::collections::BTreeMap<String, serde_json::Value>,
}
impl Default for Saved {
    fn default() -> Self {
        Self {
            windows: vec![],
            tabs: vec![],
            active: 0,
            bookmarks: Default::default(),
            history: Default::default(),
            light: false,
            shortcuts: Default::default(),
            memory_saver: true,
            auto_release: false,
            release_minutes: 10,
            native_frame: false,
            auto_update: true,
            extras: Default::default(),
        }
    }
}
#[derive(Clone, Debug, Serialize, Deserialize, PartialEq, Eq)]
pub struct WindowSession {
    pub tabs: Vec<Entry>,
    pub active: usize,
}

pub fn durable_entry(e: &Entry) -> Option<Entry> {
    if !allowed(&e.url) {
        return None;
    }
    if !sensitive_url(&e.url) {
        return Some(e.clone());
    }
    let mut u = url::Url::parse(&e.url).ok()?;
    u.set_path("/");
    u.set_query(None);
    u.set_fragment(None);
    Some(Entry {
        title: u.host_str()?.to_owned(),
        url: u.to_string(),
    })
}
pub fn sanitize_saved(s: &mut Saved) {
    for entries in [&mut s.history, &mut s.bookmarks, &mut s.shortcuts] {
        // The writer is a read-mostly clone; do not detach a shared list just
        // to retain every element. This does not skip any URL/privacy check.
        if cfg!(feature = "shared-profile-snapshots")
            && entries.iter().all(|e| allowed(&e.url) && !sensitive_url(&e.url)) { continue; }
        entries.retain(|e| allowed(&e.url) && !sensitive_url(&e.url));
    }
    s.tabs = s.tabs.iter().filter_map(durable_entry).collect();
    for w in &mut s.windows {
        w.tabs = w.tabs.iter().filter_map(durable_entry).collect();
        w.active = w.active.min(w.tabs.len().saturating_sub(1));
    }
    s.active = s.active.min(s.tabs.len().saturating_sub(1));
}
pub fn write_session(path: &Path, saved: &Saved) -> Result<(), Box<dyn std::error::Error>> {
    let mut clean = saved.clone();
    sanitize_saved(&mut clean);
    let bytes = serde_json::to_vec(&clean)?;
    if bytes.len() as u64 > SESSION_LIMIT {
        return Err("Session exceeds safe size limit".into());
    }
    let temp = path.with_extension(format!(
        "{}.{}.tmp",
        std::process::id(),
        std::time::SystemTime::now()
            .duration_since(std::time::UNIX_EPOCH)
            .unwrap_or_default()
            .as_nanos()
    ));
    let mut file = fs::OpenOptions::new()
        .write(true)
        .create_new(true)
        .open(&temp)?;
    let result = (|| -> std::io::Result<()> {
        file.write_all(&bytes)?;
        file.sync_all()?;
        drop(file);
        fs::rename(&temp, path)?;
        Ok(())
    })();
    if result.is_err() {
        let _ = fs::remove_file(&temp);
    }
    result?;
    Ok(())
}
pub fn read_session_bytes(path: &Path) -> std::io::Result<Vec<u8>> {
    use std::io::Read;
    let f = fs::File::open(path)?;
    if f.metadata()?.len() > SESSION_LIMIT {
        return Err(std::io::Error::new(
            std::io::ErrorKind::InvalidData,
            "Session exceeds safe size limit; original preserved",
        ));
    }
    let mut bytes = Vec::new();
    f.take(SESSION_LIMIT + 1).read_to_end(&mut bytes)?;
    if bytes.len() as u64 > SESSION_LIMIT {
        return Err(std::io::Error::new(
            std::io::ErrorKind::InvalidData,
            "Session exceeds safe size limit",
        ));
    }
    Ok(bytes)
}
pub fn start_writer(path: PathBuf) -> (mpsc::Sender<Saved>, thread::JoinHandle<()>) {
    let (tx, rx) = mpsc::channel::<Saved>();
    let worker = thread::spawn(move || {
        while let Ok(mut latest) = rx.recv() {
            // Coalesce queued snapshots while disk is busy; final snapshot wins.
            while let Ok(newer) = rx.try_recv() {
                latest = newer;
            }
            if let Err(e) = write_session(&path, &latest) {
                let _ = fs::write(
                    path.with_extension("error.log"),
                    format!("Session save failed: {e}"),
                );
            }
        }
    });
    (tx, worker)
}

pub fn load_session(path: &Path) -> Result<Saved, Box<dyn std::error::Error>> {
    match read_session_bytes(path) {
        Ok(bytes) => match serde_json::from_slice(&bytes) {
            Ok(session) => Ok(session),
            Err(error) => {
                // Preserve the exact bytes, even if the caller exits before saving.
                let backup = path.with_extension("invalid.json");
                let mut file = fs::OpenOptions::new()
                    .create_new(true)
                    .write(true)
                    .open(backup)
                    .map_err(|e| {
                        format!("Session unreadable: {error}; original left untouched ({e})")
                    })?;
                file.write_all(&bytes)?;
                file.sync_all()?;
                Ok(Saved::default())
            }
        },
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => Ok(Saved::default()),
        Err(e) => Err(e.into()),
    }
}

pub fn persist_window<'a>(
    tabs: impl IntoIterator<Item = (&'a Entry, bool)>,
    selected: usize,
) -> WindowSession {
    let mut out = WindowSession {
        tabs: vec![],
        active: 0,
    };
    for (index, (entry, private)) in tabs.into_iter().enumerate() {
        if !private {
            if let Some(entry) = durable_entry(entry) {
                if index <= selected {
                    out.active = out.tabs.len();
                }
                out.tabs.push(entry);
            }
        }
    }
    out
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn v124_profile_fields_and_unknown_preferences_round_trip() {
        let source=br#"{"tabs":[{"url":"https://example.com/","title":"Selected"}],"active":0,"bookmarks":[{"url":"https://docs.example.org/","title":"Keep"}],"history":[{"url":"https://history.example.org/","title":"History"}],"memory_saver":false,"auto_release":true,"release_minutes":30,"native_frame":true,"auto_update":false,"future_option":{"keep":[1,2]}}"#;
        let saved: Saved = serde_json::from_slice(source).unwrap();
        let json = serde_json::to_vec(&saved).unwrap();
        let restored: Saved = serde_json::from_slice(&json).unwrap();
        assert_eq!(restored, saved);
        assert_eq!(restored.bookmarks[0].title, "Keep");
        assert!(restored.auto_release);
        assert!(!restored.auto_update);
    }

    #[test]
    fn private_and_invalid_tabs_never_shift_persisted_selection() {
        let mk = |u: &str| Entry {
            url: u.into(),
            title: u.into(),
        };
        let a = mk("https://example.org/a");
        let b = mk("https://example.org/b");
        let private = mk("https://private.example.org/");
        let invalid = mk("file:///tmp/test");
        let saved = persist_window(
            [
                (&a, false),
                (&private, true),
                (&invalid, false),
                (&b, false),
            ],
            3,
        );
        assert_eq!(saved.tabs, vec![a, b]);
        assert_eq!(saved.active, 1);
    }
}
