"""Tests for tools/next_session.py. Run from the project root:
    python3 -m unittest discover -s tests -v
"""
import datetime as dt
import math
import os
import random
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import next_session as ns  # noqa: E402
from technicals import rsi  # noqa: E402


def daily(n=700, sigma=0.03, seed=5):
    rng, c, bars = random.Random(seed), 100.0, []
    for i in range(n):
        o = c
        c = o * math.exp(rng.gauss(0, sigma))
        bars.append({"date": (dt.date(2020, 1, 1) + dt.timedelta(days=i)).isoformat(), "open": o,
                     "high": max(o, c) * (1 + abs(rng.gauss(0, sigma / 2))),
                     "low": min(o, c) * (1 - abs(rng.gauss(0, sigma / 2))), "close": c, "volume": 1})
    return bars


class Basics(unittest.TestCase):
    def test_wilson(self):
        lo, hi = ns.wilson(50, 100)
        self.assertTrue(0.39 < lo < 0.41 and 0.59 < hi < 0.61)
        self.assertIsNone(ns.wilson(0, 0))

    def test_outcome(self):
        self.assertEqual(ns.outcome(100, 105, 100, 104), "up_only")
        self.assertEqual(ns.outcome(100, 100, 95, 96), "down_only")
        self.assertEqual(ns.outcome(100, 103, 98, 101), "both_up")
        self.assertEqual(ns.outcome(100, 103, 98, 99), "both_down")

    def test_rsi_threshold_lands_on_the_level(self):
        closes = [b["close"] for b in daily(80)]
        th = ns.rsi_close_threshold(closes, 30)
        self.assertIsNotNone(th)
        if th < closes[-1]:
            self.assertAlmostEqual(rsi(closes + [th])[-1], 30, places=6)
            self.assertLess(rsi(closes + [th * 0.999])[-1], 30)

    def test_walk_forward_finds_no_skill_in_coin_flips(self):
        rng = random.Random(1)
        rows = [{"next_up": rng.random() < 0.5, "f": rng.choice("abcde")} for _ in range(4000)]
        w = ns.walk_forward(rows, lambda r: r["f"])
        self.assertLess(abs(w["skill_vs_base_rate"]), 0.01)
        self.assertLess(abs(w["accuracy"] - 0.5), 0.03)


class Intraday(unittest.TestCase):
    def payload(self, day, start_et_hour, closes):
        base = dt.datetime(day.year, day.month, day.day, 9, 30, tzinfo=ns.ET)
        ts = [int((base + dt.timedelta(hours=i)).timestamp()) for i in range(len(closes))]
        return {"chart": {"result": [{"meta": {}, "timestamp": ts, "indicators": {"quote": [{
            "open": closes, "high": [c + 0.5 for c in closes], "low": [c - 0.5 for c in closes],
            "close": closes, "volume": [1] * len(closes)}]}}]}}

    def test_times_are_new_york_time_in_summer_and_winter(self):
        for day in (dt.date(2026, 7, 15), dt.date(2026, 1, 15)):
            sessions = ns.intraday_sessions(self.payload(day, 9, [100, 101, 102]))
            bars = sessions[day.isoformat()]
            self.assertEqual(ns.bucket_label(bars[0]["t"], 60), "9:30-10:30")
            self.assertEqual(ns.bucket_label(bars[2]["t"], 60), "11:30-12:30")

    def test_session_path_order_and_turn(self):
        day = dt.date(2026, 7, 15)
        bars = ns.intraday_sessions(self.payload(day, 9, [101, 104, 99, 98, 100]))[day.isoformat()]
        p = ns.session_path(bars, prev_close=100.0)
        self.assertEqual(p["kind"], "both_down")
        self.assertEqual(p["order"], "up_first")
        self.assertEqual(ns.bucket_label(p["turn_t"], 60), "10:30-11:30")   # the high, before the fall
        self.assertEqual(ns.bucket_label(p["cross_t"], 60), "11:30-12:30")  # first trade back below 100
        self.assertEqual(ns.bucket_label(dt.datetime(2026, 7, 15, 15, 30, tzinfo=ns.ET), 60), "15:30-16:00")


class Build(unittest.TestCase):
    def test_build_closed_and_open_market(self):
        bars = daily()
        r = ns.build("XYZ", {"symbol": "XYZ"}, bars, now=0)
        self.assertFalse(r["reference"]["partial"])
        self.assertEqual(r["history"]["to"], bars[-2]["date"])
        self.assertGreater(r["stats"]["all"]["n"], 400)
        self.assertAlmostEqual(sum(r["stats"]["all"]["outcomes"].values()), 1.0)
        now = time.time()
        bars[-1]["date"] = dt.datetime.fromtimestamp(now, ns.ET).date().isoformat()
        meta = {"symbol": "XYZ", "currentTradingPeriod": {"regular": {"start": now - 60, "end": now + 60}}}
        r2 = ns.build("XYZ", meta, bars, now=now)
        self.assertTrue(r2["reference"]["partial"])
        self.assertEqual(r2["history"]["to"], bars[-3]["date"])   # the session before today is still open-ended

    def test_condition_estimates(self):
        bars = daily()
        cfg = {"conditions": [{"label": "dip {k}", "type": "dip_below_prev_close", "k": 1.5},
                              {"label": "drop", "type": "day_change_at_or_below", "value": -5},
                              {"label": "above 5d", "type": "close_above_sma", "sma": 5},
                              {"label": "rsi", "type": "rsi_below", "value": 30}]}
        r = ns.build("XYZ", {"symbol": "XYZ"}, bars, cfg, now=0)
        shares = [c["all"] for c in r["conditions"]]
        self.assertTrue(all(0 <= s <= 1 for s in shares))
        self.assertEqual(r["conditions"][0]["label"], "dip 1.5")


if __name__ == "__main__":
    unittest.main()
