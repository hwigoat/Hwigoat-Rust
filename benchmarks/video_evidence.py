"""Additional evidence for the Windows video trial. No command line is persisted."""
import ctypes as C
from ctypes import wintypes as W
import math
import re
import statistics as stats

from compare import MIB, bind


def role(command):
    def flag(name):
        m = re.search(r'(?:^|[\s"])--' + name + r'=([a-zA-Z0-9._-]+)(?=$|[\s"])', command)
        return m.group(1) if m else ""
    kind = flag("type")
    if kind == "utility":
        return {"network.mojom.NetworkService": "network", "storage.mojom.StorageService": "storage",
                "audio.mojom.AudioService": "audio"}.get(flag("utility-sub-type"), "utility")
    if kind in ("renderer", "gpu-process", "crashpad-handler"):
        return kind
    return "other" if kind else "engine"


def annotate(win, root, tree):
    # ProcessCommandLineInformation on Windows 10+. Read only this trial's
    # descendants using the same limited query rights as Private Bytes.
    class UnicodeString(C.Structure):
        _fields_ = [("length", W.USHORT), ("capacity", W.USHORT), ("buffer", C.c_void_p)]
    query = bind(C.WinDLL("ntdll"), "NtQueryInformationProcess", W.LONG,
                 W.HANDLE, W.ULONG, C.c_void_p, W.ULONG, C.POINTER(W.ULONG))
    for p in tree:
        if p["pid"] == root:
            p["role"] = "app"
            continue
        p["role"] = "unknown"
        handle = win.open(0x1000, False, p["pid"])
        if not handle:
            continue
        try:
            buf = C.create_string_buffer(131072)
            used = W.ULONG()
            if query(handle, 60, buf, len(buf), C.byref(used)) != 0:
                continue
            s = UnicodeString.from_buffer(buf)
            if (s.buffer and s.length and not s.length % 2 and C.addressof(buf) <= s.buffer and
                    s.buffer + s.length <= C.addressof(buf) + min(used.value, len(buf))):
                p["role"] = role(C.wstring_at(s.buffer, s.length // 2))
        finally:
            win.close(handle)


def proof(row):
    start, end = row["first_frame"], row["samples"][-1]
    if not (start["id"] == end["id"] and 0 <= start["media"] < 3 and
            start["width"] == 1280 and start["height"] == 720 and
            0 < start["frames"] < end["frames"] and start["rate"] == 1 and
            math.isfinite(start["current"]) and end["current"] - start["current"] >= 5 and
            end["media"] - start["media"] >= 5 and start["wall"] < end["wall"] and
            all(s["id"] == start["id"] and abs(s["current"] - s["media"]) < .25
                for s in [start, *row["samples"]])):
        raise ValueError("missing first presented frame or inconsistent media clock")
    return (f"first={start['media']:.3f}s f{start['frames']} "
            f"clock={start['current']:.3f}->{end['current']:.3f}s "
            f"media={end['media']:.3f}s f{end['frames']} dropped={end['dropped']}")


def profile(group):
    roles = sorted({p["role"] for r in group for s in r["samples"] for p in s["processes"]})
    values = {}
    for name in roles:
        values[name] = stats.median(stats.median(
            sum(p["private_bytes"] for p in s["processes"] if p["role"] == name)
            for s in r["samples"]) for r in group) / MIB
    return values
