"""Compare real WebView2 app entries. No browser flags, CDP, remote sites or recordings."""
from contextlib import contextmanager
import ctypes as C
from ctypes import wintypes as W
import hashlib
import json
import os
from pathlib import Path
import queue
import statistics
import subprocess as sp
import sys
import tempfile
import time
from zipfile import ZipFile

import imageio_ffmpeg
from compare import Windows, bind, MIB
from compare_video import encode, serve, trial

BASE_SHA = "91f1d3b6abdccf547ae8ea722d735501d7af92c77b4698b75c3826a4666cf493"
BASE_EXE_SHA = "6f12544097c7757baf7982f1a8f5d3dd02aad4a91750ebe0e67a6d7e6fb1fd8d"
BASE_URL = "https://github.com/hwigoat/Hwigoat-Rust/releases/download/1.3.1c/Hwigoat-The-Next-1.3.1c-Windows-x64.zip"
NEXT = "HwigoatTheNext132PublicBeta"
BASE = "HwigoatTheNext131WebView2"


def digest(data):
    return hashlib.sha256(data).hexdigest()


def baseline(root):
    archive = root / "baseline.zip"
    sp.run(["curl.exe", "--proto", "=https", "--proto-redir", "=https", "-fLsS",
            "--max-time", "60", "--retry", "2", "-o", str(archive), BASE_URL], check=True, timeout=185)
    assert digest(archive.read_bytes()) == BASE_SHA, "1.3.1c published archive did not match"
    with ZipFile(archive) as z:
        candidates = [x for x in z.infolist() if x.filename.lower().endswith(".exe") and x.file_size < 12 << 20]
        matches = [b for i in candidates if digest(b := z.read(i)) == BASE_EXE_SHA]
        assert len(matches) == 1, "expected exactly one matching published 1.3.1c executable"
        path = root / "baseline-1.3.1c.exe"
        path.write_bytes(matches[0])
    return path


def record(path, **row):
    with path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")
    print("RESULT", json.dumps({k: v for k, v in row.items() if k != "samples"}, ensure_ascii=False), flush=True)


def expect(q, predicate, *, after=0, seconds=10):
    deadline = time.monotonic() + seconds
    last = None
    while time.monotonic() < deadline:
        try:
            last = q.get(timeout=0.5)
        except queue.Empty:
            continue
        if last.get("type") in ("media_error", "play_error"):
            raise RuntimeError(f"fixture failed: {last}")
        if last["wall"] >= after and predicate(last):
            return last
    raise RuntimeError(f"fixture condition timed out; last sample: {last}")


@contextmanager
def ordinary_browser(win, exe, directory, url):
    profile = directory / NEXT / "session.json"
    profile.parent.mkdir(parents=True)
    profile.write_text(json.dumps({
        "windows": [{"active": 0, "tabs": [
            {"title": "Ordinary video", "url": url},
            {"title": "Quiet tab", "url": url + "/quiet"},
        ]}],
        "auto_update": False, "auto_release": False,
    }), encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith(("HWIGOAT_", "WEBVIEW2_"))}
    env["LOCALAPPDATA"] = str(directory)
    app = sp.Popen([str(exe)], cwd=exe.parent, env=env)
    hwnd = None
    try:
        hwnd = win.get_window(app)
        win.focus(hwnd, app)
        yield app, hwnd
    finally:
        if hwnd and app.poll() is None:
            win.message(hwnd, 0x10, 0, 0)
        try:
            assert app.wait(20) == 0, "real browser did not close cleanly"
            state=json.loads(profile.read_text(encoding="utf-8"))
            print("RESTORE STATE", [(w["active"], [t.get("title","") for t in w["tabs"]]) for w in state["windows"]], flush=True)
        except sp.TimeoutExpired:
            app.terminate()
            app.wait(5)
            raise


def click(win, hwnd, color=0xd313e9):
    u = C.WinDLL("user32")
    cursor = bind(u, "SetCursorPos", W.BOOL, C.c_int, C.c_int)
    mouse = bind(u, "mouse_event", None, W.DWORD, W.DWORD, W.DWORD, W.DWORD, C.c_size_t)
    for _ in range(35):
        assert win.foreground() == hwnd
        rect = W.RECT()
        assert win.rect(hwnd, C.byref(rect))
        dc = win.dc(None)
        assert dc
        try:
            x = (rect.right + rect.left) // 2
            point = next(((x, y) for y in range((rect.bottom+rect.top)//2, rect.bottom, 8)
                          if all(win.pixel(dc, x+dx, y+dy) == color
                                 for dx, dy in ((0,0),(-3,0),(3,0),(0,-3),(0,3)))), None)
        finally:
            win.release_dc(None, dc)
        if point:
            assert cursor(*point)
            mouse(2, 0, 0, 0, 0)
            mouse(4, 0, 0, 0, 0)
            return
        time.sleep(.18)
    raise RuntimeError(f"visible media control not located (owned page, expected pixel {color:06x})")


def select_neighbor(win, hwnd, next_tab):
    assert win.foreground() == hwnd
    if not next_tab:
        # The selected quiet tab has no interactive elements or handlers.
        # Give its genuine content controller focus before sending the shortcut.
        rect=W.RECT()
        assert win.rect(hwnd,C.byref(rect))
        u=C.WinDLL("user32")
        assert bind(u,"SetCursorPos",W.BOOL,C.c_int,C.c_int)(
            rect.left+(rect.right-rect.left)//4,rect.top+(rect.bottom-rect.top)//2)
        mouse=bind(u,"mouse_event",None,W.DWORD,W.DWORD,W.DWORD,W.DWORD,C.c_size_t)
        mouse(2,0,0,0,0)
        mouse(4,0,0,0,0)
        time.sleep(.16)
    # Hold modifier across the asynchronous WebView2 accelerator callback.
    # Use the extended PageUp/PageDown keys, not a rapid batched chord.
    key=0x22 if next_tab else 0x21
    win.keys((0x11,0,0))
    try:
        time.sleep(.12)
        win.keys((key,0,1))
        time.sleep(.16)
        win.keys((key,0,3))
        time.sleep(.06)
    finally:
        win.keys((0x11,0,2))


def verify_quiet_pixels(win, hwnd):
    for _ in range(50):
        assert win.foreground() == hwnd
        rect = W.RECT()
        assert win.rect(hwnd, C.byref(rect))
        dc = win.dc(None)
        assert dc
        try:
            # Sample the owned window's content well away from the PiP overlay.
            x = rect.left + (rect.right-rect.left)//4
            y = rect.top + (rect.bottom-rect.top)//2
            if all(win.pixel(dc,x+dx,y+dy)==0x887744
                   for dx,dy in ((0,0),(12,0),(0,12),(-12,0),(0,-12))):
                return
        finally:
            win.release_dc(None,dc)
        time.sleep(.12)
    raise RuntimeError("quiet tab content not visible")


def overlay_windows(win, app, main, width, height):
    # Inspect only windows that are attributable to this fixture's browser process tree.
    _, _, tree = win.private_bytes(app.pid, "webview2", details=True)
    pids = {p["pid"] for p in tree}
    output = []
    class_name = bind(C.WinDLL("user32"), "GetClassNameW", C.c_int, W.HWND, W.LPWSTR, C.c_int)

    @win.callback
    def visit(hwnd, _):
        pid = W.DWORD()
        win.pid(hwnd, C.byref(pid))
        if hwnd != main and pid.value in pids and win.visible(hwnd):
            r = W.RECT()
            cls = C.create_unicode_buffer(256)
            if win.rect(hwnd, C.byref(r)) and class_name(hwnd, cls, len(cls)):
                w,h = r.right-r.left, r.bottom-r.top
                if w >= width*.6 and h >= height*.6 and w <= width*2.0+80 and h <= height*2.0+80:
                    output.append({"hwnd": hwnd, "class": cls.value, "width": w, "height": h})
        return True
    win.enum(visit, 0)
    return output


def audio_meter(meter, pid):
    result = sp.run([str(meter), str(pid)], capture_output=True, text=True,
                    timeout=9, creationflags=sp.CREATE_NO_WINDOW)
    if result.returncode:
        raise RuntimeError(result.stderr.strip()[:180] or f"meter exit {result.returncode}")
    return json.loads(result.stdout)


def wasapi_audio_controls(meter, output):
    if not meter or not meter.is_file():
        record(output, gate="windows-audio-output-unmeasured", reason="Meter build unavailable")
        return False
    c = sp.Popen([str(meter), "--render-control"], stdout=sp.PIPE, stderr=sp.PIPE,
                 text=True, creationflags=sp.CREATE_NO_WINDOW)
    try:
        time.sleep(.6)
        if c.poll() is not None:
            raise RuntimeError(c.communicate(timeout=1)[1].strip()[:180] or "positive control unavailable")
        positive = audio_meter(meter, c.pid)
        negative = audio_meter(meter, os.getpid())
        assert positive["frames"]>=35000 and positive["active"]>=26000 and positive["rms"]>450, positive
        assert negative["peak"]<200, negative
        assert c.wait(6)==0
        record(output, gate="windows-audio-meter-controls", positive=positive, negative=negative)
        return True
    except (RuntimeError, AssertionError, sp.SubprocessError, ValueError) as exc:
        record(output, gate="windows-audio-output-unmeasured", reason=str(exc))
        return False
    finally:
        if c.poll() is None:
            c.terminate()
            c.wait(5)


def wait_audio_interval(output, meter, pid, name):
    start = time.monotonic()
    if meter:
        result = audio_meter(meter, pid)
        assert result["frames"]>=35000 and result["active"]>=26000 and result["rms"]>200, result
        record(output, gate=name+"-wasapi", sample=result)
    time.sleep(max(0,3.0-(time.monotonic()-start)))


def restored_sample(q, previous, since, name, output):
    same=expect(q, lambda r:r.get("type")=="probe", after=since)
    assert same["id"]==previous["id"] and not same["hidden"] and same["trusted"], same
    elapsed=same["wall"]-previous["wall"]
    advance=same["clock"]-previous["clock"]
    assert elapsed>=2.5 and .85<=advance/elapsed<=1.15, (name,elapsed,advance)
    assert not same["paused"] and same["peak"]>.002 and same["context"]=="running",same
    assert same.get("audioDecoded",0)>previous["audioDecoded"],same
    record(output,gate=name,sample=same,elapsed=elapsed,media_advance=advance,
           note="Bracketing evidence, not a direct measurement of the physical speaker.")
    return same


def overlay_pattern(win, hwnd):
    rect = W.RECT()
    assert win.rect(hwnd,C.byref(rect))
    width,height = rect.right-rect.left,rect.bottom-rect.top
    u = C.WinDLL("user32")
    at = bind(u,"WindowFromPoint",W.HWND,W.POINT)
    ancestor = bind(u,"GetAncestor",W.HWND,W.HWND,W.UINT)
    dc=win.dc(None)
    assert dc
    values={}
    try:
        for i in range(2,9):
            for j in range(3,7):
                x,y=rect.left+width*i//10,rect.top+height*j//10
                if ancestor(at(W.POINT(x,y)),2)==hwnd:
                    values[(i,j)]=win.pixel(dc,x,y)
    finally:
        win.release_dc(None,dc)
    return values


def verify_media(win, exe, root, output, stream, meter):
    meter = meter if wasapi_audio_controls(meter,output) else None
    page = Path(__file__).with_name("next132-player.html").read_bytes()
    with serve(stream, "h264", page=page, with_quiet=True) as (url,q), (
        ordinary_browser(win, exe, root / "media", url)
    ) as (app, hwnd):
        click(win, hwnd)
        start = expect(q, lambda r: r.get("type") == "play")
        assert start["trusted"]
        foreground = expect(q, lambda r: r.get("type") == "sample" and r["clock"] > 1.1 and r["frames"] > 20)
        assert foreground["peak"] > .002 and foreground["context"] == "running" and foreground.get("audioDecoded",0) > 0
        record(output, gate="foreground-media", sample=foreground)
        media_id = foreground["id"]
        since = time.monotonic()
        select_neighbor(win, hwnd, True)
        expect(q, lambda r: r.get("quiet") is True, after=since)
        verify_quiet_pixels(win,hwnd)
        wait_audio_interval(output,meter,app.pid,"background-audio")
        reenter=time.monotonic()
        select_neighbor(win, hwnd, False)
        click(win,hwnd,0x42dd66)
        restored=restored_sample(q,foreground,reenter,"background-audio-clock-and-decode",output)

        select_neighbor(win, hwnd, True)
        verify_quiet_pixels(win,hwnd)
        win.show(hwnd,6)
        iconic = bind(C.WinDLL("user32"),"IsIconic",W.BOOL,W.HWND)
        assert iconic(hwnd), "Browser did not minimize"
        wait_audio_interval(output,meter,app.pid,"minimized-audio")
        win.focus(hwnd,app)
        assert not iconic(hwnd)
        verify_quiet_pixels(win,hwnd)
        reenter=time.monotonic()
        select_neighbor(win, hwnd, False)
        click(win,hwnd,0x42dd66)
        restored_sample(q,restored,reenter,"minimized-audio-clock-and-decode",output)

        before = {x["hwnd"] for x in overlay_windows(win, app, hwnd, 260, 146)}
        click(win, hwnd)
        pip = expect(q, lambda r: r.get("type") in ("pip_enter", "pip_error"))
        assert pip["trusted"]
        record(output, gate="picture-in-picture-request", sample=pip)
        assert pip["type"]=="pip_enter" and pip["pip"] and pip.get("width",0)>0 and pip.get("height",0)>0
        native = [x for x in overlay_windows(win, app, hwnd, pip["width"], pip["height"]) if x["hwnd"] not in before]
        assert native, "native PiP window unavailable or not attributable"
        record(output, gate="attributable-pip-window", matches=native)

        # The Media Element spec permits a PiP document to stay visible. Use a
        # different local page's distinctive pixels to prove the second tab became active.
        win.focus(hwnd, app)
        since=time.monotonic()
        select_neighbor(win, hwnd, True)
        # Real quiet-tab pixels are confirmed below using its chosen background.
        verify_quiet_pixels(win,hwnd)
        overlay = native[0]["hwnd"]
        # A single fixed-time 1.5-second pair may alias a repeating test pattern.
        # Sample a bounded sequence at unequal intervals. Preserve every prior gate:
        # same attributed overlay, active quiet-tab raster, >=12 owned sample
        # points, >=4 distinct colors and >=3 changes in at least one pair.
        first=overlay_pattern(win,overlay)
        pairs=[]
        for delay in (0.7, 1.1, 0.9, 1.4):
            time.sleep(delay)
            assert any(x["hwnd"]==overlay for x in overlay_windows(win,app,hwnd,pip["width"],pip["height"]))
            verify_quiet_pixels(win,hwnd)
            second=overlay_pattern(win,overlay)
            common=first.keys() & second.keys()
            change=sum(first[k] != second[k] for k in common)
            pairs.append(dict(sampled_points=len(common), changed_points=change, colors=len(set(first.values()))))
            if len(common)>=12 and change>=3 and len(set(first.values()))>=4:
                break
        record(output,gate="picture-in-picture-background-raster-samples",pairs=pairs)
        assert any(p["sampled_points"]>=12 and p["changed_points"]>=3 and p["colors"]>=4 for p in pairs), pairs
        record(output,gate="picture-in-picture-background-render",**pairs[-1])
        assert any(x["hwnd"]==overlay for x in overlay_windows(win,app,hwnd,pip["width"],pip["height"]))
        select_neighbor(win, hwnd, False)
        click(win, hwnd)
        end=expect(q,lambda r:r.get("type") in ("pip_exit","pip_error"))
        assert end["type"]=="pip_exit" and end["trusted"] and not end["pip"],end
        record(output,gate="picture-in-picture-exit",sample=end)


def ram(win, exe, root, output, stream):
    base = baseline(root)
    record(output, gate="memory-sources", baseline_exe=BASE_EXE_SHA, baseline_zip=BASE_SHA,
           candidate_exe=digest(exe.read_bytes()), stream=digest(stream), codec="VP9", dimensions="1280x720", fps=30)
    groups = {"1.3.1c": [], "1.3.2-beta": []}
    failures = []
    for n in range(1,4):
        pair = [("1.3.1c", base, BASE), ("1.3.2-beta", exe, NEXT)]
        if n % 2 == 0:
            pair.reverse()
        for lane, path, profile in pair:
            row = dict(lane=lane, codec="vp9", repeat=n, samples=[])
            try:
                with serve(stream, "vp9") as (url, events):
                    trial(win, path, root / f"{lane}-{n}", url, events, row, profile_dir=profile)
                private = statistics.median(s["private_bytes"] for s in row["samples"])/MIB
                working = statistics.median(sum(p["working_set"] for p in s["processes"]) for s in row["samples"])/MIB
                groups[lane].append((private, working))
                record(output, gate="ram-trial", med_private_mib=private, summed_working_set_mib=working, **row)
            except Exception as error:
                failures.append(f"{lane} #{n}: {type(error).__name__}: {error}")
                record(output, gate="ram-invalid", issue=failures[-1], **row)
            time.sleep(2)
    if failures or not all(len(g)==3 for g in groups.values()):
        raise RuntimeError("No comparable memory result: " + "; ".join(failures))
    old, new = (statistics.median(x[0] for x in groups[k]) for k in ("1.3.1c", "1.3.2-beta"))
    record(output, gate="ram-valid", baseline_private_mib=old, beta_private_mib=new,
           private_pct_change=(new/old-1)*100, trial_medians=groups,
           note="Same runner, six process-tree samples per trial at proven playback; working sets may include shared pages.")


def main(exe, outdir):
    outdir.mkdir(parents=True, exist_ok=True)
    output = outdir / "playback.jsonl"
    assert not output.exists()
    with tempfile.TemporaryDirectory(prefix="hwigoat-playback-", ignore_cleanup_errors=True) as name:
        root=Path(name)
        win=Windows()
        mode = sys.argv[3]
        try:
            if mode == "media":
                h264 = root / "h264.mp4"
                encode(h264, "h264")
                mp4 = root / "av.mp4"
                sp.run([imageio_ffmpeg.get_ffmpeg_exe(), "-v","error","-nostdin","-i",str(h264),
                        "-f","lavfi","-i","sine=frequency=440:duration=30","-c:v","copy","-c:a","aac",
                        "-t","30","-movflags","+faststart",str(mp4)],check=True,timeout=120)
                verify_media(win,exe,root,output,mp4.read_bytes(),Path(sys.argv[4]) if len(sys.argv)>4 else None)
            elif mode == "ram":
                ram(win,exe,root,output,encode(root/"vp9.webm","vp9"))
            else:
                raise ValueError(mode)
        except Exception as error:
            record(output,gate="incomplete",mode=mode,reason=f"{type(error).__name__}: {error}")
            raise


if __name__=="__main__":
    main(Path(sys.argv[1]).resolve(strict=True),Path(sys.argv[2]))
