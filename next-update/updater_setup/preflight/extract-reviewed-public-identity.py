"""Recover only the already audited PUBLIC anchor from exact public Setup bytes."""
import base64
import hashlib
import re
import sys
from pathlib import Path

SETUP = "e08576a95f278864821f94a48a7a65a3bbafc6797b10b8bee892280a40713e21"
PUBLIC = "3e91ad3eb28e20a9328cd6ec6ef3b784dbdf0d20647e88452c16c7954cdd073e"

def digest(raw):
    return hashlib.sha256(raw).hexdigest()

if len(sys.argv) != 3:
    raise SystemExit("Expected exact published Setup file and fresh public-key output path")
p = Path(sys.argv[1])
if not p.is_file() or p.is_symlink() or p.stat().st_size > 32 << 20:
    raise SystemExit("Wrong historical Setup input")
body = p.read_bytes()
if digest(body) != SETUP:
    raise SystemExit("Historical Setup SHA256 mismatch")
matches = set()
# Only match the already independently audited public key fingerprint. Never
# print or persist unrelated data; this is not a secret or generic key scanner.
for m in re.finditer(rb"(?=([A-Za-z0-9+/]{43}=))", body):
    text = m.group(1)
    decoded = base64.b64decode(text)
    if base64.b64encode(decoded) == text and digest(decoded) == PUBLIC:
        matches.add(text)
if len(matches) != 1:
    raise SystemExit("Expected exactly one distinct audited public anchor")
out = Path(sys.argv[2])
with out.open("xb") as f:
    f.write(matches.pop())
print("Exact published Setup SHA256 and known public anchor SHA256 verified; no secret access.")
