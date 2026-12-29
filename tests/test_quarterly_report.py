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
    base = {"revenue": [100] * 5, "operating_income": [12] * 5, "net_income": [10] * 5, "operating_cash_flow": [15] * 5,
            "capex": [3] * 5, "stock_pay": [2] * 5, "receivables": [50] * 5, "contract_assets": [0] * 5}
    return {k: {e: v for e, v in zip(ENDS, vals) if v is not None} for k, vals in {**base, **changes}.items()}


def customers(shares, **extra):
    return {"customers": {"period": "Q3", "shares_pct": shares, "source": SOURCE, **extra}}


class Checks(unittest.TestCase):
    def test_healthy_company_passes(self):
        got = qr.run_checks(quarters(), ENDS, customers([12]))
        self.assertEqual([c["status"] for c in got], [qr.OK] * 4)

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


class Report(unittest.TestCase):
    CFG = {"name": "Example", "underlying": "EX"}

    def test_report_names_the_checks_that_need_a_look(self):
        text = qr.build_report(self.CFG, FILING, quarters(operating_cash_flow=[15, 40, 15, 15, -1]), customers([43, 26]), "## V")
        self.assertIn("**2 of 4 checks need a closer look: cash behind the profit, customer concentration.**", text)
        self.assertIn(f"([source]({SOURCE}))", text)
        self.assertNotIn("Not checked:", text)

    def test_missing_notes_are_said_plainly(self):
        self.assertIn("**0 of 4 checks need a closer look.** Not checked: customer concentration.",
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
