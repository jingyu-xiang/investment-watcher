"""Tests for tools/sec_facts.py (no network). Run from the project root:
    python3 -m unittest discover -s tests -v
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import sec_facts as sf  # noqa: E402


def flow(start, end, val, filed="2026-01-01"):
    return {"start": start, "end": end, "val": val, "filed": filed}


def facts(**tags):
    return {"facts": {"us-gaap": {tag: {"units": {"USD": rows}} for tag, rows in tags.items()}}}


class Quarters(unittest.TestCase):
    def test_year_so_far_numbers_become_single_quarters(self):
        got = sf.flow_values([flow("2026-01-01", "2026-03-31", 10), flow("2026-01-01", "2026-06-30", 25),
                              flow("2026-01-01", "2026-09-30", 20), flow("2026-01-01", "2026-12-31", 60)])
        self.assertEqual(got, {"2026-03-31": 10, "2026-06-30": 15, "2026-09-30": -5, "2026-12-31": 40})

    def test_a_reported_quarter_wins_over_subtraction(self):
        got = sf.flow_values([flow("2026-01-01", "2026-03-31", 10), flow("2026-01-01", "2026-06-30", 25),
                              flow("2026-04-01", "2026-06-30", 16)])
        self.assertEqual(got["2026-06-30"], 16)

    def test_a_missing_quarter_is_not_filled_with_two(self):
        got = sf.flow_values([flow("2026-01-01", "2026-03-31", 10), flow("2026-01-01", "2026-09-30", 40)])
        self.assertEqual(got, {"2026-03-31": 10})

    def test_the_latest_filing_wins_after_a_restatement(self):
        q = sf.quarterly(facts(Revenues=[flow("2026-01-01", "2026-03-31", 90, "2026-08-01"),
                                         flow("2026-01-01", "2026-03-31", 100, "2026-05-01")]))
        self.assertEqual(q["revenue"], {"2026-03-31": 90})

    def test_the_first_tag_wins_and_later_tags_fill_gaps(self):
        q = sf.quarterly(facts(Revenues=[flow("2026-04-01", "2026-06-30", 7)],
                               RevenueFromContractWithCustomerExcludingAssessedTax=[flow("2026-01-01", "2026-03-31", 5),
                                                                                    flow("2026-04-01", "2026-06-30", 6)]))
        self.assertEqual(q["revenue"], {"2026-03-31": 5, "2026-06-30": 7})

    def test_income_tax_is_read_and_a_credit_stays_negative(self):
        q = sf.quarterly(facts(IncomeTaxExpenseBenefit=[flow("2026-08-01", "2026-10-31", -457)]))
        self.assertEqual(q["income_tax"], {"2026-10-31": -457})

    def test_consecutive_and_year_before(self):
        ends = ["2025-09-27", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]
        self.assertTrue(sf.consecutive(ends))
        self.assertFalse(sf.consecutive(["2025-12-31", "2026-06-30"]))
        self.assertEqual(sf.year_before("2026-09-30", ends), "2025-09-27")
        self.assertIsNone(sf.year_before("2026-06-30", ends))


class CoverCounts(unittest.TestCase):
    def test_each_report_gives_the_count_of_its_quarter(self):
        row = lambda filed, val, form="10-Q": {"filed": filed, "val": val, "form": form}  # noqa: E731
        rows = [row("2026-02-09", 280, "10-K"), row("2026-02-20", 999, "10-K"), row("2025-10-28", 236), row("2026-01-20", 5, "8-K"), row("2026-08-20", 300), row("2025-10-20", 0)]
        facts = {"facts": {"dei": {"EntityCommonStockSharesOutstanding": {"units": {"shares": rows}}}}}
        ends = ["2025-09-30", "2025-12-31", "2026-03-31"]
        self.assertEqual(sf.cover_counts(facts, ends), {"2025-09-30": 236, "2025-12-31": 280})       # August is too late for March
        self.assertEqual(sf.cover_counts({"facts": {}}, ends), {})


class FourthQuarters(unittest.TestCase):
    ENDS = ("2025-03-31", "2025-06-30", "2025-09-30", "2025-12-31")

    def average(self, cover, year=105.0, quarters=(100.0, 102.0, 104.0)):
        row = lambda s, e, v, f: {"start": s, "end": e, "val": v, "filed": f, "form": "10-K"}  # noqa: E731
        starts = ("2025-01-01", "2025-04-01", "2025-07-01", "2025-10-01")
        shares = [row(s, e, v, e[:7] + "-31") for s, e, v in zip(starts, self.ENDS, quarters) if v] + [row("2025-01-01", "2025-12-31", year, "2026-02-09")]
        revenue = [row(s, e, 1.0, "2026-02-09") for s, e in zip(starts, self.ENDS)]
        facts = {"facts": {"us-gaap": {"Revenues": {"units": {"USD": revenue}}, "WeightedAverageNumberOfSharesOutstandingBasic": {"units": {"shares": shares}}},
                           "dei": {"EntityCommonStockSharesOutstanding": {"units": {"shares": [{"filed": "2026-02-09", "val": cover, "form": "10-K"}] if cover else []}}}}}
        return sf.quarterly(facts)

    def test_worked_out_from_the_year(self):
        q = self.average(cover=115.0)
        self.assertEqual(q["average_shares"], {"2025-03-31": 100.0, "2025-06-30": 102.0, "2025-09-30": 104.0, "2025-12-31": 114.0})     # 4 x 105 - 306
        self.assertIn("2025-12-31", self.average(cover=134.0)["average_shares"])                         # shares sold between the quarter and the report
        self.assertNotIn("2025-12-31", q["shares"])                                                      # other tools only see what was reported

    def test_nonsense_is_left_out(self):
        for change in ({"cover": 91.0}, {"cover": 143.0}, {"cover": None}, {"cover": 115.0, "quarters": (100.0, None, 104.0)}, {"cover": 1050.0, "year": 1050.0}):
            self.assertNotIn("2025-12-31", self.average(**change)["average_shares"], change)


class LatestReport(unittest.TestCase):
    def test_picks_the_newest_quarter_and_skips_amendments_and_other_forms(self):
        s = {"cik": "0001664703", "filings": {"recent": {
            "form": ["8-K", "10-Q", "10-Q/A", "10-Q"], "filingDate": ["2026-11-01", "2026-10-22", "2026-07-29", "2026-07-28"],
            "reportDate": ["2026-11-01", "2026-09-30", "2026-06-30", "2026-06-30"],
            "accessionNumber": ["0-0-1", "0001628280-26-066931", "0-0-3", "0-0-4"], "primaryDocument": ["a", "be.htm", "c", "d"]}}}
        self.assertEqual(sf.latest_report(s), {
            "form": "10-Q", "filed": "2026-10-22", "quarter_end": "2026-09-30",
            "folder": "https://www.sec.gov/Archives/edgar/data/1664703/000162828026066931",
            "url": "https://www.sec.gov/Archives/edgar/data/1664703/000162828026066931/be.htm"})

    def test_unknown_ticker_says_where_to_add_it(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d, "ciks.json")
            path.write_text('{"BE": 1664703}')
            self.assertEqual(sf.cik_for("BE", path), 1664703)
            with self.assertRaisesRegex(ValueError, "sec_ciks.json"):
                sf.cik_for("XYZ", path)


if __name__ == "__main__":
    unittest.main()
