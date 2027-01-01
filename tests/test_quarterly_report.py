"""Tests for tools/quarterly_report.py (no network). Run from the project root:
    python3 -m unittest discover -s tests -v
"""
import json
import os
import sys
import tempfile
import unittest
from functools import partial
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import quarterly_report as qr  # noqa: E402

ENDS = ["2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]
FILING = {"form": "10-Q", "filed": "2026-10-22", "quarter_end": "2026-09-30", "url": "https://www.sec.gov/x/a.htm",
          "folder": "https://www.sec.gov/x"}
SOURCE = "https://www.sec.gov/Archives/R38.htm"


def quarters(**changes):
    """A healthy company with five equal quarters; pass a list of five values to change a figure."""
    base = {"revenue": [100] * 5, "operating_income": [12] * 5, "income_tax": [2] * 5, "net_income": [10] * 5, "operating_cash_flow": [15] * 5,
            "capex": [3] * 5, "stock_pay": [2] * 5, "receivables": [50] * 5, "contract_assets": [0] * 5,
            "shares": [50] * 5, "diluted_shares": [50] * 5, "average_shares": [50] * 5, "cover_shares": [50] * 5}
    return {k: {e: v for e, v in zip(ENDS, vals) if v is not None} for k, vals in {**base, **changes}.items()}


def customers(shares, **extra):
    return {"customers": {"period": "Q3", "shares_pct": shares, "source": SOURCE, **extra}}


def growth(now, ago, *acquired, **extra):
    """Revenue in one part, and (name, revenue that came with it) for each acquisition; "at least" that much if the amount is a string."""
    return {"growth": {"parts": [{"name": "All", "now": now, "ago": ago}],
                       "acquired": [{"name": n, "closed": "2026-02-11", "usd": float(v) if isinstance(v, str) else v, "at_least": isinstance(v, str)} for n, v in acquired],
                       "what": "More orders.", "source": SOURCE, **extra}}


TOGETHER = {"year_end": "2026-06-30", "now": 12312e6, "ago": 10486e6, "names": ["A", "B"], "source": SOURCE + "l"}


def promises(total, *due):
    return {"promises": {"total": total, "due": [{"by": by, "usd": v} for by, v in due], "what": "Parts.", "source": SOURCE}}


class Checks(unittest.TestCase):
    def test_healthy_company_passes(self):
        got = qr.run_checks(quarters(), ENDS, {**customers([12]), **growth(100, 100), **promises(10)})
        self.assertEqual([c["status"] for c in got], [qr.OK] * 8)

    def test_growth_that_was_bought(self):
        got = lambda now, *acquired: qr.check_growth_source(quarters(revenue=[100, 100, 100, 100, now]), ENDS, growth(now, 100, *acquired))  # noqa: E731
        self.assertEqual([got(140, ("B", v))["status"] for v in (9.9, 10, 40)], [qr.OK, qr.LOOK, qr.LOOK])      # a quarter of the added 40
        self.assertEqual(got(140, ("B", 6), ("C", 5))["status"], qr.LOOK)                                       # together
        self.assertEqual(got(90, ("B", 1))["status"], qr.LOOK)                                                  # shrinking in spite of it
        self.assertEqual([got(v)["status"] for v in (140, 100, 90)], [qr.OK] * 3)
        self.assertEqual(got(140, ("B", None))["status"], qr.LOOK)                                              # named, but not how much
        self.assertEqual(qr.check_growth_source(quarters(), ENDS, customers([12]))["status"], qr.NOT_CHECKED)
        self.assertEqual(qr.check_growth_source(quarters(revenue=[None, 1, 1, 1, 1]), ENDS, growth(1, 1))["status"], qr.NOT_CHECKED)

    def test_growth_without_acquisitions_in_words_and_numbers(self):
        q = quarters(revenue=[v * 1e6 for v in (2474, 2594, 3002, 3410, 3445)])
        text = lambda *acquired, **extra: qr.check_growth_source(q, ENDS, growth(3445e6, 2474e6, *acquired, **extra))["finding"]  # noqa: E731
        self.assertEqual("Revenue US$3.44B, against US$2.47B a year ago (+39.2%). At least US$353M of it came with CyberArk, 36% of what was added. Without that: at most +25.0%. "
                         "The company also names Chronosphere as a reason, without saying how much revenue came with it.", text(("CyberArk", "353e6"), ("Chronosphere", None)))
        self.assertIn(" US$400M of it came with A and B, 41% of what was added. Without that: +23.1%.", text(("A", 300e6), ("B", 100e6)))
        self.assertIn(" US$300M of it came with A, 31% of what was added. Without that: at most +27.1%. The company also names B", text(("A", 300e6), ("B", None)))
        self.assertTrue(text().endswith("(+39.2%). The company names no acquisition behind it."))
        self.assertIn(f"With A and B counted in both years, revenue in the fiscal year to 2026-06-30 grew +17.4% ([source]({SOURCE}l)).", text(("A", "300e6"), together=TOGETHER))
        got = qr.check_growth_source(self.LONGER, sorted(self.LONGER["revenue"]), growth(3445e6, 2474e6, ("A", "300e6"), together=TOGETHER))
        self.assertIn("grew +17.4%, against +24.5% as reported ([source]", got["finding"])
        self.assertIn("| All | US$3.44B | US$2.47B | US$971M |", got["details"])
        shrinking = qr.check_growth_source(quarters(revenue=[100e6, 1, 1, 1, 90e6]), ENDS, growth(90e6, 100e6, ("B", 5e6)))["finding"]
        self.assertIn("(-10.0%). There was no growth. US$5M of it came with B. Without that: -15.0%.", shrinking)      # no share of a minus

    # Two years more of PANW's quarters, moved to the calendar of ENDS.
    LONGER = {**quarters(), "revenue": {e: v * 1e6 for e, v in zip(("2024-09-30", "2024-12-31", "2025-03-31", "2025-06-30", *ENDS), (2139, 2257, 2289, 2536, 2474, 2594, 3002, 3410, 3445))}}

    def test_the_last_fiscal_year_counts_only_while_it_says_more_than_the_quarter(self):
        ends = sorted(self.LONGER["revenue"])
        def together(*closed, year_end="2026-06-30"):
            g = growth(1, 1, *((f"B{i}", "5e6") for i in range(len(closed))), together={**TOGETHER, "year_end": year_end})
            for a, day in zip(g["growth"]["acquired"], closed):
                a["closed"] = day
            return qr.own_growth(self.LONGER, ends, g)["together"]
        self.assertEqual({k: round(v, 3) if isinstance(v, float) else v for k, v in together("2026-02-11", "2026-01-29").items()}, {"year_end": "2026-06-30", "names": ["A", "B"], "rate": 0.174, "reported": 0.245})
        self.assertIsNone(together("2026-02-11", "2025-09-30"))                 # one was there at the end of the quarter a year ago
        self.assertIsNotNone(together("2025-10-01"))
        self.assertIsNone(together("2026-02-11", "2026-07-01"))                 # one was bought after that fiscal year, so those figures don't have it
        self.assertIsNone(together())                                           # nothing was bought
        self.assertIsNone(qr.own_growth(quarters(revenue=[1, None, 1, 1, 2]), ENDS, growth(1, 1, ("B", None), together=TOGETHER))["together"]["reported"])

    def test_the_last_fiscal_year_never_hides_a_better_figure_of_the_quarter(self):
        ends = sorted(self.LONGER["revenue"])
        together = lambda *acquired: qr.own_growth(self.LONGER, ends, growth(1, 1, *acquired, together=TOGETHER))["together"]  # noqa: E731
        self.assertIsNotNone(together(("B", "353e6")))                          # at most +25.0% in the quarter, +17.4% in the year
        self.assertIsNotNone(together(("B", None)))
        self.assertIsNone(together(("B", 353e6)))                               # the quarter's figure is exact
        self.assertIsNotNone(together(("B", "540e6")))                          # at most +17.42%, against +17.41%
        self.assertIsNone(together(("B", "541e6")))                             # at most +17.38%: the quarter's limit is the lower one

    def test_one_off_items_in_the_revenue(self):
        q = quarters(revenue=[100e6, 1, 1, 1, 100e6], operating_income=[10e6, 1, 1, 1, 5e6])
        item = {"quarter": "2026-09-30", "line": "operating", "usd": -5e6, "what": "x", "source": SOURCE, "in_revenue": True}
        notes = {**growth(100e6, 100e6), "one_offs": [item]}
        self.assertIn("There was no growth. One-off items took US$5M off it; without them: +5.0%.", qr.check_growth_source(q, ENDS, notes)["finding"])
        self.assertIn("operating margin 9.5%, against 10.0%", " ".join(qr.check_profit_source(q, ENDS, notes)["details"]))        # 10 of 105, not of 100
        self.assertIsNone(qr.growth_without_one_offs(1e6, 1e6, {"one_offs": [dict(item, in_revenue=False)]}, "2026-09-30"))
        with self.assertRaisesRegex(ValueError, "in_revenue is for"):
            qr.check_one_off(dict(item, line="other"), "x", "2026-09-30")

    def test_the_diluted_count_is_for_the_stock_and_not_for_its_peers(self):
        cfg = {"underlying": "X", "fundamentals": {"share_count": "diluted", "peers": ["P"]}}
        own = {"shares": 11e6, "ttm_revenue": 1.0}
        with mock.patch.object(qr.valuation, "fetch_price", return_value=(1.0, "d")), mock.patch.object(qr.valuation, "fetch_fundamentals") as got, \
                mock.patch.object(qr.valuation, "company_figures", return_value=own), mock.patch.object(qr.valuation, "report", return_value="V"):
            text = qr.valuation_section(cfg, {}, None)
            self.assertEqual([c.args[2] for c in got.call_args_list], [True, False])
            self.assertIn("counted with the diluted average, 11.0M shares", text)
            self.assertNotIn("diluted", qr.valuation_section({"underlying": "X", "fundamentals": {}}, {}, None))

    def test_a_purchase_that_is_not_named_as_a_reason(self):
        q = quarters(revenue=[100e6, 1, 1, 1, 139e6])
        def notes(*acquired, reason=(False,)):
            g = growth(139e6, 100e6, *acquired)
            for a, r in zip(g["growth"]["acquired"], reason):
                a["reason"] = r
            return g
        got = qr.check_growth_source(q, ENDS, notes(("Wiz", None)))
        self.assertEqual(got["status"], qr.OK)
        self.assertIn("The company bought Wiz (on 2026-02-11). It doesn't name it as a reason for the growth, and doesn't say how much revenue came with it.", got["finding"])
        self.assertNotIn("names", got["finding"])
        self.assertIn("name them as a reason", qr.check_growth_source(q, ENDS, notes(("Wiz", None), ("Intersect", None), reason=(False, False)))["finding"])
        self.assertIn("but doesn't name them as a reason", qr.own_growth_named(qr.own_growth(q, ENDS, notes(("Wiz", None)))))
        small = notes(("Wiz", None))
        small["growth"]["acquired"][0]["small"] = True
        self.assertIn("calls the revenue that came with it not significant.", qr.check_growth_source(q, ENDS, small)["finding"])
        self.assertEqual((qr.own_growth(q, ENDS, small)["small"], qr.own_growth(q, ENDS, notes(("Wiz", None)))["small"]), (True, False))
        both = notes(("Wiz", None), ("B", 30e6))
        self.assertEqual((qr.check_growth_source(q, ENDS, both)["status"], qr.own_growth(q, ENDS, both)["minor"]), (qr.LOOK, False))
        self.assertFalse(qr.own_growth(q, ENDS, growth(1, 1))["minor"])
        with self.assertRaisesRegex(ValueError, "reason is false only"):
            Notes().read(notes(("Wiz", 5e6)))

    def test_own_growth_in_words(self):
        q = quarters(revenue=[100e6, 1, 1, 1, 139e6])
        said = lambda *acquired, **extra: qr.own_growth_named(qr.own_growth(q, ENDS, growth(1, 1, *acquired, **extra)))  # noqa: E731
        self.assertEqual(said(), "That is +39.0% in the latest quarter, and the company names no purchase behind it")
        self.assertEqual(said(("B", 14e6)), "In the latest quarter that is about +25.0%")
        self.assertEqual(said(("B", "14e6")), "In the latest quarter that is at most +25.0%")
        self.assertEqual(said(("B", None)), "The latest quarter's +39.0% includes acquisitions, and the company doesn't say how much")
        self.assertEqual(said(("B", "14e6"), together=TOGETHER), "With A and B counted in both years, revenue grew +17.4% in the fiscal year to 2026-06-30")
        self.assertIn("hasn't been looked into yet", qr.own_growth_named(None))

    def test_own_growth(self):
        q = quarters(revenue=[100e6, 1, 1, 1, 139e6])
        own = lambda *acquired, **extra: qr.own_growth(q, ENDS, growth(1, 1, *acquired, **extra))  # noqa: E731
        self.assertAlmostEqual(own(("B", 14e6))["own"], 0.25)
        self.assertEqual([own(*a)["open"] for a in ((("B", 1e6),), (("B", "1e6"),), (("B", None),), (("B", 1e6), ("C", None)), ())], [False, True, True, True, False])
        partly = growth(1, 1, ("B", 24e6))
        partly["growth"]["acquired"][0]["ago_usd"] = 10e6                       # it was there for a part of the quarter a year ago
        self.assertAlmostEqual(qr.own_growth(q, ENDS, partly)["own"], 0.25)
        self.assertEqual((own()["any"], own(("B", None))["any"]), (False, True))
        self.assertIsNone(qr.own_growth(q, ENDS, None))

    def test_more_shares(self):
        status = lambda **c: qr.check_shares(quarters(**c), ENDS, None)["status"]  # noqa: E731
        both = lambda *v: {"shares": v, "average_shares": v}  # noqa: E731
        self.assertEqual([status(**both(100, 100, 100, 100, v)) for v in (90, 104.9, 105)], [qr.OK, qr.OK, qr.LOOK])
        self.assertEqual(status(**both(100, 1, 1, 1, 200)), qr.LOOK)                                    # a 10-Q's two averages are adjusted for splits, so this is real
        # The last quarter of a fiscal year is worked out from older reports, where a split shows as a jump.
        fourth = lambda v: dict(shares=[100, 1, 1, 1, None], average_shares=[100, 1, 1, 1, v])  # noqa: E731
        self.assertEqual([status(**fourth(v)) for v in (106, 179, 180, 56, 55)], [qr.LOOK, qr.LOOK, qr.NOT_CHECKED, qr.OK, qr.NOT_CHECKED])
        pages = lambda now, **c: status(shares=[None] * 5, average_shares=[None, 1, 1, 1, 200], cover_shares=[100, 1, 1, 1, now], **c)  # noqa: E731
        self.assertEqual([pages(v) for v in (104, 106, 180)], [qr.OK, qr.LOOK, qr.NOT_CHECKED])         # only one average: both from the first pages
        self.assertEqual(status(shares=[None] * 5, average_shares=[None] * 5, cover_shares=[None] * 5), qr.NOT_CHECKED)

    def test_growth_per_share(self):
        q = quarters(revenue=[519e6, 1, 1, 1, 1236e6], average_shares=[234.9e6, 1, 1, 1, 294.8e6], diluted_shares=[234.9e6, 1, 1, 1, 324.3e6])
        got = qr.check_shares(q, ENDS, {"shares": {"what": "Notes became shares.", "source": SOURCE, "also": SOURCE + "l"}})
        self.assertEqual("294.8M shares on average in the quarter, against 234.9M a year ago (+25.5%). Revenue +138.2%, revenue per share +89.8%. "
                         "With the notes, options and staff awards that can still turn into shares: 324.3M.", got["finding"])
        self.assertEqual([f"Where the change comes from: Notes became shares. ([source]({SOURCE}), [second source]({SOURCE}l))"], got["details"])
        self.assertEqual(["The reason hasn't been noted yet."], qr.check_shares(q, ENDS, None)["details"])
        self.assertEqual([], qr.check_shares(quarters(), ENDS, None)["details"])
        finding = lambda **c: qr.check_shares(quarters(**c), ENDS, None)["finding"]  # noqa: E731
        self.assertNotIn("turn into shares", finding(diluted_shares=[50.4] * 5))
        self.assertIn("aren't given, because the quarter ended with a loss", finding(net_income=[10, 10, 10, 10, -1]))
        fourth = quarters(shares=[50e6, 1, 1, 60e6, None], average_shares=[50e6, 1, 1, 60e6, 61e6], diluted_shares=[1, 1, 1, 66e6, None])      # a fiscal year ends
        self.assertIn(" With the notes, options and staff awards that could still turn into shares, it was 66.0M a quarter earlier.", qr.check_shares(fourth, ENDS, None)["finding"])
        fourth["diluted_shares"]["2026-06-30"] = 60.1e6
        self.assertNotIn("a quarter earlier", qr.check_shares(fourth, ENDS, None)["finding"])
        self.assertTrue(qr.check_shares(quarters(), ENDS, growth(1, 1))["follow_up"].startswith("Look for more"))
        self.assertTrue(qr.check_shares(quarters(), ENDS, growth(1, 1, ("B", 1e6)))["follow_up"].startswith("If the new shares paid for an acquisition"))
        pages = finding(average_shares=[None] * 5)                                                       # a count from weeks later doesn't fit the quarter's revenue
        self.assertIn("on the first page of the report, some weeks after the quarter", pages)
        self.assertNotIn("per share", pages)

    def test_a_fine_does_not_lower_the_tax(self):
        s = {"operating": 90.0, "net": 60.0}
        fine = {"line": "operating", "usd": -10.0}
        self.assertEqual(qr.without_one_offs(s, [fine]), (100.0, 60.0 + 7.9))
        self.assertEqual(qr.without_one_offs(s, [{**fine, "deductible": False}]), (100.0, 70.0))
        item = {"quarter": ENDS[-1], "line": "operating", "usd": -10e6, "what": "A fine.", "source": SOURCE, "deductible": False}
        qr.check_one_off(item, "x", ENDS[-1])
        with self.assertRaisesRegex(ValueError, "before tax"):
            qr.check_one_off({**item, "line": "tax"}, "x", ENDS[-1])

    def test_profit_from_outside_the_main_business_is_named_next_to_the_cash(self):
        million = lambda *v: [x * 1e6 for x in v]  # noqa: E731
        def said(operating, tax, net):
            return qr.check_cash_conversion(quarters(operating_income=million(*[operating] * 5), income_tax=million(*[tax] * 5), net_income=million(*[net] * 5),
                                                     operating_cash_flow=million(*[net] * 5)), ENDS)["finding"]
        self.assertNotIn("includes", said(100, 20, 80))
        self.assertNotIn("includes", said(100, 20, 91))                         # 11 of 111
        got = said(100, 20, 92)                                                 # 12 of 112, but the profit is below operating income
        self.assertIn("The profit includes US$48M from outside the main business, before tax", got)
        self.assertNotIn("price-to-earnings", got)
        self.assertIn("The main business earned US$400M before tax, so a price-to-earnings ratio", said(100, 50, 150))
        self.assertIn("The main business lost US$40M before tax, so a price-to-earnings", said(-10, 5, 30))
        credit = said(100, -30, 130)
        self.assertIn("The profit includes US$120M of tax credits.", credit)
        self.assertIn("price-to-earnings", credit)
        self.assertNotIn("includes", said(-50, -10, -40))                       # a loss isn't made of tax credits

    def test_growth_without_one_offs_is_not_put_in_percent_after_a_loss(self):
        fine = [{"quarter": ENDS[-1], "line": "operating", "usd": -5e6, "what": "A fine.", "source": SOURCE}]
        million = lambda *v: [x * 1e6 for x in v]  # noqa: E731
        said = lambda first: self.source(fine, revenue=million(*[100] * 5), operating_income=million(first, 1, 1, 1, 15), income_tax=million(*[1] * 5),  # noqa: E731
                                         net_income=million(first - 1, 1, 1, 1, 14))["finding"]
        self.assertIn("**Without the one-off items below: operating income +100%, profit about ", said(10))
        self.assertIn("**Without the one-off items below: operating income US$20M, against -US$10M; profit about ", said(-10))

    def test_quarters_that_burned_cash_are_counted_from_the_latest(self):
        said = lambda *cash: qr.check_cash_left(quarters(operating_cash_flow=[9, *cash]), ENDS)["finding"]  # noqa: E731
        self.assertNotIn("negative", said(1, 1, 1, 9))
        self.assertIn("was negative in the latest quarter (", said(1, 1, 9, 1))
        self.assertIn("was negative in each of the last 2 quarters (", said(1, 9, 1, 1))
        self.assertIn("each of the last 4 quarters", said(1, 1, 1, 1))

    def test_promised_payments(self):
        # Revenue 400 a year, operating income 48: costs of 352 a year.
        status = lambda total, **c: qr.check_promises(quarters(**c), ENDS, promises(total))["status"]  # noqa: E731
        self.assertEqual([status(v) for v in (0, 351, 352)], [qr.OK, qr.OK, qr.LOOK])
        burning = dict(operating_cash_flow=[1] * 5)                                                             # minus 3 of investment
        self.assertEqual([status(v, **burning) for v in (0, 87, 88)], [qr.OK, qr.OK, qr.LOOK])
        self.assertEqual(status(1e9, operating_income=[None] * 5), qr.OK)                                       # nothing to compare it with
        self.assertEqual(qr.check_promises(quarters(), ENDS, None)["status"], qr.NOT_CHECKED)

    def test_promised_payments_are_compared_with_costs_and_not_with_cash(self):
        q = {k: {e: v * 1e6 for e, v in x.items()} for k, x in quarters().items()}
        got = qr.check_promises(q, ENDS, promises(828e6, ("2026-12-31", 28e6), ("2027-12-31", 300e6), (None, 500e6)))
        self.assertEqual("US$828M in signed contracts, against US$352M of costs in the last four quarters. The most in one year: US$300M, in the year to 2027-12-31.", got["finding"])
        lump = qr.check_promises(q, ENDS, promises(828e6, ("2027-09-30", 200e6), (None, 628e6)))["finding"]
        self.assertTrue(lump.endswith(" US$200M of it falls in the year to 2027-09-30."))                       # a later year may hold more
        self.assertIn("not with the cash in the bank", got["why"])
        self.assertEqual(["| 2026-12-31 (what is left of it) | US$28M |", "| 2027-12-31 | US$300M |", "| later | US$500M |"], got["details"][2:5])
        self.assertEqual("US$828M in signed contracts, against US$352M of costs in the last four quarters.", qr.check_promises(q, ENDS, promises(828e6))["finding"])
        q["operating_cash_flow"] = {e: 1e6 for e in ENDS}
        self.assertIn(" The company also burned cash in these four quarters: -US$8M of free cash flow.", qr.check_promises(q, ENDS, promises(828e6))["finding"])
        older = promises(828e6, ("2026-12-31", 800e6), (None, 28e6))
        older["promises"]["as_of"] = "2025-12-31"                               # the 10-K's figures, in a report for September
        got = qr.check_promises(q, ENDS, older)
        self.assertIn("US$828M in signed contracts on 2025-12-31, the newest figure noted", got["finding"])
        self.assertIn("US$800M of it was due in the year to 2026-12-31.", got["finding"])
        self.assertEqual(["| Year to | To be paid in it, as of 2025-12-31 |", "| 2026-12-31 | US$800M |"], [got["details"][0], got["details"][2]])
        silent = qr.check_promises(q, ENDS, promises(None))
        self.assertTrue(silent["silent"])
        self.assertEqual((silent["status"], silent["finding"]), (qr.NOT_CHECKED, "The filing gives no total."))
        none = qr.check_promises(q, ENDS, promises(0))
        self.assertEqual((none["finding"], none["details"]), ("The filing names no such contracts of note.", [f"Parts. ([source]({SOURCE}))"]))

    def source(self, items=None, **changes):
        return qr.check_profit_source(quarters(**changes), ENDS, None if items is None else {"one_offs": items})

    def test_profit_from_other_items_or_tax(self):
        last = lambda v, usual: [usual] * 4 + [v]  # noqa: E731
        status = lambda **c: self.source(**c)["status"]  # noqa: E731
        self.assertEqual(status(), qr.OK)
        # 12 earned, 3 (25%) from elsewhere, 2 of tax: at the limit. 2.9 is below it.
        self.assertEqual(status(net_income=last(13, 10)), qr.LOOK)
        self.assertEqual(status(net_income=last(12.9, 10)), qr.OK)
        self.assertEqual(status(net_income=last(7, 10)), qr.LOOK)                                  # a loss elsewhere counts too
        # Under 2% of revenue it doesn't matter, however large it is next to a tiny operating income.
        self.assertEqual(status(operating_income=[1] * 5, income_tax=[0.5] * 5, net_income=last(2.4, 0.5)), qr.OK)
        self.assertEqual(status(income_tax=last(-3, 2), net_income=last(15, 10)), qr.LOOK)         # a tax credit
        self.assertEqual(status(income_tax=last(4.9, 2), net_income=last(7.1, 10)), qr.LOOK)       # 41% tax
        self.assertEqual(status(income_tax=last(4.7, 2), net_income=last(7.3, 10)), qr.OK)         # 39%
        self.assertEqual(status(net_income=[14, 10, 10, 10, 10]), qr.LOOK)                         # only the quarter a year ago
        self.assertEqual([self.source(net_income=v)["year_ago_only"] for v in ([14, 10, 10, 10, 10], [14, 10, 10, 10, 14], last(13, 10))], [True, False, False])
        self.assertEqual(status(net_income=[10, 14, 14, 14, 10]), qr.OK)                           # not part of the comparison
        self.assertEqual(status(income_tax=last(None, 2)), qr.NOT_CHECKED)
        self.assertEqual(status(income_tax=[None, 2, 2, 2, 2], net_income=[14, 10, 10, 10, 10]), qr.OK)  # a year ago isn't known

    def test_profit_source_shows_both_quarters_and_adds_up(self):
        million = lambda *v: [x * 1e6 for x in v]  # noqa: E731
        got = self.source(revenue=million(2474, 1, 1, 1, 3445), operating_income=million(309, 1, 1, 1, 96),
                          income_tax=million(78, 1, 1, 1, -457), net_income=million(334, 1, 1, 1, 482))
        self.assertEqual(got["status"], qr.LOOK)
        self.assertIn("Operating income US$96M, against US$309M a year ago (-69%). Profit US$482M, against US$334M (+44%). "
                      "Operating margin 2.8%, against 12.5%.", got["finding"])
        self.assertIn("| Other items, such as interest and investments | -US$71M | US$103M |", got["details"])
        self.assertIn("| Income tax (a plus is a tax credit) | US$457M | -US$78M |", got["details"])
        self.assertIn("One-off or unusual items: nobody has looked for them in the filing yet.", got["details"])
        self.assertIn("One-off or unusual items: the filing names none of note in either quarter.", self.source([])["details"])

    def test_one_offs_are_taken_out_of_both_quarters(self):
        item = lambda quarter, line, usd: {"quarter": quarter, "line": line, "usd": usd, "what": "Why.", "source": SOURCE}  # noqa: E731
        million = lambda *v: [x * 1e6 for x in v]  # noqa: E731
        # Netflix, Q3 2026: a tax expense a year ago, inside operating income, makes +37% out of +15%.
        netflix = dict(revenue=million(11510, 1, 1, 1, 12874), operating_income=million(3248, 1, 1, 1, 4459),
                       income_tax=million(562, 1, 1, 1, 653), net_income=million(2547, 1, 1, 1, 3664))
        self.assertEqual(self.source([], **netflix)["status"], qr.OK)
        got = self.source([item(ENDS[0], "operating", -619e6)], **netflix)
        self.assertEqual(got["status"], qr.LOOK)
        self.assertIn(f"- Quarter to 2025-09-30, in operating income: -US$619M. Why. ([source]({SOURCE}))", got["details"])
        self.assertIn("Without them: operating income US$4.46B, against US$3.87B a year ago (+15%); profit about US$3.66B, "
                      "against US$3.04B (+21%); operating margin 34.6%, against 33.6%. Items before tax are counted after 21% tax.", got["details"])
        self.assertEqual(self.source([item(ENDS[0], "operating", -200e6)], **netflix)["status"], qr.OK)     # under 2% of revenue
        steps = {"operating": 100, "net": 90}
        self.assertEqual(qr.without_one_offs(steps, [item("", "tax", 20), item("", "other", 10), item("", "operating", -10)]), (110, 70))

    def test_a_moved_margin_asks_for_the_reason(self):
        text = lambda reason, *income: "\n".join(qr.check_profit_source(  # noqa: E731
            quarters(operating_income=[*income[:1], 12, 12, 12, *income[1:]]), ENDS, {"one_offs": [], **reason})["details"])
        asked = "hasn't been noted yet"
        self.assertIn("The operating margin moved -5 points in a year. The reason " + asked, text({}, 17, 12))
        self.assertIn("moved +6 points", text({}, 6, 12))
        self.assertNotIn(asked, text({}, 16.9, 12))
        given = text({"margin": {"what": "Costs of a purchase.", "source": SOURCE}}, 17, 12)
        self.assertIn(f"Why the operating margin moved: Costs of a purchase. ([source]({SOURCE}))", given)
        self.assertNotIn(asked, given)

    def test_an_item_a_year_ago_is_measured_against_todays_size(self):
        million = lambda *v: [x * 1e6 for x in v]  # noqa: E731
        # Bloom, Q3 2026: 31 of interest was large next to 8 earned a year ago, but not next to 225 now.
        bloom = dict(revenue=million(519, 1, 1, 1, 1236), operating_income=million(8, 1, 1, 1, 225),
                     income_tax=million(0, 0, 0, 0, 1), net_income=million(-23, 1, 1, 1, 250))
        got = self.source([], **bloom)
        self.assertEqual(got["status"], qr.OK)
        self.assertIn("US$225M, against US$8M a year ago (28 times as much)", got["finding"])
        impairment = {"quarter": ENDS[0], "line": "operating", "usd": -21.8e6, "what": "Why.", "source": SOURCE}
        self.assertEqual(self.source([impairment], **bloom)["status"], qr.OK)
        self.assertEqual(self.source([dict(impairment, usd=-24.8e6)], **bloom)["status"], qr.LOOK)     # 2% of today's revenue
        # 3 from elsewhere is 25% of what was earned a year ago and 3% of that revenue, but 0.3% of today's.
        small = dict(operating_income=[12] * 5, net_income=[13, 10, 10, 10, 10])
        self.assertEqual(self.source([], **small)["status"], qr.LOOK)
        self.assertEqual(self.source([], revenue=[100, 1, 1, 1, 1000], **small)["status"], qr.OK)
        # The current quarter is judged by itself, even if a year ago was larger.
        self.assertEqual(self.source(operating_income=[40, 12, 12, 12, 12], net_income=[38, 10, 10, 10, 13])["status"], qr.LOOK)

    def test_growth_in_words_when_a_percentage_would_mislead(self):
        self.assertEqual([qr.change(*v) for v in ((3, 2), (9.9, 2), (10, 2), (3, -2), (-3, 2), (-3, -2))],
                         ["+50%", "+395%", "5 times as much", "from a loss to a profit", "from a profit to a loss", "a loss in both"])

    def test_profit_without_cash(self):
        status = lambda **c: qr.check_cash_conversion(quarters(**c), ENDS)["status"]  # noqa: E731
        self.assertEqual(status(operating_cash_flow=[15, 7, 7, 7, 7]), qr.LOOK)       # 28 of cash for 40 of profit
        self.assertEqual(status(operating_cash_flow=[15, 40, 15, 15, -1]), qr.LOOK)   # good year, bad latest quarter
        self.assertEqual(status(net_income=[-5] * 5), qr.OK)                          # a loss, but cash comes in
        self.assertEqual(status(net_income=[-5] * 5, operating_cash_flow=[-1] * 5), qr.LOOK)
        self.assertEqual(status(operating_cash_flow=[15, None, 15, 15, 15]), qr.NOT_CHECKED)

    def test_cash_left_subtracts_investment_and_stock_pay(self):
        got = qr.check_cash_left(quarters(stock_pay=[13] * 5), ENDS)  # 60 - 12 - 52
        self.assertEqual(got["status"], qr.LOOK)
        self.assertIn("leaves -US$0M", got["finding"])
        self.assertEqual(qr.check_cash_left(quarters(stock_pay=[12] * 5), ENDS)["status"], qr.OK)  # exactly zero

    def test_waiting_is_compared_with_a_year_ago_and_counts_unbilled_work(self):
        self.assertEqual(qr.waiting_days(quarters(contract_assets=[0, 0, 0, 0, 50]), ENDS[-1]), 91)
        self.assertEqual(qr.check_waiting(quarters(contract_assets=[0, 0, 0, 0, 50]), ENDS)["status"], qr.LOOK)
        # High now and a year ago, low in between: a yearly pattern, not a warning.
        self.assertEqual(qr.check_waiting(quarters(contract_assets=[50, 0, 0, 0, 50]), ENDS)["status"], qr.OK)
        self.assertEqual(qr.check_waiting(quarters(receivables=[None, 50, 50, 50, 50]), ENDS)["status"], qr.NOT_CHECKED)

    def test_customers(self):
        status = lambda *a, **k: qr.check_customers(customers(*a, **k))["status"]  # noqa: E731
        self.assertEqual(status([15, 15]), qr.OK)
        self.assertEqual(status([25]), qr.LOOK)
        self.assertEqual(status([20, 18, 12]), qr.LOOK)
        self.assertEqual(status([12], related_party_pct=12), qr.LOOK)
        self.assertEqual(status([]), qr.OK)
        self.assertEqual(qr.check_customers(None)["status"], qr.NOT_CHECKED)
        self.assertIn("2 distributors above 10% of revenue, at 15% and 15% (30% together)",
                      qr.check_customers(customers([15, 15], kind="distributor"))["finding"])


class Notes(unittest.TestCase):
    def read(self, entry):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d, "filing_notes.json")
            path.write_text(json.dumps({"quarters": {"2026-09-30": entry}}))
            return qr.notes_for(path, "2026-09-30")

    def test_missing_file_or_quarter_is_none(self):
        self.assertIsNone(qr.notes_for(Path("no/such/file.json"), "2026-09-30"))
        with tempfile.TemporaryDirectory() as d:
            path = Path(d, "n.json")
            path.write_text('{"quarters": {}}')
            self.assertIsNone(qr.notes_for(path, "2026-09-30"))

    def test_typing_mistakes_are_refused(self):
        self.assertEqual(self.read(customers([43, 26]))["customers"]["shares_pct"], [43, 26])
        for bad in (customers([0.43]), customers([60, 50]), {"customers": {"period": "Q3", "shares_pct": [43], "source": "https://blog.example"}},
                    {"guidance": {"low": 5, "high": 4, "label": "2026 x", "source": SOURCE}}, *({"guidance": {"low": 4, "high": 5, "label": x, "source": SOURCE}} for x in ("revenue guidance", "December 2026: fiscal 2027 revenue", "first quarter 2027 revenue"))):
            with self.assertRaises(ValueError):
                self.read(bad)

    def test_one_offs_are_checked(self):
        good = {"quarter": "2026-09-30", "line": "tax", "usd": 369e6, "what": "A tax credit.", "source": SOURCE}
        self.assertEqual(len(self.read({"one_offs": [good, dict(good, quarter="2025-09-30")]})["one_offs"]), 2)
        self.assertEqual(self.read({"one_offs": []})["one_offs"], [])
        for change, said in (({"quarter": "2026-06-30"}, "a year earlier"), ({"line": "net"}, "line must be"), ({"usd": 369}, "not in millions"),
                             ({"what": ""}, "one line"), ({"what": "a\nb"}, "one line"), ({"source": "https://blog.example"}, "sec.gov")):
            with self.assertRaisesRegex(ValueError, said):
                self.read({"one_offs": [dict(good, **change)]})
        for key in ("margin", "shares"):
            with self.assertRaisesRegex(ValueError, f"{key}: the source"):
                self.read({key: {"what": "Why.", "source": "https://blog.example"}})
            with self.assertRaisesRegex(ValueError, f"{key}: the source"):
                self.read({key: {"what": "Why.", "source": SOURCE, "also": "https://blog.example"}})

    def test_growth_and_promises_are_checked(self):
        good = growth(3445e6, 2474e6, ("B", 353e6), ("C", None), together=TOGETHER)
        self.assertEqual(len(self.read(good)["growth"]["acquired"]), 2)
        change = lambda **c: {"growth": {**good["growth"], **c}}  # noqa: E731
        self.read(change(acquired=[{**good["growth"]["acquired"][0], "closed": "2026-09-30"}]))                 # on the last day
        bought = lambda **c: change(acquired=[{**good["growth"]["acquired"][0], **c}])  # noqa: E731
        for bad, said in ((growth(3445, 2474), "now must be the full amount"), (growth(3445e6, 2474), "ago must be"), (growth(3e9, 2e9, ("B", 353)), "usd must be the full"),
                          (growth(3e9, 2e9, ("B", -5e6)), "or null"), (growth(3e9, 2e9, ("B", 0)), "or null"), (change(parts=[]), "parts must list"), (change(what=""), "growth: what must"),
                          (bought(closed="2026-10-01"), "can't be after the quarter"), (bought(ago_usd=353e6), "ago_usd, if any, is smaller"), (bought(ago_usd=-2e6), "is smaller"),
                          (bought(ago_usd=100), "ago_usd must be the full"), (bought(usd=None, ago_usd=5e6), "says nothing without usd"), (growth(3e9, 2e9, ("B", 2e9), ("C", 1.1e9)), "for a longer period"),
                          (change(together={**TOGETHER, "now": 12312}), "together: now"), (change(together={**TOGETHER, "names": []}), "names must list"), (change(together={**TOGETHER, "names": [None]}), "names must list"), (change(together={**TOGETHER, "year_end": "2025-10-15"}), "last full fiscal year"),
                          (change(together={**TOGETHER, "year_end": "2026-12-31"}), "last full fiscal year"), (change(together={**TOGETHER, "source": "https://x.y"}), "together: the source")):
            with self.assertRaisesRegex(ValueError, said):
                self.read(bad)
        due = (("2026-12-31", 100e6), ("2027-12-31", 2.6e9), (None, 3.1e9))
        self.assertEqual(len(self.read(promises(5.8e9, *due))["promises"]["due"]), 3)
        self.assertEqual(self.read(promises(0))["promises"]["total"], 0)
        self.assertIsNone(self.read(promises(None))["promises"]["total"])
        with self.assertRaisesRegex(ValueError, "total is null only if"):
            self.read(promises(None, *due))
        self.read(promises(5.7e9, *due))                                                                        # rounded in the filing
        for bad, said in ((promises(5800, *due), "total must be the full amount"), (promises(5.6e9, *due), "add up to total"), (promises(5.8e9, *due[::-1]), "due needs days"),
                          (promises(100e6, ("2026-09-30", 100e6)), "due needs days"), (promises(100e6, (None, 50e6), ("2026-12-31", 50e6)), "due needs days"), (promises(100e6, ("2026-12-31", 50e6), ("2026-12-31", 50e6)), "due needs days")):
            with self.assertRaisesRegex(ValueError, said):
                self.read(bad)

    LONG = {"revenue": Checks.LONGER["revenue"]}

    def against_sec(self, entry, earlier=None, oldest=None):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d, "n.json")
            path.write_text(json.dumps({"quarters": {"2026-03-31": oldest or {}, "2026-06-30": earlier or {}, "2026-09-30": entry or {}}}))
            qr.check_against_sec(entry, self.LONG, sorted(self.LONG["revenue"]), path)

    def test_the_parts_must_add_up_to_the_reported_revenue(self):
        self.against_sec(growth(3445e6, 2474e6))
        self.against_sec(growth(3430e6, 2474e6))                                                                # rounding
        self.against_sec(None)
        for now, ago, end in ((3400e6, 2474e6, "2026-09-30"), (3445e6, 2400e6, "2025-09-30")):
            with self.assertRaisesRegex(ValueError, f"in the quarter to {end}, but revenue was"):
                self.against_sec(growth(now, ago))

    def test_an_acquisition_counts_until_it_is_in_both_quarters(self):
        def bought(closed, name="B", **extra):
            g = growth(3445e6, 2474e6, (name, 5e6))
            g["growth"]["acquired"][0].update(closed=closed, **extra)
            return g
        plain = bought
        self.assertEqual(qr.counts_from("2026-09-30"), "2025-08-16")                                            # the middle of the quarter a year ago
        for day in ("2025-08-16", "2025-09-30", "2025-10-01", "2026-02-11"):
            if day <= "2025-09-30":                                                                             # there for a part of the quarter a year ago
                with self.assertRaisesRegex(ValueError, "Add ago_usd"):
                    self.against_sec(plain(day))
                self.against_sec(plain(day, usd=None))
                bought = partial(plain, ago_usd=0)
            else:
                bought = plain
            self.against_sec(bought(day))
            self.against_sec(bought(day), bought(day))
            with self.assertRaisesRegex(ValueError, f"B, bought on {day}, is missing"):
                self.against_sec(growth(3445e6, 2474e6), bought(day))
            with self.assertRaisesRegex(ValueError, "B, bought on"):
                self.against_sec(bought(day, "C"), bought(day))
            self.against_sec(bought(day, "B Software Ltd."), bought(day))                                       # the same company, by a longer name
            with self.assertRaisesRegex(ValueError, "B, bought on"):
                self.against_sec(growth(3445e6, 2474e6), bought(day), growth(1e9, 1e9))                         # the newest entry before this one counts
        with self.assertRaisesRegex(ValueError, "before 2025-08-16, so it is in both quarters"):
            self.against_sec(plain("2025-08-15"))
        self.against_sec(plain("2025-08-15", ago_usd=2e6))                                                      # allowed if both amounts are known
        self.against_sec(plain("2025-07-02", ago_usd=2e6))
        with self.assertRaisesRegex(ValueError, "in both quarters"):
            self.against_sec(plain("2025-07-01", ago_usd=2e6))                                                  # there for the whole quarter
        self.against_sec(growth(3445e6, 2474e6), bought("2025-08-15"))                                          # a year has passed: it may go

    def test_the_last_fiscal_year_is_no_use_after_a_purchase_in_the_one_before(self):
        def together(*closed):
            """The entry's figures for the year to June 2026, when these purchases are in an older entry."""
            with tempfile.TemporaryDirectory() as d:
                path = Path(d, "n.json")
                old = growth(1e9, 1e9, *((f"A{i}", 5e6) for i in range(len(closed))))
                for a, day in zip(old["growth"]["acquired"], closed):
                    a["closed"] = day
                path.write_text(json.dumps({"quarters": {"2025-12-31": old, "2026-03-31": {}, "2026-09-30": growth(1e9, 1e9, ("B", 5e6), together=TOGETHER)}}))
                return qr.notes_for(path, "2026-09-30")["growth"]["together"]
        for day, usable in (("2024-06-30", True), ("2024-07-01", False), ("2025-06-30", False), ("2025-07-01", True)):
            self.assertEqual(bool(together(day)), usable, day)
        self.assertFalse(together("2024-01-01", "2025-02-11"))
        self.assertTrue(together())

    def test_the_figures_with_the_bought_companies_cannot_be_smaller_than_without(self):
        year = lambda **c: growth(3445e6, 2474e6, ("B", 5e6), together={**TOGETHER, **c})  # noqa: E731
        self.against_sec(year())
        for change, said in (({"now": 10486e6, "ago": 12312e6}, "now is US\\$10.49B, less than the US\\$11.48B"), ({"ago": 9000e6}, "ago is US\\$9.00B, less than the US\\$9.22B")):
            with self.assertRaisesRegex(ValueError, said):
                self.against_sec(year(**change))


class Report(unittest.TestCase):
    CFG = {"name": "Example", "underlying": "EX"}

    def test_report_names_the_checks_that_need_a_look(self):
        text = qr.build_report(self.CFG, FILING, quarters(operating_cash_flow=[15, 40, 15, 15, -1]),
                               {**customers([43, 26]), **growth(100, 100), **promises(10)}, "## V")
        self.assertIn("**2 of 8 checks need a closer look: cash behind the profit, customer concentration.**", text)
        self.assertIn(f"([source]({SOURCE}))", text)
        self.assertIn("\n\nLOOK CLOSER means that a fixed rule was triggered", text)
        self.assertIn("not with growth that came with acquisitions. That is +0.0% in the latest quarter, and the company names no purchase behind it. Then ask how likely that is to last.", text)
        self.assertNotIn("Not checked:", text)
        self.assertIn("### Does the profit come from the main business?\n\nOK. Operating income US$0M, against US$0M a year ago (+0%).", text)
        self.assertIn("yet.\n\nWhy it matters: Operating income is", text)

    def test_a_report_with_parts_that_do_not_add_up_is_not_written(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d, "ex")
            folder.mkdir()
            (folder / "watch_config.json").write_text(json.dumps(self.CFG))
            q = quarters(revenue=[100e6] * 5)
            for now, fits in ((90e6, False), (100e6, True)):
                (folder / "filing_notes.json").write_text(json.dumps({"quarters": {"2026-09-30": growth(now, 100e6)}}))
                with mock.patch.object(qr.sec_facts, "fetch_latest_report", return_value=FILING), mock.patch.object(qr.sec_facts, "fetch_company_facts", return_value={}), \
                        mock.patch.object(qr.sec_facts, "quarterly", return_value=q), mock.patch.object(qr, "valuation_section", return_value="## V"):
                    if fits:
                        self.assertIn("Wrote", qr.write_report("ex", Path(d)))
                    else:
                        with self.assertRaisesRegex(ValueError, "the parts add up to"):
                            qr.write_report("ex", Path(d))
                self.assertEqual((folder / "quarterly" / "2026-09-30.md").exists(), fits)

    def test_missing_notes_are_said_plainly(self):
        self.assertIn("**0 of 8 checks need a closer look.** Not checked: where the growth comes from, customer concentration, promised payments.",
                      qr.build_report(self.CFG, FILING, quarters(), None, "## V"))

    def test_due_until_the_report_exists(self):
        with tempfile.TemporaryDirectory() as d:
            folder = Path(d, "ex")
            (folder / "quarterly").mkdir(parents=True)
            (folder / "watch_config.json").write_text('{"underlying": "EX"}')
            due = qr.due_line("ex", Path(d), lambda t: FILING)
            self.assertTrue(due.startswith("DUE ex (EX)"))
            self.assertTrue(due.endswith("completed on 2025-08-16 or later"))
            (folder / "quarterly" / "2026-09-30.md").write_text("x")
            self.assertTrue(qr.due_line("ex", Path(d), lambda t: FILING).startswith("UP TO DATE"))

    def test_an_sec_failure_is_reported_not_raised(self):
        def broken(ticker):
            raise OSError("HTTP Error 403")
        with tempfile.TemporaryDirectory() as d:
            Path(d, "ex").mkdir()
            Path(d, "ex", "watch_config.json").write_text('{"underlying": "EX"}')
            self.assertEqual(qr.due_line("ex", Path(d), broken), "UNAVAILABLE ex (EX): HTTP Error 403")


if __name__ == "__main__":
    unittest.main()
