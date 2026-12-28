"""Isolated pinned Windows media ownership A/B and native handoff instrumentation.

The patched upstream files only exist inside the disposable CI checkout. All six
arms run the same optimized executable, identical fixtures and network deny.
The baseline retains the mapped decoder frame as in pinned Servo. The candidate
variants release the original decoded map either immediately after deep copy or
at the end of the render handoff; independently, the COW snapshot arm shares
immutable frame pixels until mutation. Texture ownership and clock policy are unchanged.
"""
from pathlib import Path
import sys
import hashlib

def replace_once(src,old,new):
    if src.count(old)!=1:
        raise RuntimeError("Pinned source anchor not unique: "+old[:80])
    return src.replace(old,new,1)

def change(path,transforms):
    src=path.read_text(encoding="utf-8")
    digest=hashlib.sha256(src.encode()).hexdigest()
    for old,new in transforms:
        src=replace_once(src,old,new)
    path.write_text(src,encoding="utf-8",newline="\n")
    print(f"HWIGOAT_MEDIA_OWNERSHIP_PATCH {path.name} before={digest} after={hashlib.sha256(src.encode()).hexdigest()}")

guard = '''fn hwigoat_ci_media_probe() -> bool {
    static ACTIVE: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
    *ACTIVE.get_or_init(|| {
        ["GITHUB_ACTIONS", "HWIGOAT_CI_ACTIVE_GUARD", "HWIGOAT_CI_TOTAL_EGRESS_DENY"]
            .iter().zip(["true", "1", "1"])
            .all(|(key, expected)| std::env::var(key).is_ok_and(|v| v == expected))
            && std::env::var("HWIGOAT_CI_RAW_BACKING_RELEASE")
                .is_ok_and(|v| matches!(v.as_str(), "0" | "1" | "2" | "3" | "4" | "5"))
    })
}

'''
root=Path(sys.argv[1]).resolve(strict=True)
video=root/"components/media/player/video.rs"
change(video,[
    ("_buffer: Arc<dyn Buffer>,","_buffer: Option<Arc<dyn Buffer>>,"),
    ("_buffer: buffer,","_buffer: Some(buffer),"),
    ("    pub fn get_width(&self)",'''    /// Packed raw pixels already own their storage. No mapped decoder backing
    /// is needed once a deep copy has completed.
    pub fn from_owned_raw(width: i32, height: i32, data: Arc<Vec<u8>>) -> Self {
        Self {
            width,
            height,
            data: VideoFrameData::Raw(data),
            _buffer: None,
        }
    }

    /// Detach only a raw frame's mapped backing; its deep-copied pixels
    /// remain owned by this frame and clones. The caller controls when the
    /// detached reference dies. Texture frames must keep their backing.
    pub fn take_raw_backing(&mut self) -> Option<Arc<dyn Buffer>> {
        if matches!(&self.data, VideoFrameData::Raw(_)) {
            self._buffer.take()
        } else {
            None
        }
    }

    pub fn get_width(&self)''')
])
render=root/"components/media/backends/gstreamer/render.rs"
change(render,[
    ("#[derive(MallocSizeOf)]\npub struct GStreamerRender",guard+'''fn hwigoat_release_raw_backing() -> bool {
    static RELEASE: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
    *RELEASE.get_or_init(|| {
        let active = hwigoat_ci_media_probe();
        let mode = std::env::var("HWIGOAT_CI_RAW_BACKING_RELEASE").unwrap_or_default();
        let release = cfg!(target_os = "windows") && active
            && matches!(mode.as_str(), "1" | "4");
        if active {
            println!("HWIGOAT_MEDIA_RAW_BACKING_MODE={mode} immediate={release}");
        }
        release
    })
}

fn make_raw_frame(
    width: i32,
    height: i32,
    backing: GStreamerBuffer,
    release_backing: bool,
) -> Option<VideoFrame> {
    if release_backing {
        let VideoFrameData::Raw(data) = backing.to_vec()? else {
            return None;
        };
        // to_vec returns a deep copy of map rows (packed BGRA). Dropping
        // this temporary immediately releases the map and decoder buffer.
        drop(backing);
        Some(VideoFrame::from_owned_raw(width, height, data))
    } else {
        VideoFrame::new(width, height, Arc::new(backing))
    }
}

#[derive(MallocSizeOf)]
pub struct GStreamerRender'''),
    ('''            VideoFrame::new(
                info.width() as i32,
                info.height() as i32,
                Arc::new(GStreamerBuffer {
                    frame,
                    stride,
                    row_bytes,
                }),
            )''','''            make_raw_frame(
                info.width() as i32,
                info.height() as i32,
                GStreamerBuffer {
                    frame,
                    stride,
                    row_bytes,
                },
                hwigoat_release_raw_backing(),
            )'''),
    ("    // VideoToolbox aligns rows",'''    #[test]
    fn raw_owned_rows_match_and_release_map() {
        gstreamer::init().unwrap();
        // Both tight and padded rows must be byte-identical after releasing
        // the source sample and map. Clone must preserve copy lifetime.
        for stride in [3416usize, 3424] {
            let get = |release_backing| {
                let source = sample(854, 4, stride);
                let info = gstreamer_video::VideoInfo::from_caps(source.caps().unwrap()).unwrap();
                let frame = gstreamer_video::VideoFrame::from_buffer_readable(
                    source.buffer_owned().unwrap(), &info,
                ).unwrap();
                drop(source);
                make_raw_frame(854, 4, GStreamerBuffer {
                    frame, stride, row_bytes: 3416,
                }, release_backing).unwrap()
            };
            let baseline = get(false);
            let mut deferred = get(false);
            let backing = deferred.take_raw_backing().expect("mapped raw backing");
            let deferred_clone = deferred.clone();
            assert!(deferred.take_raw_backing().is_none());
            drop(backing);
            assert_eq!(deferred_clone.get_data().as_slice(), baseline.get_data().as_slice());
            let candidate = get(true);
            let candidate_clone = candidate.clone();
            drop(candidate);
            assert_eq!(candidate_clone.get_data().as_slice(), baseline.get_data().as_slice());
            assert_eq!(candidate_clone.get_data().len(), 3416 * 4);
            for (y, row) in candidate_clone.get_data().chunks_exact(3416).enumerate() {
                assert!(row.iter().all(|byte| *byte == y as u8 + 1));
            }
        }
    }

    // VideoToolbox aligns rows''')
])
player=root/"components/media/backends/gstreamer/player.rs"
change(player,[
    ("const DEFAULT_MUTED: bool",guard+"const DEFAULT_MUTED: bool"),
    ('''                let weak_video_renderer = Arc::downgrade(&video_renderer);

                move |sample: gstreamer::Sample| {
                    let Some(frame) = render.lock().unwrap().get_frame_from_sample(sample) else {''',
     '''                let weak_video_renderer = Arc::downgrade(&video_renderer);
                static NEXT_PROBE_ID: std::sync::atomic::AtomicU64 =
                    std::sync::atomic::AtomicU64::new(0);
                let probe_id = NEXT_PROBE_ID.fetch_add(1, Ordering::Relaxed);
                let probe = hwigoat_ci_media_probe();
                let deferred = probe && cfg!(target_os = "windows") &&
                    std::env::var("HWIGOAT_CI_RAW_BACKING_RELEASE")
                        .is_ok_and(|v| matches!(v.as_str(), "2" | "5"));

                move |sample: gstreamer::Sample| {
                    let probe_start = probe.then(time::Instant::now);
                    let pts = if probe {
                        sample.buffer().and_then(|b| b.pts()).map(|t| t.nseconds())
                    } else { None };
                    let Some(mut frame) = render.lock().unwrap().get_frame_from_sample(sample) else {'''),
    ('''                    match weak_video_renderer.upgrade() {
                        Some(video_renderer) => {
                            video_renderer.lock().unwrap().render(frame);''',
     '''                    let converted_us = probe_start.map(|t| t.elapsed().as_micros());
                    let dims = if probe { Some((frame.get_width(), frame.get_height())) } else { None };
                    let backing = if deferred { frame.take_raw_backing() } else { None };
                    let detached = backing.is_some();
                    match weak_video_renderer.upgrade() {
                        Some(video_renderer) => {
                            video_renderer.lock().unwrap().render(frame);'''),
    ('''                    let _ = notify!(observer, PlayerEvent::VideoFrameUpdated);
                    Ok(gstreamer::FlowSuccess::Ok)''',
     '''                    let release_start = probe.then(time::Instant::now);
                    drop(backing);
                    let release_us = release_start.map(|t| t.elapsed().as_micros()).unwrap_or(0);
                    if let (Some(t), Some(pts), Some((width, height)), Some(convert_us)) =
                        (probe_start, pts, dims, converted_us)
                    {
                        let wall_ms = time::SystemTime::now()
                            .duration_since(time::UNIX_EPOCH).unwrap_or_default().as_millis();
                        println!("HWIGOAT_GST_HANDOFF player={probe_id} wall_ms={wall_ms} pts_ns={pts} width={width} height={height} convert_us={convert_us} total_us={} detached={detached} release_us={release_us}", t.elapsed().as_micros());
                    }
                    let _ = notify!(observer, PlayerEvent::VideoFrameUpdated);
                    Ok(gstreamer::FlowSuccess::Ok)''')
])
render2=root/"components/script/dom/html/embedded_content/media_elements/media_frame_renderer.rs"
change(render2,[
    ("#[derive(MallocSizeOf, PartialEq)]",guard+"#[derive(MallocSizeOf, PartialEq)]"),
    ("        let descriptor = ImageDescriptor::new(",'''        let probe = hwigoat_ci_media_probe();
        let probe_dims = if probe { Some((frame.get_width(), frame.get_height())) } else { None };
        let descriptor = ImageDescriptor::new('''),
    ('''        self.paint_api
            .update_images(self.webview_id.into(), updates);
    }
}''',
     '''        self.paint_api
            .update_images(self.webview_id.into(), updates);
        if let Some((width, height)) = probe_dims {
            let wall_ms = std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH).unwrap_or_default().as_millis();
            println!("HWIGOAT_WR_SUBMIT wall_ms={wall_ms} width={width} height={height}");
        }
    }
}''')
])
video_element=root/"components/script/dom/html/embedded_content/htmlvideoelement.rs"
change(video_element,[
    ("use crate::dom::bindings::cell::AtomicSafeBorrowMut;",guard+'''fn hwigoat_cow_video_snapshot() -> bool {
    static SHARE: std::sync::OnceLock<bool> = std::sync::OnceLock::new();
    *SHARE.get_or_init(|| {
        let mode = std::env::var("HWIGOAT_CI_RAW_BACKING_RELEASE").unwrap_or_default();
        let share = cfg!(target_os = "windows") && hwigoat_ci_media_probe()
            && matches!(mode.as_str(), "3" | "4" | "5");
        if hwigoat_ci_media_probe() {
            println!("HWIGOAT_COW_VIDEO_SNAPSHOT={share}");
        }
        share
    })
}

use crate::dom::bindings::cell::AtomicSafeBorrowMut;'''),
    ('''                    Some(Snapshot::from_vec(
                        size.cast(),
                        SnapshotPixelFormat::BGRA,
                        alpha_mode,
                        frame.get_data().to_vec(),
                    ))''',
     '''                    let data = frame.get_data();
                    // This is immutable VideoFrameData::Raw. Snapshot's shared
                    // variant clones only on mutation; its pixel format, alpha,
                    // dimensions and origin-clean checks are unchanged.
                    if hwigoat_cow_video_snapshot() {
                        Some(Snapshot::from_arc_vec(
                            size.cast(), SnapshotPixelFormat::BGRA, alpha_mode,
                            data, ..
                        ))
                    } else {
                        Some(Snapshot::from_vec(
                            size.cast(), SnapshotPixelFormat::BGRA, alpha_mode,
                            data.to_vec(),
                        ))
                    }''')
])
pixel_snapshot=root/"components/pixels/snapshot.rs"
change(pixel_snapshot,[
    ("impl SharedSnapshot {",'''#[cfg(test)]
mod hwigoat_video_snapshot_tests {
    use super::*;

    #[test]
    fn cow_video_snapshot_preserves_pixels_and_isolation() {
        let original = Arc::new(vec![10u8, 20, 30, 255, 70, 80, 90, 128]);
        let size = Size2D::new(2, 1);
        let alpha = SnapshotAlphaMode::Transparent { premultiplied: false };
        let mut eager = Snapshot::from_vec(size, SnapshotPixelFormat::BGRA, alpha, original.to_vec());
        let mut cow = Snapshot::from_arc_vec(size, SnapshotPixelFormat::BGRA, alpha, original.clone(), ..);
        assert_eq!(cow.as_raw_bytes().as_ptr(), original.as_ptr());
        assert_eq!(cow.as_raw_bytes(), eager.as_raw_bytes());
        let target_alpha = SnapshotAlphaMode::Transparent { premultiplied: true };
        eager.transform(target_alpha, SnapshotPixelFormat::RGBA);
        cow.transform(target_alpha, SnapshotPixelFormat::RGBA);
        assert_eq!(cow.as_raw_bytes(), eager.as_raw_bytes());
        assert_eq!(original.as_slice(), &[10u8, 20, 30, 255, 70, 80, 90, 128]);
        assert_ne!(cow.as_raw_bytes().as_ptr(), original.as_ptr());
    }
}

impl SharedSnapshot {''')
])
