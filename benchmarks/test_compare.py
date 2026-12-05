import unittest
from urllib.request import urlopen

from compare import Fixture, descendants, median_private, MIB, report, rgb


class BenchTests(unittest.TestCase):
    def test_fixture_assigns_stable_visit_labels_but_not_document_tokens(self):
        with Fixture() as fixture:
            address = fixture.address("cef-1-1", 1)
            with urlopen(address, timeout=3) as r:
                self.assertEqual(r.headers["Cache-Control"], "no-store")
                self.assertIn(b"getRandomValues", r.read())
            with urlopen(address.replace("/page/", "/paint/") + "/123456abcdef", timeout=3) as r:
                self.assertEqual(r.status, 204)
            self.assertEqual(fixture.wait("cef-1-1", 1), "123456abcdef")
            self.assertTrue(fixture.loaded_once("cef-1-1", 1))
        self.assertEqual(len({rgb(i) for i in range(1, 21)}), 20)

    def test_memory_scope_and_sample_median(self):
        rows = {9: (1, "browser"), 10: (9, "child"), 11: (10, "grandchild"), 12: (1, "other-browser")}
        self.assertEqual(descendants(rows, 9), {9, 10, 11})
        self.assertEqual(median_private([{"private_bytes": [MIB, 3*MIB]}, {"private_bytes": [4*MIB]}]), 3)

    def test_never_prints_unmatched_or_unobserved_comparisons(self):
        rows = [{"browser": name, "tabs": 5, "private_bytes": [MIB], "warm_pixels_ms": []}
                for name in ("webview2", "cef") for _ in range(3)]
        summary = report(rows, [])
        self.assertIn("| 5 | 3 / 3 | 1.0 | 1.0 | +0.0% | not measured | not measured |", summary)
        self.assertIn("| 5 | 3 RC / 2 Beta; incomplete | —", report(rows[:-1], []))


if __name__ == "__main__":
    unittest.main()
