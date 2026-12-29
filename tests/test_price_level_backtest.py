"""Tests for tools/price_level_backtest.py (no network). Run from the project root:
    python3 -m unittest discover -s tests -v
"""
import datetime as dt
import os
import random
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import price_level as pl  # noqa: E402
import price_level_backtest as bt  # noqa: E402


def stock(seed, days=1500, start="2015-01-01"):
    pick, close, closes = random.Random(seed), 100.0, []
    for _ in range(days):
        closes.append(close)
        close *= 1 + pick.gauss(0.0005, 0.02)
    first = dt.date.fromisoformat(start)
    return {"dates": [(first + dt.timedelta(days=i)).isoformat() for i in range(days)], "closes": closes, "per_share": [1.0] * days}


class Backtest(unittest.TestCase):
    def test_it_ranks_exactly_like_the_routine(self):
        pick = random.Random(1)
        ps = [None if 300 < i < 420 else round(pick.uniform(1, 9), 1) for i in range(1100)]
        for window in pl.WINDOWS.values():
            self.assertEqual(bt.ranks(ps, window), [pl.rank_at(ps, i, window) for i in range(len(ps))])

    def test_shuffling_keeps_each_stocks_moves_and_the_shared_order(self):
        a, b = stock(1), dict(stock(1), per_share=[2.0] * 1500)
        x, y = bt.shuffled([a, b], 7)
        self.assertNotEqual(x["closes"], a["closes"])
        self.assertAlmostEqual(x["closes"][-1], a["closes"][-1])
        self.assertEqual(x["closes"], y["closes"])
        self.assertEqual(bt.shuffled([a], 7)[0]["closes"], x["closes"])          # the same seed gives the same prices

    def test_prices_that_predict_nothing_still_favour_low_readings(self):
        # The reason for the shuffled prices: comparing with the stock's own average is biased.
        found = bt.summary([stock(s) for s in range(40)], "2015-01-01")
        better, count, median = found["low", "2y", 120]
        self.assertGreater(better / count, 0.55)
        self.assertGreater(median, 0)
        self.assertLess(found["high", "2y", 120][2], 0)

    def test_report_puts_chance_next_to_every_result(self):
        stocks = [stock(s) for s in range(12)]
        text = bt.report(bt.summary(stocks, "2015-01-01"), [bt.summary(bt.shuffled(stocks, n), "2015-01-01") for n in range(3)])
        self.assertEqual(len(text.splitlines()), 2 + 2 * len(pl.WINDOWS) * len(bt.HOLDS))
        self.assertRegex(text.splitlines()[2], r"^\| low \| 1y \| 60 \| \d+ of 12 \(\d+%\) \| \d+% \(\d+ to \d+%\) \| [+-][\d.]+ points \| [+-][\d.]+ \(")


if __name__ == "__main__":
    unittest.main()
