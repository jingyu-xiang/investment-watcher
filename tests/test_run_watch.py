"""Tests for tools/run_watch.py with a fake tool runner. Run from the project root:
    python3 -m unittest discover -s tests -v
"""
import datetime as dt
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import run_watch as rw  # noqa: E402

MONDAY = dt.datetime(2026, 11, 9, 11, 45, tzinfo=dt.timezone(dt.timedelta(hours=-5)))


class FakeRunner:
    """Records each tool call and writes the files the real tool would write."""

    def __init__(self, research: Path, last_bar="2026-11-09", partial=True, fail=()):
        self.calls, self.research, self.last_bar, self.partial, self.fail = [], research, last_bar, partial, set(fail)

    def __call__(self, args, out_file, env):
        tool = Path(args[0]).name
        flag = lambda name: args[args.index(name) + 1] if name in args else None  # noqa: E731
        self.calls.append((tool, flag("--ticker")))
        if (tool, flag("--ticker")) in self.fail or tool in self.fail:
            Path(out_file).write_text("HTTP Error 403: Forbidden\n")
            return 1
        if tool == "technicals.py":
            ticker = flag("--ticker")
            Path(flag("--out-dir"), ticker.replace(".", "_") + "_technicals_latest.json").write_text(json.dumps(
                {"ticker": ticker, "generated_at": MONDAY.isoformat(), "last_bar_date": self.last_bar,
                 "last_bar_is_partial": self.partial}))
        if tool == "snapshot_facts.py":
            Path(out_file).write_text(f"Check time: ...\nSnapshot file: {flag('--snapshot-dir')}/2026-11-09_1145.md\n")
            return 0
        Path(out_file).write_text("ok\n")
        return 0


class RunWatch(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.research = self.root / "research"
        for slug, tk, cdr in (("alpha", "AAA", "AAA.TO"), ("beta", "BBB", None)):
            d = self.research / slug
            d.mkdir(parents=True)
            cfg = {"underlying": tk, "benchmarks": "SPY,QQQ", "conditions": []}
            if cdr:
                cfg["cdr_yahoo_symbol"] = cdr
            (d / "watch_config.json").write_text(json.dumps(cfg))

    def tearDown(self):
        self.tmp.cleanup()

    def run_one(self, slug, runner, **kw):
        self.logged = []
        return rw.watch_stock(slug, self.research, "data/yahoo", self.root / "out", {}, retry_wait=0,
                              runner=runner, now=MONDAY, logger=lambda path, t: self.logged.append(path), **kw)

    def test_runs_each_tool_once_in_order(self):
        runner = FakeRunner(self.research)
        res = self.run_one("alpha", runner)
        self.assertEqual([Path(p).name for p in self.logged], ["AAA_snapshot_log.csv"])
        self.assertEqual(runner.calls, [("technicals.py", "AAA"), ("technicals.py", "AAA.TO"), ("entry_levels.py", "AAA"),
                                        ("conditions.py", None), ("snapshot_facts.py", None)])
        self.assertEqual(res["status"], "ok")
        self.assertTrue(res["snapshot"].endswith("research/alpha/snapshots/2026-11-09_1145.md"))
        for name in ("underlying", "cdr", "levels", "conditions", "facts"):
            self.assertTrue((self.root / "out" / "alpha" / f"{name}.txt").exists(), name)

    def test_next_session_odds_only_from_3_30_pm(self):
        self.assertFalse(rw.odds_due(MONDAY, "15:30"))                        # 11:45
        self.assertFalse(rw.odds_due(MONDAY.replace(hour=15, minute=24), "15:30"))
        self.assertTrue(rw.odds_due(MONDAY.replace(hour=15, minute=26), "15:30"))   # a 15:30 run that starts early
        self.assertTrue(rw.odds_due(MONDAY.replace(hour=15, minute=30), "15:30"))
        late = MONDAY.replace(hour=15, minute=45)
        self.assertTrue(rw.odds_due(late, "15:30"))
        self.assertFalse(rw.odds_due(late, None))
        runner = FakeRunner(self.research)
        self.logged = []
        res = rw.watch_stock("alpha", self.research, "data/yahoo", self.root / "out", {}, retry_wait=0, runner=runner,
                             now=late, logger=lambda p, t: None)
        self.assertEqual(runner.calls[-1], ("next_session.py", "AAA"))
        self.assertTrue(res.get("odds"))
        self.assertIn("next-session odds included", rw.summary([res], late))

    def test_stock_without_cdr_skips_that_step(self):
        runner = FakeRunner(self.research)
        self.run_one("beta", runner)
        self.assertNotIn(("technicals.py", None), runner.calls)
        self.assertEqual([c[0] for c in runner.calls].count("technicals.py"), 1)

    def test_holiday_writes_note_and_stops(self):
        runner = FakeRunner(self.research, last_bar="2026-11-06", partial=False)
        res = self.run_one("alpha", runner)
        self.assertEqual(res["status"], "market closed today")
        self.assertEqual(runner.calls, [("technicals.py", "AAA")])
        self.assertEqual(self.logged, [])   # a closed day adds no row to the snapshot log
        self.assertEqual(Path(res["snapshot"]).read_text(), "Market closed today, no snapshot.\n")
        res = self.run_one("alpha", FakeRunner(self.research, last_bar="2026-11-06", partial=False), allow_closed=True)
        self.assertEqual(res["status"], "ok")

    def test_data_failure_is_retried_then_noted(self):
        runner = FakeRunner(self.research, fail={("technicals.py", "AAA")})
        res = self.run_one("alpha", runner)
        self.assertEqual(runner.calls, [("technicals.py", "AAA"), ("technicals.py", "AAA")])
        self.assertEqual(res["status"], "data failed")
        self.assertIn("HTTP Error 403", Path(res["snapshot"]).read_text())

    def test_failed_later_step_is_reported(self):
        res = self.run_one("alpha", FakeRunner(self.research, fail={"conditions.py"}))
        self.assertEqual(res["status"], "ok, but these steps failed: conditions")

    def test_watchlist_and_summary(self):
        wl = {"stocks": [{"slug": "alpha"}, {"slug": "beta", "enabled": False}]}
        self.assertEqual(rw.enabled_stocks(wl), ["alpha"])
        self.assertEqual(rw.enabled_stocks(wl, only="beta"), ["beta"])
        with self.assertRaises(SystemExit):
            rw.enabled_stocks(wl, only="gamma")
        res = [self.run_one("alpha", FakeRunner(self.research)),
               self.run_one("beta", FakeRunner(self.research, last_bar="2026-11-06", partial=False))]
        text = rw.summary(res, MONDAY)
        self.assertIn("- alpha (AAA, CDR AAA.TO): ok | write the snapshot to", text)
        self.assertIn("- beta (BBB): market closed today | note already written to", text)
        self.assertTrue(text.endswith("Commit message: Watch check 2026-11-09 11:45 ET: AAA, BBB"))


if __name__ == "__main__":
    unittest.main()
