"""Create a single guarded Windows image with default and lower-JS-heap policies.
No forced GC, tab eviction, cache disabling, media changes, or release path.
"""
from pathlib import Path
import sys
from prepare import replace_once
import prepare_media_probe as probe

POLICY = r'''
fn memory_policy() -> servo::Preferences {
    let mut prefs = servo::Preferences::default();
    let candidate = media_probe_mode() &&
        std::env::args_os().any(|arg| arg == "--ci-compact-js-heap");
    if candidate {
        // Do not cap live JS memory or disable caching. Compact major GCs and
        // trigger collection earlier for malloc allocations attached to JS.
        prefs.js_mem_gc_compacting_enabled = true;
        prefs.js_mem_gc_malloc_threshold_base_mb = 24;
    }
    if media_probe_mode() {
        println!("HWIGOAT_MEM_POLICY candidate={} compact={} malloc_threshold_mb={}", candidate,
            prefs.js_mem_gc_compacting_enabled, prefs.js_mem_gc_malloc_threshold_base_mb);
    }
    prefs
}

fn memory_diagnostics(servo: &Servo) {
    use servo_base::generic_channel::GenericCallback;
    use servo::profile_traits::mem::MemoryReportResult;
    let Ok(callback) = GenericCallback::new(move |value| {
        let result: MemoryReportResult = match value {
            Ok(value) => value,
            Err(_) => { println!("HWIGOAT_MEM_REPORT_ERROR"); return; }
        };
        for process in &result.results {
            let mut grouped = std::collections::BTreeMap::<String, usize>::new();
            for row in &process.reports {
                // Only report fixed categories, never URL/path strings. Keep
                // categories separate to avoid double-counting overlapping
                // aggregate counters from the heap and GC reporters.
                let words = &row.path;
                let group = if let Some(pos) = words.iter().position(|p| p == "gc-heap") {
                    match words.get(pos+1).map(String::as_str) {
                        Some("used") => "js-gc-used",
                        Some("unused") => "js-gc-unused",
                        Some("admin") => "js-gc-admin",
                        Some("decommitted") => "js-gc-decommitted",
                        _ => "js-gc-other"
                    }
                } else if words.iter().any(|p| p == "js") && words.iter().any(|p| p == "malloc-heap") {
                    "js-malloc"
                } else if words.iter().any(|p| p == "js") && words.iter().any(|p| p == "non-heap") {
                    "js-nonheap"
                } else if words.iter().any(|p| p == "image-cache") {
                    "image-cache"
                } else if words.iter().any(|p| p == "layout") {
                    "layout"
                } else if words.iter().any(|p| p == "dom-tree") {
                    "dom-tree"
                } else { continue; };
                let item = grouped.entry(group.to_owned()).or_default();
                *item = item.saturating_add(row.size);
            }
            for (group, size) in grouped {
                println!("HWIGOAT_MEM_REPORT pid={} main={} category={} bytes={}", process.pid,
                    process.is_main_process, group, size);
            }
        }
        println!("HWIGOAT_MEM_REPORT_DONE processes={}", result.results.len());
    }) else { println!("HWIGOAT_MEM_REPORT_ERROR"); return; };
    servo.create_memory_report(callback);
}
'''

def prepare(root):
    probe.prepare(root)
    d=root/"components/servo/examples"
    (d/"hwigoat-media-probe.html").write_bytes(Path(__file__).with_name("memory_policy.html").read_bytes())
    source=d/"winit_minimal.rs"
    src=source.read_text(encoding="utf-8")
    src=replace_once(src,"fn main() ->",POLICY + "\nfn main() ->")
    src=replace_once(src,"let servo = ServoBuilder::default()","let servo = ServoBuilder::default().preferences(memory_policy())")
    src=replace_once(src,'println!("HWIGOAT_TYPED_SERVO PRESENTED case={case} url={url}");',
        'println!("HWIGOAT_TYPED_SERVO PRESENTED case={case} url={url}");\n                        if media_probe_mode() && bit == 8 { memory_diagnostics(&state.servo); }')
    source.write_text(src,encoding="utf-8")
if __name__=="__main__":prepare(Path(sys.argv[1]).resolve(strict=True))
