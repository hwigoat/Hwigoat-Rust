import unittest

from test_compare_video import recording
from video_evidence import proof, role, profile


class ProcessTests(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(role('app.exe --type=renderer --url=a'), "renderer")
        self.assertEqual(role('app.exe --type=utility --utility-sub-type=network.mojom.NetworkService'), "network")
        self.assertEqual(role('app.exe --type=gpu-process'), "gpu-process")
        self.assertEqual(role('app.exe --type=unknown-service'), "other")

    def test_first_and_last(self):
        row = recording()
        for s in row["samples"]:
            s["current"] = s["media"]
            for p in s["processes"]:
                p["role"] = "app" if p["pid"] == 10 else "renderer"
        row["first_frame"] = dict(row["samples"][0], media=0, current=0, frames=1, wall=0)
        self.assertIn("f270", proof(row))
        self.assertEqual(profile([row])["renderer"], 200 / 1048576)
        for key, value in (("id", "other"), ("current", 4), ("frames", 0), ("media", 4)):
            with self.assertRaises(ValueError):
                proof(dict(row, first_frame=dict(row["first_frame"], **{key: value})))
