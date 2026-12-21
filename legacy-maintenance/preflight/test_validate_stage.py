import json
from pathlib import Path
import struct
import tempfile
import unittest
import zipfile
import io

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

import validate_stage as s


class PreflightTests(unittest.TestCase):
    def test_presence_and_absence_are_not_recovery(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            ag = root/"HwigoatRustSetup"/"update-agent-261211_1.2.6.exe"
            br = root/"Programs"/"Hwigoat Rust"/"Hwigoat Rust.exe.previous"
            expected = (s.digest(b"test stock agent"),s.digest(b"test stock browser"))
            ag.parent.mkdir()
            br.parent.mkdir(parents=True)
            self.assertFalse(s.local_recovery(root, *expected)["local_recovery_inputs_present"])
            ag.write_bytes(b"test stock agent")
            br.write_bytes(b"wrong browser")
            self.assertFalse(s.local_recovery(root, *expected)["local_recovery_inputs_present"])
            br.write_bytes(b"test stock browser")
            self.assertTrue(s.local_recovery(root, *expected)["local_recovery_inputs_present"])
            self.assertFalse(s.local_recovery(root)["local_recovery_inputs_present"])
            self.assertEqual(br.read_bytes(), b"test stock browser")

    def test_PE_detection_not_signature_verification(self):
        pe=bytearray(512)
        pe[:2]=b"MZ"
        struct.pack_into("<I",pe,60,64)
        pe[64:68]=b"PE\0\0"
        struct.pack_into("<H",pe,68,0x8664)
        struct.pack_into("<H",pe,84,240)
        struct.pack_into("<H",pe,88,0x20B)
        self.assertEqual(s.cert_table(pe),(0,0))
        struct.pack_into("<II",pe,232,448,16)
        self.assertEqual(s.cert_table(pe),(448,16))
        self.assertRaises(ValueError,s.cert_table,b"not an exe")

    def test_archive_uses_one_exact_regular_name(self):
        def make(name, payloads):
            raw=io.BytesIO()
            with zipfile.ZipFile(raw,"w") as z:
                z.writestr(name,b"MZ-test")
                for f in payloads:z.writestr(f,b"unexpected")
            return raw.getvalue()
        self.assertEqual(s.archive_body(make("hwigoat-rust.exe",[])),b"MZ-test")
        self.assertRaises(ValueError,s.archive_body,make("../hwigoat-rust.exe",[]))
        self.assertRaises(ValueError,s.archive_body,make("hwigoat-rust.exe",["second.exe"]))

    def test_fixed_entry_requires_reviewed_pins_and_exact_bundled_bytes(self):
        publisher = b"reviewed publisher pin"
        worker = b"worker fixture " + publisher
        dispatcher = b"dispatcher fixture " + s.digest(worker).encode("ascii")
        setup = b"setup fixture " + s.digest(dispatcher).encode("ascii") + s.digest(worker).encode("ascii")
        assets = dict(zip(s.FIXED_PE, (dispatcher, worker)))
        outer = b"successor fixture " + dispatcher + worker
        self.assertEqual(s.fixed_executables(assets, setup, outer, publisher),
                         {"Managed-Dispatcher.exe": dispatcher, "Managed-Worker.exe": worker})
        for unsafe in ((assets, setup, dispatcher, publisher),
                       (assets, setup, outer, b"wrong publisher"),
                       (assets, b"wrong setup pins", outer, publisher),
                       (dict(zip(s.FIXED_PE, (worker, dispatcher))), setup, outer, publisher),
                       (dict.fromkeys(s.FIXED_PE, worker), setup, outer, publisher)):
            self.assertRaises(ValueError, s.fixed_executables, *unsafe)

    def test_verification_only_uses_public_known_vector(self):
        # RFC 8032 test 1 (empty message). No signing/test private key.
        public=bytes.fromhex("d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a")
        sig=bytes.fromhex("e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
                          "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b")
        key=Ed25519PublicKey.from_public_bytes(public)
        encoded=s.base64.b64encode(sig)
        self.assertIsNone(s.signed(key,b"",encoded))
        self.assertRaises(InvalidSignature,s.signed,key,b"",encoded,s.CONTROL_DOMAIN)
        self.assertRaises(ValueError,s.strict_b64,encoded+b"\n",64)


if __name__ == "__main__":
    unittest.main()
