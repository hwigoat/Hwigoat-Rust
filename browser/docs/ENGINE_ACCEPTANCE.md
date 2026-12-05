# Engine change acceptance for Hwigoat Rust

The product targets observed in the Obscura work are fast ordinary browsing without address flicker, Chrome-like recent downloads/settings, profile preservation, safe startup/exit updates, and lower RAM without harming active work. The candidate starts only when requested, uses a disposable profile, and is not a replacement for the WebView2 browser yet. A Chromium compatibility layer is not independent proof of speed, security or codec parity.

## A/B evidence before changing the default

- Compare the verified WebView2 build and CEF candidate on the same Windows x64 machine and power setting. Use identical content, tab count (1/5/20), video format/resolution, display, runtime revision record, and temporary profiles. Run at least 3 alternating repetitions and retain raw timings.
- Report browser plus renderer private memory, 60-second idle CPU, startup to first content frame, warm tab and recovered tab p50/p95, and video dropped frames with PiP on/off. Keep warm/app frames distinct from the lab's requestAnimationFrame readiness signal.
- Target at least 20% lower p95 private memory with 20 loaded tabs, no more than 10% slower warm p95 switching, and no worse dropped-frame ratio in the controlled video fixture. Targets are not claims. Publish the label and raw measurements, including what the fixture does not cover.
- Confirm startup/exit, crash recovery, active input/media protection, PiP continuity and exit, downloads, window restore and the user’s actual sites. Use a copied or synthetic profile. Existing user settings, bookmarks and profile directories must not be rewritten during evaluation.

## Security and release

- Require the stock renderer sandbox. Never disable it to make tests pass. The development SDK archive is pinned and verified before extraction; Rust dependency audits and Chromium/CEF security maintenance are separate checks. Do not turn an unpatched CEF SDK into a fixed production runtime.
- Primary GitHub development workflow has no signing key, no release permissions and no auto-update writes. For production, require verified signatures for installer and update manifest; tampered, replayed or downgraded updates must be rejected. Confirm that an in-place upgrade preserves data, and a failed launch restores the last verified installation.
- Do not promote the candidate based on a successful compile or local fixture alone. VP9 playback does not prove PIP window behavior, codec/DRM parity or lower memory.
