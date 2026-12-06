"""Prepare a separate beta installer from the tested compatibility helpers."""
from pathlib import Path
import shutil
import sys

root = Path(sys.argv[1])
here = Path(__file__).resolve().parent
setup = root / "setup.go"
text = setup.read_text(encoding="utf-8")
anchor = "func main() {"
if text.count(anchor) != 1:
    raise SystemExit("Unexpected setup entry point")
setup.write_text(text.replace(anchor, "func legacySetupMain() {"), encoding="utf-8")
for name in ("bridge.go", "bridge_test.go"):
    shutil.copyfile(here / name, root / ("public_beta_" + name))
shutil.copyfile(here / "launcher" / "shellcheck.go", root / "public_beta_shellcheck.go")
# Pin the signed compatibility launcher to the same publisher as the engine DLL.
runtime = root / "cef_runtime.go"
text = runtime.read_text(encoding="utf-8")
old = "'HwigoatRustCef.dll','HwigoatRustCefUpdatePreview.exe'"
if text.count(old) != 1:
    raise SystemExit("Unexpected publisher pin policy")
runtime.write_text(text.replace(old, old + ",'Hwigoat Rust.exe'"), encoding="utf-8")
shutil.copyfile(sys.argv[2], root / "prebuilt.exe")
