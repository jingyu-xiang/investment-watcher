"""Tests for the add-stock helper (no network). Run from the project root:
    python3 -m unittest discover -s tests -v
"""
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("new_stock", ROOT / ".claude/skills/add-stock/scripts/new_stock.py")
ns = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ns)

CFG = {"underlying": "X", "slug": "example", "cdr_yahoo_symbol": "X.TO", "conditions": [
    {"id": "x_drop", "label": "X one-day drop of 4% or more", "short": "4% drop day", "short_zh": "单日跌 4% 以上", "type": "day_change_at_or_below", "ticker": "X", "value": -4},
    {"id": "x_dip", "label": "X trades lower", "type": "dip_below_prev_close", "ticker": "X", "cdr_ticker": "X.TO"}]}
TEXT = """X: 500 sessions 2020-01-02 to 2026-12-29. 20-session return: mean +1.7%, median +1.8%, up in 60% of windows.

Window: 10 sessions. Cost per share.
DCA: equal buys over the window          |  +9.00   [ +0.4, +1.2]   +0.92     41%   100% |   +0.73 |    +0.91   [ +0.1, +1.7]     100%

Window: 20 sessions. Cost per share.
Start days 2021-01-04 to 2026-11-30; in-sample before 2020-01-01, out-of-sample from 2020-01-01.
buy at today's close (reference)         |  +0.00   [ +0.0, +0.0]   +0.00      0%   100% |   +0.00 |    +0.00   [ +0.0, +0.0]     100%
DCA: equal buys over the window          |  +0.79   [ +0.4, +1.2]   +0.92     41%   100% |   +0.73 |    +0.91   [ +0.1, +1.7]     100%
signal: one-day drop of 4%+              |  {}   [ +0.9, +2.3]   +1.17     44%    29% |   +1.75 |    +1.51   [ +0.1, +2.7]      38%
hindsight: lowest close in window        |  -4.24   [ -4.7, -3.8]   -2.88     84%   100% |   -4.04 |    -4.67   [ -5.6, -3.8]     100%

Window: 60 sessions. Cost per share.
DCA: equal buys over the window          |  +8.00   [ +0.4, +1.2]   +0.92     41%   100% |   +0.73 |    +0.91   [ +0.1, +1.7]     100%

Fill-rate check.
k=1.5 (now 3.3% below): reached within 50% / 62% / 74% | model 73% | before 61%, from 63%

How often each condition was met, sessions 2021-01-04 to 2026-12-29 (6.0 years)
- X RSI(14) below 30: on 2% of sessions
"""


class NewStock(unittest.TestCase):
    def test_the_drop_that_comes_about_six_times_a_year(self):
        bars, close = [{"date": "2019-01-01", "close": 100.0}], 100.0
        for i in range(504):                                    # two years: 12 days of just over -5%, 4 of -9%, and the rest flat
            close *= 0.949 if i % 42 == 1 else 0.909 if i % 126 == 2 else 1.0
            bars.append({"date": f"2020-{i:04d}", "close": close})
        size, often = ns.drop_size(bars)
        self.assertEqual((size, often[5], often[6]), (5, 8.0, 2.0))         # 8 a year is closer to 6 than 2 is
        self.assertEqual(often[9], 2.0)

    def test_the_readme_takes_its_figures_from_the_20_session_window(self):
        text = ns.readme(CFG, TEXT.format("+1.67"), "2026-12-29", "levels.txt")
        self.assertIn("cost 0.8% to 1.7% more on average than buying at once, for all 2 rules", text)
        self.assertIn("| Signal: a one-day drop of 4% or more | +1.7% | +1.2% | 44% | 29% |", text)
        self.assertIn("| Hindsight: the lowest close in the window | -4.2% | -2.9% | 84% | - |", text)
        self.assertIn("| 1.5 | 3.3% | 62% | 73% | 61% | 63% |", text)
        self.assertIn("- X RSI(14) below 30: on 2% of sessions", text)
        self.assertIn("start days 2021-01-04 to 2026-11-30", text)
        self.assertIn("A stock that mostly rises punishes waiting.", text)
        self.assertIn("differed by at most 2 points", text)

    def test_a_stock_that_mostly_falls_is_not_said_to_rise(self):
        for old, new in (("mean +1.7%", "mean -1.2%"), ("up in 60%", "up in 43%")):
            self.assertNotIn("mostly rises", ns.readme(CFG, TEXT.format("+1.67").replace(old, new), "2026-12-29", "levels.txt"))
        self.assertIn("differed by at most 31 points", ns.readme(CFG, TEXT.format("+1.67").replace("from 63%", "from 30%"), "2026-12-29", "levels.txt"))

    def test_what_is_left_of_another_stock_is_refused(self):
        self.assertEqual(ns.foreign_tickers(CFG), [])
        for n, key, value in ((0, "ticker", "OLD"), (1, "cdr_ticker", "OLD.TO"), (0, "label", "OLD one-day drop"), (0, "short_zh", "单日跌 14% 以上"), (0, "short", "5% drop day")):
            cfg = json.loads(json.dumps(CFG))
            cfg["conditions"][n][key] = value
            self.assertEqual(len(ns.foreign_tickers(cfg)), 1, key)

    def test_results_that_are_newer_than_the_last_report(self):
        recent = {"form": ["8-K", "8-K", "10-Q", "8-K"], "filingDate": ["2026-12-20", "2026-12-09", "2026-09-22", "2026-09-10"], "items": ["5.02", "2.02,9.01", "", "2.02"]}
        with mock.patch.object(ns.sec_facts, "cik_for", return_value=1), mock.patch.object(ns.sec_facts, "_get", return_value={"filings": {"recent": recent}}):
            self.assertEqual(ns.newer_results("X", "2026-09-22"), "2026-12-09")
            self.assertIsNone(ns.newer_results("X", "2026-12-09"))

    def test_the_readme_never_claims_that_waiting_always_cost_more(self):
        text = ns.readme(CFG, TEXT.format("-0.20"), "2026-12-29", "levels.txt")
        self.assertNotIn("No rule for waiting", text)
        self.assertIn("1 of 2 rules for waiting had a lower average cost than buying at once** (signal: one-day drop of 4%+)", text)

    def test_a_company_number_has_to_belong_to_the_ticker(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d, "ciks.json")
            path.write_text('{"ZZ": 1}')
            with mock.patch.object(ns.sec_facts, "CIK_FILE", path), mock.patch.object(ns.sec_facts, "_get", return_value={"name": "Example", "tickers": ["AA"]}):
                ns.add_cik("AA", 5)
                self.assertEqual(list(json.loads(path.read_text()).items()), [("AA", 5), ("ZZ", 1)])
                with self.assertRaises(SystemExit):
                    ns.add_cik("BB", 5)

    def test_cash_margins_are_a_year_apart(self):
        ends = [f"{y}-{m}" for y in (2024, 2025, 2026) for m in ("03-31", "06-30", "09-30", "12-31")]
        q = {"revenue": dict.fromkeys(ends, 100.0), "operating_cash_flow": {e: 30.0 if e >= "2026" else 20.0 for e in ends}, "capex": dict.fromkeys(ends, 10.0)}
        self.assertEqual(ns.cash_margins(q, ends), [("2026-12-31", 20.0), ("2025-12-31", 10.0), ("2024-12-31", 10.0)])
        self.assertEqual([e for e, _ in ns.cash_margins(q, [e for e in ends if e != "2025-03-31"])], ["2026-12-31"])


if __name__ == "__main__":
    unittest.main()
