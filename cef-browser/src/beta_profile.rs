//! CEF keeps an independent site profile; only validated legacy session metadata is imported.
use super::MAX_TABS;
use hwigoat_browser_core::{
    navigation::{allowed, auth_url, sensitive_url},
    profile::{Entry, Saved, WindowSession, load_session, read_session_bytes, start_writer, write_session},
};
use std::{
    fs,
    path::{Path, PathBuf},
    sync::mpsc,
    thread,
};

const MAX_HISTORY: usize = 500;
const MAX_BOOKMARKS: usize = 500;
// Manual public preview never opens the installed, developer or WebView2 store.
const PREVIEW_PROFILE_NAME: &str = if cfg!(feature="public-beta") {
    "HwigoatRust-Cef-1.3.0-PublicBeta"
} else { "HwigoatRust-Cef-Beta3" };
const INSTALLED_PROFILE_NAME: &str = "HwigoatRust-Cef";
const AUTO_UPDATE_ORIGIN: &str = "cef_auto_update_origin";

#[derive(Clone, Copy)]
enum ProfileKind {
    Preview,
    Installed,
}

// A valid deployment ID may name the directory, but its core must still
// identify this exact CEF build. A standalone copy stays in Preview.
fn engine_id_matches_build(id: &str, core: &str) -> bool {
    fn valid_date(date: &str) -> bool {
        let bytes = date.as_bytes();
        if bytes.len() != 6 || !bytes.iter().all(u8::is_ascii_digit) { return false; }
        let part = |i: usize| u32::from(bytes[i] - b'0') * 10 + u32::from(bytes[i + 1] - b'0');
        let (year, month, day) = (2000 + part(0), part(2), part(4));
        let max = match month {
            1 | 3 | 5 | 7 | 8 | 10 | 12 => 31,
            4 | 6 | 9 | 11 => 30,
            2 if year % 4 == 0 => 29, // 2000 through 2099
            2 => 28,
            _ => return false,
        };
        (1..=max).contains(&day)
    }
    let version = if let Some((date, version)) = id.split_once('_') {
        if !valid_date(date) { return false; }
        if let Some(base) = version.strip_suffix('b') { return base == core; }
        version
    } else {
        id
    };
    if version == core || version.strip_suffix('b') == Some(core) { return true; }
    version.strip_prefix(core).and_then(|r| r.strip_prefix('.')).is_some_and(|rev| {
        !rev.is_empty() && rev.len() <= 6 && !rev.starts_with('0')
            && rev.as_bytes().iter().all(u8::is_ascii_digit)
    })
}

fn profile_kind(data: &Path, executable: &Path) -> ProfileKind {
    let Some(id) = executable.parent().and_then(Path::file_name).and_then(|name| name.to_str()) else {
        return ProfileKind::Preview;
    };
    if !engine_id_matches_build(id, env!("CARGO_PKG_VERSION")) { return ProfileKind::Preview; }
    let installed = data.join("Programs/Hwigoat Rust/cef-engines")
        .join(id)
        .join("HwigoatRustCef.exe");
    if let (Ok(actual), Ok(expected)) = (executable.canonicalize(), installed.canonicalize()) {
        if actual == expected
            || (cfg!(windows) && actual.to_string_lossy().eq_ignore_ascii_case(&expected.to_string_lossy()))
        {
            return ProfileKind::Installed;
        }
    }
    ProfileKind::Preview
}

pub(super) struct Profile {
    pub(super) root: PathBuf,
    pub(super) saved: Saved,
    kind: ProfileKind,
    work_path: Option<PathBuf>,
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

// Copy only known non-credential metadata. Never open WebView2 cookie, login,
// local-storage or cache databases and never modify the original session.
fn import_legacy_once(data:&Path,pref:&Path)->Result<(),Box<dyn std::error::Error>>{
    match fs::symlink_metadata(pref){
        Ok(_) => return Ok(()),
        Err(e) if e.kind()==std::io::ErrorKind::NotFound=>{},
        Err(e)=>return Err(e.into()),
    }
    let legacy=data.join("HwigoatRust");
    let meta=match fs::symlink_metadata(&legacy){
        Ok(m)=>m,
        Err(e) if e.kind()==std::io::ErrorKind::NotFound=>return Ok(()),
        Err(e)=>return Err(e.into()),
    };
    if is_link(&meta)||!meta.is_dir(){return Err("Unsafe legacy profile directory".into());}
    let source=legacy.join("session.json");
    let meta=match fs::symlink_metadata(&source){
        Ok(m)=>m,
        Err(e) if e.kind()==std::io::ErrorKind::NotFound=>return Ok(()),
        Err(e)=>return Err(e.into()),
    };
    if is_link(&meta)||!meta.is_file(){return Err("Unsafe legacy session file".into());}
    let old:Saved=serde_json::from_slice(&read_session_bytes(&source)?)?;
    let entries=|items:&[Entry],limit:usize|->Vec<Entry>{
        items.iter().filter(|e|durable_site(&e.url)).take(limit).map(|e|Entry{url:e.url.clone(),title:display_title(&e.title)}).collect()
    };
    let mut imported=Saved{
        bookmarks:entries(&old.bookmarks,MAX_BOOKMARKS),
        history:entries(&old.history,MAX_HISTORY),
        shortcuts:entries(&old.shortcuts,50),
        light:old.light,
        auto_update:old.auto_update,
        // Persist legacy preferences without applying WebView2 policies in
        // CEF. In particular, an old opt-in cannot enable tab discard here.
        memory_saver: old.memory_saver,
        auto_release: old.auto_release,
        release_minutes: match old.release_minutes {
            3 | 10 | 30 => old.release_minutes,
            _ => Saved::default().release_minutes,
        },
        native_frame:false,
        ..Default::default()
    };
    imported.extras.insert(AUTO_UPDATE_ORIGIN.into(), "legacy".into());
    // Open at most the supported number of tabs from the first legacy window.
    // The full original session remains available for recovery.
    let legacy=if old.windows.is_empty(){vec![WindowSession{tabs:old.tabs.clone(),active:old.active}]}else{old.windows.clone()};
    for source in legacy {
        let mut window=WindowSession{tabs:vec![],active:0};
        for (index,entry) in source.tabs.iter().enumerate(){
            if !durable_site(&entry.url){continue;}
            if index<=source.active{window.active=window.tabs.len();}
            window.tabs.push(Entry{url:entry.url.clone(),title:display_title(&entry.title)});
        }
        if !window.tabs.is_empty(){imported.windows.push(window);}
    }
    if !imported.windows.is_empty(){imported.extras.insert("cef_restore_tabs".into(),true.into());}
    // Publish the fully written snapshot without replacing a profile another
    // process may have created. The original is untouched even on failure.
    let temp=pref.with_extension(format!("import-{}-{}.json",std::process::id(),std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH)?.as_nanos()));
    write_session(&temp,&imported)?;
    let result=fs::hard_link(&temp,pref);
    let _=fs::remove_file(&temp);
    match result{
        Ok(())=>Ok(()),
        Err(e) if e.kind()==std::io::ErrorKind::AlreadyExists=>Ok(()),
        Err(e)=>Err(e.into()),
    }
}

impl Profile {
    pub(super) fn open() -> Result<Self, Box<dyn std::error::Error>> {
        // No command-line profile override. Only the installed engine imports legacy data.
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
        let kind = if cfg!(feature="public-beta") {
            let exe=std::env::current_exe()?.canonicalize()?;
            for protected in ["Programs/Hwigoat Rust","HwigoatRust",INSTALLED_PROFILE_NAME,"HwigoatRust-Cef-Beta3"] {
                if let Ok(dir)=data.join(protected).canonicalize() {
                    if exe.ancestors().any(|p|p.as_os_str().eq_ignore_ascii_case(dir.as_os_str())) {
                        return Err("Extract the public beta in its own folder".into());
                    }
                }
            }
            ProfileKind::Preview
        } else if cfg!(windows) {
            profile_kind(&data, &std::env::current_exe()?)
        } else {
            ProfileKind::Preview
        };
        Self::open_in(&data, kind)
    }

    fn open_in(data: &Path, kind: ProfileKind) -> Result<Self, Box<dyn std::error::Error>> {
        let root = data.join(match kind {
            ProfileKind::Preview => PREVIEW_PROFILE_NAME,
            ProfileKind::Installed => INSTALLED_PROFILE_NAME,
        });
        safe_directory(&root)?;
        safe_directory(&root.join("site-profile"))?;
        let pref = root.join("browser.json");
        if let Ok(meta) = fs::symlink_metadata(&pref)
            && (is_link(&meta) || !meta.is_file())
        {
            return Err("Invalid CEF profile preferences path".into());
        }
        if matches!(kind, ProfileKind::Installed) {
            import_legacy_once(data, &pref)?;
        }
        let mut saved = load_session(&pref)?;
        // Preserve the installed preference, not permission to run an
        // updater. A missing origin on an older CEF profile is ambiguous:
        // retain its saved value instead of undoing a possible opt-out.
        if matches!(kind, ProfileKind::Preview) {
            saved.auto_update = false;
            saved.extras.remove(AUTO_UPDATE_ORIGIN);
        }
        saved.history.retain(|entry| durable_site(&entry.url));
        saved.bookmarks.retain(|entry| durable_site(&entry.url));
        saved.history.truncate(MAX_HISTORY);
        saved.bookmarks.truncate(MAX_BOOKMARKS);
        let (tx, worker) = start_writer(pref);
        Ok(Self {
            root,
            saved,
            kind,
            work_path: None,
            tx: Some(tx),
            worker: Some(worker),
        })
    }

    pub(super) fn is_preview(&self) -> bool {
        matches!(self.kind, ProfileKind::Preview)
    }

    pub(super) fn toggle_installed_auto_update(&mut self) {
        if !self.is_preview() {
            self.saved.auto_update = !self.saved.auto_update;
            self.saved.extras.insert(AUTO_UPDATE_ORIGIN.into(), "explicit".into());
        }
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
    // A new execution never replaces another execution's recovery file.
    pub(super) fn checkpoint_work(&mut self, windows:Vec<WindowSession>)->Result<(),Box<dyn std::error::Error>>{
        if !self.restore_enabled() || windows.is_empty(){return Ok(());}
        if windows.iter().map(|w|w.tabs.len()).sum::<usize>()>MAX_TABS ||
            windows.iter().any(|w|w.tabs.is_empty()||w.active>=w.tabs.len()||w.tabs.iter().any(|e|!durable_site(&e.url))){return Err("Invalid work checkpoint".into());}
        safe_directory(&self.root)?;
        let dir=self.root.join("session-work");
        safe_directory(&dir)?;
        let path=if let Some(path)=self.work_path.clone(){path}else{
            // Bound retained executions; never evict an older recovery file silently.
            if fs::read_dir(&dir)?.take(32).count()>=32{return Err("Work checkpoint limit reached".into());}
            let stamp=std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH)?.as_nanos();
            dir.join(format!("work-{}-{stamp}.json",std::process::id()))
        };
        if let Ok(meta)=fs::symlink_metadata(&path){if is_link(&meta)||!meta.is_file()||self.work_path.is_none(){return Err("Invalid work checkpoint path".into());}}
        let mut snapshot=Saved::default();
        snapshot.windows=windows;
        snapshot.extras.insert("cef_restore_tabs".into(),true.into());
        // Use the same bounded atomic session writer as the primary profile.
        write_session(&path,&snapshot)?;
        self.work_path=Some(path);
        Ok(())
    }

    fn work_directory(&self)->Result<PathBuf,String>{
        let dir=self.root.join("session-work");
        for path in [&self.root,&dir]{
            let m=fs::symlink_metadata(path).map_err(|_|"작업본 폴더 없음 또는 접근 실패")?;
            if is_link(&m)||!m.is_dir(){return Err("안전하지 않은 작업본 폴더".into());}
        }
        Ok(dir)
    }
    fn valid_work_name(name:&str)->bool{
        let Some(stem)=name.strip_prefix("work-").and_then(|s|s.strip_suffix(".json"))else{return false;};
        let Some((pid,stamp))=stem.split_once('-')else{return false;};
        !pid.is_empty()&&!stamp.is_empty()&&pid.len()<=10&&stamp.len()<=39&&pid.bytes().all(|b|b.is_ascii_digit())&&stamp.bytes().all(|b|b.is_ascii_digit())
    }
    pub(super) fn read_work(&self,name:&str)->Result<Vec<WindowSession>,String>{
        if !Self::valid_work_name(name){return Err("잘못된 작업본 이름".into());}
        let path=self.work_directory()?.join(name);
        let meta=fs::symlink_metadata(&path).map_err(|_|"작업본을 찾을 수 없음")?;
        if is_link(&meta)||!meta.is_file()||meta.len()>1024*1024{return Err("안전하지 않은 파일 또는 1 MiB 초과".into());}
        let bytes=read_session_bytes(&path).map_err(|_|"작업본 읽기 실패")?;
        if bytes.len()>1024*1024{return Err("작업본 크기 초과".into());}
        let raw:serde_json::Value=serde_json::from_slice(&bytes).map_err(|_|"작업본 JSON 형식 오류")?;
        let windows:Vec<WindowSession>=serde_json::from_value(raw.get("windows").cloned().ok_or("창 목록 없음")?).map_err(|_|"창 목록 형식 오류")?;
        if windows.is_empty()||windows.iter().map(|w|w.tabs.len()).sum::<usize>()>MAX_TABS||windows.iter().any(|w|w.tabs.is_empty()||w.active>=w.tabs.len()||w.tabs.iter().any(|e|!durable_site(&e.url))){return Err("탭 수, 선택 위치 또는 URL 검증 실패".into());}
        Ok(windows)
    }
    pub(super) fn work_names(&self)->Vec<String>{
        let Ok(dir)=self.work_directory()else{return vec![];};
        let Ok(entries)=fs::read_dir(dir)else{return vec![];};
        let mut names:Vec<_>=entries.filter_map(Result::ok).filter_map(|e|e.file_name().into_string().ok()).filter(|n|Self::valid_work_name(n)).take(32).collect();
        names.sort();names
    }
    pub(super) fn work_checkpoint_count(&self)->usize{
        let dir=self.root.join("session-work");
        if fs::symlink_metadata(&dir).ok().is_none_or(|m|is_link(&m)||!m.is_dir()){return 0;}
        fs::read_dir(dir).ok().into_iter().flatten().filter_map(Result::ok)
            .filter(|e|e.file_name().to_string_lossy().starts_with("work-")&&e.path().extension().is_some_and(|x|x=="json")&&e.file_type().is_ok_and(|t|t.is_file())).count()
    }

    pub(super) fn restore_windows(&self)->Vec<WindowSession>{
        if self.restore_enabled(){self.saved.windows.clone()}else{vec![]}
    }
    fn session_windows(&self, sessions: Vec<WindowSession>) -> Vec<WindowSession> {
        if self.restore_enabled(){sessions.into_iter().filter(|s|!s.tabs.is_empty()).collect()}else{vec![]}
    }
    pub(super) fn set_windows(&mut self,sessions:Vec<WindowSession>){
        self.saved.windows=self.session_windows(sessions);self.save();
    }
    pub(super) fn set_session(&mut self,session:WindowSession){self.set_windows(vec![session]);}



    pub(super) fn commit_windows(&mut self, session: Vec<WindowSession>) -> Result<(), Box<dyn std::error::Error>> {
        let mut proposed = self.saved.clone();
        proposed.windows = self.session_windows(session);
        // Let every queued snapshot finish before the checked commit.
        // Reopen the writer even on failure or cancellation of close.
        self.tx.take();
        if let Some(worker) = self.worker.take() {
            let _ = worker.join();
        }
        let pref = self.root.join("browser.json");
        let result = write_session(&pref, &proposed);
        if result.is_ok() {
            self.saved = proposed;
        }
        let (tx, worker) = start_writer(pref);
        self.tx = Some(tx);
        self.worker = Some(worker);
        result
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
    fn dated_install_paths_use_the_existing_installed_profile_only_for_this_build() {
        let core = env!("CARGO_PKG_VERSION");
        let root = std::env::temp_dir().join(format!("hg-dated-profile-{}-{}",
            std::process::id(), std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos()));
        let engines = root.join("Programs/Hwigoat Rust/cef-engines");
        for (id, installed) in [
            (core.to_owned(), true),
            (format!("{core}b"), true),
            (format!("{core}_dev"), false),
            (format!("{core}b_pb"), false),
            (format!("v{core}"), false),
            (format!("261208_{core}"), true),
            (format!("261208_{core}b"), true),
            (format!("240229_{core}.1"), true),
            (format!("261329_{core}"), false),
            (format!("260229_{core}"), false),
            (format!("261208_{core}bb"), false),
            (format!("261208_{core}.1b"), false),
            (format!("{core}.0"), false),
            ("261209_99.99.99".into(), false),
        ] {
            let path = engines.join(id).join("HwigoatRustCef.exe");
            fs::create_dir_all(path.parent().unwrap()).unwrap();
            fs::write(&path, b"profile path fixture").unwrap();
            assert_eq!(matches!(profile_kind(&root,&path),ProfileKind::Installed),installed,"{path:?}");
        }
        let preview = root.join("Downloads").join(format!("261208_{core}")).join("HwigoatRustCef.exe");
        fs::create_dir_all(preview.parent().unwrap()).unwrap();
        fs::write(&preview,b"preview").unwrap();
        assert!(matches!(profile_kind(&root,&preview),ProfileKind::Preview));
        fs::remove_dir_all(root).unwrap();
    }
    #[test]
    fn imports_legacy_metadata_once_without_writing_original(){
        let dir=std::env::temp_dir().join(format!("hwigoat-import-{}-{}",std::process::id(),std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos()));
        fs::create_dir_all(dir.join("HwigoatRust")).unwrap();
        let source=dir.join("HwigoatRust/session.json");
        let legacy=br#"{"tabs":[{"url":"https://example.org/a","title":"A"},{"url":"https://accounts.google.com/login","title":"Login"}],"active":1,"bookmarks":[{"url":"https://example.org/b","title":"B"}],"history":[{"url":"https://example.org/c","title":"C"}],"shortcuts":[{"url":"https://example.org/d","title":"D"}],"light":true,"auto_update":true,"unknown_secret":"not imported"}"#;
        fs::write(&source,legacy).unwrap();
        let preview_exe = dir.join("HwigoatRustCef.exe");
        let installed_exe = dir.join("Programs/Hwigoat Rust/cef-engines")
            .join(env!("CARGO_PKG_VERSION"))
            .join("HwigoatRustCef.exe");
        fs::create_dir_all(installed_exe.parent().unwrap()).unwrap();
        fs::write(&preview_exe, b"preview").unwrap();
        fs::write(&installed_exe, b"installed").unwrap();
        let preview_kind = profile_kind(&dir, &preview_exe);
        let installed_kind = profile_kind(&dir, &installed_exe);
        assert!(matches!(preview_kind, ProfileKind::Preview));
        assert!(matches!(installed_kind, ProfileKind::Installed));
        {
            let mut preview = Profile::open_in(&dir, preview_kind).unwrap();
            assert!(preview.saved.bookmarks.is_empty());
            preview.toggle_installed_auto_update();
            assert!(!preview.saved.auto_update);
            assert!(!preview.saved.extras.contains_key(AUTO_UPDATE_ORIGIN));
            preview.toggle_bookmark("https://example.org/preview", "Preview bookmark");
        }
        let preview_prefs = dir.join(PREVIEW_PROFILE_NAME).join("browser.json");
        let preview_original = fs::read(&preview_prefs).unwrap();
        {
            let mut p=Profile::open_in(&dir, installed_kind).unwrap();
            assert!(p.saved.light);
            assert!(p.saved.auto_update);
            assert_eq!(p.saved.extras[AUTO_UPDATE_ORIGIN], "legacy");
            assert_eq!(p.saved.bookmarks.len(),1);
            assert_eq!(p.saved.history.len(),1);
            assert_eq!(p.saved.shortcuts.len(),1);
            assert_eq!(p.restore().unwrap().tabs.len(),1);
            assert_eq!(p.restore().unwrap().active,0);
            assert!(!p.saved.extras.contains_key("unknown_secret"));
            p.saved.light=false;
            p.toggle_installed_auto_update();
            p.save();
        }
        assert_eq!(fs::read(&source).unwrap().as_slice(),legacy);
        let p=Profile::open_in(&dir, installed_kind).unwrap();
        assert!(!p.saved.light);
        assert!(!p.saved.auto_update);
        assert_eq!(p.saved.extras[AUTO_UPDATE_ORIGIN], "explicit");
        drop(p);
        assert_eq!(fs::read(preview_prefs).unwrap(), preview_original);
        assert_eq!(fs::read(&source).unwrap().as_slice(),legacy);
        fs::remove_dir_all(dir).unwrap();
    }
    #[test]
    fn imports_legacy_memory_preferences_without_seeding_shortcuts() {
        for (label, source, expected) in [
            ("standard", r#"{"memory_saver":false,"auto_release":false,"release_minutes":3}"#, (false,false,3)),
            ("balanced", r#"{"memory_saver":true,"auto_release":false,"release_minutes":10}"#, (true,false,10)),
            ("opt-in", r#"{"memory_saver":true,"auto_release":true,"release_minutes":30}"#, (true,true,30)),
            ("missing", r#"{}"#, (true,false,10)),
            ("invalid-delay", r#"{"memory_saver":true,"auto_release":true,"release_minutes":0}"#, (true,true,10)),
        ] {
            let dir = std::env::temp_dir().join(format!(
                "hwigoat-memory-pref-{label}-{}-{}",
                std::process::id(),
                std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos()
            ));
            fs::create_dir_all(dir.join("HwigoatRust")).unwrap();
            let legacy = dir.join("HwigoatRust/session.json");
            fs::write(&legacy, source).unwrap();
            for _ in 0..2 {
                let p = Profile::open_in(&dir, ProfileKind::Installed).unwrap();
                assert_eq!((p.saved.memory_saver, p.saved.auto_release, p.saved.release_minutes), expected, "{label}");
                assert!(p.saved.shortcuts.is_empty(), "{label}");
            }
            assert_eq!(fs::read(&legacy).unwrap(), source.as_bytes(), "{label}");
            fs::remove_dir_all(dir).unwrap();
        }
    }

    #[test]
    fn preserves_stock_capacity_and_existing_cef_session() {
        let dir = std::env::temp_dir().join(format!(
            "hwigoat-tab-cap-{}-{}",
            std::process::id(),
            std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos()
        ));
        fs::create_dir_all(dir.join("HwigoatRust")).unwrap();
        let legacy = dir.join("HwigoatRust/session.json");
        let tabs: Vec<Entry> = (0..80).map(|i| Entry {
            title: format!("Tab {i}"),
            url: format!("https://example.invalid/tab/{i}"),
        }).collect();
        let mut entries = tabs.clone();
        entries.insert(3, Entry { title: "Excluded".into(), url: "http://127.0.0.1/private".into() });
        let old = Saved {
            windows: vec![WindowSession { tabs: entries, active: 80 }],
            ..Default::default()
        };
        let original = serde_json::to_vec(&old).unwrap();
        fs::write(&legacy, &original).unwrap();
        {
            let mut p = Profile::open_in(&dir, ProfileKind::Installed).unwrap();
            assert_eq!(p.restore(), Some(WindowSession { tabs: tabs.clone(), active: 79 }));
            // A changed CEF session must not be replaced or merged with legacy
            // entries during a restart, including for earlier preview testers.
            p.set_session(WindowSession { tabs: vec![tabs[20].clone()], active: 0 });
        }
        {
            let p = Profile::open_in(&dir, ProfileKind::Installed).unwrap();
            assert_eq!(p.restore(), Some(WindowSession { tabs: vec![tabs[20].clone()], active: 0 }));
        }
        assert_eq!(fs::read(&legacy).unwrap(), original);
        fs::remove_dir_all(dir).unwrap();
    }

    #[test]
    fn keeps_legacy_opt_out_and_never_reinterprets_older_cef_opt_out() {
        let dir = std::env::temp_dir().join(format!(
            "hwigoat-auto-pref-{}-{}",
            std::process::id(),
            std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos()
        ));
        fs::create_dir_all(dir.join("HwigoatRust")).unwrap();
        let legacy = dir.join("HwigoatRust/session.json");
        fs::write(&legacy, br#"{"auto_update":false}"#).unwrap();
        let pref = dir.join(INSTALLED_PROFILE_NAME).join("browser.json");
        {
            let p = Profile::open_in(&dir, ProfileKind::Installed).unwrap();
            assert!(!p.saved.auto_update);
            assert_eq!(p.saved.extras[AUTO_UPDATE_ORIGIN], "legacy");
        }
        // Earlier development builds wrote a false value without provenance.
        // Neither that value nor an explicit older opt-out should be promoted.
        fs::write(&legacy, br#"{"auto_update":true}"#).unwrap();
        fs::write(&pref, br#"{"auto_update":false}"#).unwrap();
        {
            let mut p = Profile::open_in(&dir, ProfileKind::Installed).unwrap();
            assert!(!p.saved.auto_update);
            assert!(!p.saved.extras.contains_key(AUTO_UPDATE_ORIGIN));
            p.toggle_installed_auto_update();
            p.save();
        }
        {
            let p = Profile::open_in(&dir, ProfileKind::Installed).unwrap();
            assert!(p.saved.auto_update);
            assert_eq!(p.saved.extras[AUTO_UPDATE_ORIGIN], "explicit");
        }
        fs::remove_dir_all(dir).unwrap();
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
            let mut p = Profile::open_in(&dir, ProfileKind::Preview).unwrap();
            assert!(p.site_cache().starts_with(dir.join(PREVIEW_PROFILE_NAME)));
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
            let p = Profile::open_in(&dir, ProfileKind::Preview).unwrap();
            assert_eq!(p.saved.history.len(), 1);
            assert_eq!(p.saved.bookmarks.len(), 1);
            assert_eq!(p.restore().unwrap().tabs.len(), 1);
        }
        fs::remove_dir_all(dir).unwrap();
    }
}
