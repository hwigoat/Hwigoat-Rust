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
shutil.copyfile(sys.argv[2], root / "prebuilt.exe")
