"""Read-only fixture tests for production no-embed checks; not signer authorization."""
from pathlib import Path
import sys
import tempfile
from validate_stage import exact_stock_pair, check_local_inventory, reject_embedded_stock, digest, STOCK_SETUP, STOCK_BROWSER


def denied(callback):
    try:
        callback()
    except (OSError, ValueError):
        return
    raise AssertionError("unexpected success")


old_installer = Path(sys.argv[1])
setup, browser = exact_stock_pair(old_installer)
assert digest(setup) == STOCK_SETUP and digest(browser) == STOCK_BROWSER
reject_embedded_stock([("new PE", b"MZ incomplete inert input")], (setup, browser))
for leaked in (setup, browser):
    denied(lambda: reject_embedded_stock([("new PE", b"prefix"+leaked+b"suffix")], (setup, browser)))
with tempfile.TemporaryDirectory() as temporary:
    root = Path(temporary)
    stage = root/"stage"
    stage.mkdir()
    (stage/"managed").mkdir()
    (stage/"managed"/"new.exe").write_bytes(b"MZ inert")
    check_local_inventory(stage, {"managed/new.exe"})
    (stage/"managed"/"renamed.bin").write_bytes(browser)
    denied(lambda: check_local_inventory(stage, {"managed/new.exe"}))
    (stage/"managed"/"renamed.bin").unlink()
    denied(lambda: check_local_inventory(stage, {"managed/missing.exe"}))
    damaged = root/"tampered-historical-comparison.exe"
    damaged.write_bytes(setup[:-1]+bytes([setup[-1]^1]))
    denied(lambda: exact_stock_pair(damaged))
print("PASS exact external stock digest; no embedded stock bytes and no extra staged artifacts; tamper rejected")
