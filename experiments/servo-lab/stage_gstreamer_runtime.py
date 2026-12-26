"""Stage only the official pinned Servo Windows GStreamer runtime selection."""
import ast
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys

def read_list(path):
    lines = [line.strip() for line in path.read_text(encoding="utf-8").splitlines()]
    value = ast.literal_eval("\n".join(line for line in lines if line and not line.startswith("//")))
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise RuntimeError("Unexpected pinned upstream plugin list")
    return value

def stage(upstream, root, destination, manifest):
    parsed = ast.parse((upstream / "python/servo/gstreamer.py").read_text(encoding="utf-8"))
    wanted = {"GSTREAMER_BASE_LIBS", "GSTREAMER_WIN_DEPENDENCY_LIBS"}
    lists = {}
    for node in parsed.body:
        if isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name) and target.id in wanted:
                    lists[target.id] = ast.literal_eval(node.value)
    if set(lists) != wanted:
        raise RuntimeError("Could not verify upstream runtime lists")
    dlls = lists["GSTREAMER_WIN_DEPENDENCY_LIBS"] + [f"{name}-1.0-0.dll" for name in lists["GSTREAMER_BASE_LIBS"]]
    directory = upstream / "components/servo/gstreamer_plugin_lists"
    plugins = [f"{name}.dll" for filename in ("common.rs.in", "windows.rs.in")
               for name in read_list(directory / filename)]
    if len(dlls) < 40 or len(plugins) < 20 or len(set(dlls+plugins)) != len(dlls+plugins):
        raise RuntimeError("Unexpected curated upstream runtime set")
    assert {"gstvpx.dll", "gstlibav.dll", "gstisomp4.dll", "gstmatroska.dll"} <= set(plugins)
    rows = []
    for folder, names in ((root / "bin", dlls), (root / "lib/gstreamer-1.0", plugins)):
        for name in names:
            if not re.fullmatch(r"[A-Za-z0-9_+.-]+\.dll", name):
                raise RuntimeError("Invalid upstream DLL name")
            source = (folder / name).resolve(strict=True)
            if not source.is_file() or not source.is_relative_to(root):
                raise RuntimeError("Runtime DLL outside pinned dependency directory")
            target = destination / name
            if target.exists():
                raise RuntimeError("Unexpected runtime staging collision")
            shutil.copyfile(source, target)
            digest = hashlib.sha256(source.read_bytes()).hexdigest()
            if hashlib.sha256(target.read_bytes()).hexdigest() != digest:
                raise RuntimeError("Staged runtime digest mismatch")
            rows.append({"name":name,"sha256":digest,"bytes":target.stat().st_size})
    manifest.write_text(json.dumps({"expected_version":"1.22.8","curated_runtime":rows}, indent=2)+"\n",encoding="utf-8")
    print(f"HWIGOAT_GSTREAMER_STAGED runtime_dlls={len(dlls)} plugins={len(plugins)} sha256_manifest_written")

if __name__ == "__main__":
    upstream, root, destination, manifest = [Path(a).resolve() for a in sys.argv[1:]]
    stage(upstream,root,destination,manifest)
