"""Windows-only fixture helper: launch and normally close a test-owned browser."""
import os
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "browser" / "tests"))
from windows_next_profile import close_window, wait

exe = Path(sys.argv[1]).resolve(strict=True)
local = Path(sys.argv[2]).resolve(strict=True)
mark = local / "legacy-migration-runtime.ok"
env = {k: v for k, v in os.environ.items() if k.upper() != "LOCALAPPDATA" and not k.upper().startswith("HWIGOAT_")}
env.update(LOCALAPPDATA=str(local), HWIGOAT_LAUNCH_MARK=str(mark))
process = subprocess.Popen([str(exe)], cwd=exe.parent, env=env)
try:
    wait(lambda: mark.is_file() and "version=1.3.1-c\n" in mark.read_text(encoding="utf-8"),
         process, "mapped Next version and normal startup")
    # The marker checks usable controllers, not settled page navigation.
    # Closing is gated by the fixture's active-page receipt via Go.
    observed = local / "legacy-migration-selected.ok"
    wait(observed.is_file, process, "selected migrated page reached")
    close_window(process)
finally:
    if process.poll() is None:
        process.terminate()
        process.wait(15)
