"""Tests for tools/prune_snapshots.py. Run from the project root:
    python3 -m unittest discover -s tests -v
"""
import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import prune_snapshots as ps  # noqa: E402

ALPHA = ["2026-11-06_0937.md", "2026-11-06_1237.md", "2026-11-09_0946.md", "2026-11-09_0946_2.md", "2026-11-10_1032.md"]


class SnapshotNameTest(unittest.TestCase):
    def test_orders_by_date_then_time_then_number_in_the_minute(self):
        names = ["2026-11-10_0930.md", "2026-11-09_1533_10.md", "2026-11-09_1533_2.md", "2026-11-09_1533.md",
                 "2026-11-09_0946.md", "2025-12-31_1545.md"]
        self.assertEqual(sorted(names, key=ps.snapshot_key),
                         ["2025-12-31_1545.md", "2026-11-09_0946.md", "2026-11-09_1533.md", "2026-11-09_1533_2.md",
                          "2026-11-09_1533_10.md", "2026-11-10_0930.md"])

    def test_other_files_are_not_snapshots(self):
        for name in ["README.md", ".gitkeep", "2026-11-09_1533.txt", "2026-11-09.md", "notes_2026-11-09_1533.md",
                     "2026-11-09_1533.md.bak", "2026-11-09_153.md"]:
            self.assertIsNone(ps.snapshot_key(name), name)


class OldestBeyondTest(unittest.TestCase):
    def test_deletes_the_oldest_first(self):
        shuffled = [ALPHA[3], ALPHA[0], ALPHA[4], ALPHA[2], ALPHA[1]]
        self.assertEqual(ps.oldest_beyond(shuffled, 3), ALPHA[:2])

    def test_nothing_to_delete_at_or_under_the_limit(self):
        self.assertEqual(ps.oldest_beyond(ALPHA, 5), [])
        self.assertEqual(ps.oldest_beyond(ALPHA, 30), [])
        self.assertEqual(ps.oldest_beyond([], 30), [])

    def test_other_files_do_not_count(self):
        self.assertEqual(ps.oldest_beyond(["README.md", ".gitkeep", *ALPHA], 5), [])
        self.assertEqual(ps.oldest_beyond(["README.md", *ALPHA], 4), ALPHA[:1])


class PruneTest(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self.research = self.root / "research"
        self.alpha = self.research / "alpha" / "snapshots"
        self.beta = self.research / "beta" / "snapshots"
        for folder, names in ((self.alpha, ALPHA + ["README.md"]), (self.beta, ALPHA[:2])):
            folder.mkdir(parents=True)
            for name in names:
                (folder / name).write_text("x")
        (self.alpha / "2026-11-11_1030.md").mkdir()  # a folder, not a snapshot file: left alone
        (self.research / "gamma").mkdir()  # a stock without a snapshots folder

    def tearDown(self):
        self._tmp.cleanup()

    def files(self, folder):
        return sorted(p.name for p in folder.iterdir() if p.is_file())

    def test_keeps_the_newest_in_each_folder(self):
        report = ps.prune(self.research, 3)
        self.assertEqual(self.files(self.alpha), sorted(ALPHA[2:] + ["README.md"]))
        self.assertEqual(self.files(self.beta), ALPHA[:2])
        self.assertTrue((self.alpha / "2026-11-11_1030.md").is_dir())
        self.assertEqual(report, [{"stock": "alpha", "count": 5, "deleted": ALPHA[:2]},
                                  {"stock": "beta", "count": 2, "deleted": []}])

    def test_running_again_deletes_nothing_more(self):
        ps.prune(self.research, 3)
        self.assertEqual([r["deleted"] for r in ps.prune(self.research, 3)], [[], []])

    def test_dry_run_deletes_nothing(self):
        report = ps.prune(self.research, 1, dry_run=True)
        self.assertEqual(report[0]["deleted"], ALPHA[:4])
        self.assertEqual(self.files(self.alpha), sorted(ALPHA + ["README.md"]))

    def test_keep_must_be_at_least_one(self):
        with self.assertRaises(ValueError):
            ps.prune(self.research, 0)
        self.assertEqual(self.files(self.alpha), sorted(ALPHA + ["README.md"]))

    def test_keep_setting_comes_from_the_watchlist(self):
        wl = self.root / "watchlist.json"
        wl.write_text(json.dumps({"snapshots_to_keep": 12, "stocks": []}))
        self.assertEqual(ps.keep_setting(wl), 12)
        wl.write_text(json.dumps({"stocks": []}))
        self.assertEqual(ps.keep_setting(wl), 30)
        self.assertEqual(ps.keep_setting(self.root / "missing.json"), 30)

    def test_summary_lines(self):
        text = ps.summary(ps.prune(self.research, 3, dry_run=True), 3, dry_run=True)
        self.assertEqual(text.splitlines(), [
            "Prune old snapshots: keep the newest 3 per stock",
            "",
            "- alpha: 5 snapshots, would delete the oldest 2: 2026-11-06_0937.md, 2026-11-06_1237.md",
            "- beta: 2 snapshots, nothing to delete",
        ])
        self.assertIn("deleted the oldest 2", ps.summary(ps.prune(self.research, 3), 3))

    def test_command_line_uses_the_watchlist_and_keep_overrides_it(self):
        wl = self.root / "watchlist.json"
        wl.write_text(json.dumps({"snapshots_to_keep": 4, "stocks": []}))
        base = ["--research-dir", str(self.research), "--watchlist", str(wl)]
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            ps.main(base + ["--dry-run"])
        self.assertIn("keep the newest 4 per stock", out.getvalue())
        self.assertEqual(len(self.files(self.alpha)), 6)  # dry run: nothing deleted
        with contextlib.redirect_stdout(io.StringIO()):
            ps.main(base + ["--keep", "2"])
        self.assertEqual(self.files(self.alpha), sorted(ALPHA[3:] + ["README.md"]))
        with self.assertRaises(SystemExit):
            ps.main(base + ["--keep", "0"])


if __name__ == "__main__":
    unittest.main()
