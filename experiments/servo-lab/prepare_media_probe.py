"""Verify local synthetic media and extend the guarded Windows lab only."""
from pathlib import Path
import hashlib
import base64
import json
import struct
import subprocess
import sys

from prepare import replace_once

RUST = r'''
fn media_probe_mode() -> bool {
    MODE.load(Ordering::Relaxed) == 1 &&
        std::env::args_os().any(|arg| arg == "--ci-media-capability-probe")
}

fn media_probe_asset(url: &Url) -> Option<(&'static [u8], &'static str)> {
    match url.as_str() {
        "https://hwigoat-test.invalid/media/direct.webm" => Some((include_bytes!("hwigoat-direct.webm"), "video/webm")),
        "https://hwigoat-test.invalid/media/direct.mp4" => Some((include_bytes!("hwigoat-direct.mp4"), "video/mp4")),
        "https://hwigoat-test.invalid/media/init.mp4" => Some((include_bytes!("hwigoat-init.mp4"), "video/mp4")),
        "https://hwigoat-test.invalid/media/segment.mp4" => Some((include_bytes!("hwigoat-segment.mp4"), "video/mp4")),
        "https://hwigoat-test.invalid/media/tone.m4a" => Some((include_bytes!("hwigoat-tone.m4a"), "audio/mp4")),
        _ => None,
    }
}

fn media_probe_range(raw: &str, len: usize) -> Option<(usize, usize)> {
    let rest = raw.strip_prefix("bytes=")?;
    let (a, b) = rest.split_once('-')?;
    if a.is_empty() {
        let suffix = b.parse::<usize>().ok()?;
        if suffix == 0 { return None; }
        return Some((len.saturating_sub(suffix), len - 1));
    }
    let start = a.parse::<usize>().ok()?;
    let end = if b.is_empty() { len - 1 } else { b.parse::<usize>().ok()?.min(len - 1) };
    (start <= end && end < len).then_some((start, end))
}
'''
INTERCEPT = r'''    // A separate, fixed, in-memory media fixture in dedicated test mode. Never add
    // the synthetic origin to the network/transport allowlist.
    if media_probe_mode() && !request.is_for_main_frame && method_ok && no_credentials {
        if let Some((bytes, mime)) = media_probe_asset(&url) {
            let mut response = embedder_traits::WebResourceResponse::new(url.clone());
            let range = request.headers.get("range");
            let (start, end) = if let Some(value) = range {
                let Some(pair) = value.to_str().ok().and_then(|raw| media_probe_range(raw, bytes.len())) else {
                    load.intercept(response).cancel();
                    return;
                };
                response.status_code = 206u16.try_into().unwrap();
                response.status_message = b"Partial Content".to_vec();
                response.headers.insert("content-range", format!("bytes {}-{}/{}", pair.0, pair.1, bytes.len()).parse().unwrap());
                pair
            } else { (0, bytes.len() - 1) };
            response.headers.insert("content-type", mime.parse().unwrap());
            response.headers.insert("accept-ranges", "bytes".parse().unwrap());
            response.headers.insert("content-length", (end-start+1).to_string().parse().unwrap());
            let head = request.method.as_str() == "HEAD";
            let partial = range.is_some();
            let mut intercepted = load.intercept(response);
            if !head { intercepted.send_body_data(bytes[start..=end].to_vec()); }
            intercepted.finish();
            println!("HWIGOAT_MEDIA_PROBE LOCAL_ASSET path={} partial={}", url.path(), partial);
            return;
        }
    }
    if media_probe_mode() && request.is_for_main_frame && document == 8 && method_ok && no_credentials {
        let mut response = embedder_traits::WebResourceResponse::new(url);
        response.headers.insert("content-type", "text/html; charset=utf-8".parse().unwrap());
        response.headers.insert("content-security-policy", "default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; media-src 'self' blob:; connect-src 'self'".parse().unwrap());
        let mut intercepted = load.intercept(response);
        intercepted.send_body_data(include_bytes!("hwigoat-media-probe.html").to_vec());
        intercepted.finish();
        GUARDED.fetch_or(8, Ordering::Relaxed);
        println!("HWIGOAT_MEDIA_PROBE SYNTHETIC_FIXTURE_NO_NETWORK");
        return;
    }
'''

FIXTURE_HASHES = {
    "hwigoat-direct.webm": "52dac62261e142500a8ed1318531df2e2fd67a9ff51472ad9eb4f86eba6b807d",
    "hwigoat-direct.mp4": "878e21a9c0ad88e76dc4d8145327a68918028634ccab3c515220ab8ece882633",
    "hwigoat-fragmented.mp4": "1599b0a6ddfa11b27aa07e0bade3f21517bad859de0832430cc1ea00d52dacf1"
}

def materialize_fixtures(directory):
    fixture = Path(__file__).with_name("synthetic_media_fixtures.json")
    document = json.loads(fixture.read_text(encoding="utf-8"))
    records = document["fixtures"]
    if set(records) != set(FIXTURE_HASHES):
        raise RuntimeError("unexpected synthetic fixture names")
    for name, expected in FIXTURE_HASHES.items():
        record = records[name]
        raw = base64.b64decode(record["base64"], validate=True)
        digest = hashlib.sha256(raw).hexdigest()
        if digest != expected or digest != record["sha256"] or len(raw) != record["bytes"] or not 100 < len(raw) < 2_000_000:
            raise RuntimeError(f"synthetic fixture digest/size failure: {name}")
        stream = record["stream"]
        if stream["codec_type"] != "video" or (stream["width"], stream["height"]) != (160, 96):
            raise RuntimeError(f"unexpected synthetic fixture metadata: {name}")
        (directory / name).write_bytes(raw)
        print(f"HWIGOAT_MEDIA_FIXTURE {name} sha256={digest} bytes={len(raw)}")
    print("HWIGOAT_MEDIA_FIXTURE owned silent video-only data generated and decoded locally; pinned hashes verified")

def split_mp4(source, init, segment):
    data = source.read_bytes()
    offset = 0
    boxes = []
    while offset < len(data):
        if offset + 8 > len(data):
            raise RuntimeError("truncated MP4 header")
        size, kind = struct.unpack_from(">I4s", data, offset)
        if size < 8 or offset + size > len(data):
            raise RuntimeError("unexpected MP4 box length")
        boxes.append((kind, offset))
        offset += size
    marker = next(start for kind, start in boxes if kind == b"moof")
    assert any(kind == b"moov" and start < marker for kind, start in boxes)
    assert any(kind == b"mdat" and start > marker for kind, start in boxes)
    tail = next((start for kind, start in boxes if kind == b"mfra" and start > marker), len(data))
    init.write_bytes(data[:marker])
    segment.write_bytes(data[marker:tail])
    print("HWIGOAT_MEDIA_FIXTURE init/media MP4 boundaries verified")

def materialize_tone(directory):
    """An owned diagnostic sine tone, no external media or recording."""
    import imageio_ffmpeg
    target = directory / "hwigoat-tone.m4a"
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-v", "error", "-nostdin",
                    "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=44100:duration=18",
                    "-c:a", "aac", "-b:a", "96k", "-vn", "-movflags", "+faststart",
                    "-y", str(target)], check=True, timeout=90)
    data = target.read_bytes()
    if not 1000 < len(data) < 500_000 or b"ftyp" not in data[:32] or b"mp4a" not in data:
        raise RuntimeError("Generated AAC fixture did not pass format and size guard")
    print(f"HWIGOAT_MEDIA_FIXTURE diagnostic AAC sha256={hashlib.sha256(data).hexdigest()} bytes={len(data)}")


def prepare(root):
    directory = root / "components/servo/examples"
    source = directory / "winit_minimal.rs"
    materialize_fixtures(directory)
    materialize_tone(directory)
    fragmented = directory / "hwigoat-fragmented.mp4"
    split_mp4(fragmented, directory / "hwigoat-init.mp4", directory / "hwigoat-segment.mp4")
    def avc_codec(path):
        data = path.read_bytes()
        i = data.index(b"avcC")
        assert data[i+4] == 1
        return "avc1." + data[i+5:i+8].hex().upper()
    codec = avc_codec(directory / "hwigoat-init.mp4")
    assert codec == avc_codec(directory / "hwigoat-direct.mp4")
    print(f"HWIGOAT_MEDIA_FIXTURE actual_h264_codec={codec}")
    html = Path(__file__).with_name("media_probe.html").read_text(encoding="utf-8")
    (directory / "hwigoat-media-probe.html").write_text(html.replace("__HWIGOAT_AVC_CODEC__", codec), encoding="utf-8", newline="\n")
    src = source.read_text(encoding="utf-8")
    src = replace_once(src, "fn main() ->", RUST + "\nfn main() ->")
    src = replace_once(src, "    let proxy = event_loop.create_proxy();", """    if media_probe_mode() {
        println!("HWIGOAT_MEDIA_PROBE FEATURE_GSTREAMER={}", cfg!(feature = "media-gstreamer"));
        #[cfg(feature = "media-gstreamer")]
        {
            let (major, minor, micro, nano) = gstreamer::version();
            println!("HWIGOAT_MEDIA_PROBE RUNTIME_GSTREAMER={major}.{minor}.{micro}.{nano}");
        }
    }
    let proxy = event_loop.create_proxy();""")
    src = replace_once(src, "    if request.is_for_main_frame && document == 8 && method_ok && no_credentials {",
                       INTERCEPT + "    if request.is_for_main_frame && document == 8 && method_ok && no_credentials {")
    # Read the flags and result in one evaluation. Pinned Servo invokes callbacks
    # while holding its JavaScript evaluator RefCell mutable borrow; nested
    # evaluate_javascript would panic before the screenshot request.
    src = replace_once(src, "                            return (isSecureContext ? 1 : 0)",
                       "                            const flags = (isSecureContext ? 1 : 0)")
    src = replace_once(src, "                                | (document.head && document.head.children.length > 0 ? 2048 : 0);",
        """                                | (document.head && document.head.children.length > 0 ? 2048 : 0)
                                | (document.getElementById('hwigoat-media-result') ? 4096 : 0);
                            const marker = location.hostname === 'hwigoat-test.invalid'
                                ? document.getElementById('hwigoat-media-result') : null;
                            return marker ? [flags, marker.textContent || ''] : flags;""")
    src = replace_once(src, """                            let flags = match result {
                                Ok(embedder_traits::JSValue::Number(n)) => n as i32,
                                _ => -1,
                            };""", """                            let (flags, media_result) = match result {
                                Ok(embedder_traits::JSValue::Number(n)) => (n as i32, None),
                                Ok(embedder_traits::JSValue::Array(values)) => match values.as_slice() {
                                    [embedder_traits::JSValue::Number(n), embedder_traits::JSValue::String(text)]
                                        if !text.is_empty() && text.len() <= 4096 => (*n as i32, Some(text.clone())),
                                    _ => (-1, None),
                                },
                                _ => (-1, None),
                            };""")
    src = replace_once(src, "                                && (bit != 8 || flags & 128 != 0)",
        """                                && (bit != 8 || flags & 128 != 0)
                                && (bit != 8 || !media_probe_mode() || flags & 4096 != 0 && media_result.is_some())""")
    src = replace_once(src, "                            let ready = wake.clone();",
        """                            if bit == 8 && media_probe_mode() {
                                if let Some(text) = media_result {
                                    println!("HWIGOAT_MEDIA_PROBE RESULT {text}");
                                }
                            }
                            let ready = wake.clone();""")
    source.write_text(src, encoding="utf-8", newline="\n")

if __name__ == "__main__":
    prepare(Path(sys.argv[1]).resolve(strict=True))
