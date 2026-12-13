import copy
import unittest
import urllib.request

from compare_video import byte_range, serve, summarize, validate


def recording():
    return {"codec": "vp9", "lane": "cef-html-default", "pid": 10, "repeat": 1,
            "first_frame": {"id": "doc", "media": 0, "current": 0, "frames": 1,
                            "width": 1280, "height": 720, "rate": 1, "wall": 0},
            "stream_sha256": "a" * 64, "samples": [
                {"id": "doc", "live": True, "width": 1280, "height": 720, "rate": 1,
                 "frames": i * 30, "total": i * 30, "dropped": 0, "media": i, "wall": i, "current": i,
                 "private_bytes": 300, "processes": [
                    {"pid": 10, "parent": 1, "created_filetime_100ns": 123, "image": "hwigoatrustcef.exe",
                     "private_bytes": 100, "working_set": 120},
                    {"pid": 11, "parent": 10, "created_filetime_100ns": 124, "image": "hwigoatrustcef.exe",
                     "private_bytes": 200, "working_set": 245}]}
                for i in range(4, 10)]}


class VideoTests(unittest.TestCase):
    def test_ranged_delivery(self):
        self.assertEqual(byte_range("bytes=-4", 6), (2, 5))
        self.assertEqual(byte_range("bytes=1-", 6), (1, 5))
        for h in ("bytes=7-", "bytes=3-1", "bytes=-0", "bytes=0-1,3-4"):
            with self.assertRaises(ValueError):
                byte_range(h, 6)
        with serve(b"abcdef", "h264") as (url, events):
            conn = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            req = urllib.request.Request(url + "/stream", headers={"Range": "bytes=2-4"})
            with conn.open(req, timeout=4) as response:
                self.assertEqual(response.status, 206)
                self.assertEqual(response.headers["Content-Range"], "bytes 2-4/6")
                self.assertEqual(response.headers["Content-Type"], "video/mp4")
                self.assertEqual(response.read(), b"cde")
            with conn.open(url + "/sample", data=b'{"media":4}', timeout=4) as res:
                self.assertEqual(res.status, 204)
            self.assertEqual(events.get(timeout=1)["media"], 4)

    def test_rejects_invalid_playback(self):
        self.assertEqual(validate(recording()), 30)
        for key, value in (("live", False), ("width", 640), ("height", 480),
                           ("rate", .5), ("media", 0), ("id", "reloaded"), ("frames", 20),
                           ("dropped", 5), ("private_bytes", 299)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                row = recording()
                row["samples"][3][key] = value
                validate(row)
        with self.assertRaises(ValueError):
            row = recording()
            for s in row["samples"]:
                s["frames"] = s["media"] * 24
            validate(row)

    def test_rejects_missing_or_unrelated_processes(self):
        for key, value in (("pid", 10), ("parent", 46), ("image", "other.exe"),
                           ("working_set", 0), ("created_filetime_100ns", 122),
                           ("created_filetime_100ns", 125)):
            with self.subTest(key=key), self.assertRaises(ValueError):
                row = recording()
                row["samples"][1]["processes"][1][key] = value
                validate(row)

    def test_no_substitution_between_lanes_or_codecs(self):
        digest = "a" * 64
        rows = [dict(recording(), repeat=i) for i in range(1, 4)]
        self.assertEqual(set(summarize(rows, "vp9", digest)), {"cef-html-default"})
        self.assertEqual(summarize(rows, "h264", digest), {})
        self.assertEqual(summarize(rows[:2], "vp9", digest), {})
        self.assertEqual(summarize(rows, "vp9", "b" * 64), {})
        for bad in ({"lane": "cef-native-option"}, {"error": "decoder error"}, {"repeat": 2}):
            other = copy.deepcopy(rows)
            other[0].update(bad)
            self.assertEqual(summarize(other, "vp9", digest), {})


if __name__ == "__main__":
    unittest.main()
