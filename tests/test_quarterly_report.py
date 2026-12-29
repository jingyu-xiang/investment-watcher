"""Tests for tools/quarterly_report.py (no network). Run from the project root:
    python3 -m unittest discover -s tests -v
"""
import json
import os
import sys
import tempfile
import unittest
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
            "shares": [50] * 5, "diluted_shares": [50] * 5, "cover_shares": [50] * 5, "cash": [40] * 5, "short_term_investments": [0] * 5, "current_debt": [5] * 5}
    return {k: {e: v for e, v in zip(ENDS, vals) if v is not None} for k, vals in {**base, **changes}.items()}


def customers(shares, **extra):
    return {"customers": {"period": "Q3", "shares_pct": shares, "source": SOURCE, **extra}}


def growth(now, ago, *acquired):
    """Revenue in one part, and (name, revenue that came with it) for each acquisition."""
    return {"growth": {"parts": [{"name": "All", "now": now, "ago": ago}], "acquired": [{"name": n, "usd": v} for n, v in acquired],
                       "what": "More orders.", "source": SOURCE}}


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
        q = quarters(revenue=[v * 1e6 for v in (2474, 1, 1, 1, 3445)])
        notes = growth(3445e6, 2474e6, ("CyberArk", 353e6), ("Chronosphere", None))
        got = qr.check_growth_source(q, ENDS, notes)
        self.assertEqual("Revenue US$3.44B, against US$2.47B a year ago (+39.2%). US$353M of it came with CyberArk, 36% of what was added. Without that: +25.0%. "
                         "The filing also names Chronosphere without saying how much revenue came with it, so the company's own growth is lower still.", got["finding"])
        self.assertIn("| All | US$3.44B | US$2.47B | US$971M |", got["details"])
        own = qr.own_growth(q, ENDS, notes)
        self.assertAlmostEqual(own["own"], 0.2498, 4)
        self.assertTrue(own["open"])
        self.assertFalse(qr.own_growth(q, ENDS, growth(1, 1, ("B", 1)))["open"])
        self.assertIn("names no acquisition", qr.check_growth_source(q, ENDS, growth(1, 1))["finding"])
        self.assertIn("so the company's own growth is lower.", qr.check_growth_source(q, ENDS, growth(1, 1, ("B", None)))["finding"])
        shrinking = qr.check_growth_source(quarters(revenue=[100e6, 1, 1, 1, 90e6]), ENDS, growth(1, 1, ("B", 5e6)))["finding"]
        self.assertIn("US$5M of it came with B. Without that: -15.0%.", shrinking)                              # no share of a minus

    def test_more_shares(self):
        status = lambda **c: qr.check_shares(quarters(**c), ENDS, None)["status"]  # noqa: E731
        self.assertEqual([status(shares=[100, 100, 100, 100, v]) for v in (90, 104.9, 105)], [qr.OK, qr.OK, qr.LOOK])
        # The last quarter of a fiscal year has no average: then both counts come from the reports' first pages.
        self.assertEqual(status(shares=[None, 9, 9, 9, 200], cover_shares=[100, 1, 1, 1, 104]), qr.OK)
        self.assertEqual(status(shares=[100, 9, 9, 9, None], cover_shares=[100, 1, 1, 1, 106]), qr.LOOK)
        self.assertEqual([status(shares=[None] * 5, cover_shares=[100, 1, 1, 1, v]) for v in (179, 180, 56, 55)], [qr.LOOK, qr.NOT_CHECKED, qr.OK, qr.NOT_CHECKED])
        self.assertEqual(status(shares=[None] * 5, cover_shares=[None] * 5), qr.NOT_CHECKED)
        self.assertEqual(status(shares=[100, 1, 1, 1, 200]), qr.LOOK)                                           # averages are restated for splits, so this is real

    def test_growth_per_share(self):
        q = quarters(revenue=[519e6, 1, 1, 1, 1236e6], shares=[234.9e6, 1, 1, 1, 294.8e6], diluted_shares=[234.9e6, 1, 1, 1, 324.3e6])
        got = qr.check_shares(q, ENDS, {"shares": {"what": "Notes became shares.", "source": SOURCE, "also": SOURCE + "l"}})
        self.assertEqual("294.8M shares on average in the quarter, against 234.9M a year ago (+25.5%). Revenue +138.2%, revenue per share +89.8%. "
                         "With the notes, options and staff awards that can still turn into shares: 324.3M.", got["finding"])
        self.assertEqual([f"Where the change comes from: Notes became shares. ([source]({SOURCE}), [second source]({SOURCE}l))"], got["details"])
        self.assertEqual(["The reason hasn't been noted yet."], qr.check_shares(q, ENDS, None)["details"])
        self.assertEqual([], qr.check_shares(quarters(), ENDS, None)["details"])
        self.assertNotIn("turn into shares", qr.check_shares(quarters(diluted_shares=[50.4] * 5), ENDS, None)["finding"])

    def test_promised_payments(self):
        # Revenue 400 a year, operating income 48: costs of 352 a year.
        status = lambda total, **c: qr.check_promises(quarters(**c), ENDS, promises(total))["status"]  # noqa: E731
        self.assertEqual([status(v) for v in (0, 351, 352)], [qr.OK, qr.OK, qr.LOOK])
        burning = dict(operating_cash_flow=[1] * 5)                                                             # minus 3 of investment
        self.assertEqual([status(v, **burning) for v in (87, 88)], [qr.OK, qr.LOOK])
        self.assertEqual([status(1, current_debt=[1, 1, 1, 1, v]) for v in (40, 41)], [qr.OK, qr.LOOK])         # more debt due than the cash of 40
        self.assertEqual(status(1, current_debt=[41] * 5, short_term_investments=[1] * 5), qr.OK)
        self.assertEqual(status(1, current_debt=[None] * 5, cash=[None] * 5), qr.OK)
        self.assertEqual(qr.check_promises(quarters(), ENDS, None)["status"], qr.NOT_CHECKED)

    def test_promised_payments_are_not_taken_off_free_cash_flow(self):
        q = {k: {e: v * 1e6 for e, v in x.items()} for k, x in quarters().items()}
        got = qr.check_promises(q, ENDS, promises(528e6, ("2026-12-31", 28e6), ("2027-12-31", 300e6), (None, 200e6)))
        self.assertEqual("US$528M, as much as all its costs in 1.5 years at the pace of the last four quarters (US$352M a year). Cash and short-term investments US$40M, "
                         "debt that may fall due within a year US$5M, free cash flow in the last four quarters US$48M.", got["finding"])
        self.assertIn("would count the same spending twice", got["why"])
        self.assertEqual(["| 2026-12-31 | US$28M |", "| 2027-12-31 | US$300M |", "| later | US$200M |"], got["details"][2:5])
        self.assertIn("names no such contracts", qr.check_promises(q, ENDS, promises(0))["finding"])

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
                      "against US$3.04B (+21%). Items before tax are counted after 21% tax.", got["details"])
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
                    {"guidance": {"low": 5, "high": 4, "label": "x", "source": SOURCE}}):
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
        good = growth(3445e6, 2474e6, ("B", 353e6), ("C", None))
        self.assertEqual(len(self.read(good)["growth"]["acquired"]), 2)
        for bad, said in ((growth(3445, 2474), "now must be the full amount"), (growth(3445e6, 2474), "ago must be"), (growth(3e9, 2e9, ("B", 353)), "usd must be the full"),
                          (growth(3e9, 2e9, ("B", -5e6)), "or null"), (growth(3e9, 2e9, ("B", 0)), "or null"), ({"growth": dict(good["growth"], parts=[])}, "parts must list"),
                          ({"growth": dict(good["growth"], what="")}, "growth: what must")):
            with self.assertRaisesRegex(ValueError, said):
                self.read(bad)
        due = (("2026-12-31", 100e6), ("2027-12-31", 2.6e9), (None, 3.1e9))
        self.assertEqual(len(self.read(promises(5.8e9, *due))["promises"]["due"]), 3)
        self.assertEqual(self.read(promises(0))["promises"]["total"], 0)
        self.read(promises(5.7e9, *due))                                                                        # rounded in the filing
        for bad, said in ((promises(5800, *due), "total must be the full amount"), (promises(5.6e9, *due), "add up to total"), (promises(5.8e9, *due[::-1]), "due needs days"),
                          (promises(100e6, ("2026-09-30", 100e6)), "due needs days"), (promises(100e6, (None, 50e6), ("2026-12-31", 50e6)), "due needs days"), (promises(100e6, ("2026-12-31", 50e6), ("2026-12-31", 50e6)), "due needs days")):
            with self.assertRaisesRegex(ValueError, said):
                self.read(bad)

    def test_the_parts_must_add_up_to_the_reported_revenue(self):
        q = quarters(revenue=[2474e6, 1, 1, 1, 3445e6])
        qr.check_against_sec(growth(3445e6, 2474e6), q, ENDS, Path("n.json"))
        qr.check_against_sec(growth(3430e6, 2474e6), q, ENDS, Path("n.json"))                                   # rounding
        qr.check_against_sec(None, q, ENDS, Path("n.json"))
        for now, ago, end in ((3400e6, 2474e6, "2026-09-30"), (3445e6, 2400e6, "2025-09-30")):
            with self.assertRaisesRegex(ValueError, f"in the quarter to {end}, but revenue was"):
                qr.check_against_sec(growth(now, ago), q, ENDS, Path("n.json"))


class Report(unittest.TestCase):
    CFG = {"name": "Example", "underlying": "EX"}

    def test_report_names_the_checks_that_need_a_look(self):
        text = qr.build_report(self.CFG, FILING, quarters(operating_cash_flow=[15, 40, 15, 15, -1]),
                               {**customers([43, 26]), **growth(100, 100), **promises(10)}, "## V")
        self.assertIn("**2 of 8 checks need a closer look: cash behind the profit, customer concentration.**", text)
        self.assertIn(f"([source]({SOURCE}))", text)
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
            self.assertTrue(qr.due_line("ex", Path(d), lambda t: FILING).startswith("DUE ex (EX)"))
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
