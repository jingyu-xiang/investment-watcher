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

    def test_company_figures(self):
        q = lambda vals: [(f"2026-0{i + 1}-30", v) for i, v in enumerate(vals)]  # noqa: E731
        f = {"quarterlyTotalRevenue": q([100, 110, 120, 130, 200]), "quarterlyOperatingIncome": q([0, 10, 10, 10, 20]),
             "quarterlyFreeCashFlow": q([0, 5, 5, 5, 25]), "quarterlyOrdinarySharesNumber": q([10]),
             "quarterlyTotalDebt": q([300]), "quarterlyCashCashEquivalentsAndShortTermInvestments": q([100])}
        c = va.company_figures("XYZ", f, price=50.0, price_date="2026-11-06")
        self.assertEqual((c["market_cap"], c["ev"], c["ttm_revenue"]), (500.0, 700.0, 560))
        self.assertAlmostEqual(c["latest_q_growth"], 1.0)
        self.assertAlmostEqual(c["ttm_op_margin"], 50 / 560)
        self.assertAlmostEqual(c["ttm_fcf_margin"], 40 / 560)


if __name__ == "__main__":
    unittest.main()
