#[cfg(test)]
mod large_search_preflight {
    use super::*;
    use std::time::Instant;
    #[test]
    fn real_selected_folder_ab() {
        let root = PathBuf::from(std::env::var_os("HWIGOAT_FILE_FIXTURE").expect("synthetic selected folder"));
        let shared = Shared::default();
        let mut index = Index::default();
        let started = Instant::now();
        let _pins = pin_ancestors(&root).unwrap();
        index.walk(&root, None, "", 0, &shared.stopped).unwrap();
        let index_ms = started.elapsed().as_secs_f64() * 1000.0;
        assert_eq!(index.entries.len(), 12016);
        assert!(!index.partial);
        #[cfg(baseline)]
        let folded_bytes: usize = index.entries.iter().map(|e| e.folded_name.capacity()+e.folded_relative.capacity()).sum();
        #[cfg(not(baseline))]
        let folded_bytes: usize = index.entries.iter().map(|e| e.folded_name.as_ref().map_or(0, String::capacity)+e.folded_relative.as_ref().map_or(0, String::capacity)).sum();
        let query = |text: &str, folder: Option<usize>| {
            let r = Request { text: text.into(), folder };
            #[cfg(baseline)]
            { index.search(&r, &shared.stopped) }
            #[cfg(not(baseline))]
            { index.search(&r, &shared, 0).unwrap() }
        };
        let root_page = query("", None).page;
        assert_eq!(root_page.matches, 12);
        let folder = root_page.rows.iter().find(|r| r.name == "group-00").unwrap().id;
        let p = query("sample-000123", Some(folder));
        assert_eq!(p.page.matches, 1);
        assert_eq!(p.page.rows[0].relative, "group-00/sample-000123.dxf");
        assert_eq!(p.paths[0].1, PathBuf::from("group-00"));
        assert_eq!(query("SAMPLE-", None).page.matches, 12000);
        assert_eq!(query("SAMPLE-", Some(folder)).page.matches, 1000);
        assert_eq!(query("부품", None).page.matches, 4);
        assert_eq!(query("UPPER", None).page.matches, 4);
        assert_eq!(query("UPPER", None).page.rows.len(), 4);
        assert_eq!(query("sample-", None).page.rows.len(), MAX_RESULTS);
        let request = Request { text: "nonexistent-very-long-filename".into(), folder: None };
        let t = Instant::now();
        for _ in 0..100 { std::hint::black_box(query(&request.text, None)); }
        let current_ms = t.elapsed().as_secs_f64() * 1000.0;
        let t = Instant::now();
        #[cfg(baseline)]
        for _ in 0..100 { std::hint::black_box(index.search(&request, &shared.stopped)); }
        #[cfg(not(baseline))]
        {
            // A newer revision has arrived before each old request begins.
            // Cancellation also polls this revision every 256 visited entries.
            shared.revision.store(1, Ordering::Relaxed);
            for _ in 0..100 {
                assert!(std::hint::black_box(index.search(&request, &shared, 0)).is_none());
            }
            let latest = index.search(&Request { text: "부품".into(), folder: None }, &shared, 1).unwrap();
            assert_eq!(latest.page.matches, 4);
        }
        let stale_ms = t.elapsed().as_secs_f64() * 1000.0;
        println!("FILE_SEARCH_AB entries={} folded_capacity_bytes={folded_bytes} logical_text_bytes={} index_ms={index_ms:.3} current_100_ms={current_ms:.3} superseded_100_ms={stale_ms:.3}", index.entries.len(), index.bytes);
    }
}
