"""Produce the exact signed CEF archive metadata using the existing 1.2.4 update key."""
import base64
import hashlib
import json
import os
import re
from datetime import datetime
import sys
from pathlib import Path
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

root = Path(sys.argv[1])
version = sys.argv[2] if len(sys.argv) == 3 else "1.3.0"
if version != "1.3.0":
    match = re.fullmatch(r"([0-9]{6})_1\.3\.0", version)
    if not match:
        raise SystemExit("Invalid first CEF deployment ID")
    datetime.strptime("20" + match[1], "%Y%m%d")
name = f"Hwigoat_Rust_CEF_Preview_v{version}_x64.zip"
package = root / name
if not package.is_file() or not 0 < package.stat().st_size <= 384 * 1024 * 1024:
    raise SystemExit("Invalid CEF runtime archive size")
key = Ed25519PrivateKey.from_private_bytes(base64.b64decode(os.environ["UPDATE_SIGNING_KEY"], validate=True))
public = key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
if public != base64.b64decode(os.environ["UPDATE_PUBLIC_KEY"], validate=True):
    raise SystemExit("Existing installed updater trust key does not match")
with package.open("rb") as stream:
    digest = hashlib.file_digest(stream, "sha256").hexdigest()
manifest = json.dumps({"Version": version, "SHA256": digest, "Size": package.stat().st_size, "File": name, "Kind": "cef-preview-win64"}, separators=(",", ":")).encode()
(root / "cef-preview.json").write_bytes(manifest)
(root / "cef-preview.sig").write_bytes(base64.b64encode(key.sign(manifest)))
print(digest)
