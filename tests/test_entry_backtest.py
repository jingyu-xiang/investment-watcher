"""Tests for the research sections of tools/entry_backtest.py. Run from the project root:
    python3 -m unittest discover -s tests -v
"""
import datetime as dt
import math
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import entry_backtest as eb  # noqa: E402


def walk(n=700, sigma=0.02, seed=3, crash_at=(400, 500)):
    rng, c, bars = random.Random(seed), 100.0, []
    for i in range(n):
        o = c
        c = o * (0.85 if i in crash_at else math.exp(rng.gauss(0, sigma)))   # two 15% drops
        bars.append({"date": (dt.date(2020, 1, 1) + dt.timedelta(days=i)).isoformat(), "open": o,
                     "high": max(o, c) * 1.005, "low": min(o, c) * 0.995, "close": c, "volume": 1})
    return bars


class Reports(unittest.TestCase):
    def test_condition_report_counts_drops_and_dips(self):
        cfg = {"conditions": [
            {"id": "d", "label": "drop of 10% or more", "type": "day_change_at_or_below", "value": -10},
            {"id": "k", "label": "dip of {k} sigma", "type": "dip_below_prev_close", "k": 1.5},
            {"id": "r", "label": "RSI below 30", "type": "rsi_below", "value": 30},
            {"id": "s", "label": "close above 5-day", "type": "close_above_sma", "sma": 5},
            {"id": "x", "label": "back above 5-day", "type": "close_crosses_above_sma", "sma": 5},
            {"id": "p", "label": "fixed price", "type": "price_at_or_below", "value": 1}]}
        text = eb.condition_report(walk(), cfg)
        self.assertIn("- drop of 10% or more: 2 sessions", text)
        self.assertIn("- dip of 1.5 sigma: met on", text)
        self.assertIn("separate spells", text)
        self.assertIn("closed back above it about", text)
        self.assertRegex(text, r"- back above 5-day: met on \d+% of sessions \(about \d\.\d times a month\)")
        self.assertIn("no history check for condition type 'price_at_or_below'", text)

    def test_long_average_does_not_crash(self):
        bars = walk(n=320)
        cfg = {"conditions": [{"id": "s", "label": "close above 300-day", "type": "close_above_sma", "sma": 300}]}
        self.assertIn("closed above it on", eb.condition_report(bars, cfg))
        rows = eb.evaluate(bars, 10, "2021-01-01", reps=0, cfg=cfg)
        self.assertIn("signal: close crosses above 300-day avg", [r["rule"] for r in rows])

    def test_rolling_mean(self):
        self.assertEqual(eb.rolling_mean([1, 2, 3, 4], 2), [None, 1.5, 2.5, 3.5])
        self.assertFalse(eb.crossed_above([1, 2], [None, 1.5], 1))

    def test_calibration_report_has_a_row_per_k(self):
        text = eb.calibration_report(walk(), "2021-01-01", ks=(1, 2), windows=(10, 20))
        self.assertEqual(text.count("k=1 (now"), 1)
        self.assertEqual(text.count("k=2 (now"), 1)
        self.assertIn("Daily re-set dip rule", text)


if __name__ == "__main__":
    unittest.main()
