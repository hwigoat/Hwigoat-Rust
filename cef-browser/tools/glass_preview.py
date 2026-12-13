"""Build an offline interactive preview from the actual CEF UI, with a fake picker."""

import base64
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SRC = ROOT / "src"


def chrome():
    with tempfile.TemporaryDirectory() as d:
        f = Path(d) / ("builder.exe" if os.name == "nt" else "builder")
        subprocess.run(
            ["rustc", "--edition=2024", "build.rs", "-o", str(f)], check=True, cwd=ROOT
        )
        subprocess.run(
            [str(f)],
            check=True,
            cwd=ROOT,
            capture_output=True,
            env=dict(os.environ, OUT_DIR=d, CARGO_FEATURE_CEF_PREVIEW="1"),
        )
        return (Path(d) / "chrome.html").read_text(encoding="utf8")


def factories(offline):
    css = (SRC / "future_glass.css").read_text(encoding="utf8")
    if offline:
        uri = (
            "data:image/webp;base64,"
            + base64.b64encode((SRC / "fjord.webp").read_bytes()).decode()
        )
        css = css.replace("https://hwigoat.localhost/fjord.webp", uri)
    return (
        "function makeTheme(){return ("
        + (SRC / "future_glass.js").read_text(encoding="utf8")
        + ")("
        + json.dumps(css)
        + ")}\n"
        "function makePanel(token){return ("
        + (SRC / "file_panel.js").read_text(encoding="utf8")
        + ")("
        + json.dumps((SRC / "file_panel.css").read_text(encoding="utf8"))
        + ",token)}\n"
    )


def mock():
    return (ROOT / "tools/glass-demo.js").read_text(encoding="utf8")


def preview(path):
    html = chrome()
    wire = (SRC / "chrome_transport.js").read_text(encoding="utf8")
    assert wire in html
    html = html.replace(wire, factories(True) + mock()).replace(
        "connect-src 'self'; img-src https://hwigoat.localhost/fjord.webp;",
        "connect-src 'none'; img-src data:;",
    )
    # The Windows caption is a native overlay. Show its equivalent for scale.
    html = html.replace(
        "</style>",
        """body.cef-integrated #windowControls{display:flex!important;position:absolute;right:4px;top:3px;pointer-events:none}
    body.cef-integrated #windowControls button{opacity:0.85}</style>""",
        1,
    )
    html = html.replace(
        "<title>Hwigoat Rust</title>",
        "<title>휘고트 더 퓨처글래스 · 오프라인 목업</title>",
    )
    path.write_text(html, encoding="utf8")


if __name__ == "__main__":
    preview(Path(sys.argv[1]))
