"""Exercise actual guarded Servo baseline with generated silent media only."""
import ctypes as c
from ctypes import wintypes as w
import json
import os
import re
from pathlib import Path
import subprocess
import sys
import tempfile
import time

from windows_typed_proof import WIN_ENUM, user, title, send, wait

WINDOW = "Hwigoat The Next 1.3.2 / Servo Acceptance"
BRANCH = "refs/heads/verify/dec28-servo-aac-output"
RESULT = "HWIGOAT_MEDIA_PROBE RESULT "
PRESENTED = "HWIGOAT_TYPED_SERVO PRESENTED case=synthetic url=https://hwigoat-test.invalid/search?"


def sanitized_failure_diagnostics(path):
    # Only panic/fatal/borrow-error context, not the potentially verbose full log.
    if not path.is_file():
        return "No stderr file produced.\n"
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
    selected = []
    for i, line in enumerate(lines):
        if re.search(r"panic|BorrowMutError|already borrowed|already mutably borrowed|fatal|abort|error:", line, re.I):
            selected.extend(range(max(0, i - 1), min(len(lines), i + 3)))
    result = []
    for i in sorted(set(selected))[-40:]:
        line = lines[i]
        line = re.sub(r"\x1b\[[0-9;]*[A-Za-z]", "", line)
        line = re.sub(r"https?://[^\s\"<>]+", "<url>", line)
        line = re.sub(r"(?i)[A-Z]:\\[^:\r\n]*", "<absolute-path>", line)
        line = re.sub(r"[A-Za-z0-9+/=_-]{48,}", "<long-value>", line)
        result.append("".join(ch for ch in line if ch.isprintable())[:500])
    return "\n".join(result) + "\n" if result else "No matching panic/fatal diagnostics.\n"


def meter_sample(meter, pid):
    completed = subprocess.run([str(meter), str(pid)], capture_output=True, text=True, timeout=9)
    if completed.returncode:
        raise RuntimeError(completed.stderr.strip()[:180] or f"meter exit {completed.returncode}")
    return json.loads(completed.stdout)


def signal_ok(row, rms):
    return row["frames"] >= 35000 and row["active"] >= 26000 and row["rms"] > rms


def meter_controls(meter):
    if not meter or not meter.is_file():
        return {"measured": False, "reason": "meter build unavailable"}
    control = subprocess.Popen([str(meter), "--render-control"], stdout=subprocess.PIPE,
                               stderr=subprocess.PIPE, text=True)
    try:
        time.sleep(.6)
        if control.poll() is not None:
            raise RuntimeError(control.communicate(timeout=1)[1].strip()[:180] or "render control unavailable")
        positive = meter_sample(meter, control.pid)
        negative = meter_sample(meter, os.getpid())
        if not signal_ok(positive, 450) or negative["peak"] >= 200:
            return {"measured": False, "reason": "positive or negative audio control failed",
                    "positive": positive, "negative": negative}
        if control.wait(6) != 0:
            raise RuntimeError("render control did not close cleanly")
        return {"measured": True, "positive": positive, "negative": negative}
    except (OSError, RuntimeError, subprocess.SubprocessError, ValueError, KeyError) as error:
        return {"measured": False, "reason": str(error)[:200]}
    finally:
        if control.poll() is None:
            control.terminate()
            control.wait(5)


def proof(exe, profile, evidence, meter=None):
    if os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get("GITHUB_REF") != BRANCH \
            or os.environ.get("HWIGOAT_CI_ACTIVE_GUARD") != "1" or os.environ.get("HWIGOAT_CI_TOTAL_EGRESS_DENY") != "1":
        raise RuntimeError("Media proof requires its guarded disposable CI")
    isolated = Path(tempfile.mkdtemp(prefix="media-", dir=profile))
    empty_plugins = isolated / "no-global-plugins"
    empty_plugins.mkdir()
    # The curated plugins are loaded explicitly from the staged executable
    # directory by pinned Servo. Disable registry helper and global/home scans.
    env = {key:value for key,value in os.environ.items() if not key.upper().startswith("GST_")}
    env.update(HWIGOAT_TYPED_EVIDENCE=str(evidence), APPDATA=str(isolated),
               LOCALAPPDATA=str(isolated), USERPROFILE=str(isolated),
               GST_PLUGIN_PATH=str(empty_plugins), GST_PLUGIN_PATH_1_0=str(empty_plugins),
               GST_PLUGIN_SYSTEM_PATH=str(empty_plugins), GST_PLUGIN_SYSTEM_PATH_1_0=str(empty_plugins),
               GST_REGISTRY=str(isolated / "gst-registry.bin"), GST_REGISTRY_1_0=str(isolated / "gst-registry.bin"),
               GST_REGISTRY_FORK="no", GST_PLUGIN_SCANNER=str(empty_plugins / "disabled-scanner.exe"),
               GST_PLUGIN_SCANNER_1_0=str(empty_plugins / "disabled-scanner.exe"))
    controls = meter_controls(meter)
    output = {"controls": controls, "process_output": "unmeasured"}
    (evidence / "audio-output.json").write_text(json.dumps(output, indent=2), encoding="utf-8")
    print("HWIGOAT_AUDIO_CONTROLS", json.dumps(controls), flush=True)
    log = isolated / "stdout.log"
    stderr = isolated / "stderr.log"

    def lines():
        return log.read_text(encoding="utf-8", errors="replace").splitlines()

    with log.open("wb") as out, stderr.open("wb") as err:
        process = subprocess.Popen([str(exe), "--ci-typed-https-proof",
                                    "--local-search-control", "--ci-media-capability-probe"],
                                   stdout=out, stderr=err, cwd=isolated, env=env)
        try:
            def owned():
                found = []
                @WIN_ENUM
                def callback(hwnd, _):
                    owner = w.DWORD()
                    user.GetWindowThreadProcessId(hwnd, c.byref(owner))
                    if owner.value == process.pid and title(hwnd) == WINDOW and user.IsWindowVisible(hwnd):
                        found.append(hwnd)
                    return True
                user.EnumWindows(callback, 0)
                return found[0] if len(found) == 1 else None
            host = wait(process, owned, "actual media probe browser window", timeout=25)
            assert "HWIGOAT_MEDIA_PROBE FEATURE_GSTREAMER=true" in lines(), "GStreamer feature not enabled"
            assert any(x.startswith("HWIGOAT_MEDIA_PROBE RUNTIME_GSTREAMER=1.22.8.") for x in lines()), "Linked GStreamer runtime version mismatch"
            edit = user.GetDlgItem(host, 310)
            assert edit and user.IsWindowVisible(edit)
            send(edit, 0x00B1, 0, -1)
            for ch in "청주 날씨":
                send(edit, 0x0102, ord(ch), 1)
            value = c.create_unicode_buffer(1025)
            send(edit, 0x000D, len(value), c.addressof(value))
            assert value.value == "청주 날씨"
            send(edit, 0x0100, 13, 1)
            # Wait for the browser's locally intercepted AAC media request.
            # Sample only that process tree. This is a diagnostic tone in a
            # disposable runner, never an arbitrary recording.
            if controls["measured"]:
                try:
                    wait(process, lambda: any("HWIGOAT_MEDIA_PROBE LOCAL_ASSET path=/media/tone.m4a" in x for x in lines()),
                         "local audio fixture request", timeout=65)
                    time.sleep(.8)
                    observed = meter_sample(meter, process.pid)
                    output.update(process_output="detected" if signal_ok(observed, 200) else "not_detected",
                                  sample=observed)
                except (OSError, RuntimeError, subprocess.SubprocessError, ValueError, KeyError) as error:
                    output.update(process_output="unmeasured", reason=str(error)[:200])
                finally:
                    (evidence / "audio-output.json").write_text(json.dumps(output, indent=2), encoding="utf-8")
                    print("HWIGOAT_AUDIO_OUTPUT", json.dumps(output), flush=True)
            result_line = wait(process, lambda: next((x for x in lines() if x.startswith(RESULT)), None),
                               "structured local media probe result", timeout=80)
            result = json.loads(result_line[len(RESULT):])
            (evidence / "media-result.json").write_text(json.dumps(result, ensure_ascii=False, indent=2), encoding="utf-8")
            assert not result["assayError"], result
            for codec in ("webm", "mp4"):
                direct = result[codec]
                positive = (direct["width"] == 160 and direct["height"] == 96 and direct["clockAdvanced"] and
                            (direct["frameCallbacks"] >= 2 or direct["canvasChanged"]))
                assert direct["decodedFramesAndClock"] == positive, f"inconsistent {codec} evidence"
                print(f"HWIGOAT_MEDIA_VERDICT direct_{codec} decoded_frames_and_clock={positive}", flush=True)
            audio = result["audio"]
            decoded_clock = (audio["clockAdvanced"] and audio["mediaAdvance"] >= 5 and
                             audio["loadeddata"] and audio["playResolved"] and not audio["paused"] and
                             not audio["muted"] and not audio["error"])
            print(f"HWIGOAT_MEDIA_VERDICT AAC unmuted_clock={decoded_clock} process_output={output['process_output']}", flush=True)
            mse = result["mse"]
            if not mse["mediaSource"] or not mse["sourceBuffer"]:
                print("HWIGOAT_MEDIA_VERDICT MSE API absent; append/playback not attempted", flush=True)
            elif not mse["isTypeSupported"]:
                print("HWIGOAT_MEDIA_VERDICT MSE API present but test codec not supported", flush=True)
            else:
                positive = (mse["sourceOpen"] and mse["initAppend"] and mse["mediaAppend"] and
                            mse["bufferedEnd"] > 0 and mse["playback"] is not None and mse["playback"]["decodedFramesAndClock"])
                print(f"HWIGOAT_MEDIA_VERDICT MSE append_and_decode={positive}", flush=True)
            wait(process, lambda: any(x.startswith(PRESENTED) for x in lines()),
                 "strict synthetic media report raster", timeout=30)
            assert (evidence / "synthetic-servo-content.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
            capture = Path(__file__).with_name("windows_hwnd_capture.py")
            subprocess.run([sys.executable, str(capture), str(host), str(process.pid),
                            str(evidence / "media-owned-window.png")], check=True, timeout=8)
            assert user.PostMessageW(host, 0x0010, 0, 0)
            assert process.wait(15) == 0
            print("HWIGOAT_MEDIA_PROBE ASSAY_COMPLETED (capability outcomes are reported separately)", flush=True)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(10)
            result = "\n".join(x for x in lines() if x.startswith(("HWIGOAT_MEDIA_", "HWIGOAT_TYPED_")))
            (evidence / "media-probe-log.txt").write_text(result+"\n", encoding="utf-8")
            print(result, flush=True)
            diagnostics = sanitized_failure_diagnostics(stderr)
            (evidence / "media-probe-stderr-sanitized.txt").write_text(diagnostics, encoding="utf-8")
            print(diagnostics, flush=True)

if __name__ == "__main__":
    proof(*[Path(a).resolve(strict=True) for a in sys.argv[1:4]],
          meter=Path(sys.argv[4]).resolve() if len(sys.argv) > 4 else None)
