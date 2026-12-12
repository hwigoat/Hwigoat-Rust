"""Synthetic unit tests of acceptance logic, not performance evidence."""
import unittest
from compare_chrome import LANES, COUNTS, summarize


def fixture():
    rows = []
    for count in COUNTS:
        for lane, size in zip(LANES, (100, 110, 85)):
            for repeat in range(1, 4):
                row = {"browser": lane, "trial": repeat, "tabs": count,
                       "private_bytes": [size]*6, "first_paint_ms": 100,
                       "warm_pixels_ms": [20]*count if count > 1 else []}
                if lane.startswith("cef-"):
                    row.update(chrome_mode_verified=lane[4:], process_counts=[1]*6,
                               process_tree_samples=[[{"pid": 1, "private_bytes": size}]]*6)
                rows.append(row)
    return rows


class AcceptanceTest(unittest.TestCase):
    def test_complete_and_targets(self):
        complete, passed, report = summarize(fixture())
        self.assertTrue(complete and passed)
        self.assertIn("PASS", report)

    def test_missing_or_duplicate_trial(self):
        rows = fixture()
        self.assertFalse(summarize(rows[:-1])[0])
        rows[-1]["trial"] = 2
        self.assertFalse(summarize(rows)[0])

    def test_wrong_mode_or_nonreconciling_tree_fails(self):
        rows = fixture()
        native = next(r for r in rows if r["browser"] == "cef-native")
        native["chrome_mode_verified"] = "html"
        with self.assertRaises(ValueError):
            summarize(rows)
        native["chrome_mode_verified"] = "native"
        native["process_tree_samples"][0][0]["private_bytes"] += 1
        with self.assertRaises(ValueError):
            summarize(rows)

    def test_no_credit_for_target_miss(self):
        rows = fixture()
        for row in rows:
            if row["browser"] == "cef-native" and row["tabs"] == 5:
                row["private_bytes"] = [95]*6
                row["process_tree_samples"] = [[{"pid": 1, "private_bytes": 95}]]*6
        complete, passed, report = summarize(rows)
        self.assertTrue(complete)
        self.assertFalse(passed)
        self.assertIn("FAIL", report)


if __name__ == "__main__":
    unittest.main()
