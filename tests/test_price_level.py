"""Tests for tools/price_level.py (no network). Run from the project root:
    python3 -m unittest discover -s tests -v
"""
import contextlib
import datetime as dt
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import price_level as pl  # noqa: E402


def bars(closes, start="2020-01-01"):
    first = dt.date.fromisoformat(start)
    return [{"date": (first + dt.timedelta(days=i)).isoformat(), "open": c, "high": c, "low": c, "close": c, "volume": 1}
            for i, c in enumerate(closes)]


def filing(end, filed, revenue=1000.0, shares=100.0, shares_filed=None):
    return {"quarter_end": end, "filed": filed, "revenue_4q": revenue, "shares": shares, "shares_filed": shares_filed or filed}


def always(closes):
    """Filings that keep sales per share at 1, so that P/S equals the price on every day."""
    out, day, end = [], dt.date(2019, 12, 1), dt.date(2020, 1, 1) + dt.timedelta(days=len(closes))
    while day < end:
        out.append(filing(day.isoformat(), (day + dt.timedelta(days=1)).isoformat(), 100.0, 100.0))
        day += dt.timedelta(days=90)
    return {"filings": out}


class Bands(unittest.TestCase):
    def test_limits_belong_to_low_and_high(self):
        self.assertEqual(pl.band(1 / 3), "low")
        self.assertEqual(pl.band(1 / 3 + 0.002), "normal")
        self.assertEqual(pl.band(2 / 3 - 0.002), "normal")
        self.assertEqual(pl.band(2 / 3), "high")
        self.assertIsNone(pl.band(None))

    def test_the_price_limits_agree_with_the_bands(self):
        for n in (200, 251, 504, 755):
            history = [float(v) for v in range(n)]
            low, high = pl.edges(history)
            rank = lambda v: pl.band(pl.percentile(history, v))  # noqa: E731
            self.assertEqual((rank(low), rank(low + 0.5)), ("low", "normal"), n)
            self.assertEqual((rank(high), rank(high + 0.5)), ("normal", "high"), n)

    def test_too_little_history_gives_no_answer(self):
        self.assertIsNone(pl.percentile([1.0] * 199 + [None] * 50, 2.0))
        self.assertIsNotNone(pl.percentile([1.0] * 200, 2.0))
        r = pl.build("X", bars([10.0] * 150), [], always([0] * 150))
        self.assertIsNone(r["band"])
        self.assertIsNone(r["low_below"])
        self.assertEqual(r["track"]["result"], "unknown")
        self.assertIn("NOT ENOUGH HISTORY", pl.text(r))


class Series(unittest.TestCase):
    def test_a_report_counts_only_from_the_day_after_it_was_filed(self):
        days = bars([100.0] * 60, "2026-04-01")
        known = [filing("2025-12-31", "2026-02-01"), filing("2026-03-31", "2026-04-30", revenue=2000.0)]
        ps = dict(zip([b["date"] for b in days], pl.ps_series(days, known, [])))
        self.assertEqual(ps["2026-04-30"], 10.0)
        self.assertEqual(ps["2026-05-01"], 5.0)

    def test_no_value_before_the_first_report_or_on_old_revenue(self):
        days = bars([100.0] * 300, "2026-01-01")
        ps = dict(zip([b["date"] for b in days], pl.ps_series(days, [filing("2025-12-31", "2026-02-01")], [])))
        self.assertIsNone(ps["2026-02-01"])
        self.assertEqual(ps["2026-02-02"], 10.0)
        self.assertEqual(ps["2026-07-19"], 10.0)     # 200 days after the quarter's end
        self.assertIsNone(ps["2026-07-20"])

    def test_a_late_filing_for_an_older_quarter_does_not_replace_a_newer_one(self):
        days = bars([100.0] * 10, "2026-05-01")
        known = [filing("2026-03-31", "2026-04-20"), filing("2025-12-31", "2026-05-04", revenue=1.0)]
        self.assertEqual(set(pl.ps_series(days, known, [])), {10.0})

    def test_a_split_leaves_no_jump(self):
        # Yahoo restates past prices after a split; the share count filed before it has to follow.
        days = bars([50.0] * 40, "2026-05-01")
        before = filing("2026-03-31", "2026-04-20", shares=100.0)
        after = filing("2026-04-30", "2026-05-25", shares=200.0)     # filed after the split, already in new shares
        self.assertEqual(set(pl.ps_series(days, [before, after], [("2026-05-20", 2.0)])), {10.0})

    def test_splits_are_read_from_the_yahoo_chart(self):
        payload = {"chart": {"result": [{"meta": {"gmtoffset": -18000}, "events": {"splits": {
            "1734359400": {"date": 1734359400, "numerator": 2.0, "denominator": 1.0}}}}]}}
        self.assertEqual(pl.splits_from(payload), [("2024-12-16", 2.0)])
        self.assertEqual(pl.splits_from({"chart": {"result": [{"meta": {}}]}}), [])


class Filings(unittest.TestCase):
    ENDS = ["2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31"]

    def facts(self, shares):
        starts = ["2025-01-01", "2025-04-01", "2025-07-01", "2025-01-01", "2026-01-01"]
        filed = ["2025-05-01", "2025-08-01", "2025-11-01", "2026-02-20", "2026-05-01"]
        vals = [10, 11, 12, 46, 14]              # the fourth is the whole year, so that quarter was 13
        rows = [{"start": s, "end": e, "val": v, "filed": f} for s, e, v, f in zip(starts, self.ENDS, vals, filed)]
        rows.append({"start": "2025-01-01", "end": "2025-09-30", "val": 33, "filed": "2025-11-01"})  # the year so far
        rows.append({"start": "2025-04-01", "end": "2025-06-30", "val": 11, "filed": "2026-08-01"})  # repeated a year later
        return {"facts": {"us-gaap": {"Revenues": {"units": {"USD": rows}},
                                      "WeightedAverageNumberOfSharesOutstandingBasic": {"units": {"shares": shares}}}}}

    def rows(self, shares):
        facts = self.facts(shares)
        return pl.filings_from(facts, pl.sec_facts.quarterly(facts)["revenue"])

    def test_revenue_is_dated_by_its_first_filing(self):
        q3 = {"start": "2025-07-01", "end": "2025-09-30", "val": 100, "filed": "2025-11-01"}
        got = self.rows([q3])
        self.assertEqual([(f["quarter_end"], f["filed"], f["revenue_4q"]) for f in got],
                         [("2025-12-31", "2026-02-20", 46), ("2026-03-31", "2026-05-01", 50)])

    def test_the_year_average_is_used_only_without_a_recent_quarter(self):
        year = {"start": "2025-01-01", "end": "2025-12-31", "val": 90, "filed": "2026-02-20"}
        q3 = {"start": "2025-07-01", "end": "2025-09-30", "val": 100, "filed": "2025-11-01"}
        so_far = {"start": "2025-01-01", "end": "2025-09-30", "val": 95, "filed": "2025-11-01"}
        self.assertEqual([(f["shares"], f["shares_filed"]) for f in self.rows([q3, so_far, year])], [(100, "2025-11-01")] * 2)
        self.assertEqual([f["shares"] for f in self.rows([year])], [90, 90])
        self.assertEqual(self.rows([]), [])


class Confidence(unittest.TestCase):
    def result(self, closes):
        return pl.build("X", bars(closes), [], always(closes))

    def test_windows_that_disagree_mean_low_confidence(self):
        # Two years ago far dearer, a year ago far cheaper: high against 1 year, normal against 2.
        closes = [100.0 + i / 100 for i in range(400)] + [50.0 + i / 100 for i in range(400)] + [60.0]
        r = self.result(closes)
        self.assertEqual(r["bands"]["1y"], "high")
        self.assertNotEqual(len(set(r["bands"].values())), 1)
        self.assertTrue(r["low_confidence"])

    def test_track_record(self):
        # A price that swings between 60 and 140 every 240 days: low readings are followed by gains.
        swing = [100 + 40 * (1 if (i // 240) % 2 else -1) + (i % 7) for i in range(1600)]
        ps = [float(v) for v in swing]
        self.assertEqual(pl.track_record(ps, ps)["result"], "worked")
        rising = [float(100 + i) for i in range(1600)]           # only ever high: nothing to compare
        self.assertEqual(pl.track_record(rising, rising)["result"], "unknown")
        self.assertTrue(self.result(rising)["low_confidence"])

    def test_worked_and_agreeing_windows_are_not_low_confidence(self):
        closes = [100 + 40 * (1 if (i // 240) % 2 else -1) + (i % 7) for i in range(1600)] + [200.0]
        r = self.result([float(c) for c in closes])
        self.assertEqual((set(r["bands"].values()), r["track"]["result"], r["low_confidence"]), ({"high"}, "worked", False))
        self.assertFalse(r["near_edge"])

    def test_near_edge(self):
        closes = [100.0 + i % 100 for i in range(800)]
        self.assertTrue(self.result(closes + [135.5])["near_edge"])
        self.assertFalse(self.result(closes + [150.5])["near_edge"])


class Growth(unittest.TestCase):
    FIGURES = {"shares": 100.0, "debt": 50.0, "cash": 20.0, "ttm_revenue": 1000.0, "ttm_fcf_margin": 0.1, "last_quarter": "2026-09-30"}

    def test_starts_from_the_latest_guidance_else_from_revenue(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d, "filing_notes.json")
            cfg = {"fundamentals": {"fcf_margins": [0.1, 0.3, 0.2], "discount_rates": [0.13, 0.09, 0.11]}}
            self.assertEqual(pl.growth_inputs(cfg, path, self.FIGURES)["revenue"], 1000.0)
            path.write_text(json.dumps({"quarters": {"2026-06-30": {"guidance": {"low": 1100, "high": 1300}}, "2027-03-31": {}}}))
            g = pl.growth_inputs(cfg, path, self.FIGURES)
            self.assertEqual((g["revenue"], g["fcf_margin"], g["discount_rate"], g["net_debt"]), (1200, 0.2, 0.11, 30.0))

    def test_a_higher_price_assumes_more_growth(self):
        g = {"shares": 100.0, "net_debt": 0.0, "revenue": 1000.0, "fcf_margin_now": 0.1, "fcf_margin": 0.2, "discount_rate": 0.11}
        self.assertLess(pl.growth_in_price(50.0, g), pl.growth_in_price(100.0, g))
        self.assertIsNone(pl.growth_in_price(50.0, None))


class SecOutage(unittest.TestCase):
    def run_main(self, folder, facts):
        chart = {"chart": {"result": [{"meta": {"gmtoffset": 0, "dataGranularity": "1d"}, "timestamp": [
            int(dt.datetime(2025, 1, 1, tzinfo=dt.timezone.utc).timestamp()) + 86400 * i for i in range(500)],
            "indicators": {"quote": [{k: [100.0] * 500 for k in ("open", "high", "low", "close", "volume")}]}}]}}
        cfg = Path(folder, "watch_config.json")
        cfg.write_text(json.dumps({"underlying": "X"}))
        out = io.StringIO()
        with mock.patch.object(pl, "load_chart", return_value=chart), \
                mock.patch.object(pl.sec_facts, "fetch_company_facts", side_effect=facts), \
                mock.patch.object(sys, "argv", ["price_level.py", "--config", str(cfg), "--out", str(Path(folder, "out.json"))]), \
                contextlib.redirect_stdout(out):
            pl.main()
        return json.loads(Path(folder, "out.json").read_text()), out.getvalue()

    def test_saved_figures_are_used_and_dated(self):
        with tempfile.TemporaryDirectory() as d:
            r, said = self.run_main(d, OSError("blocked"))
            self.assertIsNone(r["band"])
            self.assertIn("nothing saved to fall back on", said)
            saved = {"sec_date": "2026-05-01", "quarter_end": "2026-03-31", "latest_growth": -0.05, "checks": [],
                     "filings": [filing(e, f) for e, f in (("2025-03-31", "2025-05-01"), ("2025-09-30", "2025-11-01"),
                                                           ("2026-03-31", "2026-05-01"))]}
            Path(d, "out.json").write_text(json.dumps(saved))
            r, said = self.run_main(d, OSError("blocked"))
            self.assertIn("using the figures saved on 2026-05-01", said)
            self.assertEqual((r["sec_date"], r["latest_growth"], r["ps"]), ("2026-05-01", -0.05, 10.0))
            self.assertEqual(r["band"], "low")
            self.assertEqual(r["filings"], saved["filings"])        # kept for the next outage


if __name__ == "__main__":
    unittest.main()
