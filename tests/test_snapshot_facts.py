"""Tests for tools/snapshot_facts.py. Run from the project root:
    python3 -m unittest discover -s tests -v
"""
import csv
import datetime as dt
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import snapshot_facts as sf  # noqa: E402

GEN = "2026-11-09T11:45-05:00"   # a Monday, market open
CFG = {"underlying": "BE", "cdr_yahoo_symbol": "BE.TO", "benchmarks": "SPY,QQQ"}


def tech(ticker, cur, close, prev_close, partial=True, generated_at=GEN, bars=260, sma20=True):
    chart = [{"d": (dt.date(2025, 11, 1) + dt.timedelta(days=i)).isoformat(), "o": 1, "h": 1, "l": 1, "c": 1}
             for i in range(bars - 2)]
    chart += [{"d": "2026-11-06", "o": prev_close, "h": prev_close, "l": prev_close, "c": prev_close},
              {"d": "2026-11-09", "o": close, "h": close * 1.02, "l": close * 0.97, "c": close}]
    mas = {"SMA5": {"value": close * 1.1, "price_vs_ma_pct": -9.1, "slope_5d_pct": -2.0},
           "SMA10": {"value": close * 1.2, "price_vs_ma_pct": -16.7, "slope_5d_pct": None}}
    if sma20:
        mas["SMA20"] = {"value": close * 1.3, "price_vs_ma_pct": -23.1, "slope_5d_pct": 1.5}
    return {"ticker": ticker, "currency": cur, "generated_at": generated_at, "last_bar_date": "2026-11-09",
            "last_bar_is_partial": partial, "bars": bars,
            "last": {"open": close, "high": close * 1.02, "low": close * 0.97, "close": close, "volume": 2_500_000,
                     "chg_pct": (close / prev_close - 1) * 100, "vol_x_avg20": 0.8},
            "moving_averages": mas, "alignment": "bear stack (close<5<10<20)", "position": "below5/below10/below20",
            "close_needed_to_finish_above": {"session": "today", "levels": {"SMA5": 200.0, "SMA10": 210.0, "SMA20": 220.0}},
            "crossovers": {"close x SMA5": [{"date": "2026-11-04", "dir": "down"}], "close x SMA50": []},
            "momentum": {"rsi14": 33.3, "macd_hist": -1.5, "bollinger_pct_b": 7.0},
            "range": {"high_20d": 276.0, "low_20d": 156.0},
            "risk": {"one_sigma_move_1d_pct": 7.0, "one_sigma_move_5d_pct": 15.7},
            "chart": chart}


def yahoo(symbol, closes, open_now):
    now = dt.datetime.now().timestamp()
    ts = [int(dt.datetime(2026, 11, 5 + i, 15).timestamp()) for i in range(len(closes))]
    return {"chart": {"result": [{
        "meta": {"symbol": symbol, "dataGranularity": "1d", "gmtoffset": -18000,
                 "currentTradingPeriod": {"regular": {"start": now - 60 if open_now else now - 7200,
                                                      "end": now + 60 if open_now else now - 3600}}},
        "timestamp": ts,
        "indicators": {"quote": [{"open": closes, "high": closes, "low": closes, "close": closes,
                                  "volume": [1] * len(closes)}]}}]}}


class Facts(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.tech, self.data, self.snaps = root / "tech", root / "yahoo", root / "snaps"
        for d in (self.tech, self.data, self.snaps):
            d.mkdir()
        self.write("BE_technicals_latest.json", tech("BE", "USD", 180.0, 173.24))
        self.write("BE_TO_technicals_latest.json", tech("BE.TO", "CAD", 14.0, 13.54, bars=15, sma20=False))
        with open(self.tech / "BE_snapshot_log.csv", "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["generated_at", "last_bar_date", "partial", "price", "chg_pct", "sma5", "sma10", "sma20",
                        "vs5_pct", "vs10_pct", "vs20_pct", "rsi14", "position", "alignment"])
            w.writerow(["2026-11-09T09:45-05:00", "2026-11-09", "True", "170.0", "-1.9", "", "", "",
                        "-12.0", "-19.0", "-25.0", "30.0", "below5/below10/below20", "bear stack (close<5<10<20)"])
            row = ["2026-11-09T11:45-05:00", "2026-11-09", "True", "180.0", "3.9", "", "", "",
                   "-9.1", "-16.7", "-23.1", "33.3", "above5/below10/below20", "mixed"]
            w.writerow(row)
            w.writerow(row)   # a repeated run in the same minute must be skipped
        self.write("conditions_state.json", {"checked": "2026-11-09 11:45 EST", "met": {"a": True, "b": False},
                                             "met_count": 1, "total": 4,
                                             "changed": [{"id": "a", "label": "long label", "short": "1.5-sigma dip", "met": True}]})
        (self.data / "SPY_1d_max.json").write_text(json.dumps(yahoo("SPY", [700.0, 707.0], False)))
        (self.data / "QQQ_1d_max.json").write_text(json.dumps(yahoo("QQQ", [600.0, 594.0], False)))

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, name, obj):
        (self.tech / name).write_text(json.dumps(obj), encoding="utf-8")

    def facts(self):
        return sf.make_facts(CFG, self.tech, str(self.data), str(self.snaps))

    def test_cdr_equivalents_use_the_price_ratio(self):
        text, _ = self.facts()
        ratio = 14.0 / 180.0
        self.assertIn(f"CDR/BE price ratio {ratio:.5f}", text)
        self.assertIn(f"5-day: above US$200.00 (+11.1% vs last price) = CDR about C${200 * ratio:,.2f}", text)
        self.assertIn(f"20-day: above US$220.00 (+22.2% vs last price) = CDR about C${220 * ratio:,.2f}", text)

    def test_benchmark_day_change(self):
        text, _ = self.facts()
        self.assertIn("SPY 707.00 (+1.00% on 2026-11-06)", text)
        self.assertIn("QQQ 594.00 (-1.00% on 2026-11-06)", text)

    def test_since_last_check_skips_repeated_rows(self):
        text, _ = self.facts()
        self.assertIn("Since the last check (2026-11-09 09:45 ET", text)
        self.assertIn("BE price US$170.00 -> US$180.00 (+US$10.00, +5.88%)", text)
        self.assertIn("vs 5-day -12.0% -> -9.1% (+2.9 pts)", text)
        self.assertIn("position: below5/below10/below20 -> above5/below10/below20 (CHANGED)", text)

    def test_crossovers_new_and_reversed(self):
        self.write("facts_state.json", {"ticker": "BE", "generated_at": "2026-11-09T09:45-05:00",
                                        "crossovers": [["close x SMA10", "2026-11-09", "up"]]})
        text, state = self.facts()
        self.assertIn("price crossed below the 5-day average on 2026-11-04", text)            # new vs previous state
        self.assertIn("No longer showing (the move reversed before the close): price crossed above the 10-day", text)
        self.assertEqual(state["crossovers"], [["close x SMA5", "2026-11-04", "down"]])

    def test_notification_line_is_complete_and_short(self):
        text, _ = self.facts()
        line = next(l.strip() for l in text.splitlines() if l.strip().startswith("BE $"))
        self.assertEqual(line, "BE $180.00 (+3.9%), CDR C$14.00 | conditions 1/4 met, changed: 1.5-sigma dip now met"
                               " | below 5/10/20d avgs")
        self.assertLessEqual(len(line), sf.NOTIFY_MAX)

    def test_stale_cdr_snapshot_is_left_out(self):
        self.write("BE_TO_technicals_latest.json",
                   tech("BE.TO", "CAD", 14.0, 13.54, generated_at="2026-11-09T08:00-05:00", bars=15, sma20=False))
        text, _ = self.facts()
        self.assertIn("not this run, so CDR figures are left out", text)
        self.assertNotIn("CDR about C$", text)

    def test_snapshot_name_and_cdr_20_day_fallback(self):
        text, _ = self.facts()
        self.assertIn("Snapshot file: ", text)
        self.assertIn("snaps/2026-11-09_1145.md\n", text)
        self.assertIn("20-day n/a (only 15 sessions of history); BE's 20-day position applies: BE price -23.1%", text)
        (self.snaps / "2026-11-09_1145.md").write_text("x")
        text, _ = self.facts()
        self.assertIn("snaps/2026-11-09_1145_2.md", text)

    def test_base_rate_line(self):
        t = tech("BE", "USD", 180.0, 173.24)
        t["first_bar_date"] = "2018-07-25"
        row = lambda p, n: {"p_up": p, "n": n}  # noqa: E731
        t["base_rates_since_ipo"] = {"position vs 5/10/20-day SMAs": {"current": "below5/below10/below20", "horizons": {
            "1": {"when_like_today": row(48.6, 700), "all_days": row(49.4, 2000)},
            "5": {"when_like_today": row(51.2, 700), "all_days": row(50.3, 2000)}}}}
        self.assertEqual(sf.base_rate_line(t),
                         "Since 2018, after days in this position against the 5/10/20-day averages (below5/below10/below20), "
                         "BE closed higher 1 session later 49% of the time and 5 sessions later 51% of the time "
                         "(all days: 49% and 50%; 700 similar days).")
        self.assertIn("not available", sf.base_rate_line(tech("BE", "USD", 1, 1)))

    def test_position_text(self):
        self.assertEqual(sf.position_text("below5/below10/below20"), "below 5/10/20d avgs")
        self.assertEqual(sf.position_text("above5/below10/above20"), "above 5/20d, below 10d avgs")
        self.assertEqual(sf.position_text("n/a (only 14 sessions)"), "position n/a")


if __name__ == "__main__":
    unittest.main()
