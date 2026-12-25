//! Ephemeral filename index for the trusted Future Glass shell. Never accepts
//! a text path from the renderer; only the native folder picker sets the root.
use std::{
    ffi::OsString,
    fs, io,
    path::{Component, Path, PathBuf},
    sync::{
        atomic::{AtomicBool, AtomicU64, Ordering},
        Arc, Condvar, Mutex, MutexGuard,
    },
};

const MAX_ENTRIES: usize = 100_000;
const MAX_VISITED: usize = 200_000;
const MAX_TEXT_BYTES: usize = 40 * 1024 * 1024;
const MAX_DEPTH: usize = 48;
const MAX_RESULTS: usize = 120;

#[derive(Clone, Debug, PartialEq, Eq)]
pub struct SearchRow {
    pub id: usize,
    pub name: String,
    pub relative: String,
    pub folder: bool,
}
#[derive(Clone, Debug, PartialEq, Eq)]
pub struct SearchPage {
    pub rows: Vec<SearchRow>,
    pub indexed: usize,
    pub matches: usize,
    pub partial: bool,
    pub folder: Option<usize>,
    pub parent: Option<usize>,
    pub folder_name: Option<String>,
}
#[derive(Clone, Debug, PartialEq, Eq)]
pub enum SearchPoll {
    Indexing,
    Pending,
    Ready(SearchPage),
    Failed,
}
/// Identifies a publication without cloning its file names or native paths.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub(crate) struct PollStamp {
    revision: u64,
    phase: PollPhase,
}
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum PollPhase { Indexing, Pending, Ready, Failed }

#[derive(Clone, Default)]
struct Request {
    text: String,
    folder: Option<usize>,
}
struct Published {
    page: SearchPage,
    // Native relative names can contain non-Unicode units; UI display
    // strings cannot reconstruct those paths.
    paths: Vec<(usize, PathBuf)>,
}
#[derive(Default)]
struct State {
    request: Request,
    revision: u64,
    indexed: bool,
    failed: bool,
    shown: Option<Published>,
}
#[derive(Default)]
struct Shared {
    stopped: AtomicBool,
    revision: AtomicU64,
    state: Mutex<State>,
    changed: Condvar,
}
impl Shared {
    fn lock(&self) -> MutexGuard<'_, State> {
        self.state.lock().unwrap_or_else(|p| p.into_inner())
    }
    fn stopped(&self) -> bool {
        self.stopped.load(Ordering::Relaxed)
    }
    fn superseded(&self, revision: u64) -> bool {
        self.stopped() || self.revision.load(Ordering::Relaxed) != revision
    }
}

pub struct FileSearch {
    root: PathBuf,
    shared: Arc<Shared>,
}
impl FileSearch {
    pub fn start(root: PathBuf) -> io::Result<Self> {
        Self::start_with_wake(root, Arc::new(|| {}))
    }
    pub fn start_with_wake(root: PathBuf, wake: Arc<dyn Fn() + Send + Sync>) -> io::Result<Self> {
        validate_root(&root)?;
        let shared = Arc::new(Shared::default());
        let task = shared.clone();
        let selected = root.clone();
        std::thread::Builder::new()
            .name("future-glass-files".into())
            .spawn(move || index_task(selected, &task, wake.as_ref()))?;
        Ok(Self { root, shared })
    }
    pub fn query(&self, text: &str) {
        self.query_at(text, None);
    }
    pub fn query_at(&self, text: &str, folder: Option<usize>) {
        let mut state = self.shared.lock();
        if state.failed {
            return;
        }
        state.revision = state.revision.wrapping_add(1);
        self.shared.revision.store(state.revision, Ordering::Relaxed);
        state.request = Request {
            text: text.chars().take(128).collect(),
            folder,
        };
        state.shown = None;
        self.shared.changed.notify_one();
    }
    pub fn poll(&self) -> SearchPoll {
        self.poll_changed(None).expect("an initial poll always returns").1
    }
    pub(crate) fn poll_changed(&self, previous: Option<PollStamp>) -> Option<(PollStamp, SearchPoll)> {
        let state = self.shared.lock();
        let phase = if state.failed {
            PollPhase::Failed
        } else if state.shown.is_some() {
            PollPhase::Ready
        } else if state.indexed {
            PollPhase::Pending
        } else {
            PollPhase::Indexing
        };
        let stamp = PollStamp { revision: state.revision, phase };
        if previous == Some(stamp) {
            return None;
        }
        let poll = match phase {
            PollPhase::Failed => SearchPoll::Failed,
            PollPhase::Ready => SearchPoll::Ready(state.shown.as_ref().expect("ready publication").page.clone()),
            PollPhase::Pending => SearchPoll::Pending,
            PollPhase::Indexing => SearchPoll::Indexing,
        };
        Some((stamp, poll))
    }
    /// Pass the guard's path to the native directory-reveal action while the
    /// guard is alive. Never send it to the renderer or use it to open a file.
    pub fn reveal_folder(&self, id: usize) -> io::Result<RevealFolder> {
        let relative = {
            let state = self.shared.lock();
            state.shown.as_ref().and_then(|shown| {
                shown.paths.iter().find(|(row_id, _)| *row_id == id)
            }).map(|(_, path)| path.clone()).ok_or_else(denied)?
        };
        let path = self.root.join(relative);
        let pins = pin_ancestors(&path)?;
        Ok(RevealFolder { path, _pins: pins })
    }
}
impl Drop for FileSearch {
    fn drop(&mut self) {
        let _state = self.shared.lock();
        self.shared.stopped.store(true, Ordering::Relaxed);
        self.shared.changed.notify_one();
    }
}
pub struct RevealFolder {
    path: PathBuf,
    _pins: Vec<Pin>,
}
impl AsRef<Path> for RevealFolder {
    fn as_ref(&self) -> &Path { &self.path }
}

fn denied() -> io::Error {
    io::ErrorKind::PermissionDenied.into()
}
fn validate_root(path: &Path) -> io::Result<()> {
    if !path.is_absolute() || path.parent().is_none()
        || path.components().any(|c| matches!(c, Component::ParentDir | Component::CurDir))
    {
        return Err(denied());
    }
    #[cfg(windows)]
    {
        use std::path::Prefix;
        // Excludes UNC, device paths and mapped network drives. Drive roots
        // themselves are rejected above, even for local fixed drives.
        let Some(Component::Prefix(prefix)) = path.components().next() else {
            return Err(denied());
        };
        let Prefix::Disk(letter) = prefix.kind() else {
            return Err(denied());
        };
        let drive = [u16::from(letter), b':' as u16, b'\\' as u16, 0];
        #[link(name = "kernel32")]
        extern "system" {
            fn GetDriveTypeW(root_path_name: *const u16) -> u32;
        }
        // SAFETY: drive is a live, NUL-terminated UTF-16 drive root.
        if !matches!(unsafe { GetDriveTypeW(drive.as_ptr()) }, 2 | 3) {
            return Err(denied());
        }
    }
    Ok(())
}
fn linked(metadata: &fs::Metadata) -> bool {
    #[cfg(windows)]
    {
        use std::os::windows::fs::MetadataExt;
        if metadata.file_attributes() & 0x400 != 0 {
            return true;
        }
    }
    metadata.file_type().is_symlink()
}
#[cfg(windows)]
type Pin = fs::File;
#[cfg(not(windows))]
type Pin = ();
#[cfg(windows)]
fn pin(dir: &Path) -> io::Result<Pin> {
    use std::os::windows::fs::OpenOptionsExt;
    let handle = fs::OpenOptions::new()
        .access_mode(0x80) // FILE_READ_ATTRIBUTES
        .share_mode(3) // do not share deletion/rename while inspecting the directory
        .custom_flags(0x02000000 | 0x00200000) // backup semantics, open reparse point itself
        .open(dir)?;
    let metadata = handle.metadata()?;
    if linked(&metadata) || !metadata.is_dir() {
        return Err(denied());
    }
    Ok(handle)
}
#[cfg(not(windows))]
fn pin(dir: &Path) -> io::Result<Pin> {
    let metadata = fs::symlink_metadata(dir)?;
    if linked(&metadata) || !metadata.is_dir() {
        return Err(denied());
    }
    Ok(())
}
fn pin_ancestors(path: &Path) -> io::Result<Vec<Pin>> {
    let mut ancestors: Vec<_> = path.ancestors().collect();
    ancestors.reverse();
    let mut pins = Vec::with_capacity(ancestors.len());
    for ancestor in ancestors {
        pins.push(pin(ancestor)?);
    }
    Ok(pins)
}

#[derive(Debug)]
struct Entry {
    row: SearchRow,
    native: OsString,
    parent: Option<usize>,
    end: usize, // DFS subtree endpoint (exclusive)
    // Identical lowercase strings borrow the original display string.
    folded_name: Option<String>,
    folded_relative: Option<String>,
}
impl Entry {
    fn folded_name(&self) -> &str { self.folded_name.as_deref().unwrap_or(&self.row.name) }
    fn folded_relative(&self) -> &str { self.folded_relative.as_deref().unwrap_or(&self.row.relative) }
}
#[derive(Default)]
struct Index {
    entries: Vec<Entry>,
    bytes: usize,
    visited: usize,
    capped: bool,
    partial: bool,
}
impl Index {
    fn walk(
        &mut self,
        dir: &Path,
        parent: Option<usize>,
        display: &str,
        depth: usize,
        stopped: &AtomicBool,
    ) -> io::Result<()> {
        for item in fs::read_dir(dir)? {
            if stopped.load(Ordering::Relaxed) || self.capped {
                return Ok(());
            }
            if self.visited == MAX_VISITED {
                self.capped = true;
                self.partial = true;
                return Ok(());
            }
            self.visited += 1;
            let Ok(item) = item else {
                self.partial = true;
                continue;
            };
            let native = item.file_name();
            if !matches!(Path::new(&native).components().next(), Some(Component::Normal(n)) if n == native.as_os_str()) {
                self.partial = true;
                continue;
            }
            let Ok(metadata) = item.metadata() else {
                self.partial = true;
                continue;
            };
            if linked(&metadata) || !(metadata.is_file() || metadata.is_dir()) {
                continue;
            }
            let name = native.to_string_lossy().into_owned();
            let relative = if display.is_empty() {
                name.clone()
            } else {
                format!("{display}/{name}")
            };
            let folded_name = name.to_lowercase();
            let folded_relative = relative.to_lowercase();
            let added_bytes = name.capacity() + relative.capacity()
                + native.len() + folded_name.capacity() + folded_relative.capacity();
            if self.entries.len() >= MAX_ENTRIES || self.bytes + added_bytes > MAX_TEXT_BYTES {
                self.capped = true;
                self.partial = true;
                return Ok(());
            }
            self.bytes += added_bytes;
            let id = self.entries.len();
            let folder = metadata.is_dir();
            // Preserve the existing logical text cap and enumeration scope.
            // Retain a separate normalized allocation only if bytes differ.
            let folded_name = (folded_name != name).then_some(folded_name);
            let folded_relative = (folded_relative != relative).then_some(folded_relative);
            self.entries.push(Entry {
                row: SearchRow { id, name, relative: relative.clone(), folder },
                native, parent, end: id + 1, folded_name, folded_relative,
            });
            if folder {
                if depth >= MAX_DEPTH {
                    self.partial = true;
                } else {
                    let child = item.path();
                    match pin(&child) {
                        Ok(_entry_pin) => {
                            if self.walk(&child, Some(id), &relative, depth + 1, stopped).is_err() {
                                self.partial = true;
                            }
                        }
                        Err(_) => self.partial = true,
                    }
                }
                self.entries[id].end = self.entries.len();
            }
            if self.capped { return Ok(()); }
        }
        Ok(())
    }
    fn native_relative(&self, mut id: Option<usize>) -> PathBuf {
        let mut names = Vec::new();
        while let Some(v) = id {
            let entry = &self.entries[v];
            names.push(&entry.native);
            id = entry.parent;
        }
        names.into_iter().rev().collect()
    }

    fn search(&self, request: &Request, shared: &Shared, revision: u64) -> Option<Published> {
        let folder = request.folder.filter(|id| self.entries.get(*id).is_some_and(|entry| entry.row.folder));
        let (start, end, parent, folder_name) = if let Some(id) = folder {
            let dir = &self.entries[id];
            (id + 1, dir.end, dir.parent, Some(dir.row.name.clone()))
        } else {
            (0, self.entries.len(), None, None)
        };
        let text = request.text.trim().to_lowercase();
        let words: Vec<&str> = text.split_whitespace().collect();
        let mut matches = 0usize;
        let mut ranks: [Vec<&Entry>; 4] = Default::default();
        if text.is_empty() {
            let mut cursor = start;
            while cursor < end {
                if matches & 255 == 0 && shared.superseded(revision) {
                    return None;
                }
                let entry = &self.entries[cursor];
                debug_assert_eq!(entry.parent, folder);
                matches += 1;
                if entry.row.folder {
                    if ranks[0].len() < MAX_RESULTS {
                        ranks[0].push(entry);
                    }
                    // List only direct children: a DFS entry already stores
                    // its exclusive subtree end. Files keep a linear scan.
                    cursor = entry.end;
                } else {
                    if ranks[1].len() < MAX_RESULTS {
                        ranks[1].push(entry);
                    }
                    cursor += 1;
                }
            }
        } else {
            for (offset, entry) in self.entries[start..end].iter().enumerate() {
                if offset & 255 == 0 && shared.superseded(revision) {
                    return None;
                }
                let rank = if entry.folded_name() == text
                    || (!entry.row.folder && entry.folded_name().rsplit_once('.')
                        .is_some_and(|(stem, _)| stem == text))
                {
                    0
                } else if entry.folded_name().starts_with(&text) {
                    1
                } else if words.iter().all(|word| entry.folded_name().contains(word)) {
                    2
                } else if words.iter().all(|word| entry.folded_relative().contains(word)) {
                    3
                } else {
                    continue;
                };
                matches += 1;
                if ranks[rank].len() < MAX_RESULTS {
                    ranks[rank].push(entry);
                }
            }
        }
        if shared.superseded(revision) { return None; }
        for rank in &mut ranks {
            rank.sort_unstable_by(|a, b| a.folded_name().cmp(b.folded_name())
                .then_with(|| a.folded_relative().cmp(b.folded_relative())));
        }
        let rows: Vec<_> = ranks.into_iter().flatten().take(MAX_RESULTS)
            .map(|entry| entry.row.clone()).collect();
        let paths = rows.iter().map(|row| {
            let entry = &self.entries[row.id];
            let dir = if row.folder { Some(row.id) } else { entry.parent };
            (row.id, self.native_relative(dir))
        }).collect();
        Some(Published { paths, page: SearchPage {
            rows, indexed: self.entries.len(), matches, partial: self.partial,
            folder, parent, folder_name,
        } })
    }
}

fn index_task(root: PathBuf, shared: &Shared, wake: &(dyn Fn() + Send + Sync)) {
    let mut index = Index::default();
    let result = (|| {
        // Release these handles as soon as indexing finishes. Reacquire them
        // for an explicit reveal; no handle is kept during normal browsing.
        let _parents = pin_ancestors(&root)?;
        index.walk(&root, None, "", 0, &shared.stopped)
    })();
    if shared.stopped() {
        return;
    }
    if result.is_err() {
        shared.lock().failed = true;
        wake();
        return;
    }
    let mut last_seen = None;
    loop {
        let (revision, request) = {
            let mut state = shared.lock();
            state.indexed = true;
            while !shared.stopped() && last_seen == Some(state.revision) {
                state = shared.changed.wait(state).unwrap_or_else(|p| p.into_inner());
            }
            if shared.stopped() { return; }
            (state.revision, state.request.clone())
        };
        let page = index.search(&request, shared, revision);
        let mut state = shared.lock();
        if shared.stopped() { return; }
        last_seen = Some(revision);
        if state.revision == revision {
            if let Some(page) = page {
                state.shown = Some(page);
                drop(state);
                wake();
            }
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use std::{sync::mpsc, time::Duration};

    struct Fixture(PathBuf);
    impl Fixture {
        fn new() -> Self {
            static SERIAL: std::sync::atomic::AtomicUsize = std::sync::atomic::AtomicUsize::new(0);
            let id = SERIAL.fetch_add(1, Ordering::Relaxed);
            let path = std::env::temp_dir().join(format!("future-file-tests-{}-{id}", std::process::id()));
            fs::create_dir(&path).unwrap();
            Self(path)
        }
    }
    impl Drop for Fixture {
        fn drop(&mut self) { let _ = fs::remove_dir_all(&self.0); }
    }
    fn start(fixture: &Fixture) -> (FileSearch, mpsc::Receiver<()>) {
        let (tx, rx) = mpsc::channel();
        let search = FileSearch::start_with_wake(fixture.0.clone(), Arc::new(move || { let _ = tx.send(()); })).unwrap();
        (search, rx)
    }
    fn next(search: &FileSearch, rx: &mpsc::Receiver<()>) -> SearchPage {
        loop {
            rx.recv_timeout(Duration::from_secs(5)).unwrap();
            if let SearchPoll::Ready(page) = search.poll() { return page; }
        }
    }
    #[test]
    fn unchanged_poll_skips_copy_but_delivers_new_phase_or_revision() {
        let search = FileSearch { root: PathBuf::new(), shared: Arc::new(Shared::default()) };
        let (indexing, value) = search.poll_changed(None).unwrap();
        assert_eq!(value, SearchPoll::Indexing);
        assert!(search.poll_changed(Some(indexing)).is_none());
        search.shared.lock().indexed = true;
        let (pending, value) = search.poll_changed(Some(indexing)).unwrap();
        assert_eq!(value, SearchPoll::Pending);
        let index = Index::default();
        search.shared.lock().shown = index.search(&Request::default(), &search.shared, search.shared.revision.load(Ordering::Relaxed));
        let (ready, value) = search.poll_changed(Some(pending)).unwrap();
        assert!(matches!(value, SearchPoll::Ready(_)));
        assert!(search.poll_changed(Some(ready)).is_none());
        // A reopened view or failed delivery always retries with no stamp.
        assert_eq!(search.poll_changed(None), Some((ready, value)));
        // Even if the next request gives the same rows, its reply is distinct.
        search.query("");
        search.shared.lock().shown = index.search(&Request::default(), &search.shared, search.shared.revision.load(Ordering::Relaxed));
        let (latest, value) = search.poll_changed(Some(ready)).unwrap();
        assert!(matches!(value, SearchPoll::Ready(_)));
        search.shared.lock().failed = true;
        assert_eq!(search.poll_changed(Some(latest)).unwrap().1, SearchPoll::Failed);
    }
    #[test]
    fn no_disk_root() {
        let f = Fixture::new();
        let disk = f.0.ancestors().last().unwrap().to_path_buf();
        assert!(FileSearch::start(disk).is_err());
    }
    #[test]
    fn recursive_filename_match_rank_and_scope() {
        let f = Fixture::new();
        fs::create_dir(f.0.join("Design")).unwrap();
        fs::create_dir(f.0.join("Design/Nested")).unwrap();
        for name in ["Design/ALPHA.txt", "Design/Nested/alpha-draft.txt", "x-alpha.txt"] {
            fs::write(f.0.join(name), b"synthetic").unwrap();
        }
        let (search, rx) = start(&f);
        let root = next(&search, &rx);
        assert_eq!(root.indexed, 5);
        assert_eq!(root.rows.len(), 2);
        assert_eq!(root.rows[0].name, "Design");
        let dir_id = root.rows[0].id;
        search.query_at("", Some(dir_id));
        let sub = next(&search, &rx);
        assert_eq!(sub.folder_name.as_deref(), Some("Design"));
        assert_eq!(sub.matches, 2);
        search.query_at("ALPHA", Some(dir_id));
        let results = next(&search, &rx);
        assert_eq!(results.matches, 2);
        assert_eq!(results.rows[0].name, "ALPHA.txt");
        let guard = search.reveal_folder(results.rows[0].id).unwrap();
        assert_eq!(guard.as_ref(), f.0.join("Design"));
        assert!(search.reveal_folder(usize::MAX).is_err());
    }
    #[test]
    fn duplicate_filenames_reveal_the_selected_nested_directory() {
        let f = Fixture::new();
        for branch in ["A", "B"] {
            let directory = f.0.join(branch).join("부품");
            fs::create_dir_all(&directory).unwrap();
            fs::write(directory.join("샘플.txt"), b"synthetic").unwrap();
        }
        let (search, rx) = start(&f);
        next(&search, &rx);
        search.query("샘플.txt");
        let page = next(&search, &rx);
        assert_eq!(page.matches, 2);
        for branch in ["A", "B"] {
            let relative = format!("{branch}/부품/샘플.txt");
            let row = page.rows.iter().find(|row| row.relative.replace('\\', "/") == relative).unwrap();
            let guard = search.reveal_folder(row.id).unwrap();
            assert_eq!(guard.as_ref(), f.0.join(branch).join("부품"));
        }
    }
    #[test]
    fn blank_listing_skips_subtrees_but_text_search_still_recurses() {
        let f = Fixture::new();
        fs::create_dir_all(f.0.join("A/Child")).unwrap();
        fs::create_dir(f.0.join("B")).unwrap();
        for name in ["A/Child/deep.txt", "A/z-local.txt", "top.txt"] {
            fs::write(f.0.join(name), b"").unwrap();
        }
        let (search, rx) = start(&f);
        let root = next(&search, &rx);
        assert_eq!(root.matches, 3);
        assert_eq!(root.rows.iter().map(|row| row.name.as_str()).collect::<Vec<_>>(),
                   ["A", "B", "top.txt"]);
        let id = root.rows[0].id;
        search.query_at(" \t", Some(id));
        let child = next(&search, &rx);
        assert_eq!(child.matches, 2);
        assert_eq!(child.rows.iter().map(|row| row.name.as_str()).collect::<Vec<_>>(),
                   ["Child", "z-local.txt"]);
        search.query_at("deep", Some(id));
        let recursive = next(&search, &rx);
        assert_eq!(recursive.matches, 1);
        assert_eq!(recursive.rows[0].name, "deep.txt");
        search.query_at("", Some(root.rows[1].id));
        assert_eq!(next(&search, &rx).matches, 0);
        search.query_at("", Some(usize::MAX));
        assert_eq!(next(&search, &rx), root);
    }
    #[test]
    fn latest_query_wins_and_results_are_bounded() {
        let f = Fixture::new();
        for id in 0..(MAX_RESULTS + 4) {
            fs::write(f.0.join(format!("doc-{id}.dxf")), b"").unwrap();
        }
        let (search, rx) = start(&f);
        search.query("this is stale");
        search.query("doc-");
        let page = next(&search, &rx);
        assert_eq!(page.matches, MAX_RESULTS + 4);
        assert_eq!(page.rows.len(), MAX_RESULTS);
    }
    #[cfg(unix)]
    #[test]
    fn refuses_symlinked_root_and_skips_symlinked_child() {
        use std::os::unix::fs::symlink;
        let f = Fixture::new();
        let other = Fixture::new();
        fs::write(other.0.join("do-not-index.txt"), b"").unwrap();
        symlink(&other.0, f.0.join("alias")).unwrap();
        let (search, rx) = start(&f);
        assert_eq!(next(&search, &rx).indexed, 0);
        let (tx, fail_rx) = mpsc::channel();
        let linked = FileSearch::start_with_wake(f.0.join("alias"), Arc::new(move || { let _ = tx.send(()); })).unwrap();
        fail_rx.recv_timeout(Duration::from_secs(5)).unwrap();
        assert_eq!(linked.poll(), SearchPoll::Failed);
    }
    #[cfg(unix)]
    #[test]
    fn stale_result_never_reveals_replaced_directory_link() {
        use std::os::unix::fs::symlink;
        let f = Fixture::new();
        let other = Fixture::new();
        let path = f.0.join("visible");
        fs::create_dir(&path).unwrap();
        let (search, rx) = start(&f);
        let id = next(&search, &rx).rows[0].id;
        fs::remove_dir(&path).unwrap();
        symlink(&other.0, &path).unwrap();
        assert!(search.reveal_folder(id).is_err());
    }
}
