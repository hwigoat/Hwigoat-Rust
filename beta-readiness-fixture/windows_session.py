"""Operate only the documented, exact fixture children on the CI desktop."""
import os
import ctypes
import ctypes.wintypes as w
from pathlib import Path
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time


user32 = ctypes.windll.user32
callback = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
user32.EnumWindows.argtypes = [callback, w.LPARAM]
user32.GetWindowThreadProcessId.argtypes = [w.HWND, ctypes.POINTER(w.DWORD)]
user32.IsWindowVisible.argtypes = [w.HWND]
user32.IsWindowVisible.restype = w.BOOL
user32.PostMessageW.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
user32.PostMessageW.restype = w.BOOL


def close_visible(pid):
    user32.GetWindow.argtypes = [w.HWND, w.UINT]
    user32.GetWindow.restype = w.HWND
    user32.GetWindowTextW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
    user32.GetClassNameW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]
    deadline = time.monotonic() + 12
    windows = []
    while time.monotonic() < deadline:
        candidates = []
        windows.clear()

        @callback
        def take(hwnd, _):
            owner_pid = w.DWORD()
            user32.GetWindowThreadProcessId(hwnd, ctypes.byref(owner_pid))
            if owner_pid.value == pid:
                title = ctypes.create_unicode_buffer(256)
                kind = ctypes.create_unicode_buffer(256)
                user32.GetWindowTextW(hwnd, title, len(title))
                user32.GetClassNameW(hwnd, kind, len(kind))
                owner = user32.GetWindow(hwnd, 4)  # GW_OWNER
                visible = bool(user32.IsWindowVisible(hwnd))
                windows.append((hex(hwnd), title.value, kind.value, owner, visible))
                if visible and not owner and title.value == "Hwigoat The Next":
                    candidates.append(hwnd)
            return 1

        assert user32.EnumWindows(take, 0), "could not enumerate fixture windows"
        if len(candidates) == 1:
            assert user32.PostMessageW(candidates[0], 0x10, 0, 0), f"cannot close exact browser child {pid}"
            return
        time.sleep(0.1)
    raise RuntimeError(f"missing exact visible fixture browser window from PID {pid}: {windows!r}")


def one_flow(caller, args, expected, env=None):
    mode = ["--managed-session-fixture"] if env else ["--session-fixture", "--opt-in"]
    p = subprocess.Popen([str(caller), *mode, *map(str, args)], env=env,
                         stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace")
    lines = queue.Queue()

    def read():
        for line in p.stdout:
            lines.put(line.rstrip("\r\n"))
        lines.put(None)

    threading.Thread(target=read, daemon=True).start()
    seen = []
    deadline = time.monotonic() + 145
    try:
        for target in expected:
            while True:
                line = lines.get(timeout=max(1, deadline-time.monotonic()))
                assert line is not None, (target, seen)
                print(line, flush=True)
                if line.startswith(("BETA_READY ", "STABLE_READY ")):
                    assert not line.startswith("BETA_READY ") or target == "BETA_READY", (target, line)
                    assert not line.startswith("STABLE_READY ") or target == "STABLE_READY", (target, line)
                if line.split(" ", 1)[0] == target:
                    seen.append(line)
                    if target.endswith("_READY"):
                        close_visible(int(line.split(" ")[1]))
                    break
        assert p.wait(timeout=10) == 0, (p.returncode, seen)
    finally:
        if p.poll() is None:
            # Killing the local test controller itself should only be needed
            # when the Windows fixture is broken or has already timed out.
            try:
                p.wait(timeout=48)  # bounded owned-child cleanup first
            except subprocess.TimeoutExpired:
                p.kill()
                p.wait(timeout=8)


def main(caller, zip_path, manifest, signature, stable):
    exact = [zip_path, manifest, signature, stable]
    no = subprocess.run([str(caller), "--session-fixture", *map(str, exact)],
                        capture_output=True, text=True, timeout=10)
    assert no.returncode != 0 and "explicit --opt-in" in no.stderr, no
    one_flow(caller, exact, ["BETA_READY", "BETA_CLOSED", "STABLE_READY", "RETURN_OK"])
    with tempfile.TemporaryDirectory(prefix="Hwigoat fixture mutations ") as temp:
        root = Path(temp)
        altered = root / "invalid.zip"
        shutil.copyfile(zip_path, altered)
        with altered.open("ab") as f:
            f.write(b"X")
        one_flow(caller, [altered, manifest, signature, stable], ["BETA_REFUSED", "STABLE_READY", "RETURN_OK"])
        broken_sig = root / "invalid.sig"
        raw = bytearray(signature.read_bytes())
        raw[0] ^= 1
        broken_sig.write_bytes(raw)
        one_flow(caller, [zip_path, manifest, broken_sig, stable], ["BETA_REFUSED", "STABLE_READY", "RETURN_OK"])
    print("opt-in, signed beta launch, graceful stable return, and prelaunch rejection with safe stable fallback verified")

    with tempfile.TemporaryDirectory(prefix="Hwigoat managed consent ") as temp:
        root = Path(temp)
        consent_root = root / "HwigoatTheNextBetaUpdater"
        consent_root.mkdir()
        env = dict(os.environ, LOCALAPPDATA=str(root))
        stable_root = root / "HwigoatTheNextUpdater"
        stable_root.mkdir()
        canary = stable_root / "next-active-v1.json"
        canary.write_bytes(b"stable-pointer-untouched")
        one_flow(caller, exact, ["BETA_REFUSED", "STABLE_READY", "RETURN_OK"], env=env)
        subprocess.run([str(caller), "--beta-consent", "on"], env=env, check=True, timeout=10)
        one_flow(caller, exact, ["BETA_READY", "BETA_CLOSED", "STABLE_READY", "RETURN_OK"], env=env)
        subprocess.run([str(caller), "--beta-consent", "off"], env=env, check=True, timeout=10)
        one_flow(caller, exact, ["BETA_REFUSED", "STABLE_READY", "RETURN_OK"], env=env)
        (consent_root / "beta-consent-v1.json").write_bytes(b'{"enabled":true}')
        one_flow(caller, exact, ["BETA_REFUSED", "STABLE_READY", "RETURN_OK"], env=env)
        assert canary.read_bytes() == b"stable-pointer-untouched"
    print("managed choice persisted across processes, missing/revoked/corrupt consent failed closed")


if __name__ == "__main__":
    main(*(Path(p).resolve(strict=True) for p in sys.argv[1:]))
