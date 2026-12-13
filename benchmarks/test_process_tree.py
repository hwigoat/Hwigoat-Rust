import unittest
from compare import descendants


class CreationTimeTests(unittest.TestCase):
    def test_reused_pid_prunes_stale_branches_not_browser_descendants(self):
        rows = {4408: (991, "app"), 704: (4408, "renderer"),
                716: (704, "stale"), 844: (704, "stale"), 991: (716, "unrelated"),
                990: (704, "helper"), 992: (990, "helper"), 710: (4408, "gpu")}
        starts = {4408: 400, 704: 401, 716: 41, 844: 42, 991: 700, 990: 401, 992: 405, 710: 402}
        visited = []

        def read(pid, parent_start):
            visited.append(pid)
            return starts[pid]
        self.assertEqual(descendants(rows, 4408, read), {4408, 704, 990, 992, 710})
        self.assertNotIn(991, visited)

    def test_fails_closed_on_missing_evidence(self):
        rows = {1: (5, "app"), 2: (1, "worker")}
        with self.assertRaises(ValueError):
            descendants(rows, 1, lambda pid, _: 1 if pid == 1 else 0)
        with self.assertRaises(ValueError):
            descendants(rows, 3, lambda pid, _: 1)
