"""Launch the real hidden WebView2 probe with explicitly inherited Windows handles."""
import msvcrt
import os
from pathlib import Path
import queue
import re
import secrets
import subprocess
import sys
import tempfile
import threading


def read_eof(fd):
    result = queue.Queue(maxsize=1)

    def worker():
        try:
            with os.fdopen(fd, "rb") as stream:
                result.put(stream.read(1024))
        except OSError as exc:
            result.put(exc)

    threading.Thread(target=worker, daemon=True).start()
    reply = result.get(timeout=10)
    if isinstance(reply, BaseException):
        raise reply
    assert len(reply) < 1024, "unbounded or repeated probe response"
    return reply


def start(exe, env, args, fd=None):
    startup = subprocess.STARTUPINFO()
    handle = None if fd is None else msvcrt.get_osfhandle(fd)
    if handle is not None:
        startup.lpAttributeList = {"handle_list": [handle]}
        os.set_handle_inheritable(handle, True)
    try:
        return subprocess.Popen([str(exe), *args], env=env, close_fds=True, startupinfo=startup)
    finally:
        if handle is not None:
            os.set_handle_inheritable(handle, False)


def check(exe):
    def await_exit(process):
        try:
            return process.wait(timeout=55)
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=10)

    with tempfile.TemporaryDirectory(prefix="Hwigoat 132 readiness ", ignore_cleanup_errors=True) as tmp:
        local = Path(tmp)
        probes = local / "HwigoatTheNextBetaUpdater" / "probes"
        probes.mkdir(parents=True)
        env = {k: v for k, v in os.environ.items() if not k.startswith(("HWIGOAT_", "WEBVIEW2_"))}
        env.update(LOCALAPPDATA=str(local))
        saved = {}
        for name in ("HwigoatTheNextUpdater", "HwigoatRust", "HwigoatTheNext131WebView2", "HwigoatTheNext132PublicBeta"):
            marker = local / name / "session.json"
            marker.parent.mkdir()
            saved[marker] = ("fixture-" + name).encode()
            marker.write_bytes(saved[marker])
        env["WEBVIEW2_USER_DATA_FOLDER"] = str(local / "HwigoatTheNext131WebView2")
        env["HWIGOAT_SMOKE_FILE"] = str(local / "untrusted.marker")

        nonce = secrets.token_hex(16)
        flag = f"--next-beta-readiness-ticket={nonce}"
        assert await_exit(start(exe, env, [flag])) != 0, "missing pipe accepted"
        with tempfile.TemporaryFile() as nonpipe:
            nonpipe.write(b"unchanged")
            nonpipe.flush()
            args = [flag, f"--next-beta-readiness-pipe={msvcrt.get_osfhandle(nonpipe.fileno())}"]
            assert await_exit(start(exe, env, args, nonpipe.fileno())) != 0, "regular file accepted as pipe"
            nonpipe.seek(0)
            assert nonpipe.read() == b"unchanged", "non-pipe file was modified"
        assert not list(probes.iterdir()), "invalid requests created a profile"

        def pipe_case(ticket, duplicate=False):
            r, w = os.pipe()
            try:
                selected = [ticket] + ([ticket] if duplicate else [])
                args = selected + [f"--next-beta-readiness-pipe={msvcrt.get_osfhandle(w)}"]
                proc = start(exe, env, args, w)
            except BaseException:
                os.close(r)
                raise
            finally:
                os.close(w)
            return await_exit(proc), read_eof(r)

        assert pipe_case(flag, duplicate=True) == (1, b""), "duplicate ticket produced a reply"
        assert not list(probes.iterdir()), "duplicate ticket created a profile"
        code, received = pipe_case(flag)
        expected = rf"HWIGOAT-NEXT-BETA-READY/1 {nonce} 1\.3\.2_pb Hwigoat\.TheNext\.132PublicBeta [1-9][0-9]*"
        assert code == 0 and re.fullmatch(expected, received.decode("ascii").strip()), (code, received)
        marker = probes / nonce / "ready.marker"
        assert marker.read_text(encoding="utf-8") == "UI IPC and content DOM verified\nversion=1.3.2-beta\n"
        after = list(probes.iterdir())
        assert pipe_case(flag) == (1, b""), "a replay reused a profile or reported readiness"
        assert list(probes.iterdir()) == after and not (local / "untrusted.marker").exists(), "replay or inherited smoke path was accepted"
        for marker, expected in saved.items():
            assert marker.read_bytes() == expected, f"changed existing profile: {marker.parent.name}"
            assert list(marker.parent.iterdir()) == [marker], f"wrote in existing profile: {marker.parent.name}"
        print("real hidden beta WebView2 UI+content DOM ready; IPC nonce, product identity, stable/beta profile isolation, and invalid handle rejection proven")


if __name__ == "__main__":
    check(Path(sys.argv[1]).resolve(strict=True))
