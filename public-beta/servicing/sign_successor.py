"""Sign an installed CEF ZIP made from the complete verified runtime bundle."""
import base64
import hashlib
import json
import os
import re
import sys
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

root = Path(sys.argv[1])
version = sys.argv[2]
if not re.fullmatch(r"(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}", version):
    raise SystemExit("Invalid successor version")
if tuple(map(int, version.split("."))) <= (1, 3, 0):
    raise SystemExit("Successor must follow 1.3.0")

name = f"Hwigoat_Rust_CEF_Installed_v{version}_x64.zip"
archive = root / name
if not archive.is_file():
    raise SystemExit("Missing exact successor archive")
size = archive.stat().st_size
if not 0 < size <= 384 << 20:
    raise SystemExit("Invalid successor archive size")

key = Ed25519PrivateKey.from_private_bytes(
    base64.b64decode(os.environ["UPDATE_SIGNING_KEY"], validate=True)
)
trusted = base64.b64decode(os.environ["UPDATE_PUBLIC_KEY"], validate=True)
if key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw) != trusted:
    raise SystemExit("Successor signing key does not match installed trust root")

with archive.open("rb") as stream:
    digest = hashlib.file_digest(stream, "sha256").hexdigest()
manifest = json.dumps(
    {"channel": "cef-installed-win64-v1", "version": version, "archive": name,
     "size": size, "sha256": digest},
    separators=(",", ":"),
).encode("ascii")
signature = base64.b64encode(key.sign(b"HwigoatRust installed CEF update v1\x00" + manifest))
(root / "cef-installed-update.json").write_bytes(manifest)
(root / "cef-installed-update.sig").write_bytes(signature)
