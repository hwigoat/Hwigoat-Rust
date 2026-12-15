# Hwigoat The Next 1.3.2 · Servo Lab

Developer experiment isolated from the shipping browser. It embeds the actual Servo
0.9.0 library in one experimental viewport, adapting the upstream MPL-licensed
winit example checkout without changing Browser/WebView2 sources. The viewport takes
no arbitrary URL, reads no user profile, and uses a hard-coded data document.
The build fetches upstream dependencies; the fixture itself is offline.

The Windows check must build the example, observe JS confirming CSS layout, and
present a frame. The check does not prove pixel-perfect rendering, process sandboxing,
real-site compatibility, PiP, video, or lower memory. This is **not** an integrated
browser tab, mixed-mode launcher, production release, or safe arbitrary-site renderer.

For a disposable Windows test environment with Servo's supported build prerequisites:
checkout the pinned upstream revision, run `python experiments/servo-lab/prepare.py <upstream-checkout>`,
and in that checkout run `mach fetch` then `cargo build --locked -p servo --example winit_minimal`.
Run the resulting example only in a disposable profile. Restore the upstream example
before re-running the generator. Never use this for untrusted web content.

Next acceptance gate: integrate isolated test viewport lifecycle into an opt-in
browser tab, verify Windows isolation first, then measure matching YouTube/VP9,
PiP/background continuity, and aggregate RAM versus WebView2. Keep WebView2 default.
