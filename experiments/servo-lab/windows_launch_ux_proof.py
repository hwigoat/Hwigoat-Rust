"""Developer-only, disposable Windows native Servo launch UX proof.

This is not a distributed launcher or production sandbox. The CI workflow must
first validate and enforce its existing firewall and transport restrictions.
"""
import ctypes as c
from ctypes import wintypes as w
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from urllib.parse import urlencode

from windows_typed_proof import WIN_ENUM, user, title, send, wait
from windows_hwnd_capture import viewport, user as capture_user

CONSENT = "Hwigoat Servo Lab - Developer consent"
IDLE_STATUS = "격리된 Servo 개발자 실험 · 일반 WebView2는 변경되지 않습니다."
REJECTED_STATUS = "지원하지 않는 주소입니다. 일반 WebView2에서 직접 새 탭을 여세요. 자동 전환 없음."
LAB = "Hwigoat The Next / Servo Lab - Isolated developer test"
BRANCH = "refs/heads/verify/1.3.2-servo-launch-ux-inline"


def checked_runtime(exe):
    names = [exe, exe.with_name("libEGL.dll"), exe.with_name("libGLESv2.dll")]
    missing = [p.name for p in names if not p.is_file()]
    if exe.name != "winit_minimal.exe" or missing:
        raise RuntimeError("Servo Lab unavailable: missing/invalid build runtime "
                           + ", ".join(missing) + ". Normal WebView2 is unchanged.")
    return exe


def owned_window(process, expected):
    found = []

    @WIN_ENUM
    def callback(hwnd, _):
        pid = w.DWORD()
        user.GetWindowThreadProcessId(hwnd, c.byref(pid))
        if pid.value == process.pid and title(hwnd) == expected and user.IsWindowVisible(hwnd):
            found.append(hwnd)
        return True

    user.EnumWindows(callback, 0)
    return found[0] if len(found) == 1 else None


def click_dialog(process, expected, button):
    hwnd = wait(process, lambda: owned_window(process, expected), expected, timeout=15)
    button_hwnd = user.GetDlgItem(hwnd, button)
    assert button_hwnd and user.IsWindowEnabled(button_hwnd), expected
    if expected == CONSENT:
        result = c.c_size_t()
        assert user.SendMessageTimeoutW(hwnd, 0x0400, 0, 0, 2, 2000, c.byref(result))
        assert result.value & 0xffff == 7, "Consent default must be No"
    assert user.PostMessageW(button_hwnd, 0x00F5, 0, 0), expected


def control_text(hwnd):
    value = c.create_unicode_buffer(1025)
    send(hwnd, 0x000D, len(value), c.addressof(value))
    return value.value


def verify_status_geometry(host, pid, status):
    assert status and user.IsWindowVisible(status)
    status_rect, view_rect, host_rect = w.RECT(), w.RECT(), w.RECT()
    assert capture_user.GetWindowRect(status, c.byref(status_rect))
    assert capture_user.GetWindowRect(viewport(host, pid), c.byref(view_rect))
    assert capture_user.GetWindowRect(host, c.byref(host_rect))
    assert host_rect.left <= status_rect.left < status_rect.right <= host_rect.right
    assert host_rect.top <= status_rect.top < status_rect.bottom <= view_rect.top, \
        "Trusted status must be outside the untrusted Servo viewport"


def submit(edit, text):
    send(edit, 0x00B1, 0, -1)
    for ch in text:
        send(edit, 0x0102, ord(ch), 1)
    readback = c.create_unicode_buffer(1025)
    send(edit, 0x000D, len(readback), c.addressof(readback))
    assert readback.value == text
    send(edit, 0x0100, 13, 1)


def proof(exe, profile, evidence, accept):
    exe = checked_runtime(exe)
    # The flag is an accidental-invocation guard, not a security boundary.
    # The workflow verifies/enforces firewall scopes before setting it.
    if os.environ.get("GITHUB_ACTIONS") != "true" or os.environ.get("GITHUB_REF") != BRANCH \
            or os.environ.get("HWIGOAT_CI_ACTIVE_GUARD") != "1":
        raise RuntimeError("No Servo Lab launch outside its disposable guarded CI workflow.")
    session = Path(tempfile.mkdtemp(prefix="dev-ux-", dir=profile))
    env = dict(os.environ, HWIGOAT_TYPED_EVIDENCE=str(evidence), APPDATA=str(session),
               LOCALAPPDATA=str(session), USERPROFILE=str(session))
    name = "accepted" if accept else "cancelled"
    log = session / "stdout.log"

    def output():
        return log.read_text(encoding="utf-8", errors="replace")

    with log.open("wb") as out, (session / "stderr.log").open("wb") as err:
        process = subprocess.Popen([str(exe), "--ci-typed-https-proof",
                                    "--local-search-control", "--developer-launch-ux-proof"],
                                   stdout=out, stderr=err, cwd=session, env=env)
        try:
            click_dialog(process, CONSENT, 6 if accept else 7)
            if not accept:
                assert process.wait(12) == 0, "Cancel must exit cleanly"
                assert "CANCELLED_BEFORE_ENGINE" in output()
                assert "CONSENT_ACCEPTED" not in output()
                assert "SUBMITTED" not in output() and "PRESENTED" not in output()
                return
            host = wait(process, lambda: owned_window(process, LAB), LAB, timeout=30)
            assert "CONSENT_ACCEPTED" in output()
            edit = user.GetDlgItem(host, 310)
            assert edit and user.IsWindowVisible(edit)
            status = user.GetDlgItem(host, 315)
            verify_status_geometry(host, process.pid, status)
            assert control_text(status) == IDLE_STATUS
            # Explicitly rejected invalid/private origin: no hidden navigation or fallback.
            submit(edit, "http://127.0.0.1/")
            wait(process, lambda: control_text(status) == REJECTED_STATUS,
                 "actual native fallback notice")
            verify_status_geometry(host, process.pid, status)
            assert user.IsWindowEnabled(host), "Inline notice must not block the window"
            assert "EXPLICIT_NORMAL_TAB_ONLY" in output()
            print("HWIGOAT_DEVELOPER_UX VISIBLE_NATIVE_STATUS_VERIFIED", flush=True)
            assert "SUBMITTED" not in output(), "Rejected input navigated"
            # Valid Korean query is intercepted locally under same strict raster gate.
            submit(edit, "청주 날씨")
            expected = "HWIGOAT_TYPED_SERVO PRESENTED case=synthetic url=https://hwigoat-test.invalid/search?" + urlencode({"q": "청주 날씨"})
            wait(process, lambda: expected in output(), "strict synthetic DOM/raster", timeout=50)
            assert control_text(status) == IDLE_STATUS
            image = evidence / "synthetic-servo-content.png"
            assert image.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")
            capture = Path(__file__).with_name("windows_hwnd_capture.py")
            subprocess.run([sys.executable, str(capture), str(host), str(process.pid),
                            str(evidence / "developer-owned-window.png")], check=True, timeout=8)
            assert user.PostMessageW(host, 0x0010, 0, 0)
            assert process.wait(15) == 0
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(10)
            result = "\n".join(line for line in output().splitlines()
                               if line.startswith(("HWIGOAT_DEVELOPER_UX", "HWIGOAT_TYPED_SERVO", "HWIGOAT_TYPED_DIAG")))
            (evidence / f"developer-{name}.txt").write_text(result + "\n", encoding="utf-8")
            print(result, flush=True)


if __name__ == "__main__":
    exe, profile, evidence = [Path(a).resolve(strict=True) for a in sys.argv[1:]]
    absent = Path(tempfile.mkdtemp(prefix="missing-runtime-", dir=profile)) / "winit_minimal.exe"
    try:
        checked_runtime(absent)
    except RuntimeError as error:
        print(f"HWIGOAT_DEVELOPER_UX MISSING_RUNTIME_REFUSED: {error}", flush=True)
    else:
        raise AssertionError("Missing runtime was accepted")
    proof(exe, profile, evidence, accept=False)
    proof(exe, profile, evidence, accept=True)
    print("HWIGOAT_DEVELOPER_UX PASS: missing runtime, default no/cancel, opt-in, unsupported notice, synthetic render, exit")
