"""Manual package offline boundary tests. Fixture keys only; not Windows trust."""
import base64
import io
import json
import struct
import tempfile
import unittest
import zipfile
from pathlib import Path
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
import validate_manual as m


def pe(label, signed=True):
    arr = bytearray(512)
    arr[:2] = b"MZ"
    struct.pack_into("<I", arr, 60, 64)
    arr[64:68] = b"PE\0\0"
    struct.pack_into("<H", arr, 68, 0x8664)
    struct.pack_into("<H", arr, 84, 240)
    struct.pack_into("<H", arr, 88, 0x20B)
    if signed:
        struct.pack_into("<II", arr, 232, 448, 16)
    return bytes(arr) + label


class ManualPreflight(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root/"bundle").mkdir()
        self.private = Ed25519PrivateKey.generate()
        self.pub = base64.b64encode(self.private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw))
        self.worker = pe(b"worker" + self.pub)
        self.dispatcher = pe(b"dispatcher" + m.digest(self.worker).encode())
        self.setup = pe(b"setup" + self.pub + m.digest(self.worker).encode() + m.digest(self.dispatcher).encode())
        self.browser = pe(b"browser")
        self.put(m.WORKER,self.worker)
        self.put(m.DISPATCHER,self.dispatcher)
        self.put(m.SETUP,self.setup)
        self.make_archive(self.browser)

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, path, buf):
        (self.root/path).write_bytes(buf)

    def make_archive(self, payload, extra=False):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf,"w") as z:
            z.writestr("hwigoat-rust.exe",payload)
            if extra:
                z.writestr("extra.exe",b"untested")
        archive=buf.getvalue()
        raw=json.dumps({"channel":m.CHANNEL,"version":m.MANAGED,"archive":m.ZIP,"size":len(archive),
                        "sha256":m.digest(archive),"required":False},separators=(",",":")).encode()
        self.put(m.ARCHIVE,archive)
        self.put(m.MANIFEST,raw)
        self.put(m.SIGNATURE,base64.b64encode(self.private.sign(m.MANAGED_DOMAIN+raw)))

    def test_exact_signed_fixture_structure(self):
        evidence, pes=m.inspect_package(self.root,self.pub)
        self.assertEqual(evidence["version"],"1.3.1d")
        self.assertEqual(pes["Managed-Browser.exe"],self.browser)
        self.assertEqual(len(pes),4)

    def test_wrong_key_or_signed_domain_rejected(self):
        wrong=base64.b64encode(Ed25519PrivateKey.generate().public_key().public_bytes(Encoding.Raw,PublicFormat.Raw))
        with self.assertRaises((ValueError,InvalidSignature)):
            m.inspect_package(self.root,wrong)
        raw=(self.root/m.MANIFEST).read_bytes()
        self.put(m.SIGNATURE,base64.b64encode(self.private.sign(raw)))
        with self.assertRaises(InvalidSignature):
            m.inspect_package(self.root,self.pub)

    def test_wrong_worker_and_extra_files_rejected(self):
        self.put(m.WORKER,self.worker+b"modified")
        with self.assertRaisesRegex(ValueError,"pins mismatch"):
            m.inspect_package(self.root,self.pub)
        self.put(m.WORKER,self.worker)
        self.put("unknown.txt",b"unreviewed")
        with self.assertRaises(ValueError):
            m.inspect_package(self.root,self.pub)

    def test_unsigned_browser_or_extra_archive_member_rejected(self):
        self.make_archive(pe(b"browser",signed=False))
        with self.assertRaisesRegex(ValueError,"unsigned first-party PE"):
            m.inspect_package(self.root,self.pub)
        self.make_archive(self.browser,extra=True)
        with self.assertRaises(ValueError):
            m.inspect_package(self.root,self.pub)


if __name__ == "__main__":
    unittest.main()
