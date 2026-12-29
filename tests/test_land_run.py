"""Tests for tools/land_run.py, with throwaway git repositories. Run from the project root:
    python3 -m unittest discover -s tests -v
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import land_run as lr  # noqa: E402

BRANCH = "claude/affectionate-goodall-abc123"


class LandRun(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        root = Path(self.tmp.name)
        self.remote, self.repo = root / "remote.git", root / "repo"
        lr.git("init", "--quiet", "--bare", "-b", "main", str(self.remote), cwd=root)
        lr.git("clone", "--quiet", str(self.remote), str(self.repo), cwd=root)
        for key, value in (("user.name", "Test"), ("user.email", "test@example.com"), ("core.autocrlf", "false"),
                           ("commit.gpgsign", "false")):
            lr.git("config", key, value, cwd=self.repo)
        lr.git("checkout", "--quiet", "-B", "main", cwd=self.repo)
        self.commit("start", {"research/log.csv": "a\n", "tools/x.py": "1\n"})
        self.push("main")

    def tearDown(self):
        self.tmp.cleanup()

    def commit(self, message, files):
        for name, text in files.items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        lr.git("add", "-A", cwd=self.repo)
        lr.git("commit", "--quiet", "-m", message, cwd=self.repo)
        return lr.git("rev-parse", "HEAD", cwd=self.repo).stdout.strip()

    def push(self, branch):
        lr.git("push", "--quiet", "origin", f"HEAD:refs/heads/{branch}", cwd=self.repo)

    def on_main(self):
        return lr.git("log", "--format=%s", "main", cwd=self.remote).stdout.split("\n")[:-1]

    def stray_run(self, files):
        """A run committed on a side branch and pushed only there."""
        lr.git("checkout", "--quiet", "-B", BRANCH, cwd=self.repo)
        sha = self.commit("Watch check", files)
        self.push(BRANCH)
        return sha

    def move_main(self, files):
        lr.git("checkout", "--quiet", "main", cwd=self.repo)
        self.commit("Other push", files)
        self.push("main")

    def land(self, sha):
        return lr.land(sha, self.repo, attempts=2, wait=0)

    def test_a_stray_run_is_added_to_main_unchanged(self):
        sha = self.stray_run({"research/snap.md": "x\n"})
        self.assertIn("Added to main", self.land(sha))
        self.assertEqual(lr.git("rev-parse", "main", cwd=self.remote).stdout.strip(), sha)

    def test_it_goes_on_top_when_main_has_moved(self):
        sha = self.stray_run({"research/snap.md": "x\n"})
        self.move_main({"research/other.md": "y\n"})
        self.assertIn("Added to main", self.land(sha))
        self.assertEqual(self.on_main(), ["Watch check", "Other push", "start"])

    def test_a_run_that_reached_main_is_left_alone(self):
        sha = self.stray_run({"research/snap.md": "x\n"})
        self.push("main")
        self.assertIn("Already on main", self.land(sha))
        self.assertEqual(self.on_main(), ["Watch check", "start"])

    def test_the_same_changes_under_another_commit_are_not_added_twice(self):
        sha = self.stray_run({"research/snap.md": "x\n"})
        self.move_main({"research/snap.md": "x\n"})
        self.assertIn("same changes", self.land(sha))
        self.assertEqual(self.on_main(), ["Other push", "start"])

    def test_code_changes_are_refused(self):
        sha = self.stray_run({"research/snap.md": "x\n", "tools/x.py": "2\n"})
        with self.assertRaisesRegex(lr.Refused, "tools/x.py"):
            self.land(sha)
        self.assertEqual(self.on_main(), ["start"])

    def test_a_conflict_is_refused_and_main_stays_as_it_was(self):
        sha = self.stray_run({"research/log.csv": "a\nrun\n"})
        self.move_main({"research/log.csv": "a\nother\n"})
        with self.assertRaisesRegex(lr.Refused, "conflicts"):
            self.land(sha)
        self.assertEqual(self.on_main(), ["Other push", "start"])


if __name__ == "__main__":
    unittest.main()
