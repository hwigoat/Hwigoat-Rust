"""Drive native Win32 controls. This injects Unicode text, not IME composition."""
import ctypes as c
from ctypes import wintypes as w
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.parse import urlencode
import time

TITLE = "Hwigoat The Next 1.3.2 / Servo Acceptance"
PREFIX = "HWIGOAT_TYPED_SERVO "
WIN_ENUM = c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
user = c.WinDLL("user32", use_last_error=True)
for name, args, result in [
    ("EnumWindows", (WIN_ENUM, w.LPARAM), w.BOOL),
    ("GetWindowTextW", (w.HWND, w.LPWSTR, c.c_int), c.c_int),
    ("GetWindowThreadProcessId", (w.HWND, c.POINTER(w.DWORD)), w.DWORD),
    ("GetDlgItem", (w.HWND, c.c_int), w.HWND),
    ("IsWindowEnabled", (w.HWND,), w.BOOL),
    ("IsWindowVisible", (w.HWND,), w.BOOL),
    ("PostMessageW", (w.HWND, w.UINT, w.WPARAM, w.LPARAM), w.BOOL),
    ("SendMessageTimeoutW", (w.HWND,w.UINT,w.WPARAM,w.LPARAM,w.UINT,w.UINT,c.POINTER(c.c_size_t)), w.LPARAM),
]:
    method = getattr(user, name)
    method.argtypes, method.restype = args, result


def title(hwnd):
    buf = c.create_unicode_buffer(2200)
    user.GetWindowTextW(hwnd, buf, len(buf))
    return buf.value


def send(hwnd, msg, wp=0, lp=0):
    result = c.c_size_t()
    if not user.SendMessageTimeoutW(hwnd, msg, wp, lp, 2, 2000, c.byref(result)):
        raise RuntimeError(f"Native message {msg:#x} failed: {c.get_last_error()}")


def wait(process, predicate, label, timeout=65):
    until = time.monotonic() + timeout
    while time.monotonic() < until:
        result = predicate()
        if result:
            return result
        if process.poll() is not None:
            raise RuntimeError(f"Servo exited {process.returncode}: {label}")
        time.sleep(0.15)
    raise RuntimeError(f"Timed out: {label}")


def proof(exe, profile, evidence, mode=None):
    profile = Path(tempfile.mkdtemp(prefix="session-", dir=profile))
    name = mode or "naver-gate"
    cases = (mode,) if mode else ("control", "naver", "back", "search")
    out = profile / "typed-stdout.log"
    env = dict(os.environ, HWIGOAT_TYPED_EVIDENCE=str(evidence), APPDATA=str(profile),
               LOCALAPPDATA=str(profile), USERPROFILE=str(profile))
    flags = [str(exe), "--ci-typed-https-proof"]
    if mode:
        flags.append("--local-search-control" if mode == "synthetic" else "--alternative-search-control")
    with out.open("wb") as stdout, (profile / "typed-stderr.log").open("wb") as stderr:
        process = subprocess.Popen(flags, stdout=stdout, stderr=stderr, cwd=profile, env=env)

        def find_controls():
            found = []

            @WIN_ENUM
            def callback(hwnd, _):
                pid = w.DWORD()
                user.GetWindowThreadProcessId(hwnd, c.byref(pid))
                if pid.value == process.pid and title(hwnd) == TITLE and user.IsWindowVisible(hwnd):
                    edit, back, forward = (user.GetDlgItem(hwnd, idx) for idx in (310, 311, 313))
                    if edit and back and forward:
                        found.append((hwnd, edit, back, forward))
                return True

            user.EnumWindows(callback, 0)
            return found[0] if len(found) == 1 else None

        def type_address(edit, value):
            send(edit, 0x00B1, 0, -1)  # EM_SETSEL
            for ch in value:
                send(edit, 0x0102, ord(ch), 1)  # WM_CHAR: real EDIT text processing
            readback = c.create_unicode_buffer(1025)
            send(edit, 0x000D, len(readback), c.addressof(readback))
            assert readback.value == value, "Native address control did not receive exact text"
        def enter(edit):
            send(edit, 0x0100, 13, 1)  # WM_KEYDOWN: actual Enter handler

        def markers():
            return [x for x in out.read_text(encoding="utf-8", errors="replace").splitlines() if x.startswith(PREFIX)]

        def hwnd_capture(host, case, attempt=0):
            path = evidence / f"hwnd-{case}-{attempt}.png"
            script = Path(__file__).with_name("windows_hwnd_capture.py")
            try:
                result = subprocess.run([sys.executable, str(script), str(host), str(process.pid), str(path)],
                                        capture_output=True, text=True, timeout=5, check=False)
                if result.returncode == 0:
                    print(f"HWIGOAT_HWND_CAPTURE case={case} attempt={attempt} {result.stdout.strip()}", flush=True)
                else:
                    print(f"HWIGOAT_HWND_CAPTURE case={case} attempt={attempt} unavailable", flush=True)
            except (OSError, subprocess.TimeoutExpired):
                print(f"HWIGOAT_HWND_CAPTURE case={case} attempt={attempt} unavailable", flush=True)

        def presented(case, url, host=None):
            accepted = None
            attempt = 0

            def check():
                nonlocal accepted, attempt
                if f"{PREFIX}PRESENTED case={case} url={url}" in markers():
                    return True
                if case == "search" and host:
                    if accepted is None and any(line.startswith("HWIGOAT_TYPED_DIAG DOM case=search ")
                            and "accepted=true" in line for line in out.read_text(encoding="utf-8", errors="replace").splitlines()):
                        accepted = time.monotonic()
                    if accepted is not None and attempt < 3 and time.monotonic() - accepted > (1, 5, 12)[attempt]:
                        attempt += 1
                        hwnd_capture(host, case, attempt)
                return False

            wait(process, check, f"{case} DOM and nonblank raster")

        try:
            host, edit, back, forward = wait(process, find_controls, "visible native address controls")
            if mode:
                type_address(edit, "청주 날씨")
                enter(edit)
                root = "https://hwigoat-test.invalid/search" if mode == "synthetic" else "https://lite.duckduckgo.com/lite/"
                presented(mode, f"{root}?{urlencode({'q':'청주 날씨'})}")
                hwnd_capture(host, mode)
            else:
                type_address(edit, "example.com")
                enter(edit)
                presented("control", "https://example.com/")
                hwnd_capture(host, "control")
                type_address(edit, "naver.com")
                enter(edit)
                presented("naver", "https://www.naver.com/")
                hwnd_capture(host, "naver")
                wait(process, lambda: user.IsWindowEnabled(back), "Back enabled")
                send(back, 0x00F5)  # BM_CLICK: actual Back control, not direct go_back()
                presented("back", "https://example.com/")
                wait(process, lambda: user.IsWindowEnabled(forward), "Forward enabled after Back")
                # Check the guard independently, then start from a fresh edit buffer.
                # Synthetic WM_IME messages do not constitute an actual Korean IME session.
                send(edit, 0x010D)  # WM_IME_STARTCOMPOSITION
                enter(edit)
                wait(process, lambda: "HWIGOAT_TYPED_IME ENTER_LEFT_TO_COMPOSITION" in out.read_text(encoding="utf-8", errors="replace"),
                     "Enter left to active IME composition", timeout=5)
                assert not any("case=search" in x for x in markers())
                send(edit, 0x010E)  # WM_IME_ENDCOMPOSITION
                type_address(edit, "청주 날씨")
                enter(edit)
                wait(process, lambda: "HWIGOAT_TYPED_DIAG SUBMITTED target=4 from=13" in out.read_text(encoding="utf-8", errors="replace"),
                     "Korean address text submitted as a search", timeout=6)
                presented("search", "https://search.naver.com/search.naver?query=%EC%B2%AD%EC%A3%BC+%EB%82%A0%EC%94%A8", host)
            for case in cases:
                assert (evidence / f"{case}-servo-content.png").read_bytes().startswith(b"\x89PNG\r\n\x1a\n"), case
            if not user.PostMessageW(host, 0x0010, 0, 0):
                raise RuntimeError("Could not close the owned proof window")
            assert process.wait(15) == 0, "Servo window did not exit cleanly"
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(10)
            output = markers()
            (evidence / f"{name}-typed-results.txt").write_text("\n".join(output) + "\n", encoding="utf-8")
            for line in output:
                print(line, flush=True)
            for line in out.read_text(encoding="utf-8", errors="replace").splitlines():
                if line.startswith(("HWIGOAT_TYPED_DIAG ", "HWIGOAT_TYPED_IME ")):
                    print(line, flush=True)

    expected = [(kind, f"case={case}") for case in cases for kind in ("PIXELS","PRESENTED")]
    assert [tuple(line.split()[1:3]) for line in output] == expected, "Four ordered DOM and raster cases required"


if __name__ == "__main__":
    launch = [Path(a).resolve(strict=True) for a in sys.argv[1:]]
    verdicts = []
    blockers = []
    for mode in (None, "synthetic", "alternative"):
        name = mode or "naver-gate"
        try:
            proof(*launch, mode=mode)
            verdicts.append(f"{name}: passed")
        except (RuntimeError, AssertionError, OSError) as error:
            verdicts.append(f"{name}: failed ({error})")
            if mode != "alternative":
                blockers.append(name)
    result = "\n".join(verdicts) + "\n"
    (launch[2] / "gate-summary.txt").write_text(result, encoding="utf-8")
    print(result, flush=True)
    if blockers:
        raise RuntimeError(f"Required proof failed: {', '.join(blockers)}")
