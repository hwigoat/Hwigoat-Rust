//! One selected directory per internal panel. No recursive indexing, file
//! contents, shell verbs, path strings from JavaScript or saved permissions.
use std::{
    collections::HashMap,
    ffi::OsString,
    fs, io,
    path::{Component, Path, PathBuf},
    sync::{
        Arc,
        atomic::{AtomicBool, Ordering},
        mpsc::{self, Receiver, SyncSender, TryRecvError},
    },
    time::UNIX_EPOCH,
};

const FIRST: usize = 64;
const PAGE: usize = 512;

#[derive(Debug)]
pub struct Row {
    pub id: u64,
    pub name: String,
    pub folder: bool,
    pub bytes: u64,
    pub modified: Option<u64>,
}
struct Batch {
    rows: Vec<(Row, Option<OsString>)>,
    skipped: usize,
    done: bool,
}
pub enum Poll {
    Pending,
    Rows(Vec<Row>, usize, bool),
    Failed,
}
struct Scan {
    stop: Arc<AtomicBool>,
    rx: Receiver<io::Result<Batch>>,
}
impl Drop for Scan {
    fn drop(&mut self) {
        // Dropping rx also wakes a producer blocked on the bounded queue.
        self.stop.store(true, Ordering::Relaxed);
    }
}
pub struct Session {
    pub owner: u64,
    pub token: u64,
    pub rev: u64,
    pub picking: bool,
    root: Option<PathBuf>,
    stack: Vec<OsString>,
    dirs: HashMap<u64, OsString>,
    scan: Option<Scan>,
}
impl Session {
    pub fn new(owner: u64, token: u64) -> Self {
        Self {
            owner,
            token,
            rev: 0,
            picking: false,
            root: None,
            stack: vec![],
            dirs: HashMap::new(),
            scan: None,
        }
    }
    pub fn matches(&self, owner: u64, tag: &str) -> bool {
        owner == self.owner && tag == format!("{}:{}", self.token, self.rev)
    }
    pub fn can_go_up(&self) -> bool {
        !self.stack.is_empty()
    }
    pub fn label(&self) -> String {
        self.stack
            .last()
            .map(|s| s.as_os_str())
            .or_else(|| self.root.as_deref()?.file_name())
            .map(|s| s.to_string_lossy().into_owned())
            .unwrap_or_else(|| "선택한 폴더".into())
    }
    pub fn choose(&mut self, path: PathBuf) -> bool {
        if !path.is_absolute() || path.components().any(|c| matches!(c, Component::ParentDir)) {
            return false;
        }
        #[cfg(windows)]
        if !matches!(path.components().next(), Some(Component::Prefix(p)) if matches!(p.kind(), std::path::Prefix::Disk(_)))
        {
            return false; // UNC, device and NT namespaces are outside local scope.
        }
        self.root = Some(path);
        self.stack.clear();
        self.start()
    }
    pub fn enter(&mut self, id: u64) -> bool {
        let Some(name) = self.dirs.get(&id).cloned() else {
            return false;
        };
        self.stack.push(name);
        self.start()
    }
    pub fn up(&mut self) -> bool {
        self.stack.pop().is_some() && self.start()
    }
    pub fn start(&mut self) -> bool {
        let Some(root) = self.root.clone() else {
            return false;
        };
        self.cancel();
        self.dirs = HashMap::new();
        let stack = self.stack.clone();
        let (tx, rx) = mpsc::sync_channel(2);
        let stop = Arc::new(AtomicBool::new(false));
        self.scan = Some(Scan {
            stop: stop.clone(),
            rx,
        });
        // A spawn failure disconnects tx and surfaces as Failed on first poll.
        let _ = std::thread::Builder::new()
            .name("local-folder".into())
            .spawn(move || {
                if let Err(e) = enumerate(root, stack, &stop, &tx) {
                    let _ = tx.send(Err(e));
                }
            });
        true
    }
    pub fn cancel(&mut self) {
        self.scan = None;
        self.rev = self.rev.wrapping_add(1);
    }
    pub fn poll(&mut self) -> Poll {
        let Some(scan) = &self.scan else {
            return Poll::Failed;
        };
        match scan.rx.try_recv() {
            Err(TryRecvError::Empty) => Poll::Pending,
            Ok(Ok(batch)) => {
                if batch.done {
                    self.scan = None;
                }
                let rows = batch
                    .rows
                    .into_iter()
                    .map(|(row, name)| {
                        if let Some(n) = name {
                            self.dirs.insert(row.id, n);
                        }
                        row
                    })
                    .collect();
                Poll::Rows(rows, batch.skipped, batch.done)
            }
            _ => {
                self.scan = None;
                Poll::Failed
            }
        }
    }
}

fn linked(m: &fs::Metadata) -> bool {
    #[cfg(windows)]
    {
        use std::os::windows::fs::MetadataExt;
        if m.file_attributes() & 0x400 != 0 {
            return true;
        }
    }
    m.file_type().is_symlink()
}
fn denied() -> io::Error {
    io::ErrorKind::PermissionDenied.into()
}

// Keep handles to each directory open without FILE_SHARE_DELETE on Windows
// during enumeration. Recheck every ancestor when returning to a directory.
#[cfg(windows)]
fn pin(dir: &Path) -> io::Result<fs::File> {
    use std::os::windows::fs::OpenOptionsExt;
    let f = fs::OpenOptions::new()
        .access_mode(0x80)
        .share_mode(3)
        .custom_flags(0x02000000 | 0x00200000)
        .open(dir)?;
    let m = f.metadata()?;
    if linked(&m) || !m.is_dir() {
        return Err(denied());
    }
    Ok(f)
}
fn enumerate(
    root: PathBuf,
    stack: Vec<OsString>,
    stop: &AtomicBool,
    tx: &SyncSender<io::Result<Batch>>,
) -> io::Result<()> {
    let mut dir = root.clone();
    for child in stack {
        let mut parts = Path::new(&child).components();
        if !matches!(parts.next(),Some(Component::Normal(n)) if n==child.as_os_str())
            || parts.next().is_some()
        {
            return Err(denied());
        }
        dir.push(child);
    }
    #[cfg(windows)]
    let mut handles = Vec::new();
    for path in dir.ancestors().collect::<Vec<_>>().into_iter().rev() {
        if stop.load(Ordering::Relaxed) {
            return Ok(());
        }
        #[cfg(windows)]
        handles.push(pin(path)?);
        let m = fs::symlink_metadata(path)?;
        if linked(&m) || !m.is_dir() {
            return Err(denied());
        }
    }
    let base = root.canonicalize()?;
    let resolved = dir.canonicalize()?;
    if !resolved.starts_with(&base) {
        return Err(denied());
    }
    let mut rows = Vec::with_capacity(FIRST);
    let mut limit = FIRST;
    let mut skipped = 0;
    for (index, entry) in fs::read_dir(resolved)?.enumerate() {
        if stop.load(Ordering::Relaxed) {
            return Ok(());
        }
        let Ok(entry) = entry else {
            skipped += 1;
            continue;
        };
        let Ok(meta) = entry.metadata() else {
            skipped += 1;
            continue;
        };
        if linked(&meta) || !(meta.is_file() || meta.is_dir()) {
            skipped += 1;
            continue;
        }
        let name = entry.file_name();
        let row = Row {
            id: index as u64 + 1,
            name: name.to_string_lossy().into_owned(),
            folder: meta.is_dir(),
            bytes: meta.len(),
            modified: meta
                .modified()
                .ok()
                .and_then(|v| v.duration_since(UNIX_EPOCH).ok())
                .map(|s| s.as_secs()),
        };
        rows.push((row, meta.is_dir().then_some(name)));
        if rows.len() == limit {
            if tx
                .send(Ok(Batch {
                    rows,
                    skipped,
                    done: false,
                }))
                .is_err()
            {
                return Ok(());
            }
            rows = Vec::with_capacity(PAGE);
            limit = PAGE;
        }
    }
    let _ = tx.send(Ok(Batch {
        rows,
        skipped,
        done: true,
    }));
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::time::{Duration, Instant, SystemTime};

    struct Folder(PathBuf);
    impl Folder {
        fn new() -> Self {
            let path = std::env::temp_dir().join(format!(
                "hwigoat-folder-{}-{}",
                std::process::id(),
                SystemTime::now()
                    .duration_since(UNIX_EPOCH)
                    .unwrap()
                    .as_nanos()
            ));
            fs::create_dir(&path).unwrap();
            Self(path)
        }
    }
    impl Drop for Folder {
        fn drop(&mut self) {
            let _ = fs::remove_dir_all(&self.0);
        }
    }
    fn poll(s: &mut Session) -> Poll {
        let started = Instant::now();
        loop {
            match s.poll() {
                Poll::Pending => {
                    assert!(started.elapsed() < Duration::from_secs(10));
                    std::thread::yield_now();
                }
                other => return other,
            }
        }
    }
    #[test]
    fn only_returned_folders_in_the_current_generation() {
        let root = Folder::new();
        let child = root.0.join("한글 폴더");
        fs::create_dir(&child).unwrap();
        fs::write(child.join("inside"), "hello").unwrap();
        fs::write(root.0.join("doc.txt"), "ok").unwrap();
        let mut s = Session::new(42, 9);
        assert!(!s.picking);
        assert!(!s.choose("../invalid".into()));
        assert!(!s.enter(1) && !s.start() && !s.up());
        assert!(s.choose(root.0.clone()));
        assert!(
            s.matches(42, "9:1")
                && !s.matches(43, "9:1")
                && !s.matches(42, "8:1")
                && !s.matches(42, "../")
        );
        let Poll::Rows(rows, 0, true) = poll(&mut s) else {
            panic!()
        };
        assert_eq!(rows.len(), 2);
        let file = rows.iter().find(|r| !r.folder).unwrap();
        assert_eq!((file.name.as_str(), file.bytes), ("doc.txt", 2));
        assert!(file.modified.is_some());
        assert!(!s.enter(file.id) && !s.enter(u64::MAX));
        let dir = rows.iter().find(|r| r.folder).unwrap();
        assert!(s.enter(dir.id));
        assert!(!s.matches(42, "9:1"));
        assert_eq!(s.label(), "한글 폴더");
        let Poll::Rows(inner, 0, true) = poll(&mut s) else {
            panic!()
        };
        assert_eq!(inner[0].name, "inside");
        assert!(s.can_go_up());
        assert!(s.up());
        assert!(!s.up());
        assert!(matches!(poll(&mut s), Poll::Rows(_, 0, true)));
    }
    #[cfg(unix)]
    #[test]
    fn rejects_linked_root_ancestor_and_replacement_after_listing() {
        use std::os::unix::fs::symlink;
        let root = Folder::new();
        let outside = Folder::new();
        let folder = root.0.join("folder");
        fs::create_dir(&folder).unwrap();
        fs::create_dir(outside.0.join("secret")).unwrap();
        let link = root.0.join("link");
        symlink(&outside.0, &link).unwrap();
        let mut s = Session::new(1, 1);
        s.choose(root.0.clone());
        let Poll::Rows(entries, 1, true) = poll(&mut s) else {
            panic!()
        };
        assert_eq!(entries.len(), 1);
        fs::remove_dir(&folder).unwrap();
        symlink(&outside.0, &folder).unwrap();
        assert!(s.enter(entries[0].id));
        assert!(matches!(poll(&mut s), Poll::Failed));
        for p in [link.clone(), link.join("secret")] {
            s.choose(p);
            assert!(matches!(poll(&mut s), Poll::Failed));
        }
    }
    #[test]
    fn first_batch_and_cancel_release_backpressure() {
        let root = Folder::new();
        for i in 0..(PAGE * 3) {
            fs::File::create(root.0.join(i.to_string())).unwrap();
        }
        let mut s = Session::new(1, 3);
        s.choose(root.0.clone());
        let Poll::Rows(entries, 0, false) = poll(&mut s) else {
            panic!()
        };
        assert_eq!(entries.len(), FIRST);
        let stop = s.scan.as_ref().unwrap().stop.clone();
        s.cancel();
        assert!(stop.load(Ordering::Relaxed));
        assert!(!s.matches(1, "3:1"));
        assert!(matches!(s.poll(), Poll::Failed));
        let now = Instant::now();
        while Arc::strong_count(&stop) > 1 {
            assert!(now.elapsed() < Duration::from_secs(3));
            std::thread::yield_now();
        }
        let other = Folder::new();
        s.choose(other.0.clone());
        let Poll::Rows(rows, 0, true) = poll(&mut s) else {
            panic!()
        };
        assert!(rows.is_empty());
    }
    #[test]
    #[ignore = "explicit filesystem measurement on temporary empty files"]
    fn measure_folder() {
        let root = Folder::new();
        let count = 50_000;
        for i in 0..count {
            fs::File::create(root.0.join(format!("휘고트-{i:05}.txt"))).unwrap();
        }
        for _ in 0..7 {
            let mut s = Session::new(1, 1);
            let before = Instant::now();
            s.choose(root.0.clone());
            let Poll::Rows(first, 0, false) = poll(&mut s) else {
                panic!()
            };
            let elapsed = before.elapsed();
            let mut n = first.len();
            loop {
                let Poll::Rows(more, 0, done) = poll(&mut s) else {
                    panic!()
                };
                n += more.len();
                if done {
                    break;
                }
            }
            assert_eq!(n, count);
            eprintln!(
                "rows={n} first={} first_us={} total_us={}",
                first.len(),
                elapsed.as_micros(),
                before.elapsed().as_micros()
            );
        }
    }
}
