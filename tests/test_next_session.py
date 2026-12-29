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


def minutes(day, start, prices, step=1):
    t0 = dt.datetime.fromisoformat(day).replace(hour=start[0], minute=start[1], tzinfo=ns.ET)
    return [(t0 + dt.timedelta(minutes=i * step), p) for i, p in enumerate(prices)]


class Basics(unittest.TestCase):
    def test_wilson(self):
        lo, hi = ns.wilson(50, 100)
        self.assertTrue(0.39 < lo < 0.41 and 0.59 < hi < 0.61)
        self.assertIsNone(ns.wilson(0, 0))

    def test_outcome_against_a_level(self):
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

    def test_higher_level_means_fewer_sessions_above_it(self):
        rows, _ = ns.daily_rows(daily())
        hist = [r for r in rows[ns.START:-1] if r["sigma"]]
        low, mid, high = (ns.slice_stats(hist, x) for x in (-1.0, 0.0, 1.0))
        self.assertGreater(low["close_above"], mid["close_above"])
        self.assertGreater(mid["close_above"], high["close_above"])
        self.assertGreater(low["outcomes"]["up_only"], high["outcomes"]["up_only"])
        for s in (low, mid, high):
            self.assertAlmostEqual(sum(s["outcomes"].values()), 1.0)


class Reference(unittest.TestCase):
    DAY = "2026-11-09"

    def test_cad_price_converts_with_the_ratio_at_the_cdrs_trade_minute(self):
        stock = minutes(self.DAY, (15, 20), [190.0, 191.0, 192.0, 193.0, 194.0, 195.0, 196.0, 197.0, 198.0, 199.0, 200.0, 201.0])
        cdr = [(dt.datetime.fromisoformat(self.DAY).replace(hour=15, minute=25, tzinfo=ns.ET), 15.0),
               (dt.datetime.fromisoformat(self.DAY).replace(hour=15, minute=31, tzinfo=ns.ET), 15.9)]
        r = ns.resolve_reference(201.0, stock, cdr, "15:30", self.DAY, price_cad=15.6, price_usd=None, fallback_ratio=None)
        self.assertEqual(r["cdr_time"], "15:25")            # the CDR's last trade before 15:30
        self.assertAlmostEqual(r["ratio"], 15.0 / 195.0)    # the stock's price in that same minute
        self.assertAlmostEqual(r["stock_ref"], 199.0)        # the stock's price as of 15:30 (the 15:29 bar)
        self.assertAlmostEqual(r["level_usd"], 15.6 / (15.0 / 195.0))
        self.assertEqual(r["level_cad"], 15.6)

    def test_without_a_price_the_cdrs_own_price_is_used(self):
        stock = minutes(self.DAY, (15, 0), [100.0] * 40)
        cdr = minutes(self.DAY, (15, 0), [8.0] * 40)
        r = ns.resolve_reference(100.0, stock, cdr, "15:30", self.DAY, None, None, None)
        self.assertEqual(r["level_cad"], 8.0)
        self.assertAlmostEqual(r["level_usd"], 100.0)
        self.assertIn("last trade before 15:30", r["source"])

    def test_fallback_ratio_and_missing_cdr(self):
        stock = minutes(self.DAY, (9, 30), [100.0] * 5)
        r = ns.resolve_reference(100.0, stock, [], None, self.DAY, price_cad=8.8, price_usd=None, fallback_ratio=0.08)
        self.assertAlmostEqual(r["level_usd"], 110.0)
        self.assertTrue(any("last closes" in n for n in r["notes"]))
        with self.assertRaises(SystemExit):
            ns.resolve_reference(100.0, stock, [], None, self.DAY, price_cad=8.8, price_usd=None, fallback_ratio=None)


class Intraday(unittest.TestCase):
    def payload(self, day, closes):
        base = dt.datetime(day.year, day.month, day.day, 9, 30, tzinfo=ns.ET)
        ts = [int((base + dt.timedelta(hours=i)).timestamp()) for i in range(len(closes))]
        return {"chart": {"result": [{"meta": {}, "timestamp": ts, "indicators": {"quote": [{
            "open": closes, "high": [c + 0.5 for c in closes], "low": [c - 0.5 for c in closes],
            "close": closes, "volume": [1] * len(closes)}]}}]}}

    def test_times_are_new_york_time_in_summer_and_winter(self):
        for day in (dt.date(2026, 7, 15), dt.date(2026, 1, 15)):
            bars = ns.intraday_sessions(self.payload(day, [100, 101, 102]))[day.isoformat()]
            self.assertEqual(ns.bucket_label(bars[0]["t"], 60), "9:30-10:30")
            self.assertEqual(ns.bucket_label(bars[2]["t"], 60), "11:30-12:30")

    def test_session_path_against_a_level(self):
        day = dt.date(2026, 7, 15)
        bars = ns.intraday_sessions(self.payload(day, [101, 104, 99, 98, 100]))[day.isoformat()]
        p = ns.session_path(bars, level=100.0)
        self.assertEqual(p["kind"], "both_down")
        self.assertEqual(p["order"], "up_first")
        self.assertEqual(ns.bucket_label(p["turn_t"], 60), "10:30-11:30")
        self.assertEqual(ns.bucket_label(p["cross_t"], 60), "11:30-12:30")
        self.assertEqual(ns.session_path(bars, level=90.0)["kind"], "up_only")
        self.assertEqual(ns.bucket_label(dt.datetime(2026, 7, 15, 15, 30, tzinfo=ns.ET), 60), "15:30-16:00")


class Build(unittest.TestCase):
    def test_build_closed_and_open_market(self):
        bars = daily()
        r = ns.build("XYZ", {"symbol": "XYZ"}, bars, now=0)
        self.assertFalse(r["today"]["partial"])
        self.assertEqual(r["history"]["to"], bars[-2]["date"])
        self.assertAlmostEqual(r["level_sigma"], 0.0)
        now = time.time()
        bars[-1]["date"] = dt.datetime.fromtimestamp(now, ns.ET).date().isoformat()
        meta = {"symbol": "XYZ", "currentTradingPeriod": {"regular": {"start": now - 60, "end": now + 60}}}
        r2 = ns.build("XYZ", meta, bars, now=now)
        self.assertTrue(r2["today"]["partial"])
        self.assertEqual(r2["history"]["to"], bars[-3]["date"])   # the session before today is still open-ended

    def test_level_from_a_reference_and_summary(self):
        bars = daily()
        ref = {"stock_ref": bars[-1]["close"], "level_usd": bars[-1]["close"] * 1.03, "level_cad": 9.9, "ratio": 0.08,
               "source": "your price", "notes": [], "at": "15:30", "ref_time": "15:29", "cdr_ref": 8.0, "cdr_time": "15:28"}
        r = ns.build("XYZ", {"symbol": "XYZ"}, bars, reference=ref, now=0)
        self.assertGreater(r["level_sigma"], 0)
        self.assertLess(r["stats"]["all"]["close_above"], 0.5)   # a level above the price is closed above less often
        text = "\n".join(ns.summary_lines(r))
        self.assertIn("C$9.90", text)
        self.assertIn("not a forecast", text)
        self.assertIsNotNone(r["ranges"]["all"]["cad"])

    def test_condition_estimates(self):
        bars = daily()
        cfg = {"conditions": [{"label": "dip {k}", "type": "dip_below_prev_close", "k": 1.5},
                              {"label": "drop", "type": "day_change_at_or_below", "value": -5},
                              {"label": "above 5d", "type": "close_above_sma", "sma": 5},
                              {"label": "rsi", "type": "rsi_below", "value": 30}]}
        r = ns.build("XYZ", {"symbol": "XYZ"}, bars, cfg, now=0)
        self.assertTrue(all(0 <= c["all"] <= 1 for c in r["conditions"]))
        self.assertEqual(r["conditions"][0]["label"], "dip 1.5")

    def test_crossing_above_an_average_needs_a_close_below_it_first(self):
        cfg = {"conditions": [{"label": "cross", "type": "close_crosses_above_sma", "sma": 5},
                              {"label": "above", "type": "close_above_sma", "sma": 5}]}
        bars = daily()
        for last, possible in ((bars[-2]["close"] * 1.2, False), (bars[-2]["close"] * 0.8, True)):
            bars[-1].update(close=last, high=max(last, bars[-1]["open"]), low=min(last, bars[-1]["open"]))
            cross, above = ns.build("XYZ", {"symbol": "XYZ"}, bars, cfg, now=0)["conditions"]
            self.assertEqual("cannot happen" in cross["what"], not possible)
            self.assertEqual(cross["all"], above["all"] if possible else 0.0)


if __name__ == "__main__":
    unittest.main()
