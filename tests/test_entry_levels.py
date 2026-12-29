"""Tests for tools/entry_levels.py. Run from the project root:
    python3 -m unittest discover -s tests -v
"""
import datetime as dt
import math
import os
import random
import statistics
import sys
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import entry_levels as el  # noqa: E402


def bar(d, o, h, l, c):
    return {"date": d, "open": o, "high": h, "low": l, "close": c, "volume": 0}


def random_walk(n=1600, sigma=0.03, seed=1):
    rng = random.Random(seed)
    day = dt.date(2015, 1, 1)
    bars, c = [], 100.0
    for i in range(n):
        o = c
        # an intraday path of 8 steps (daily vol = sigma) so lows/highs extend beyond open/close
        path = [o]
        for _ in range(8):
            path.append(path[-1] * math.exp(rng.gauss(0, sigma / math.sqrt(8))))
        c = path[-1]
        bars.append(bar((day + dt.timedelta(days=i)).isoformat(), o, max(path), min(path), c))
    return bars


class FillLimit(unittest.TestCase):
    def setUp(self):
        self.bars = [bar("d0", 100, 101, 99, 100), bar("d1", 99, 100, 96, 97),
                     bar("d2", 92, 95, 91, 94), bar("d3", 95, 99, 94, 98)]

    def test_intraday_touch_fills_at_level(self):
        self.assertEqual(el.fill_limit(self.bars, 0, 3, 96.5), (96.5, 1))

    def test_gap_below_level_fills_at_open(self):
        self.assertEqual(el.fill_limit(self.bars, 0, 3, 93.0), (92, 2))

    def test_unfilled_falls_back_to_last_close(self):
        self.assertEqual(el.fill_limit(self.bars, 0, 3, 80.0), (98, None))


class Model(unittest.TestCase):
    def test_bounds_and_monotonic(self):
        self.assertEqual(el.model_touch_prob(0.0, 0.05, 20), 1.0)
        self.assertEqual(el.model_touch_prob(1.0, 0.05, 20), 0.0)
        p = [el.model_touch_prob(d, 0.05, 20) for d in (0.02, 0.05, 0.10, 0.20)]
        self.assertTrue(all(a > b for a, b in zip(p, p[1:])))
        self.assertGreater(el.model_touch_prob(0.10, 0.05, 60), el.model_touch_prob(0.10, 0.05, 20))

    def test_rolling_sigma_matches_stdev(self):
        closes = [100 * (1.01 ** i) * (1 + 0.02 * ((-1) ** i)) for i in range(300)]
        sig = el.rolling_sigma(closes, 252)
        rets = [closes[i] / closes[i - 1] - 1 for i in range(1, 300)]
        self.assertAlmostEqual(sig[299], statistics.stdev(rets[-252:]), places=12)
        self.assertIsNone(sig[251])


class Build(unittest.TestCase):
    def test_history_fill_rate_close_to_model_on_random_walk(self):
        bars = random_walk()
        r = el.build({"symbol": "BE"}, bars, None, None, ks=(1.0,), windows=(20,), now=0)
        lv = r["levels"][0]
        actual, model = lv["history"]["20"]["fill_pct"], lv["model_touch_pct"]["20"]
        # daily lows only sample the path, so actual fills run a little below the continuous model
        self.assertLess(actual, model + 3)
        self.assertGreater(actual, model - 15)

    def test_cdr_level_converted_with_price_ratio(self):
        bars = random_walk(400)
        cfg = {"conditions": [{"id": "x", "label": "CDR at C$5", "type": "price_at_or_below",
                               "ticker": "BE.TO", "value": 5.0}]}
        be_meta = {"symbol": "BE", "regularMarketPrice": bars[-1]["close"]}
        cdr_meta = {"symbol": "BE.TO", "regularMarketPrice": 999.0}
        cdr_bars = [{"date": bars[-2]["date"], "close": bars[-2]["close"] * 0.08}]     # no trade on the stock's last day
        r = el.build(be_meta, bars, cdr_meta, cfg, ks=(1.0,), windows=(10,), now=0, cdr_bars=cdr_bars)
        u = r["user_levels"][0]
        self.assertAlmostEqual(u["be_equivalent"], 5.0 / 0.08, places=6)
        self.assertAlmostEqual(r["levels"][0]["cdr_level"], r["levels"][0]["be_level"] * 0.08, places=6)

    def test_user_dip_k_is_marked_and_reset_rule_reported(self):
        bars = random_walk(600)
        cfg = {"conditions": [{"id": "d", "label": "dip", "type": "dip_below_prev_close", "ticker": "BE", "k": 1.25}]}
        r = el.build({"symbol": "BE"}, bars, None, cfg, ks=(1.0, 2.0), windows=(10, 20), now=0)
        ks = [lv["k_sigma"] for lv in r["levels"]]
        self.assertEqual(ks, [1.0, 1.25, 2.0])
        mine = [lv for lv in r["levels"] if lv["is_user_condition"]]
        self.assertEqual(len(mine), 1)
        rr = mine[0]["reset_rule"]
        self.assertGreater(rr["within"]["20"], rr["within"]["10"] - 1e-9)
        # a level that re-sets daily is met at least as often as one fixed at the start of the window
        self.assertGreaterEqual(rr["within"]["20"] + 1e-9, mine[0]["history"]["20"]["fill_pct"] - 5)

    def test_levels_anchor_on_completed_session_while_market_open(self):
        bars = random_walk(400)
        now = time.time()
        bars[-1]["date"] = dt.datetime.fromtimestamp(now).astimezone().date().isoformat()
        meta = {"symbol": "BE", "regularMarketPrice": bars[-1]["close"],
                "currentTradingPeriod": {"regular": {"start": now - 60, "end": now + 60}}}
        r = el.build(meta, bars, None, None, ks=(1.0,), windows=(10,), now=now)
        self.assertEqual(r["reference"]["close"], bars[-2]["close"])
        self.assertEqual(r["live_price"], bars[-1]["close"])


if __name__ == "__main__":
    unittest.main()
