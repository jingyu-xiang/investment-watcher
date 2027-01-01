"""Tests for the maths in tools/valuation.py (no network). Run from the project root:
    python3 -m unittest discover -s tests -v
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import valuation as va  # noqa: E402


class ReverseDCF(unittest.TestCase):
    def test_solved_growth_reproduces_the_enterprise_value(self):
        g = va.implied_growth(50e9, 4.5e9, 0.11, 0.20, 0.11, 0.03)
        self.assertAlmostEqual(va.dcf_value(g, 4.5e9, 0.11, 0.20, 0.11, 0.03), 50e9, delta=1e3)

    def test_matches_a_hand_calculation_with_flat_margin(self):
        # no ramp, 2 years: (100*1.1*0.2)/1.1 + (121*0.2)/1.21 + 121*1.03*0.2/(0.1-0.03)/1.21
        expected = 20 + 20 + 121 * 1.03 * 0.2 / 0.07 / 1.21
        self.assertAlmostEqual(va.dcf_value(0.10, 100, 0.2, 0.2, 0.10, 0.03, years=2, ramp=0), expected, places=6)

    def test_higher_margin_or_lower_rate_needs_less_growth(self):
        base = va.implied_growth(50e9, 4.5e9, 0.11, 0.20, 0.11, 0.03)
        self.assertLess(va.implied_growth(50e9, 4.5e9, 0.11, 0.25, 0.11, 0.03), base)
        self.assertLess(va.implied_growth(50e9, 4.5e9, 0.11, 0.20, 0.09, 0.03), base)

    def test_out_of_range_returns_none(self):
        self.assertIsNone(va.implied_growth(1e15, 1e9, 0.1, 0.1, 0.11, 0.03))

    ENDS = ["2025-09-30", "2025-12-31", "2026-03-31", "2026-06-30", "2026-09-30"]

    def sec(self, **changes):
        """SEC quarters as sec_facts.quarterly() returns them."""
        base = {"revenue": [100, 110, 120, 130, 200], "operating_income": [0, 10, 10, 10, 20], "operating_cash_flow": [2, 7, 7, 7, 30],
                "capex": [2, 2, 2, 2, 5], "shares": [9, None, 9, 9, 9], "diluted_shares": [11, None, 11, 11, 11],
                "long_term_debt": [250] * 5, "current_debt": [50] * 5, "cash": [80] * 5, "short_term_investments": [20] * 5}
        return {k: {e: v for e, v in zip(self.ENDS, vals) if v is not None} for k, vals in {**base, **changes}.items()}

    def test_company_figures(self):
        yahoo = {"quarterlyOrdinarySharesNumber": {"2026-09-30": 10}}
        c = va.company_figures("XYZ", va.combine(self.sec(), yahoo), price=50.0, price_date="2026-11-06")
        self.assertEqual((c["market_cap"], c["ev"], c["ttm_revenue"]), (500.0, 700.0, 560))
        self.assertAlmostEqual(c["latest_q_growth"], 1.0)
        self.assertAlmostEqual(c["ttm_op_margin"], 50 / 560)
        self.assertAlmostEqual(c["ttm_fcf_margin"], 40 / 560)

    def test_the_first_page_of_the_report_beats_an_older_share_count(self):
        yahoo = {"quarterlyOrdinarySharesNumber": {"2026-09-30": 10}}
        for cover, used in ((9.8, 9.8), (5, 10)):       # half as many: a split, or a class of shares that is missing
            q = {**self.sec(), "cover_shares": {"2026-09-30": cover}}
            self.assertEqual(va.combine(q, yahoo)["shares"][-1], ("2026-09-30", used))

    def test_the_diluted_average_when_the_settings_ask_for_it(self):
        q = {**self.sec(), "cover_shares": {"2026-09-30": 9.8}}
        got = dict(va.combine(q, {"quarterlyOrdinarySharesNumber": {"2026-09-30": 10}}, True)["shares"])
        self.assertEqual((got["2025-12-31"], got["2026-09-30"]), (11, 11))      # a 10-K has no fourth-quarter average
        q = self.sec(diluted_shares=[11, None, 11, 11, 9])                      # a loss: the same as the plain average
        self.assertEqual(dict(va.combine(q, {}, True)["shares"])["2026-09-30"], 11)

    def test_yahoo_debt_and_cash_win_only_for_the_same_quarter(self):
        yahoo = {"quarterlyTotalDebt": {"2026-09-30": 333}, "quarterlyCashCashEquivalentsAndShortTermInvestments": {"2026-06-30": 999}}
        c = va.company_figures("XYZ", va.combine(self.sec(), yahoo), 50.0, "2026-11-06")
        self.assertEqual((c["debt"], c["cash"]), (333, 100))

    def test_works_without_yahoo_and_carries_shares_over_a_10k_quarter(self):
        year_end = {k: {e: v for e, v in vals.items() if e <= "2025-12-31"} for k, vals in self.sec().items()}
        f = va.combine(year_end, {})
        self.assertEqual(f["shares"], [("2025-09-30", 9), ("2025-12-31", 9)])

    def test_a_gap_in_the_quarters_is_refused(self):
        with self.assertRaisesRegex(ValueError, "in a row"):
            va.company_figures("XYZ", va.combine(self.sec(revenue=[100, 110, 120, None, 200]), {}), 50.0, "2026-11-06")

    def test_a_missing_quarter_of_profit_gives_no_margin(self):
        c = va.company_figures("XYZ", va.combine(self.sec(operating_income=[0, 10, None, 10, 20]), {}), 50.0, "2026-11-06")
        self.assertIsNone(c["ttm_op_margin"])


if __name__ == "__main__":
    unittest.main()
