"""Offline tests. Never start the CEF source build."""
from pathlib import Path
import runpy
import unittest


BUILD = runpy.run_path(str(Path(__file__).resolve().parents[1] / "cef-browser/tools/build-codec-sdk.py"))


class BuildReceiptTests(unittest.TestCase):
    def test_exact_runtime_and_build(self):
        cmd = BUILD["command"](Path("new"))
        self.assertIn("--checkout=" + BUILD["REV"], cmd)
        self.assertIn("--branch=8127", cmd)
        self.assertIn("--x64-build", cmd)
        self.assertIn("--minimal-distrib-only", cmd)
        self.assertNotIn("--force-clean", cmd)
        stage = Path(__file__).resolve().parents[1] / "cef-browser/tools/stage-cef-158108-candidate.ps1"
        self.assertIn(BUILD["ARCHIVE"], stage.read_text(encoding="utf-8"))

    def test_rejects_wrong_or_ambiguous_flags(self):
        good = ('target_cpu="x64"\nis_official_build = true\n'
                'proprietary_codecs=true\nffmpeg_branding = "Chrome"\n')
        check = BUILD["check_args"]
        check(good)
        for bad in (good.replace("x64", "x86"), good.replace("Chrome", "Chromium"),
                    good.replace("proprietary_codecs=true", "proprietary_codecs=false"),
                    good + "proprietary_codecs=false", ""):
            with self.assertRaises(ValueError):
                check(bad)
