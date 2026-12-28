"""Instrument a guarded Windows image with default process-heap diagnostics.
No forced GC, tab eviction, cache disabling, media changes, or release path.
"""
from pathlib import Path
import sys
from prepare import replace_once
import prepare_media_probe as probe

POLICY = r'''
fn process_heap_diagnostics(phase: &str) {
    // Win32 HEAP_SUMMARY layout from heapapi.h, supported on Windows
    // build 20348+ (this guarded Windows 2022 test). Call on default
    // process heap only, never arbitrary/private heaps or memory addresses.
    #[repr(C)]
    struct NativeHeapSummary {
        cb: u32,
        allocated: usize,
        committed: usize,
        reserved: usize,
        max_reserve: usize,
    }
    #[link(name = "kernel32")]
    unsafe extern "system" {
        fn GetProcessHeap() -> *mut std::ffi::c_void;
        fn HeapQueryInformation(heap: *mut std::ffi::c_void, class: i32,
            info: *mut std::ffi::c_void, info_len: usize, returned: *mut usize) -> i32;
        fn HeapSummary(heap: *mut std::ffi::c_void, flags: u32, summary: *mut NativeHeapSummary) -> i32;
    }
    let mut compat: u32 = 0;
    let mut returned = 0usize;
    let mut summary = NativeHeapSummary { cb: std::mem::size_of::<NativeHeapSummary>() as u32,
        allocated: 0, committed: 0, reserved: 0, max_reserve: 0 };
    let heap = unsafe { GetProcessHeap() };
    if heap.is_null() { println!("HWIGOAT_NATIVE_HEAP_ERROR phase={phase}"); return; }
    let info_ok = unsafe { HeapQueryInformation(heap, 0,
        (&mut compat as *mut u32).cast(), std::mem::size_of::<u32>(), &mut returned) } != 0;
    let summary_ok = unsafe { HeapSummary(heap, 0, &mut summary) } != 0;
    println!("HWIGOAT_NATIVE_HEAP phase={} query_ok={} compat={} summary_ok={} allocated={} committed={} reserved={}",
        phase, info_ok && returned == 4, compat, summary_ok,
        summary.allocated, summary.committed, summary.reserved);
}

fn memory_diagnostics(servo: &Servo) {
    process_heap_diagnostics("recovery");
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
                } else if words.iter().any(|p| p == "webrender") {
                    match words.last().map(String::as_str) {
                        Some("fonts") => "webrender-fonts",
                        Some("images") => "webrender-images",
                        Some("display-list") => "webrender-display-list",
                        _ => "webrender-other",
                    }
                } else if words.iter().any(|p| p == "layout-thread") {
                    match words.last().map(String::as_str) {
                        Some("display-list") => "layout-display-list",
                        Some("stylist") => "layout-stylist",
                        Some("font-context") => "layout-font-context",
                        Some("box-tree") => "layout-box-tree",
                        Some("fragment-tree") => "layout-fragment-tree",
                        Some("stacking-context-tree") => "layout-stacking-context",
                        _ => "layout-other",
                    }
                } else if words.iter().any(|p| p == "paint") && words.iter().any(|p| p == "scroll-tree") {
                    "paint-scroll-tree"
                } else if words.iter().any(|p| p == "memory-cache") {
                    "network-http-cache"
                } else if words.iter().any(|p| p == "system-fonts") {
                    "system-fonts"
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
    src=replace_once(src,"let servo = ServoBuilder::default()","if media_probe_mode() { process_heap_diagnostics(\"startup\"); }\n            let servo = ServoBuilder::default()")
    src=replace_once(src,'println!("HWIGOAT_TYPED_SERVO PRESENTED case={case} url={url}");',
        'println!("HWIGOAT_TYPED_SERVO PRESENTED case={case} url={url}");\n                        if media_probe_mode() && bit == 8 { memory_diagnostics(&state.servo); }')
    source.write_text(src,encoding="utf-8")
if __name__=="__main__":prepare(Path(sys.argv[1]).resolve(strict=True))
