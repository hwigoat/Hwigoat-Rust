//! Same test runs on the prior Vec-based and new shared-list sources.
//! Measures retained Rust container payload, not OS private/working-set RAM.
use hwigoat_rust::profile::{sanitize_saved, Entry, Saved, write_session};
use std::{collections::HashSet, mem::size_of};

fn fixture() -> Saved {
    let group = |label: &str, n| -> Vec<Entry> {
        (0..n).map(|i| Entry {
            title: format!("{label} {i:03} {}","t".repeat(60)),
            url: format!("https://example.invalid/{label}/{i:03}/{}", "p".repeat(150)),
        }).collect()
    };
    Saved { history: group("history",500).into(), bookmarks: group("bookmark",500).into(),
            shortcuts: group("shortcut",32).into(), ..Default::default() }
}

fn retained(snapshots: &[Saved]) -> (usize, usize) {
    let mut unique = HashSet::new();
    let mut bytes = 0;
    for snapshot in snapshots {
        for entries in [&snapshot.history, &snapshot.bookmarks, &snapshot.shortcuts] {
            if entries.is_empty() { continue; }
            if unique.insert(entries.as_ptr() as usize) {
                bytes += entries.capacity() * size_of::<Entry>();
                bytes += entries.iter().map(|e| e.title.capacity()+e.url.capacity()).sum::<usize>();
            }
        }
    }
    (unique.len(), bytes)
}

#[test]
fn shared_snapshot_capacity_privacy_and_durable_json() {
    let global=fixture();
    let canonical=serde_json::to_value(&global).unwrap();
    assert_eq!(canonical["history"].as_array().unwrap().len(),500);
    let clones=(0..14).map(|_| global.clone()).collect::<Vec<_>>();
    let (buffers,bytes)=retained(&clones);
    println!("PROFILE_SNAPSHOT_ALLOC copies=14 unique_buffers={buffers} payload_capacity_bytes={bytes}");
    let sharing=std::env::var("EXPECT_SNAPSHOT_SHARING").ok();
    if sharing.as_deref()==Some("1") { assert_eq!(buffers,3); }
    if sharing.as_deref()==Some("0") { assert_eq!(buffers,42); }

    let mut changed=global.clone();
    changed.history[0].title="Changed only in this snapshot".into();
    changed.shortcuts.clear();
    assert_ne!(changed.history[0].title,global.history[0].title);
    assert_eq!(global.shortcuts.len(),32);
    assert_eq!(serde_json::to_value(&global).unwrap(),canonical);
    assert!(changed.shortcuts.is_empty());
    assert_ne!(changed.history.as_ptr(),global.history.as_ptr());

    let mut clean=global.clone();
    let before=clean.history.as_ptr();
    sanitize_saved(&mut clean);
    if sharing.as_deref()==Some("1") { assert_eq!(before,clean.history.as_ptr()); }
    assert_eq!(serde_json::to_value(&clean).unwrap(),canonical);

    let mut contaminated=global.clone();
    contaminated.history.push(Entry {title:"private test marker".into(),
        url:"https://example.invalid/#access_token=synthetic".into()});
    let mut clean_contaminated=contaminated.clone();
    sanitize_saved(&mut clean_contaminated);
    assert_eq!(clean_contaminated.history.len(),500);
    assert_eq!(contaminated.history.len(),501);
    assert_eq!(global.history.len(),500);

    let path=std::env::temp_dir().join(format!("hwigoat-snapshot-{}-{}.json",
        std::process::id(), std::time::SystemTime::now().duration_since(std::time::UNIX_EPOCH).unwrap().as_nanos()));
    write_session(&path,&contaminated).unwrap();
    let persisted:serde_json::Value=serde_json::from_slice(&std::fs::read(&path).unwrap()).unwrap();
    std::fs::remove_file(path).unwrap();
    assert_eq!(persisted,canonical);
}
