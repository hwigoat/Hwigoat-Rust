# Windows performance acceptance

## Verified synthetic receipt

[Windows run 47727780512, candidate 6fe6ae6](https://github.com/hwigoat/Hwigoat-Rust/actions/runs/47727780512/job/146333478382) compared public 1.2.4 RC and the same-run CEF build on one Windows runner, with identical loopback pages and three completed trials per browser and tab count.

| Resident tabs | 1.2.4 private commit | CEF private commit | Change | Warm switching, RC → CEF |
| --- | ---: | ---: | ---: | --- |
| 1 | 125.5 MiB | 158.7 MiB | +26.4% | Not measured |
| 5 | 242.6 MiB | 265.8 MiB | +9.6% | 77 → 32 ms |
| 20 | 630.3 MiB | 628.1 MiB | −0.3% | 77 → 32 ms |

Memory is process-tree **private committed bytes**, not physical RAM. The older [b68fc23 run](https://github.com/hwigoat/Hwigoat-Rust/actions/runs/47668641070/job/146147022677) reported −8.6% at 20 tabs; the reduction is not stable across the recorded runs. Neither run isolates a source change as the cause. Startup 788 → 399 ms was direct launch to first visible loopback-page paint, not a measurement of the installed shortcut to fully ready chrome. The Windows result does not establish real-site or media RAM, CPU, power or audio behavior.

## Installed desktop trial

Use the exact installed shortcut on the same Windows machine with otherwise idle disposable profiles and matching settings. Keep the established browser sandbox and normal audio output enabled. Record the version and SHA, Windows build, GPU and driver, display settings, whether the cache was cold or warm, and the test workload. Use the same non-personal test URLs in the same order in both browsers. Either use an approved test site whose addresses survive ordinary session restore, or explicitly document why the restored session differs; the current CEF profile excludes ordinary loopback addresses from durable session restore. Do not substitute a fixture-only launch command.

1. Save 20 tabs with the same selected tab. On launch, time existing shortcut invocation, usable chrome (address input and tab strip respond), and first visible page separately. Before visiting any other tab, after a fixed settling period sample the complete verified browser process tree six times. Report visible tabs, how many pages actually loaded if observed, total private commit and summed private working set separately. Do not use a single process row or include another running browser.
2. Visit all 20 tabs using the normal UI and verify each page became usable. Return to the same selected tab, repeat the identical settling period and sample again. Distinguish **restored but unvisited** from **visited/resident**. Report medians over at least three paired trials per phase and retain per-trial samples; alternate browser order. Mark inaccessible, cross-account or churn-contaminated process samples invalid, not zero.
3. On matching media runs, verify foreground audible output, continuous playback across tab switch and minimization, and the same codec/resolution. Sample private commit, private working set, GPU memory and dropped frames separately where available. If sound stops or the codec differs, report the difference instead of claiming a fair RAM gain. Use [desktop audio acceptance](windows-desktop-acceptance.md) for detailed playback checks.
4. Do not describe fixture-only pressure release as production memory saving. Test any future reclaim policy against audio, PiP, downloads, and other active work before enabling it by default.
