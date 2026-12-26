# Servo native media capability — isolated verification, no release

## Baseline (no media backend)
[Windows run 51865248419 / job 160349335783](https://github.com/hwigoat/Hwigoat-Rust/actions/runs/51865248419/job/160349335783), source `9f3bd960272fd1bd0f22a4847d1eb27bc6cc8f1e`.
Pinned Servo embedding variant omitted media-gstreamer and selected DummyBackend. The synthetic local VP8 WebM and H.264 MP4 direct-video probes failed: empty canPlayType, play rejected, no loaded data, dimensions or advancing clock, no decoded-frame evidence. MediaSource and SourceBuffer not present. The assay itself completed and returned the negative result; CI green does not mean video played.

## GStreamer-enabled comparison
[Windows run 51871991551 / job 160371145629](https://github.com/hwigoat/Hwigoat-Rust/actions/runs/51871991551/job/160371145629), source `4927b7c7a351d4e04077e60685d92a5821689df1`.
Pinned upstream GStreamer development/runtime packages 1.22.8; linked runtime reported 1.22.8.0, feature=true. Curated 50 runtime DLLs and 36 plugins, per-file SHA-256 manifest, isolated plugin paths/registry. Synthetic fixture only; no real website traffic. Native ANGLE build and strict presentation gate passed.

| Direct-video result | VP8 WebM | H.264 MP4 |
| --- | --- | --- |
| canPlayType | probably | probably |
| play promise resolved / loadeddata | true / true | true / true |
| decoded dimensions | 160×96 | 160×96 |
| advancing media clock (seconds at sample) | 0.5085908 | 0.5014715 |
| varied decoded canvas pixels | true | true |
| decodedFramesAndClock | true | true |
| media error | 0 | 0 |

Frame-callback and quality-frame counters were zero. Evidence is independently sampled changing decoded canvas pixels and advancing media time, not hardware acceleration, sustained FPS, audio or playback quality. Native synthetic presentation: 1024×656, 833 colors, PRESENTED callback. Evidence archive SHA-256 `271d05394695f9dad1773a240b937bb085a70337c7e0b957dc95e08680498c29` (not a distributable browser).

MSE remained unavailable: MediaSource=false, SourceBuffer=false, isTypeSupported=false. No source open, init/media append, buffer or MSE playback. Direct media is now demonstrated in this isolated variant, not equivalent to adaptive streaming or YouTube support. No actual YouTube, Naver search fully presented, audio output, long-run performance, sandboxed production packaging, or equal-playback RAM comparison is established.

## Decision
Keep WebView2 as the shipping default. Servo remains a separate developer lab. Do not compare idle/no-video baseline memory to actively decoding WebView2. Before any public beta engine change, validate equivalent real-world media/site functionality, separate profile and appropriate process isolation, and repeat exact candidate QA. No release, production feed, owner linkage, or user-device configuration change occurred.
