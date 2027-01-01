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
        self.assertEqual(r["problem"], "short history")
        self.assertIn("NO VERDICT, SHORT HISTORY", pl.text(r))
        self.assertEqual(pl.build("X", bars([10.0] * 400), [], {})["problem"], "no company data")
        old = {"filings": [filing("2019-12-31", "2020-01-05")]}
        self.assertEqual(pl.build("X", bars([10.0] * 400), [], old)["problem"], "old report")

    def test_today_is_ranked_against_the_days_before_it(self):
        ps = [float(v) for v in range(1, 301)]
        self.assertEqual(pl.rank_at(ps, 299, 252), 1.0)             # dearer than on every earlier day
        self.assertEqual(pl.rank_at(ps[::-1], 299, 252), 0.0)
        # Only the days inside the window count: the first 100 of these are cheaper, but older than 252 days.
        self.assertEqual(pl.rank_at([1.0] * 100 + [9.0] * 252 + [5.0], 352, 252), 0.0)

    def test_the_windows_are_one_two_and_three_years_of_trading_days(self):
        self.assertEqual(pl.WINDOWS, {"1y": 252, "2y": 504, "3y": 756})
        closes = [30.0] * 300 + [10.0] * 252 + [30.0] * 252 + [20.0]
        r = pl.build("X", bars(closes), [], always(closes))
        self.assertEqual((r["pct"]["1y"], r["pct"]["2y"]), (0.0, 0.5))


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


def row(start, end, val, filed, form="10-Q"):
    return {"start": start, "end": end, "val": val, "filed": filed, "form": form}


class Filings(unittest.TestCase):
    YEAR = [row("2025-01-01", "2025-03-31", 10, "2025-05-01"), row("2025-04-01", "2025-06-30", 11, "2025-08-01"),
            row("2025-07-01", "2025-09-30", 12, "2025-11-01"), row("2025-01-01", "2025-09-30", 33, "2025-11-01"),
            row("2025-01-01", "2025-12-31", 46, "2026-02-20", "10-K"), row("2026-01-01", "2026-03-31", 14, "2026-05-01")]
    Q3 = row("2025-07-01", "2025-09-30", 100, "2025-11-01")

    def read(self, revenue=None, shares=(), covers=(), tag="Revenues", share_tag="WeightedAverageNumberOfSharesOutstandingBasic"):
        gaap = {tag: {"units": {"USD": revenue or self.YEAR}}, share_tag: {"units": {"shares": list(shares)}}}
        if tag != "Revenues":
            gaap["Revenues"] = {"units": {"USD": []}}
        dei = {"EntityCommonStockSharesOutstanding": {"units": {"shares": [{"filed": f, "val": v, "form": form} for f, v, form in covers]}}}
        return pl.filings_from({"facts": {"us-gaap": gaap, "dei": dei}})

    def test_four_quarters_count_once_the_last_of_them_is_filed(self):
        got = self.read(shares=[self.Q3])
        self.assertEqual([(f["quarter_end"], f["filed"], f["revenue_4q"]) for f in got],
                         [("2025-12-31", "2026-02-20", 46), ("2026-03-31", "2026-05-01", 50)])

    def test_a_restatement_does_not_change_earlier_readings(self):
        later = [row("2025-01-01", "2025-12-31", 40, "2026-06-01", "10-K/A")]
        got = self.read(self.YEAR + later, [self.Q3])
        self.assertEqual([(f["filed"], f["revenue_4q"]) for f in got], [("2026-02-20", 46), ("2026-05-01", 50), ("2026-06-01", 44)])

    def test_a_share_count_filed_later_does_not_change_earlier_readings(self):
        corrected = row("2025-07-01", "2025-09-30", 70, "2026-04-01")
        self.assertEqual([(f["filed"], f["shares"]) for f in self.read(shares=[self.Q3, corrected])], [("2026-02-20", 100), ("2026-05-01", 70)])

    def test_tags_companies_used_before_2018_and_in_years_with_a_loss(self):
        self.assertEqual(len(self.read(shares=[self.Q3], tag="SalesRevenueNet")), 2)
        got = self.read(shares=[self.Q3], share_tag="WeightedAverageNumberOfShareOutstandingBasicAndDiluted")
        self.assertEqual([f["shares"] for f in got], [100, 100])

    def test_an_old_share_count_is_not_carried_along(self):
        self.assertEqual(self.read(shares=[row("2024-01-01", "2024-03-31", 100, "2024-05-01")]), [])
        self.assertEqual(self.read(), [])

    def test_the_year_average_is_used_only_without_a_recent_quarter(self):
        year, so_far = row("2025-01-01", "2025-12-31", 90, "2026-02-20"), row("2025-01-01", "2025-09-30", 95, "2025-11-01")
        self.assertEqual([(f["shares"], f["shares_filed"]) for f in self.read(shares=[self.Q3, so_far, year])], [(100, "2025-11-01")] * 2)
        self.assertEqual([f["shares"] for f in self.read(shares=[year])], [90, 90])

    def test_the_count_on_the_cover_is_preferred_unless_it_cannot_be_right(self):
        got = self.read(shares=[self.Q3], covers=[("2026-02-20", 120, "10-K"), ("2026-05-01", 120000, "10-Q")])
        self.assertEqual([(f["shares"], f["shares_filed"]) for f in got], [(120, "2026-02-20"), (100, "2025-11-01")])
        self.assertEqual([f["shares"] for f in self.read(covers=[("2026-02-20", 120, "10-K")])], [120])

    def test_the_diluted_average_when_the_settings_ask_for_it(self):
        gaap = {"Revenues": {"units": {"USD": self.YEAR}}, "WeightedAverageNumberOfSharesOutstandingBasic": {"units": {"shares": [self.Q3]}},
                "WeightedAverageNumberOfDilutedSharesOutstanding": {"units": {"shares": [dict(self.Q3, val=109)]}}}
        facts = {"facts": {"us-gaap": gaap, "dei": {"EntityCommonStockSharesOutstanding": {"units": {"shares": [{"filed": "2026-02-20", "val": 125, "form": "10-K"}]}}}}}
        self.assertEqual([f["shares"] for f in pl.filings_from(facts)], [125, 100])
        self.assertEqual([f["shares"] for f in pl.filings_from(facts, True)], [109, 109])      # no jump on the day of an award
        plain = dict(row("2026-01-01", "2026-03-31", 101, "2026-05-01"))
        gaap["WeightedAverageNumberOfSharesOutstandingBasic"]["units"]["shares"].append(plain)
        gaap["WeightedAverageNumberOfDilutedSharesOutstanding"]["units"]["shares"].append(dict(plain))     # a loss: no options in it
        self.assertEqual([f["shares"] for f in pl.filings_from(facts, True)], [109, 109])
        gaap["WeightedAverageNumberOfDilutedSharesOutstanding"]["units"]["shares"] = [dict(plain)]           # never a profit: better than nothing
        self.assertEqual([f["shares"] for f in pl.filings_from(facts, True)], [101])
        gaap["WeightedAverageNumberOfDilutedSharesOutstanding"]["units"]["shares"] = []
        gaap["CommonStockSharesOutstanding"] = {"units": {"shares": [{"end": "2025-12-31", "val": 125, "filed": "2026-02-20", "form": "10-K"}]}}
        self.assertEqual(pl.filings_from(facts, True), [])                       # not the balance sheet: it has the unearned shares
        self.assertEqual((pl.diluted_count({"fundamentals": {"share_count": "diluted"}}), pl.diluted_count({})), (True, False))

    def test_the_balance_sheet_is_the_last_resort(self):
        held = [{"end": "2025-12-31", "val": 80, "filed": "2026-02-20", "form": "10-K"}, {"end": "2025-12-31", "val": 81, "filed": "2026-06-01", "form": "10-K"},
                {"end": "2025-12-31", "val": 83, "filed": "2026-05-01", "form": "10-Q"}, {"end": "2026-03-31", "val": 82, "filed": "2026-04-30", "form": "10-Q"}]
        def read(averages=(), **more):
            gaap = {"Revenues": {"units": {"USD": self.YEAR}}, "CommonStockSharesOutstanding": {"units": {"shares": more.get("held", held)}},
                    "WeightedAverageNumberOfSharesOutstandingBasic": {"units": {"shares": list(averages)}}}
            return [(f["shares"], f["shares_filed"]) for f in pl.filings_from({"facts": {"us-gaap": gaap}})]
        self.assertEqual(read(), [(80, "2026-02-20"), (82, "2026-04-30")])                  # what each report made known, not what came later
        self.assertEqual(read([self.Q3]), [(100, "2025-11-01")] * 2)
        self.assertEqual(read(held=[{"end": "2025-03-31", "val": 80, "filed": "2025-05-01", "form": "10-Q"}]), [])          # too old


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

    def test_windows_that_agree_are_not_low_confidence(self):
        r = self.result([100.0 + i % 7 for i in range(1600)] + [200.0])
        self.assertEqual((set(r["bands"].values()), r["low_confidence"], r["near_edge"]), ({"high"}, False, False))

    def test_days_with_a_purchase_only_in_the_share_count_lower_the_confidence(self):
        closes = [100.0 + i % 7 for i in range(1600)] + [50.0]
        days = [b["date"] for b in bars(closes)]
        def result(first, last):
            return pl.build("X", bars(closes), [], always(closes), gap={"name": "Bought Inc", "from": first, "to": last})
        for r, name in ((result(days[-757], days[-757]), "Bought Inc"), (result(days[-770], days[-758]), None)):
            self.assertEqual((r["purchase_gap"], r["low_confidence"], r["band"]), (name, bool(name), "low"))

        low = [100.0 + i % 7 for i in range(1600)] + [50.0]
        for closes, name in ((low, "Bought Inc"), (low[:-1] + [200.0], None)):              # a high verdict is reached in spite of those days
            r = pl.build("X", bars(low[:-1] + closes[-1:]), [], always(closes), gap={"name": "Bought Inc", "from": days[-300], "to": days[-290]})
            self.assertEqual((r["purchase_gap"], r["low_confidence"]), (name, bool(name)))

    def test_price_and_sales_against_a_year_ago(self):
        row = lambda end, sales: {"quarter_end": end, "revenue_4q": sales}  # noqa: E731
        self.assertAlmostEqual(pl.sales_change([row("2025-11-02", 60), row("2026-08-02", 90), row("2026-11-01", 105)]), 0.75)
        self.assertIsNone(pl.sales_change([row("2026-08-02", 90), row("2026-11-01", 105)]))
        self.assertIsNone(pl.sales_change([]))
        self.assertAlmostEqual(self.result([50.0] * 100 + [100.0] * 252 + [110.0])["price_1y"], 0.1)
        self.assertAlmostEqual(self.result([50.0] * 100 + [100.0] * 251 + [110.0])["price_1y"], 1.2)

    def test_near_edge(self):
        closes = [100.0 + i % 100 for i in range(800)]
        for price, near in ((135.5, True), (137.5, True), (139.5, False), (150.5, False), (160.5, False), (162.5, True)):
            self.assertEqual(self.result(closes + [price])["near_edge"], near, price)

    def test_the_range_covers_one_year(self):
        r = self.result([500.0] + [100.0] * 100 + [50.0] + [100.0] * 250 + [90.0])["range_52w"]
        self.assertEqual((r["low"], r["high"], r["pos"]), (50.0, 100.0, 0.8))
        r = self.result([500.0] + [100.0] * 100 + [50.0] + [100.0] * 251 + [90.0])["range_52w"]
        self.assertEqual(r["low"], 90.0)


class Growth(unittest.TestCase):
    FIGURES = {"shares": 100.0, "debt": 50.0, "cash": 20.0, "ttm_revenue": 1000.0, "ttm_fcf_margin": 0.1, "last_quarter": "2026-09-30"}

    def test_starts_from_the_latest_guidance_else_from_revenue(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d, "filing_notes.json")
            cfg = {"fundamentals": {"fcf_margins": [0.1, 0.3, 0.2], "discount_rates": [0.13, 0.09, 0.11]}}
            g = pl.growth_inputs(cfg, path, self.FIGURES)
            self.assertEqual((g["revenue"], g["start"]), (1000.0, "four quarters"))
            path.write_text(json.dumps({"quarters": {"2026-06-30": {"guidance": {"low": 1100, "high": 1300, "label": "2026 revenue guidance"}}, "2027-03-31": {}}}))
            g = pl.growth_inputs(cfg, path, self.FIGURES)
            self.assertEqual((g["revenue"], g["fcf_margin"], g["discount_rate"], g["net_debt"], g["start"]), (1200, 0.2, 0.11, 30.0, "2026 revenue guidance"))

    def test_a_higher_price_assumes_more_growth(self):
        g = {"shares": 100.0, "net_debt": 0.0, "revenue": 1000.0, "fcf_margin_now": 0.1, "fcf_margin": 0.2, "discount_rate": 0.11}
        self.assertLess(pl.growth_in_price(50.0, g), pl.growth_in_price(100.0, g))
        self.assertIsNone(pl.growth_in_price(50.0, None))
        self.assertGreater(pl.growth_in_price(50.0, g, 0.1), pl.growth_in_price(50.0, g))      # thinner margins need more sales
        self.assertIsNone(pl.growth_in_price(50.0, g, -0.1))

    def test_growth_without_acquisitions_is_passed_on(self):
        q = {"revenue": {"2025-09-30": 100e6, "2025-12-31": 1.0, "2026-03-31": 1.0, "2026-06-30": 1.0, "2026-09-30": 139e6}}
        part = lambda acquired: self.company(q, acquired)["own_growth"]  # noqa: E731
        got = part([{"name": "B", "closed": "2026-02-11", "usd": 14e6}])
        self.assertEqual((round(got["own"], 3), got["open"], got["bought"], got["together"], got["any"]), (0.25, False, 14e6, None, True))
        self.assertIs(got["minor"], False)
        self.assertTrue(part([{"name": "C", "closed": "2026-02-11", "usd": None}])["open"])
        self.assertFalse(part([])["any"])                                       # nothing was bought
        self.assertIsNone(part(None))                                           # nobody has looked: the snapshot says so
        self.assertIn("own_growth", pl.COMPANY_KEYS)                            # kept for a run without the SEC

    def test_the_settings_choose_the_share_count_for_the_rank_and_for_the_value(self):
        q = {"revenue": {"2025-09-30": 100e6, "2025-12-31": 1.0, "2026-03-31": 1.0, "2026-06-30": 1.0, "2026-09-30": 139e6}}
        for settings, asked in (({"share_count": "diluted"}, True), ({}, False)):
            with mock.patch.object(pl.sec_facts, "quarterly", return_value=q), mock.patch.object(pl, "filings_from", return_value=[]) as filings, \
                    mock.patch.object(pl.quarterly_report, "run_checks", return_value=[]), mock.patch.object(pl.valuation, "fetch_fundamentals", side_effect=OSError("off")) as value:
                pl.company_part({"underlying": "X", "fundamentals": settings}, Path("none.json"), 1.0, "2026-12-29", {})
            self.assertEqual((filings.call_args.args[1], value.call_args.args[2]), (asked, asked))

    def company(self, q, acquired):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(pl.sec_facts, "quarterly", return_value=q), mock.patch.object(pl, "filings_from", return_value=[]), \
                mock.patch.object(pl.quarterly_report, "run_checks", return_value=[]), mock.patch.object(pl.valuation, "fetch_fundamentals", side_effect=OSError("off")):
            source = "https://www.sec.gov/x"
            entry = {} if acquired is None else {"growth": {"parts": [{"name": "All", "now": 139e6, "ago": 100e6}], "acquired": acquired, "what": "x", "source": source}}
            path = Path(d, "filing_notes.json")
            path.write_text(json.dumps({"quarters": {"2026-09-30": entry}}))
            return pl.company_part({"underlying": "X"}, path, 1.0, "2026-12-29", {})

    def test_a_split_does_not_change_the_growth_in_the_price(self):
        g = {"shares": 100.0, "net_debt": 0.0, "revenue": 1000.0, "fcf_margin_now": 0.1, "fcf_margin": 0.2, "discount_rate": 0.11}
        company = {"filings": [filing("2019-12-31", "2020-01-05")], "growth_inputs": g}
        before = pl.build("X", bars([50.0] * 40), [], company)["implied_growth"]
        after = pl.build("X", bars([25.0] * 40), [("2020-02-01", 2.0)], company)
        self.assertAlmostEqual(after["implied_growth"], before)
        self.assertEqual(after["splits"], [["2020-02-01", 2.0]])

    def test_data_saved_without_the_companys_own_growth_is_not_taken_for_not_looked_into(self):
        own = lambda **saved: pl.build("X", bars([50.0] * 40), [], saved)["own_growth"]  # noqa: E731
        self.assertEqual(own(), {"missing": True})
        self.assertIsNone(own(own_growth=None))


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
            self.assertEqual(r["own_growth"], {"missing": True})    # saved before it existed, so nobody can say it wasn't looked into
            self.assertEqual(r["filings"], saved["filings"])        # kept for the next outage


if __name__ == "__main__":
    unittest.main()
