"""Same-binary guarded Servo A/B: coalesce redundant backend wake notifications.

This does not change the renderer's input, frame cadence, or workload. A single
pending Tick is sufficient because Servo::spin_event_loop drains its message
receivers. Reset the pending flag before draining so a new arrival can never be
lost between draining the queue and releasing the flag.
"""
from pathlib import Path
import sys
from prepare import replace_once

RUST = r'''
// Test-only flag; default lane is exactly the uncoalesced upstream Waker.
static COALESCE_WAKE: std::sync::atomic::AtomicBool = std::sync::atomic::AtomicBool::new(false);
static WAKE_CALLS: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
static WAKE_POSTED: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
static WAKE_MERGED: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
static WAKE_DRAINED: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
static SPIN_CALLS: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
static SPIN_MICROS: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
static PAINT_CALLS: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
static PAINT_MICROS: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);
static PRESENT_MICROS: std::sync::atomic::AtomicU64 = std::sync::atomic::AtomicU64::new(0);

fn measured_spin(state: &AppState) {
    let started = std::time::Instant::now();
    state.servo.spin_event_loop();
    SPIN_CALLS.fetch_add(1, Ordering::Relaxed);
    SPIN_MICROS.fetch_add(started.elapsed().as_micros() as u64, Ordering::Relaxed);
}
fn render_profile() {
    println!("HWIGOAT_RENDER_PROFILE mode={} calls={} posted={} merged={} drained={} spins={} spin_us={} paints={} paint_us={} present_us={}",
        COALESCE_WAKE.load(Ordering::Relaxed), WAKE_CALLS.load(Ordering::Relaxed),
        WAKE_POSTED.load(Ordering::Relaxed), WAKE_MERGED.load(Ordering::Relaxed),
        WAKE_DRAINED.load(Ordering::Relaxed), SPIN_CALLS.load(Ordering::Relaxed),
        SPIN_MICROS.load(Ordering::Relaxed), PAINT_CALLS.load(Ordering::Relaxed),
        PAINT_MICROS.load(Ordering::Relaxed), PRESENT_MICROS.load(Ordering::Relaxed));
}
'''

def patch(src):
    src = replace_once(src, '    let proxy = event_loop.create_proxy();', '''    let enabled = media_probe_mode() && args.iter().any(|a| a == "--ci-coalesce-wake");
    COALESCE_WAKE.store(enabled, Ordering::Relaxed);
    println!("HWIGOAT_RENDER_OPT coalescing={enabled}");
    let proxy = event_loop.create_proxy();''')
    src = replace_once(src, '    Ok(event_loop.run_app(&mut app)?)', '''    let outcome = event_loop.run_app(&mut app);
    render_profile();
    Ok(outcome?)''')
    src = replace_once(src, 'enum WakerEvent { Tick, ProbePulse, Command(Command) }', '''enum WakerEvent {
    Tick, CoalescedTick(std::sync::Arc<std::sync::atomic::AtomicBool>),
    ProbePulse, Command(Command)
}''')
    src = replace_once(src, 'struct Waker(winit::event_loop::EventLoopProxy<WakerEvent>);', '''struct Waker(winit::event_loop::EventLoopProxy<WakerEvent>,
    std::sync::Arc<std::sync::atomic::AtomicBool>);''')
    src = replace_once(src, 'Self(event_loop.create_proxy())', '''Self(event_loop.create_proxy(), std::sync::Arc::new(std::sync::atomic::AtomicBool::new(false)))''')
    src = replace_once(src, 'Box::new(Self(self.0.clone()))', 'Box::new(self.clone())')
    src = replace_once(src, '''        if let Err(error) = self.0.send_event(WakerEvent::Tick) {
            warn!(?error, "Failed to wake event loop");
        }''', '''        WAKE_CALLS.fetch_add(1, Ordering::Relaxed);
        let coalesce = COALESCE_WAKE.load(Ordering::Relaxed);
        let event = if coalesce {
            if self.1.swap(true, Ordering::AcqRel) {
                WAKE_MERGED.fetch_add(1, Ordering::Relaxed);
                return;
            }
            WakerEvent::CoalescedTick(self.1.clone())
        } else {
            WakerEvent::Tick
        };
        if let Err(error) = self.0.send_event(event) {
            if coalesce {
                self.1.store(false, Ordering::Release);
            }
            warn!(?error, "Failed to wake event loop");
        } else {
            WAKE_POSTED.fetch_add(1, Ordering::Relaxed);
        }''')
    src = replace_once(src, '''    fn user_event(&mut self, _event_loop: &winit::event_loop::ActiveEventLoop, event: WakerEvent) {
        if let Self::Running(state) = self {
            state.servo.spin_event_loop();''', '''    fn user_event(&mut self, _event_loop: &winit::event_loop::ActiveEventLoop, event: WakerEvent) {
        // Clear before servicing: arrivals during a drain can post the next Tick.
        match &event {
            WakerEvent::CoalescedTick(pending) => {
                pending.store(false, Ordering::Release);
                WAKE_DRAINED.fetch_add(1, Ordering::Relaxed);
            }
            WakerEvent::Tick => { WAKE_DRAINED.fetch_add(1, Ordering::Relaxed); }
            _ => {}
        }
        if let Self::Running(state) = self {
            measured_spin(state);''')
    src = replace_once(src, '            state.servo.spin_event_loop();', '            measured_spin(state);')
    src = replace_once(src, '''                    state.webviews.borrow().last().unwrap().paint();
                    state.rendering_context.present();''', '''                    let started = std::time::Instant::now();
                    state.webviews.borrow().last().unwrap().paint();
                    PAINT_CALLS.fetch_add(1, Ordering::Relaxed);
                    PAINT_MICROS.fetch_add(started.elapsed().as_micros() as u64, Ordering::Relaxed);
                    let started = std::time::Instant::now();
                    state.rendering_context.present();
                    PRESENT_MICROS.fetch_add(started.elapsed().as_micros() as u64, Ordering::Relaxed);''')
    return replace_once(src, 'fn main() ->', RUST + '\nfn main() ->')

if __name__ == "__main__":
    root = Path(sys.argv[1]).resolve(strict=True)
    p = root / "components/servo/examples/winit_minimal.rs"
    p.write_text(patch(p.read_text(encoding="utf-8")), encoding="utf-8", newline="\n")
