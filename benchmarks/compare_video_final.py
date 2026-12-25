"""Windows video comparison. Never score a paused, failed or mismatched stream."""
import argparse
from contextlib import contextmanager
import hashlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import os
from pathlib import Path
import queue
import re
import secrets
import statistics
import subprocess
import threading
import time

from compare import MIB, Windows, descendants, prepare_profile, sha
from compare_chrome import BASELINE_EXE
from video_evidence import annotate, proof, profile

LANES = ("1.2.6", "cef-html-default", "cef-native-option", "1.2.5C")
CODECS = {"vp9": ("video/webm", ["-c:v", "libvpx-vp9", "-deadline", "realtime",
                                 "-cpu-used", "6", "-row-mt", "1", "-f", "webm"]),
          "h264": ("video/mp4", ["-c:v", "libx264", "-preset", "veryfast",
                                 "-movflags", "+faststart", "-f", "mp4"])}
PAGE = b"""<!doctype html><meta charset="utf-8"><title>Controlled video playback</title>
<style>*{margin:0}body{background:#111}video{width:100vw;height:100vh;object-fit:contain}</style>
<video muted autoplay playsinline preload="auto"></video><script>
const v=document.querySelector("video"), id=crypto.randomUUID();
function report(data){
 fetch(location.pathname+"/sample",{method:"POST",body:JSON.stringify({id,...data}),
 cache:"no-store"}).catch(()=>{});
}
const caps={};
for(const [k,type] of Object.entries({avc:'video/mp4; codecs="avc1.64001f"',
 avcBaseline:'video/mp4; codecs="avc1.42E01E"',vp9:'video/webm; codecs="vp9"'}))
 caps[k]=[v.canPlayType(type),!!window.MediaSource?.isTypeSupported(type)];
let last=-1000;
function frame(t,f){
 if(t-last>=230){
  last=t;
  const q=v.getVideoPlaybackQuality();
  report({caps, current:v.currentTime, media:f.mediaTime, frames:f.presentedFrames, total:q.totalVideoFrames,
   dropped:q.droppedVideoFrames, width:v.videoWidth, height:v.videoHeight,
   rate:v.playbackRate, live:!v.paused&&!v.ended&&!document.hidden&&v.readyState>=2});
 }
 v.requestVideoFrameCallback(frame);
}
v.onerror=()=>report({caps,error:"MediaError "+v.error?.code+" "+v.error?.message});
v.muted=true;
v.requestVideoFrameCallback(frame);
v.src=location.pathname+"/stream";
v.play().catch(e=>report({caps,error:e.name+" "+e.message}));
</script>"""


def encode(path, codec):
    import imageio_ffmpeg as ff
    executable = ff.get_ffmpeg_exe()
    subprocess.run([executable, "-v", "error", "-nostdin", "-f", "lavfi", "-i",
                    "testsrc2=size=1280x720:rate=30:duration=30", "-an", "-pix_fmt",
                    "yuv420p", "-b:v", "2500k", "-g", "60", *CODECS[codec][1], str(path)],
                   check=True, timeout=180)
    return path.read_bytes()


def byte_range(header, size):
    if header is None:
        return 0, size - 1
    m = re.fullmatch(r"bytes=(\d*)-(\d*)", header)
    if not m or not any(m.groups()):
        raise ValueError("invalid range")
    left, right = m.groups()
    start = int(left) if left else max(0, size - int(right))
    end = min(int(right), size - 1) if left and right else size - 1
    if start > end:
        raise ValueError("unsatisfiable range")
    return start, end


@contextmanager
def serve(data, codec, *, page=None, with_quiet=False):
    player = PAGE if page is None else page
    prefix = "/" + secrets.token_hex(16)
    events = queue.Queue()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_):
            pass

        def do_GET(self):
            if self.path == prefix:
                body, mime, partial = player, "text/html", False
            elif with_quiet and self.path == prefix + "/quiet":
                body, mime, partial = b"<!doctype html><title>Quiet tab</title><style>html{background:#447788}</style><p>Quiet fixture</p>", "text/html", False
                events.put({"quiet": True, "wall": time.monotonic()})
            elif self.path == prefix + "/stream":
                body, mime, partial = data, CODECS[codec][0], "Range" in self.headers
            else:
                self.send_error(404)
                return
            try:
                lo, hi = byte_range(self.headers.get("Range") if partial else None, len(body))
            except ValueError:
                self.send_error(416)
                return
            self.send_response(206 if partial else 200)
            if partial:
                self.send_header("Content-Range", f"bytes {lo}-{hi}/{len(body)}")
            self.send_header("Content-Type", mime)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(hi - lo + 1))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            try:
                self.wfile.write(memoryview(body)[lo:hi+1])
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass

        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            if self.path != prefix + "/sample" or not 0 < length <= 4096:
                self.send_error(400)
                return
            event = json.loads(self.rfile.read(length))
            events.put(dict(event, wall=time.monotonic()))
            self.send_response(204)
            self.end_headers()

    with ThreadingHTTPServer(("127.0.0.1", 0), Handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            yield f"http://127.0.0.1:{server.server_port}{prefix}", events
        finally:
            server.shutdown()
            thread.join()


def validate(row):
    samples = row["samples"]
    if len(samples) != 6:
        raise ValueError("missing video samples")
    proof(row)
    previous = None
    birth = {}
    for s in samples:
        if (s["live"] is not True or s["rate"] != 1 or
                (s["width"], s["height"]) != (1280, 720) or
                not math.isfinite(s["media"]) or not math.isfinite(s["wall"]) or
                not 3 <= s["media"] < 30 or s["frames"] <= 0 or s["total"] < s["frames"] or
                not 0 <= s["dropped"] < s["total"]):
            raise ValueError("video was not playing at 720p30")
        if previous:
            elapsed = s["wall"] - previous["wall"]
            advance = s["media"] - previous["media"]
            if (s["id"] != previous["id"] or not 0.85 <= elapsed <= 1.8 or
                    not 0.85 <= advance / elapsed <= 1.15 or
                    s["frames"] <= previous["frames"] or s["total"] <= previous["total"] or
                    s["dropped"] < previous["dropped"]):
                raise ValueError("document changed, playback stalled or frame counters invalid")
        previous = s
        tree = {p["pid"]: (p["parent"], p["image"]) for p in s["processes"]}
        times = {p["pid"]: p["created_filetime_100ns"] for p in s["processes"]}
        for pid, stamp in times.items():
            if birth.setdefault(pid, stamp) != stamp:
                raise ValueError("PID reused during video measurement")
        root = row["pid"]
        child = "hwigoatrustcef.exe" if row["lane"].startswith("cef-") else "msedgewebview2.exe"
        if (len(tree) != len(s["processes"]) or set(tree) != descendants(tree, root, lambda pid, _: times[pid]) or
                not any(pid != root and image == child for pid, (_, image) in tree.items()) or
                any(p["private_bytes"] <= 0 or p["working_set"] <= 0 for p in s["processes"]) or
                sum(p["private_bytes"] for p in s["processes"]) != s["private_bytes"]):
            raise ValueError("process tree did not reconcile")
    first, last = samples[0], samples[-1]
    fps = (last["frames"] - first["frames"]) / (last["wall"] - first["wall"])
    if not 28.5 <= fps <= 31.5 or last["dropped"] != first["dropped"]:
        raise ValueError(f"unstable playback: {fps:.2f} presented fps or dropped frames")
    return fps


def verify_history_panel(app, hwnd, expected, *, action="visible"):
    """Check or invoke only controls owned by the isolated trial host."""
    script = r'''
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
$h = [IntPtr]::new([long]$env:HWIGOAT_UIA_HWND)
$root = [System.Windows.Automation.AutomationElement]::FromHandle($h)
$c = [System.Windows.Automation.PropertyCondition]::new(
    [System.Windows.Automation.AutomationElement]::NameProperty, [string]$env:HWIGOAT_UIA_EXPECTED)
$matches = $root.FindAll([System.Windows.Automation.TreeScope]::Descendants, $c)
foreach ($m in $matches) {
    if (!$m.Current.IsOffscreen) {
        if ($env:HWIGOAT_UIA_ACTION -eq 'hidden') { exit 1 }
        if ($env:HWIGOAT_UIA_ACTION -eq 'invoke') {
            $pattern=$m.GetCurrentPattern([System.Windows.Automation.InvokePattern]::Pattern)
            $pattern.Invoke()
        }
        exit 0
    }
}
if ($env:HWIGOAT_UIA_ACTION -eq 'hidden') { exit 0 }
exit 1
'''
    until = time.monotonic()+15
    while time.monotonic()<until and app.poll() is None:
        result = subprocess.run(["powershell.exe","-NoProfile","-NonInteractive","-Command",
                                 script],capture_output=True,timeout=8,creationflags=subprocess.CREATE_NO_WINDOW,
                                env=dict(os.environ,HWIGOAT_UIA_HWND=str(hwnd),HWIGOAT_UIA_EXPECTED=expected,
                                         HWIGOAT_UIA_ACTION=action))
        if result.returncode == 0:
            return
        time.sleep(.25)
    raise RuntimeError(f"UI Automation could not confirm {action} for owned history control")


def owned_browser_windows(win, process):
    import ctypes as C
    from ctypes import wintypes as W
    from compare import bind
    user=C.WinDLL("user32")
    title=bind(user,"GetWindowTextW",C.c_int,W.HWND,W.LPWSTR,C.c_int)
    owner=bind(user,"GetWindow",W.HWND,W.HWND,W.UINT)
    result=[]
    @win.callback
    def visit(hwnd,_):
        pid=W.DWORD()
        win.pid(hwnd,C.byref(pid))
        if pid.value==process.pid and win.visible(hwnd) and not owner(hwnd,4):
            buf=C.create_unicode_buffer(256)
            title(hwnd,buf,len(buf))
            if buf.value=="Hwigoat The Next":result.append(hwnd)
        return True
    win.enum(visit,0)
    return result


def switch_tab(win,hwnd,key):
    assert win.foreground()==hwnd
    win.keys((0x11,0,0))
    try:
        time.sleep(.12)
        win.keys((key,0,1))
        time.sleep(.16)
        win.keys((key,0,3))
        time.sleep(.06)
    finally:
        win.keys((0x11,0,2))


def prove_multi_tab_return(win,hwnd,events,previous):
    # Use the exact native accelerator path, not a hidden test hook.
    import ctypes as C
    from ctypes import wintypes as W
    from compare import bind
    switch_tab(win,hwnd,0x22)
    until=time.monotonic()+12
    while time.monotonic()<until:
        if win.get_color(hwnd)==(0x44,0x77,0x88):break
        time.sleep(.1)
    else:raise RuntimeError("Second tab's quiet fixture is not visibly selected")
    user=C.WinDLL("user32")
    cursor=bind(user,"SetCursorPos",W.BOOL,C.c_int,C.c_int)
    mouse=bind(user,"mouse_event",None,W.DWORD,W.DWORD,W.DWORD,W.DWORD,C.c_size_t)
    r=W.RECT()
    assert win.rect(hwnd,C.byref(r))
    assert cursor(r.left+(r.right-r.left)//2,r.top+(r.bottom-r.top)//2)
    mouse(2,0,0,0,0);mouse(4,0,0,0,0)
    time.sleep(.2)
    since=time.monotonic()
    switch_tab(win,hwnd,0x21)
    until=time.monotonic()+12
    while time.monotonic()<until:
        try:s=events.get(timeout=.5)
        except queue.Empty:continue
        if (s.get("wall",0)>=since and s.get("id")==previous["id"] and s.get("live") is True
                and s.get("media",0)>previous["media"] and s.get("frames",0)>previous["frames"]):
            return s
    raise RuntimeError("Original video did not continue in the same document after tab switch")


def trial(win, exe, directory, url, events, row, *, profile_dir=None, warm_history=False, window_count=1):
    lane = row["lane"]
    cef = lane.startswith("cef-")
    engine = "cef" if cef else "webview2"
    if profile_dir is None:
        prepare_profile(directory, engine, url)
    else:
        profile = directory / profile_dir / "session.json"
        profile.parent.mkdir(parents=True)
        data={"windows": [{"active": 0, "tabs": [{"title": "Loopback video", "url": url+"/quiet" if warm_history else url}]}],
              "auto_update": False, "auto_release": False, "future_glass": False}
        if warm_history:
            data["history"]=[{"title":f"History retained row {i:03d}", "url":f"https://example.invalid/history/{i}"} for i in range(500)]
            data["history"][0]["url"]=url
        if window_count>1:
            assert warm_history and window_count<=12
            data["windows"]=[{"active":0,"tabs":[
                {"title":"Quiet fixture","url":url+"/quiet"},
                {"title":"Other quiet tab","url":url+"/quiet"},
            ]} for _ in range(window_count)]
            group=lambda label,n: [{"title":f"{label} {i:03d} "+"t"*60,
                "url":f"https://example.invalid/{label}/{i:03d}/"+"p"*150} for i in range(n)]
            data["history"]=group("History retained row",500)
            data["history"][0]={"title":"History retained row 000","url":url}
            data["bookmarks"]=group("bookmark",500)
            data["shortcuts"]=group("shortcut",32)
        profile.write_text(json.dumps(data), encoding="utf-8")
    trace = directory / "ui.log"
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("HWIGOAT_")}
    env["LOCALAPPDATA"] = str(directory)
    if cef:
        env["HWIGOAT_CHROME_DIAGNOSTICS"] = str(trace)
    if lane == "cef-native-option":
        env["HWIGOAT_DEV_NATIVE_CHROME"] = "1"
    with (directory / "browser.log").open("wb") as log:
        app = subprocess.Popen([str(exe)] + (["--url=" + url] if cef else []),
                               env=env, cwd=exe.parent, stdout=log, stderr=log)
        row["pid"] = app.pid
        hwnd = None
        try:
            hwnd = win.get_window(app)
            if window_count>1:
                until=time.monotonic()+25
                while time.monotonic()<until:
                    handles=owned_browser_windows(win,app)
                    if len(handles)==window_count:break
                    if app.poll() is not None:raise RuntimeError("Multiwindow browser exited")
                    time.sleep(.25)
                else:raise RuntimeError(f"Expected {window_count} owned native browser windows, got {len(handles)}")
                hwnd=handles[0]
                row["native_window_count"]=len(handles)
            win.focus(hwnd, app)
            if warm_history:
                until=time.monotonic()+20
                while time.monotonic()<until:
                    if app.poll() is not None: raise RuntimeError("History warmup browser exited")
                    try:
                        event=events.get(timeout=.5)
                    except queue.Empty:
                        continue
                    if event.get("quiet") is True: break
                else: raise RuntimeError("Warmup quiet page was not requested")
                # Genuine shortcut opens history, UIA proves visible sentinel,
                # then Escape returns without closing the underlying content tab.
                time.sleep(.7)
                win.ctrl(hwnd,0x48)
                verify_history_panel(app,hwnd,"History retained row 000")
                row["history_panel_visible"]=True
                # The already authenticated visible fixture row is an ordinary
                # history navigation button. This avoids scroll-sensitive
                # close controls and address-bar completion ambiguity entirely.
                verify_history_panel(app,hwnd,"History retained row 000",action="invoke")
                verify_history_panel(app,hwnd,"History retained row 000",action="hidden")
                row["history_panel_hidden"]=True
                win.focus(hwnd,app)
            deadline = time.monotonic() + 35
            last = 0
            while len(row["samples"]) < 6:
                if app.poll() is not None or time.monotonic() > deadline:
                    raise RuntimeError("no confirmed playback before timeout or process exited")
                try:
                    s = events.get(timeout=0.5)
                except queue.Empty:
                    continue
                if s.get("quiet") is True:
                    continue
                if "caps" not in row:
                    row["caps"] = s["caps"]
                    print(lane, "canPlayType/MSE", row["caps"], flush=True)
                if "error" in s:
                    raise RuntimeError(s["error"][:250])
                if "first_frame" not in row:
                    row["first_frame"] = s
                if s["media"] < 3 or s["wall"] - last < 0.97 or time.monotonic() - s["wall"] > 0.25:
                    continue
                if win.foreground() != hwnd:
                    raise RuntimeError("lost foreground")
                if cef:
                    content = trace.read_text("utf-8", errors="replace") if trace.exists() else ""
                    native = "dev native chrome: skipping dedicated chrome BrowserView/context" in content
                    html = "command: ui_rendered" in content
                    if native == html or native != (lane == "cef-native-option"):
                        raise RuntimeError("could not confirm requested browser UI")
                total, count, tree = win.private_bytes(app.pid, engine, details=True)
                if count != len(tree) or time.monotonic() - s["wall"] > 0.5:
                    raise RuntimeError("stale frame or incomplete process snapshot")
                annotate(win, app.pid, tree)
                last = s["wall"]
                row["samples"].append(dict(s, private_bytes=total, processes=tree))
            row["presented_fps"] = validate(row)
            if window_count>1:
                assert len(owned_browser_windows(win,app))==window_count
                engine_counts=[sum(p.get("role")=="engine" for p in sample["processes"]) for sample in row["samples"]]
                row["attributed_engine_process_counts"]=engine_counts
                assert all(count==1 for count in engine_counts), engine_counts
                returned=prove_multi_tab_return(win,hwnd,events,row["samples"][-1])
                row["same_document_after_tab_switch"]=True
                row["returned_media_clock"]=returned["media"]
            print(lane, row["codec"], proof(row), flush=True)
            print("PIDs", " ".join(f"{p['pid']}:{p['role']}={p['private_bytes']/MIB:.1f}"
                                  for p in row["samples"][-1]["processes"]), flush=True)
        finally:
            if hwnd and app.poll() is None:
                if window_count>1:
                    # Close each other owned window first, keeping the proven video
                    # window last. No external process is terminated or affected.
                    handles=[h for h in owned_browser_windows(win,app) if h!=hwnd]+[hwnd]
                    for h in handles:
                        if h in owned_browser_windows(win,app):
                            win.message(h,0x0010,0,0)
                            deadline=time.monotonic()+8
                            while app.poll() is None and h in owned_browser_windows(win,app) and time.monotonic()<deadline:
                                time.sleep(.1)
                    row["closed_native_windows"]=len(handles)
                else:
                    win.message(hwnd, 0x0010, 0, 0)
            try:
                code = app.wait(timeout=20)
            except subprocess.TimeoutExpired:
                # The runner is disposable. Never kill a possibly active session.
                raise SystemExit("test browser did not close, refusing contaminated trials")
            if warm_history:
                try:
                    saved=json.loads(profile.read_text(encoding="utf-8"))
                    selected=saved["windows"][0]["tabs"][saved["windows"][0]["active"]]
                    # Only the synthetic fixture or a failure label; never record unrelated URLs.
                    row["warm_final_title"]=selected["title"] if selected["url"].startswith(url) else "<unexpected-destination>"
                    row["warm_final_is_video"]=selected["url"]==url
                    if window_count>1:
                        row["preserved_bookmarks"]=len(saved["bookmarks"])
                        row["preserved_shortcuts"]=len(saved["shortcuts"])
                        assert len(saved["bookmarks"])==500 and len(saved["shortcuts"])==32
                except (ValueError,KeyError,IndexError,OSError):
                    row["warm_state_unverified"]=True
            if code:
                raise RuntimeError(f"abnormal exit {code}")


def summarize(rows, codec, digest, lanes=LANES):
    results = {}
    for lane in lanes:
        group = [r for r in rows if r["codec"] == codec and r["lane"] == lane]
        if sorted(r["repeat"] for r in group) != [1, 2, 3]:
            continue
        if any("error" in r or r["stream_sha256"] != digest for r in group):
            continue
        for row in group:
            validate(row)
        results[lane] = statistics.median(statistics.median(
            s["private_bytes"] for s in r["samples"]) for r in group) / MIB
    return results


def main():
    parser = argparse.ArgumentParser()
    for key in ("rc", "historical", "cef", "out", "scratch"):
        parser.add_argument("--" + key, required=True, type=Path)
    extra = parser.add_mutually_exclusive_group()
    extra.add_argument("--beta3", type=Path, help="hash-pinned e23e5b1 with its original 158.0.7 runtime")
    extra.add_argument("--link-control", type=Path, help="isolated 158.0.6 runtime control")
    args = parser.parse_args()
    if os.name != "nt":
        parser.error("requires a Windows desktop")
    paths = [p.resolve(strict=True) for p in (args.rc, args.cef, args.cef, args.historical)]
    if sha(paths[0]) != BASELINE_EXE:
        raise SystemExit("wrong 1.2.6 build")
    files = dict(zip(LANES, paths))
    files.update({n: paths[1].parent / n for n in ("libcef.dll", "HwigoatRustCef.dll")})
    lanes = LANES
    if args.beta3 or args.link_control:
        label = "cef-beta3" if args.beta3 else "cef-link-control"
        lanes = (*LANES, label)
        control = (args.beta3 or args.link_control).resolve(strict=True)
        files[label] = control
        for n in ("libcef.dll", "HwigoatRustCef.dll"):
            files[label + "/" + n] = control.parent / n
        if args.link_control and sha(control.parent / "HwigoatRustCef.dll") != sha(files["HwigoatRustCef.dll"]):
            raise SystemExit("link control must use the identical Rust browser DLL")
        if args.beta3 and sha(control.parent / "libcef.dll") != sha(files["libcef.dll"]):
            raise SystemExit("memory comparison needs identical CEF runtime")
    hashes = {key: sha(p) for key, p in files.items()}
    scratch = args.scratch.resolve()
    scratch.mkdir(parents=True, exist_ok=False)
    args.out.mkdir(parents=True, exist_ok=False)
    win = Windows()
    rows, streams = [], {}
    output = {"commit": os.environ.get("GITHUB_SHA"), "run": os.environ.get("GITHUB_RUN_ID"),
              "binary_sha256": hashes, "streams": streams, "trials": rows,
              "complete": False, "default_lower_both_codecs": False}
    def save():
        (args.out / "video.json").write_text(json.dumps(output, indent=2), encoding="utf-8")
    lines = ["# 720p30 playback on a single Windows runner", "",
             "Muted local test pattern. Entire process-tree Private Bytes in MiB. "
             "Three runs per lane, median of six samples each. No YouTube or audio claim. "
             "Only cef-html-default is the default CEF mode.", "",
             "| Codec | Browser | Private MiB | vs 1.2.6 | vs 1.2.5C |",
             "|---|---|---:|---:|---:|"]
    by_role = {}
    timings = ["", "## Presented frames and process attribution", "",
               "One line per eligible trial. The clock is HTML currentTime. "
               "Role values are independent medians, so their sum may differ from the tree median.", ""]
    output["role_mib"] = by_role
    complete = lower = True
    for codec in ("h264", "vp9"):
        data = encode(scratch / codec, codec)
        digest = streams[codec] = hashlib.sha256(data).hexdigest()
        for repeat in range(1, 4):
            shift = (repeat - 1 + list(CODECS).index(codec)) % len(lanes)
            for lane in lanes[shift:] + lanes[:shift]:
                row = {"lane": lane, "repeat": repeat, "codec": codec,
                       "stream_sha256": digest, "samples": []}
                rows.append(row)
                root = scratch / f"{codec}-{repeat}-{lane}"
                root.mkdir()
                try:
                    with serve(data, codec) as (url, events):
                        trial(win, files[lane], root, url, events, row)
                    mib = statistics.median(s["private_bytes"] for s in row["samples"]) / MIB
                    print(f"{lane} {codec} #{repeat}: {mib:.1f} MiB, {row['presented_fps']:.2f} fps", flush=True)
                except (RuntimeError, ValueError, OSError, subprocess.SubprocessError) as exc:
                    row["error"] = str(exc)
                    print(f"UNMEASURED {lane} {codec} #{repeat}: {exc}", flush=True)
                finally:
                    save()
        values = summarize(rows, codec, digest, lanes)
        by_role[codec] = {}
        if "cef-beta3" in values and "cef-html-default" in values:
            change = values["cef-html-default"] - values["cef-beta3"]
            print(f"Default vs e23e5b1 {codec}: {change:+.2f} MiB ({100*change/values['cef-beta3']:+.2f}%)")
        complete &= len(values) == len(lanes)
        lower &= ("cef-html-default" in values and "1.2.6" in values and
                  values["cef-html-default"] < values["1.2.6"])
        for lane in lanes:
            if lane in values:
                group = [r for r in rows if r["codec"] == codec and r["lane"] == lane]
                by_role[codec][lane] = profile(group)
                detail = " ".join(f"{k}={v:.2f}" for k,v in by_role[codec][lane].items())
                print("ROLE-MiB", codec, lane, detail)
                timings += [f"### {codec} {lane}", "", f"Private MiB by role — {detail}", ""]
                for r in group:
                    timings.append(f"- #{r['repeat']} {proof(r)}, {r['presented_fps']:.2f} fps")
                timings.append("")
            fmt = f"{values[lane]:.1f}" if lane in values else "UNMEASURED"
            diffs = [f"{(values[lane]/values[base]-1)*100:+.1f}%" if
                     lane.startswith("cef-") and lane in values and base in values else "—"
                     for base in ("1.2.6", "1.2.5C")]
            lines.append(f"| {codec} | {lane} | {fmt} | {' | '.join(diffs)} |")
    if hashes != {key: sha(p) for key, p in files.items()}:
        raise SystemExit("browser binaries changed during trials")
    output.update(complete=complete, default_lower_both_codecs=lower)
    save()
    report = "\n".join(lines + timings) + "\n"
    print(report)
    (args.out / "video.md").write_text(report, encoding="utf-8")
    if "GITHUB_STEP_SUMMARY" in os.environ:
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(report)
    return 0 if complete and lower else 1


if __name__ == "__main__":
    raise SystemExit(main())
