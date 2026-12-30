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
import entry_levels as el  # noqa: E402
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
        self.assertEqual((t["market_open_now"], t["last_bar_is_partial"], t["last_trade_date"]), (False, False, None))


class MissingClose(unittest.TestCase):
    """As Yahoo sent it on the evening of 2026-12-29: open, high, low and volume are there, the close is only in the last trade."""
    DAY = 86400
    OPEN = int(dt.datetime(2026, 12, 29, 14, 30, tzinfo=dt.timezone.utc).timestamp())

    def chart(self, rows, traded=None, price=208.51):
        """rows: (days before 29 December, open, high, low, close); traded: when the last trade was."""
        q = {k: [r[i] for r in rows] for i, k in enumerate(("open", "high", "low", "close"), 1)}
        return {"chart": {"result": [{"meta": {"gmtoffset": OFFSET, "dataGranularity": "1d", "regularMarketPrice": price,
                                               "regularMarketTime": self.OPEN + 23400 if traded is None else traded},
                                      "timestamp": [self.OPEN - r[0] * self.DAY for r in rows],
                                      "indicators": {"quote": [{**q, "volume": [1000] * len(rows)}]}}]}}

    FULL = [(n, 214.0, 215.0, 213.0, 214.14) for n in range(20, 0, -1)]

    def test_the_last_trade_is_the_close(self):
        for parse in (el.parse_chart, tc.parse_chart):
            bars = parse(self.chart([*self.FULL, (0, 213.0, 219.43, 207.92, None)]))[1]
            self.assertEqual((len(bars), bars[-1]["date"], bars[-1]["close"], bars[-1]["high"], bars[-1]["low"]), (21, "2026-12-29", 208.51, 219.43, 207.92))
        bars = el.parse_chart(self.chart([*self.FULL, (0, 213.0, 219.43, 207.92, 208.4)]))[1]
        self.assertEqual(bars[-1]["close"], 208.4)                              # a close that is there stays
        for price, low, high in ((207.0, 207.0, 219.43), (220.0, 207.92, 220.0)):
            bar = el.parse_chart(self.chart([*self.FULL, (0, 213.0, 219.43, 207.92, None)], price=price))[1][-1]
            self.assertEqual((bar["close"], bar["low"], bar["high"]), (price, low, high))

    def test_a_close_that_cannot_be_known_stops_the_run(self):
        full = [*self.FULL[:-1], (1, 214.0, 215.0, 213.0, None), (0, 213.0, 219.43, 207.92, 208.51)]       # yesterday's is missing
        with self.assertRaisesRegex(ValueError, f"{el.NO_CLOSE} 2026-12-28$"):
            el.parse_chart(self.chart(full))
        last = [*self.FULL, (0, 213.0, 219.43, 207.92, None)]
        for change in ({"traded": self.OPEN - self.DAY}, {"price": None}):
            with self.assertRaisesRegex(ValueError, f"{el.NO_CLOSE} 2026-12-29$"):
                el.parse_chart(self.chart(last, **change))
        for row in ((0, None, 219.43, 207.92, None), (0, 213.0, None, 207.92, None)):                       # the other prices aren't guessed
            with self.assertRaisesRegex(ValueError, el.NO_CLOSE):
                el.parse_chart(self.chart([*self.FULL, row]))

    def test_what_does_not_matter_is_left_out(self):
        rows = [*self.FULL[:-1], (1, None, None, None, None), (0, 213.0, 219.43, 207.92, 208.51)]
        self.assertEqual(len(el.parse_chart(self.chart(rows))[1]), 20)                                      # a day without trades
        rows = [*self.FULL, (1, 214.0, 215.0, 213.0, None), (0, 213.0, 219.43, 207.92, 208.51)]
        self.assertEqual(len(el.parse_chart(self.chart(rows))[1]), 21)                                      # a second row for a day that has one
        for n, stops in ((10, False), (9, True)):                                                           # counted from the ten newest full days
            rows = [(k, 1.0, 1.0, 1.0, None if k == n else 1.0) for k in range(20, -1, -1)]
            try:
                el.parse_chart(self.chart(rows))
                self.assertFalse(stops, n)
            except ValueError:
                self.assertTrue(stops, n)

    def test_a_missing_day_is_not_a_holiday(self):
        t = {"last_bar_date": "2026-12-28", "last_trade_date": "2026-12-29"}
        evening = dt.datetime(2026, 12, 29, 20, 20)
        self.assertEqual(sf.session_kind(t, evening), "missing")
        self.assertIn("no prices for 2026-12-29", sf.market_status(t, evening))
        self.assertEqual(sf.session_kind(t, evening.replace(day=30, hour=8)), "missing")
        self.assertEqual(sf.session_kind(dict(t, last_trade_date="2026-12-28"), evening), "no_session")
        self.assertEqual(sf.session_kind({"last_bar_date": "2026-12-28"}, evening), "no_session")
        self.assertEqual(sf.session_kind(dict(t, last_bar_date="2026-12-29"), evening), "closed_today")
        self.assertEqual(sf.session_kind(dict(t, market_open_now=True), evening), "waiting")
        self.assertEqual(el.last_trade_date({"regularMarketTime": self.OPEN, "gmtoffset": OFFSET}), "2026-12-29")
        self.assertEqual(el.last_trade_date({"regularMarketTime": self.OPEN - 10 * 3600, "gmtoffset": OFFSET}), "2026-12-28")
        self.assertIsNone(el.last_trade_date({}))


if __name__ == "__main__":
    unittest.main()
