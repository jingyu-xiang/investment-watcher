"""Tests for tools/technicals.py (no network). Run from the project root:
    python3 -m unittest discover -s tests -v
"""
import datetime as dt
import os
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import conditions as cn  # noqa: E402
import snapshot_facts as sf  # noqa: E402
import technicals as tc  # noqa: E402

OFFSET = -18000


class RightAfterTheOpen(unittest.TestCase):
    def build(self, last_day_offset, open_now=True):
        now = time.time()
        today = dt.datetime.fromtimestamp(now + OFFSET, dt.timezone.utc).date()
        bars = []
        for i in range(300):
            c = 100.0 + i % 5
            bars.append({"date": (today - dt.timedelta(days=299 - i - last_day_offset)).isoformat(), "open": c, "high": c + 1, "low": c - 1,
                         "close": c, "volume": 1000})
        bars[-1]["close"] = 80.0                      # the last day fell by about a fifth
        meta = {"gmtoffset": OFFSET, "currency": "USD", "regularMarketPrice": 80.0, "currentTradingPeriod": {
            "regular": {"start": now - 180 if open_now else now + 180, "end": now + 9999}}}
        return tc.build("X", meta, bars, {}, 260)

    def fell(self, t):
        return cn.evaluate({"id": "d", "label": "d", "type": "day_change_at_or_below", "value": -10}, t)

    def test_todays_bar_is_live(self):
        t = self.build(0)
        self.assertEqual((t["market_open_now"], t["last_bar_is_partial"]), (True, True))
        self.assertFalse(self.fell(t)["met"])         # today's fall isn't a completed session yet
        self.assertEqual(sf.session_kind(t, dt.datetime.now()), "open")

    def test_without_a_bar_for_today_the_last_one_is_complete(self):
        t = self.build(-1)
        self.assertEqual((t["market_open_now"], t["last_bar_is_partial"]), (True, False))
        r = self.fell(t)
        self.assertEqual((r["met"], r["session"]), (True, t["last_bar_date"]))       # yesterday's fall, not the day before's
        self.assertEqual(sf.session_kind(t, dt.datetime.now()), "waiting")
        self.assertIn("no prices for today yet", sf.market_status(t, dt.datetime.now()))

    def test_before_the_open(self):
        t = self.build(-1, open_now=False)
        self.assertEqual((t["market_open_now"], t["last_bar_is_partial"]), (False, False))


if __name__ == "__main__":
    unittest.main()
