"""Tests for tools/quarterly_report.py (no network). Run from the project root:
    python3 -m unittest discover -s tests -v
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import quarterly_report as qr  # noqa: E402

ENDS = ["2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]
FILING = {"form": "10-Q", "filed": "2026-10-22", "quarter_end": "2026-09-30", "url": "https://www.sec.gov/x/a.htm",
          "folder": "https://www.sec.gov/x"}
SOURCE = "https://www.sec.gov/Archives/R38.htm"


def quarters(**changes):
    """A healthy company with five equal quarters; pass a list of five values to change a figure."""
    base = {"revenue": [100] * 5, "operating_income": [12] * 5, "income_tax": [2] * 5, "net_income": [10] * 5, "operating_cash_flow": [15] * 5,
            "capex": [3] * 5, "stock_pay": [2] * 5, "receivables": [50] * 5, "contract_assets": [0] * 5}
    return {k: {e: v for e, v in zip(ENDS, vals) if v is not None} for k, vals in {**base, **changes}.items()}


def customers(shares, **extra):
    return {"customers": {"period": "Q3", "shares_pct": shares, "source": SOURCE, **extra}}


class Checks(unittest.TestCase):
    def test_healthy_company_passes(self):
        got = qr.run_checks(quarters(), ENDS, customers([12]))
        self.assertEqual([c["status"] for c in got], [qr.OK] * 5)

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
        with self.assertRaisesRegex(ValueError, "margin: the source"):
            self.read({"margin": {"what": "Why.", "source": "https://blog.example"}})


class Report(unittest.TestCase):
    CFG = {"name": "Example", "underlying": "EX"}

    def test_report_names_the_checks_that_need_a_look(self):
        text = qr.build_report(self.CFG, FILING, quarters(operating_cash_flow=[15, 40, 15, 15, -1]), customers([43, 26]), "## V")
        self.assertIn("**2 of 5 checks need a closer look: cash behind the profit, customer concentration.**", text)
        self.assertIn(f"([source]({SOURCE}))", text)
        self.assertNotIn("Not checked:", text)
        self.assertIn("### Does the profit come from the main business?\n\nOK. Operating income US$0M, against US$0M a year ago (+0%).", text)
        self.assertIn("yet.\n\nWhy it matters: Operating income is", text)

    def test_missing_notes_are_said_plainly(self):
        self.assertIn("**0 of 5 checks need a closer look.** Not checked: customer concentration.",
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
