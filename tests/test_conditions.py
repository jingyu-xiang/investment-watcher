"""Tests for the dip_below_prev_close condition in tools/conditions.py.
Run from the project root:  python3 -m unittest discover -s tests -v
"""
import os
import statistics
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import conditions as cn  # noqa: E402

COND = {"id": "dip", "label": "dip", "type": "dip_below_prev_close", "ticker": "BE", "k": 1, "cdr_ticker": "BE.TO"}


def tech(n=260, partial=False, last_low=None):
    rows, c = [], 100.0
    for i in range(n):
        c = c * (1.02 if i % 2 else 0.98)
        rows.append({"d": f"2026-01-{i:03d}", "o": c, "h": c * 1.01, "l": c * 0.99, "c": c})
    if last_low is not None:
        rows[-1]["l"] = last_low
    return {"currency": "USD", "last_bar_is_partial": partial, "chart": rows}


def level_for(t):
    closes = [r["c"] for r in t["chart"]][:-1]
    rets = [closes[i] / closes[i - 1] - 1 for i in range(len(closes) - 252, len(closes))]
    return closes[-1] * (1 - statistics.stdev(rets))


class DipCondition(unittest.TestCase):
    def test_sigma_matches_definition(self):
        closes = [r["c"] for r in tech()["chart"]]
        rets = [closes[i] / closes[i - 1] - 1 for i in range(len(closes) - 252, len(closes))]
        self.assertAlmostEqual(cn.sigma_1y(closes), statistics.stdev(rets), places=12)
        self.assertIsNone(cn.sigma_1y(closes[:252]))

    def test_met_when_low_reaches_level(self):
        t = tech()
        t["chart"][-1]["l"] = level_for(t) * 0.999
        r = cn.evaluate(COND, t)
        self.assertTrue(r["met"])
        self.assertIn("next session's level", r["detail"])

    def test_not_met_above_level(self):
        t = tech()
        t["chart"][-1]["l"] = level_for(t) * 1.01
        self.assertFalse(cn.evaluate(COND, t)["met"])

    def test_partial_bar_uses_previous_close_and_live_low(self):
        t = tech(partial=True)
        t["chart"][-1]["l"] = level_for(t) * 0.99
        r = cn.evaluate(COND, t)
        self.assertTrue(r["met"])
        self.assertIn("today's low so far", r["detail"])
        self.assertNotIn("next session", r["detail"])

    def test_cdr_equivalent_shown(self):
        t = tech()
        cdr = {"chart": [{"c": t["chart"][-1]["c"] * 0.08}]}
        r = cn.evaluate(COND, t, {"BE.TO": cdr})
        self.assertIn("CDR about C$", r["detail"])

    def test_k_is_read_from_config_and_fills_label(self):
        t = tech()
        base_level = level_for(t)
        sig = 1 - base_level / t["chart"][-2]["c"]
        t["chart"][-1]["l"] = t["chart"][-2]["c"] * (1 - 1.7 * sig)    # a 1.7-sigma dip
        for k, met in ((1.5, True), (2, False)):
            cond = dict(COND, k=k, label="BE trades {k} typical daily moves below the previous close")
            r = cn.evaluate(cond, t)
            self.assertEqual(r["met"], met, k)
            self.assertIn(f"BE trades {k:g} typical", r["label"])
            self.assertIn(f"- {k:g} x", r["detail"])

    def test_short_history_is_not_met(self):
        r = cn.evaluate(COND, tech(n=100))
        self.assertFalse(r["met"])
        self.assertIn("needs 253 sessions", r["detail"])


class CrossAboveAverage(unittest.TestCase):
    COND = {"id": "x", "label": "back above", "type": "close_crosses_above_sma", "ticker": "BE", "sma": 5}

    def check(self, *rows, partial=False):
        """Rows are (close, 5-day average), oldest first."""
        chart = [{"d": f"day {i}", "c": c, "l": c, "s5": s} for i, (c, s) in enumerate(rows)]
        return cn.evaluate(self.COND, {"currency": "USD", "last_bar_is_partial": partial, "chart": chart,
                                       "close_needed_to_finish_above": {"levels": {"SMA5": 101.5}}})

    def test_met_only_on_the_day_it_crosses(self):
        self.assertTrue(self.check((99, 100), (102, 101))["met"])
        self.assertFalse(self.check((102, 101), (103, 102))["met"])     # still above, the day after
        self.assertFalse(self.check((103, 102), (100, 102))["met"])     # crossed below
        self.assertTrue(self.check((100, 100), (102, 101))["met"])      # exactly on the average doesn't count as above

    def test_an_open_session_does_not_count_until_it_closes(self):
        r = self.check((98, 100), (99, 100), (105, 101), partial=True)
        self.assertFalse(r["met"])
        self.assertIn("met by a close above US$101.50 today; live US$105.00", r["detail"])
        self.assertTrue(self.check((99, 100), (102, 101), (90, 100), partial=True)["met"])

    def test_missing_average_is_not_met(self):
        self.assertFalse(self.check((99, None), (102, 101))["met"])


class NotificationParts(unittest.TestCase):
    def test_chinese_name_follows_k_and_falls_back(self):
        self.assertEqual(cn.short_label_zh(dict(COND, short_zh="低 {k} 个日常波动", k=1.5)), "低 1.5 个日常波动")
        self.assertEqual(cn.short_label_zh(dict(COND, short="{k}-sigma dip")), "1-sigma dip")

    def test_the_deciding_value_is_given(self):
        t = tech(last_low=90.0)
        self.assertEqual(cn.evaluate(COND, t)["value"], "US$90.00")
        t["chart"][-1]["r"] = 28.44
        self.assertEqual(cn.evaluate({"id": "r", "label": "r", "type": "rsi_below", "value": 30}, t)["value"], "28.4")
        self.assertEqual(cn.evaluate({"id": "d", "label": "d", "type": "day_change_at_or_below", "value": -10}, t)["value"], "+2.0%")


if __name__ == "__main__":
    unittest.main()
