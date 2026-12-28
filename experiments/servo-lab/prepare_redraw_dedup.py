"""Single-view redraw scheduling candidate for the exact guarded Servo A/B.

A RedrawRequested callback first drains Servo messages; the subsequent paint
will consume the resulting repaint reason. Avoid issuing a second native
redraw only from delegate notifications *during that pre-paint drain*, when
there is exactly one WebView and the current callback is already handling its
renderer window's redraw. Never bypass paint/present, OS invalidations or
notifications outside that narrow window.
"""
from pathlib import Path
import sys
from prepare import replace_once

RUST = r'''
static DEDUP_REDRAW: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);
static REDRAW_NOTIFICATIONS: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
static REDRAW_DEFERRED: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
static PRESENT_SAMPLES_LOST: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
'''

def patch(src):
    src = replace_once(src, '    COALESCE_WAKE.store(enabled, Ordering::Relaxed);', '''    COALESCE_WAKE.store(enabled, Ordering::Relaxed);
    let dedup = media_probe_mode() && args.iter().any(|a| a == "--ci-dedup-prepaint-redraw");
    DEDUP_REDRAW.store(dedup, Ordering::Relaxed);
    println!("HWIGOAT_REDRAW_OPT enabled={dedup}");''')
    src = replace_once(src, '    render_profile();', '''    render_profile();
    println!("HWIGOAT_REDRAW_PROFILE mode={} notifications={} suppressed={} samples_lost={}",
        DEDUP_REDRAW.load(Ordering::Relaxed), REDRAW_NOTIFICATIONS.load(Ordering::Relaxed),
        REDRAW_DEFERRED.load(Ordering::Relaxed), PRESENT_SAMPLES_LOST.load(Ordering::Relaxed));
    if let App::Running(state) = &app {
        for (wall_ms, paint_us, present_us) in state.present_samples.borrow().iter() {
            println!("HWIGOAT_REDRAW_SAMPLE {wall_ms} {paint_us} {present_us}");
        }
    }''')
    src = replace_once(src, '    webviews: RefCell<Vec<WebView>>,', '''    webviews: RefCell<Vec<WebView>>,
    prepaint_drain: std::cell::Cell<bool>,
    present_samples: RefCell<Vec<(u128, u64, u64)>>,''')
    src = replace_once(src, '                webviews: Default::default(),', '''                webviews: Default::default(),
                prepaint_drain: Default::default(),
                present_samples: Default::default(),''')
    src = replace_once(src, '''    fn notify_new_frame_ready(&self, _: WebView) {
        self.window.request_redraw();
    }''', '''    fn notify_new_frame_ready(&self, _: WebView) {
        REDRAW_NOTIFICATIONS.fetch_add(1, Ordering::Relaxed);
        if DEDUP_REDRAW.load(Ordering::Relaxed) && self.prepaint_drain.get() {
            REDRAW_DEFERRED.fetch_add(1, Ordering::Relaxed);
            // The renderer is already in RedrawRequested and will paint the frame.
            return;
        }
        self.window.request_redraw();
    }''')
    src = replace_once(src, '''        if let Self::Running(state) = self {
            measured_spin(state);
            if window_id == state.host.id() {''', '''        if let Self::Running(state) = self {
            // Restrict to the existing single-view embedding. Never coalesce
            // notifications for a different surface or ordinary native event.
            let will_paint = window_id == state.window.id()
                && matches!(&event, WindowEvent::RedrawRequested)
                && state.webviews.borrow().len() == 1;
            state.prepaint_drain.set(will_paint);
            measured_spin(state);
            state.prepaint_drain.set(false);
            if window_id == state.host.id() {''')
    src = replace_once(src, '''                    PAINT_MICROS.fetch_add(started.elapsed().as_micros() as u64, Ordering::Relaxed);
                    let started = std::time::Instant::now();
                    state.rendering_context.present();
                    PRESENT_MICROS.fetch_add(started.elapsed().as_micros() as u64, Ordering::Relaxed);''', '''                    let paint_us = started.elapsed().as_micros() as u64;
                    PAINT_MICROS.fetch_add(paint_us, Ordering::Relaxed);
                    let started = std::time::Instant::now();
                    state.rendering_context.present();
                    let present_us = started.elapsed().as_micros() as u64;
                    PRESENT_MICROS.fetch_add(present_us, Ordering::Relaxed);
                    // Capture per-call elapsed times without logging on the hot path.
                    let wall_ms = std::time::SystemTime::now()
                        .duration_since(std::time::UNIX_EPOCH).unwrap_or_default().as_millis();
                    let mut samples = state.present_samples.borrow_mut();
                    if samples.len() < 15000 {
                        samples.push((wall_ms, paint_us, present_us));
                    } else {
                        PRESENT_SAMPLES_LOST.fetch_add(1, Ordering::Relaxed);
                    }
                    drop(samples);''')
    return replace_once(src, 'fn main() ->', RUST + '\nfn main() ->')

if __name__ == "__main__":
    root = Path(sys.argv[1]).resolve(strict=True)
    p = root / "components/servo/examples/winit_minimal.rs"
    p.write_text(patch(p.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")
