//! Explicit first-run import of browser-owned metadata, not site data.
use hwigoat_rust::{
    navigation::{allowed, auth_url, sensitive_url},
    profile::{persist_window, read_session_bytes, write_session, Entry, Saved, WindowSession},
};
use std::{fs, io, os::windows::fs::MetadataExt, path::Path};

const MANUAL_BETA_PROFILE: &str = "HwigoatRust-Cef-1.3.0-PublicBeta";

#[derive(Clone, Copy, Debug)]
pub enum ImportSource {
    Stable,
    ManualBeta,
    BridgedBeta,
}

impl ImportSource {
    fn directories(self) -> &'static [&'static str] {
        match self {
            Self::Stable => &["HwigoatRust"],
            Self::ManualBeta => &[MANUAL_BETA_PROFILE],
            Self::BridgedBeta => &["HwigoatRustSetup", "next-130b", "installed", "data", MANUAL_BETA_PROFILE],
        }
    }

    fn filename(self) -> &'static str {
        match self {
            Self::Stable => "session.json",
            Self::ManualBeta | Self::BridgedBeta => "browser.json",
        }
    }
}

pub fn selected_source() -> Result<Option<ImportSource>, &'static str> {
    let mut chosen = None;
    for arg in std::env::args_os().skip(1) {
        let source = match arg.to_str() {
            Some("--import-legacy-stable-profile") => ImportSource::Stable,
            Some("--import-130-beta-profile") => ImportSource::ManualBeta,
            Some("--import-130-bridged-profile") => ImportSource::BridgedBeta,
            _ => continue,
        };
        if chosen.replace(source).is_some() {
            return Err("Choose exactly one previous profile");
        }
    }
    Ok(chosen)
}

fn normal_path(path: &Path, directory: bool) -> io::Result<()> {
    let stat = fs::symlink_metadata(path)?;
    if stat.file_attributes() & 0x400 != 0 || (if directory { !stat.is_dir() } else { !stat.is_file() }) {
        return Err(io::Error::new(io::ErrorKind::InvalidData, "Invalid browser metadata path"));
    }
    Ok(())
}

fn keep(entry: &Entry) -> bool {
    allowed(&entry.url) && !sensitive_url(&entry.url) && !auth_url(&entry.url)
}

fn clean_title(entry: &Entry) -> Entry {
    Entry {
        url: entry.url.clone(),
        title: entry.title.chars().filter(|c| !c.is_control()).take(180).collect(),
    }
}

fn import_window(source: &WindowSession) -> WindowSession {
    let mut out = persist_window(
        source.tabs.iter().take(80).map(|entry| (entry, !keep(entry))),
        source.active,
    );
    for entry in &mut out.tabs {
        *entry = clean_title(entry);
    }
    out
}

fn convert(old: Saved) -> Saved {
    let entries = |items: &[Entry], cap| items.iter().filter(|e| keep(e)).take(cap).map(clean_title).collect();
    let fallback = WindowSession { tabs: old.tabs.clone(), active: old.active };
    let windows: Vec<_> = if old.windows.is_empty() {
        std::iter::once(import_window(&fallback)).filter(|w| !w.tabs.is_empty()).collect()
    } else {
        old.windows.iter().take(12).map(import_window).filter(|w| !w.tabs.is_empty()).collect()
    };
    Saved {
        tabs: windows.first().map(|w| w.tabs.clone()).unwrap_or_default(),
        active: windows.first().map(|w| w.active).unwrap_or(0),
        windows,
        bookmarks: entries(&old.bookmarks, 500),
        history: entries(&old.history, 500),
        shortcuts: entries(&old.shortcuts, 50),
        light: old.light,
        memory_saver: old.memory_saver,
        release_minutes: match old.release_minutes { 3 | 10 | 30 => old.release_minutes, _ => 10 },
        auto_update: false,
        // No engine-specific extras, credentials, folder permissions, or launch flags.
        ..Saved::default()
    }
}

/// Called only for the explicit flag, while owning the new profile's mutex.
pub fn import_once(data: &Path, dest: &Path, from: ImportSource) -> Result<(), Box<dyn std::error::Error>> {
    if !data.is_absolute() {
        return Err("An absolute browser data root is required".into());
    }
    normal_path(data, true)?;
    normal_path(dest.parent().ok_or("Missing destination directory")?, true)?;
    match fs::symlink_metadata(dest) {
        Ok(_) => return Ok(normal_path(dest, false)?),
        Err(err) if err.kind() == io::ErrorKind::NotFound => {}
        Err(err) => return Err(err.into()),
    }
    let mut source_dir = data.to_path_buf();
    for part in from.directories() {
        source_dir.push(part);
        normal_path(&source_dir, true)?;
    }
    let source = source_dir.join(from.filename());
    normal_path(&source, false)?;
    let old = serde_json::from_slice(&read_session_bytes(&source)?)?;
    let nanos = std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH)?.as_nanos();
    let staged = dest.with_extension(format!("import-{}-{nanos}.json", std::process::id()));
    write_session(&staged, &convert(old))?;
    // Publish without replacing any already existing session.
    let publish = fs::hard_link(&staged, dest);
    let _ = fs::remove_file(&staged);
    match publish {
        Ok(()) => Ok(()),
        Err(err) if err.kind() == io::ErrorKind::AlreadyExists => Ok(normal_path(dest, false)?),
        Err(err) => Err(err.into()),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn excludes_sensitive_metadata_and_keeps_selection_after_filtering() {
        let old: Saved = serde_json::from_str(r#"{
          "tabs":[{"url":"https://example.org/a","title":"A"},{"url":"file:///secret","title":"drop"},
                  {"url":"https://example.org/b","title":"B"}],"active":2,
          "bookmarks":[{"url":"https://example.org/#access_token=example","title":"drop"}],
          "light":true,"memory_saver":false,"auto_update":true,"extra_permission":true
        }"#).unwrap();
        let out = convert(old);
        assert_eq!(out.tabs.len(), 2);
        assert_eq!(out.active, 1);
        assert_eq!(out.windows[0].tabs[1].url, "https://example.org/b");
        assert!(out.bookmarks.is_empty() && out.extras.is_empty());
        assert!(out.light && !out.memory_saver && !out.auto_update);
    }
}
