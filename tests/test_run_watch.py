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
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import run_watch as rw  # noqa: E402

MONDAY = dt.datetime(2026, 11, 9, 11, 45, tzinfo=dt.timezone(dt.timedelta(hours=-5)))


class FakeRunner:
    """Records each tool call and writes the files the real tool would write."""

    def __init__(self, research: Path, last_bar="2026-11-09", partial=True, fail=(), today_after=0, trade=None, error="HTTP Error 403: Forbidden", heals=99):
        self.calls, self.research, self.last_bar, self.partial, self.fail = [], research, last_bar, partial, set(fail)
        self.trade, self.error, self.heals = trade, error, heals
        self.today_after = today_after      # downloads before Yahoo has a bar for today

    def __call__(self, args, out_file, env):
        tool = Path(args[0]).name
        flag = lambda name: args[args.index(name) + 1] if name in args else None  # noqa: E731
        self.calls.append((tool, flag("--ticker")))
        if ((tool, flag("--ticker")) in self.fail or tool in self.fail) and self.calls.count(self.calls[-1]) <= self.heals:
            Path(out_file).write_text(self.error + "\n")
            return 1
        if tool == "technicals.py":
            ticker = flag("--ticker")
            waiting = self.calls.count((tool, ticker)) <= self.today_after
            Path(flag("--out-dir"), ticker.replace(".", "_") + "_technicals_latest.json").write_text(json.dumps(
                {"ticker": ticker, "generated_at": MONDAY.isoformat(), "last_bar_date": "2026-11-06" if waiting else self.last_bar,
                 "last_trade_date": self.trade, "last_bar_is_partial": self.partial and not waiting, "market_open_now": self.partial}))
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
                                        ("conditions.py", None), ("price_level.py", None), ("snapshot_facts.py", None)])
        self.assertEqual((res["status"], res["dates_due"], res["matters_due"]), ("ok", True, True))     # 11:45: everything but the odds
        (self.research / "alpha" / "open_matters.json").write_text(json.dumps({"checked": MONDAY.date().isoformat(), "matters": []}))
        res = self.run_one("alpha", FakeRunner(self.research))
        self.assertEqual((res["dates_due"], res["matters_due"]), (True, False))      # each file has its own date
        self.assertNotIn("Open matters", rw.summary([res], MONDAY))
        for name in ("underlying", "cdr", "levels", "conditions", "price_level", "facts"):
            self.assertTrue((self.root / "out" / "alpha" / f"{name}.txt").exists(), name)
        self.assertEqual(json.loads((self.root / "out" / "alpha" / "run.json").read_text()), res)

    def test_leftovers_of_an_earlier_run_are_removed(self):
        out = self.root / "out" / "alpha"
        out.mkdir(parents=True)
        for name in ("notes.json", "message.json"):
            (out / name).write_text("old")
        self.run_one("alpha", FakeRunner(self.research))
        self.assertFalse((out / "notes.json").exists() or (out / "message.json").exists())

    def test_the_next_session_odds_wait_for_3_30_pm(self):
        self.assertFalse(rw.odds_due(MONDAY, "15:30"))                        # 11:45
        self.assertFalse(rw.odds_due(MONDAY.replace(hour=15, minute=24), "15:30"))
        self.assertTrue(rw.odds_due(MONDAY.replace(hour=15, minute=26), "15:30"))   # a 15:30 run that starts early
        self.assertTrue(rw.odds_due(MONDAY.replace(hour=15, minute=30), "15:30"))
        late = MONDAY.replace(hour=15, minute=45)
        self.assertTrue(rw.odds_due(late, "15:30"))
        runner = FakeRunner(self.research)
        res = rw.watch_stock("alpha", self.research, "data/yahoo", self.root / "out", {}, retry_wait=0, runner=runner,
                             now=late, logger=lambda p, t: None)
        self.assertEqual(runner.calls[-1], ("next_session.py", "AAA"))
        text = rw.summary([res], late)
        self.assertIn("Dates to update this week: alpha\nOpen matters to check this week: alpha\n", text)
        self.assertIn("Commit message: Watch snapshot 2026-11-09 15:45 ET: AAA", text)

    def test_dates_and_open_matters_are_due_once_a_week(self):
        path = self.root / "dates.json"
        monday = dt.date(2026, 11, 9)
        self.assertTrue(rw.check_due(path, monday))                           # no file yet
        path.write_text(json.dumps({"checked": "2026-11-06", "dates": []}))   # last Friday
        self.assertTrue(rw.check_due(path, monday))
        self.assertTrue(rw.check_due(path, monday + dt.timedelta(days=1)))    # Monday was a holiday
        path.write_text(json.dumps({"checked": "2026-11-09", "dates": []}))
        self.assertFalse(rw.check_due(path, monday + dt.timedelta(days=4)))
        self.assertTrue(rw.check_due(path, monday + dt.timedelta(days=7)))

    def test_stock_without_cdr_skips_that_step(self):
        runner = FakeRunner(self.research)
        self.run_one("beta", runner)
        self.assertNotIn(("technicals.py", None), runner.calls)
        self.assertEqual([c[0] for c in runner.calls].count("technicals.py"), 1)

    def test_holiday_leaves_one_note_a_day_and_stops(self):
        closed = lambda: FakeRunner(self.research, last_bar="2026-11-06", partial=False)  # noqa: E731
        runner = closed()
        res = self.run_one("alpha", runner)
        self.assertEqual(res["status"], "market closed today")
        self.assertEqual(Path(res["note"]).read_text(encoding="utf-8"), "Market closed today, no snapshot. 今天休市，没有快照。\n")
        self.assertEqual(runner.calls, [("technicals.py", "AAA")])
        self.assertEqual(self.logged, [])   # a closed day adds no row to the snapshot log
        self.assertIsNone(self.run_one("alpha", closed())["note"])           # the next run of the same day
        self.assertEqual(len(list((self.research / "alpha" / "snapshots").iterdir())), 1)
        res = self.run_one("alpha", closed(), allow_closed=True)
        self.assertEqual(res["status"], "ok")

    def test_data_failure_is_retried_then_noted(self):
        fail = {("technicals.py", "AAA")}
        runner = FakeRunner(self.research, fail=fail)
        res = self.run_one("alpha", runner)
        self.assertEqual(runner.calls, [("technicals.py", "AAA"), ("technicals.py", "AAA")])
        self.assertEqual(res["status"], "data failed")
        self.assertIn("data failed (HTTP Error 403: Forbidden)", rw.summary([res], MONDAY))
        self.assertEqual(Path(res["note"]).read_text(encoding="utf-8"), "No snapshot: the price download failed (HTTP Error 403: Forbidden). 没有快照：股价下载失败。\n")
        self.assertIsNone(res["missing_close"])
        res = self.run_one("alpha", FakeRunner(self.research, fail=fail, error="urllib.error.URLError: <timed out>"))
        self.assertIn("failed (<timed out>).", Path(res["note"]).read_text(encoding="utf-8"))

    def test_a_run_right_after_the_open_waits_for_todays_prices(self):
        runner = FakeRunner(self.research, today_after=2)
        res = self.run_one("alpha", runner)
        self.assertEqual((res["status"], res["session"]), ("ok", "open"))
        self.assertEqual(runner.calls.count(("technicals.py", "AAA")), 3)
        self.assertEqual(len(self.logged), 1)
        runner = FakeRunner(self.research, today_after=99)
        res = self.run_one("alpha", runner)
        self.assertEqual(res["status"], "data failed")                              # not "market closed", and no old figures
        self.assertIn("no prices for today yet", rw.summary([res], MONDAY))
        self.assertEqual(runner.calls, [("technicals.py", "AAA")] * (1 + rw.WAIT_FOR_TODAY))
        self.assertEqual(self.logged, [])
        self.assertIn("没有快照：已经开盘，但雅虎还没有今天的股价。", Path(res["note"]).read_text(encoding="utf-8"))

    def test_a_missing_close_is_tried_again_and_never_called_a_holiday(self):
        gone = "ValueError: Yahoo has no closing price for 2026-11-06"
        runner = FakeRunner(self.research, fail={("technicals.py", "AAA")}, error=gone, heals=3)
        self.assertEqual(self.run_one("alpha", runner)["status"], "ok")
        self.assertEqual(runner.calls.count(("technicals.py", "AAA")), 4)
        every = [("technicals.py", "AAA")] * (1 + rw.WAIT_FOR_TODAY)
        for runner, day in ((FakeRunner(self.research, fail={("technicals.py", "AAA")}, error=gone), "2026-11-06"),
                            (FakeRunner(self.research, last_bar="2026-11-06", partial=False, trade="2026-11-09"), "2026-11-09")):
            res = self.run_one("alpha", runner)
            self.assertEqual((res["status"], runner.calls, self.logged), ("data failed", every, []))
            self.assertIn(f"Yahoo has no closing price for {day}", res["error"])
            self.assertEqual(res["missing_close"], day)
            self.assertEqual(Path(res["note"]).read_text(encoding="utf-8"), f"No snapshot: Yahoo has no closing price for {day}. 没有快照：雅虎缺 {day} 的收盘价。\n")

    def test_all_stocks_share_one_waiting_time(self):
        gone, waits, tries = "ValueError: Yahoo has no closing price for 2026-11-06", [rw.WAIT_IN_ALL], []
        for _ in range(8):
            runner = FakeRunner(self.research, fail={"technicals.py"}, error=gone)
            self.assertEqual(self.run_one("alpha", runner, waits=waits)["status"], "data failed")
            tries.append(len(runner.calls))
        self.assertEqual(tries, [7, 5, 2, 2, 2, 2, 2, 2])           # everyone gets a second try
        self.assertLessEqual((sum(tries[:6]) - 6) * 30, 450)         # six stocks have to fit into the routine's 10 minutes
        self.assertEqual(self.run_one("alpha", FakeRunner(self.research), waits=[0])["status"], "ok")

    def test_the_run_hands_the_same_waiting_time_to_every_stock(self):
        seen = []
        (self.root / "watchlist.json").write_text(json.dumps({"stocks": [{"slug": "alpha"}, {"slug": "beta"}]}))
        argv = ["run_watch.py", "--watchlist", str(self.root / "watchlist.json"), "--research-dir", str(self.research), "--out", str(self.root / "out")]
        def stock(slug, *args, waits, **kw):
            seen.append(waits)
            return {"slug": slug, "ticker": slug, "status": "ok", "out": "x", "note": None}
        with mock.patch.object(rw, "watch_stock", side_effect=stock), mock.patch.object(sys, "argv", argv), mock.patch("builtins.print"):
            rw.main()
        self.assertEqual(seen, [[rw.WAIT_IN_ALL]] * 2)
        self.assertIs(seen[0], seen[1])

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
        self.assertIn("- alpha (AAA, CDR AAA.TO): ok | tool outputs in", text)
        self.assertIn("- beta (BBB): market closed today | note written to", text)
        self.assertTrue(text.endswith("Commit message: Watch snapshot 2026-11-09 11:45 ET: AAA, BBB"))


if __name__ == "__main__":
    unittest.main()
