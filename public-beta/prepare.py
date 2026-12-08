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

# Use exactly the CEF release ordering in this isolated bridge, not in
# historical 1.2.x or stand-alone preview executables.
deployment = (here / "servicing" / "deployment.go").read_text(encoding="utf-8")
(root / "public_beta_deployment.go").write_text(deployment.replace("package servicing", "package main", 1), encoding="utf-8")
updater = root / "update.go"
generated = updater.read_text(encoding="utf-8")
start = generated.index("func parseVersion(")
end = generated.index("func trustedKey()", start)
generated = generated[:start] + """func parseVersion(s string)(releaseOrder,bool){v,e:=version(s);return v,e==nil}
func newer(a,b string)bool{x,ok:=parseVersion(a);y,ok2:=parseVersion(b);return ok&&ok2&&orderedAfter(x,y)}
""" + generated[end:]
# The generated stock installer declares a version constant. Rename only the
# parser in the copied source to avoid shadowing that build-time constant.
release = root / "public_beta_deployment.go"
copied = release.read_text(encoding="utf-8").replace("func version(", "func parseDeployment(").replace(":= version(",":= parseDeployment(")
release.write_text(copied,encoding="utf-8")
generated = generated.replace("{v,e:=version(s);return v,e==nil}", "{v,e:=parseDeployment(s);return v,e==nil}")
if generated.count("strconv.") == 0:
    generated = generated.replace(' "strconv"\n', "")
updater.write_text(generated,encoding="utf-8")
