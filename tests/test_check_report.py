"""Tests for the parts of the watcher-review checker that need no download. Run from the project root:
  python3 -m unittest discover -s tests

The checker imports nothing from tools/, so these tests feed it snapshots that tools/snapshot.py wrote and then
change a word in them: each change has to be noticed.
"""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "tools")]
import test_snapshot as ts  # noqa: E402

spec = importlib.util.spec_from_file_location("check_report", ROOT / ".claude/skills/watcher-review/scripts/check_report.py")
cr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cr)

PERMIT = dict(ts.SUIT, id="permit", title_en="A permit", title_zh="一张许可", en="It costs US$4.5 billion.", zh="要花 45 亿美元。", thesis=[1], url="https://example.com/p",
              also={"source": "AP", "url": "https://example.com/more"})


class Checker(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        ts.Stock.put(root / "watchlist.json", {"stocks": [{"slug": "alpha"}]})
        self.s = ts.Stock(root)

    def tearDown(self):
        self.tmp.cleanup()

    def snapshot(self) -> Path:
        self.s.write()
        return self.s.folder / "snapshots" / self.s.snapshots()[-1]

    def wrong(self, path: Path, change=None, half=None) -> list[str]:
        """What the checker calls WRONG or STALE after (old, new) was replaced in a copy of the text."""
        en, zh = path.read_text(encoding="utf-8").split("\n---\n")
        if change:
            self.assertIn(change[0], en + zh)
            en, zh = (en if half == "zh" else en.replace(*change)), (zh if half == "en" else zh.replace(*change))
        cr.results.clear()
        cr.check_news(en, path)
        cr.check_matters(en, zh, path, self.s.folder)
        return [f"{what}: {detail}" for status, what, detail in cr.results if status in ("WRONG", "STALE")]

    def test_every_changed_word_is_noticed(self):
        self.s.matters(ts.SUIT, PERMIT)
        path = self.snapshot()
        self.assertEqual(self.wrong(path), [])
        for old, new, half in (("4.5 billion", "45 billion", None), ("45 亿", "450 亿", None), ("2026-11-25", "2026-11-20", None), ("2026-11-26", "2026-11-25", None),
                               ("A lawsuit", "A case", "en"), ("may have to pay", "will pay", None), ("可能要赔钱", "要赔钱", None), ("court rules", "judge says so", None),
                               ("法院判决", "双方和解", None), ("[Reuters]", "[Bloomberg]", "zh"), ("example.com/p", "example.com/q", None),
                               ("last checked on 2026-12-29", "last checked on 2026-12-30", None), ("; still open and related: A permit", "", None),
                               ("；有关的事还没了结：一张许可", "", None), ("example.com/more", "example.com/less", None), ("另见 [AP]", "另见 [AFP]", None),
                               ("above; still open and related: A lawsuit", "above; still open and related: A lawsuit, A permit", None)):
            self.assertTrue(self.wrong(path, (old, new), half), old)

    def test_a_matter_that_went_missing_is_noticed(self):
        self.s.matters(ts.SUIT, PERMIT)
        path = self.snapshot()
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("- **"):
                self.assertTrue(self.wrong(path, (line + "\n", "")), line)
        # gone from the file as well: only the snapshot before still knows it
        self.s.matters(ts.SUIT)
        state = self.s.tech / "snapshot_state.json"
        ts.Stock.put(state, {"latest": dict(json.loads(state.read_text(encoding="utf-8"))["latest"], open_matters=["big-lawsuit"])})
        self.s.run(when="2026-12-30T09:33-05:00")
        self.assertEqual(self.wrong(self.snapshot()), ["open matters of the last snapshot: gone without an outcome: A permit"])

    def test_an_outcome_has_to_be_the_one_in_the_file(self):
        self.s.matters(ts.SUIT)
        self.snapshot()
        self.s.matters(dict(ts.SUIT, ended=ts.ENDED))
        self.s.run(when="2026-12-30T09:33-05:00")
        path = self.snapshot()
        self.assertEqual(self.wrong(path), [])
        for change in (("; settled and related: A lawsuit", ""), ("was dismissed", "was won"), ("驳回了起诉", "判公司赔钱"), ("Settled on 2026-12-28", "Settled on 2026-12-27")):
            self.assertTrue(self.wrong(path, change), change)

    def test_an_outcome_has_to_stay_for_two_weeks(self):
        self.s.matters(ts.SUIT)
        self.snapshot()
        self.s.matters(dict(ts.SUIT, ended=ts.ENDED))
        for day, dropped in (("2026-12-30", True), ("2027-01-13", True), ("2027-01-14", False)):
            self.s.run(when=f"{day}T09:33-05:00")
            path = self.snapshot()
            self.assertFalse([w for w in self.wrong(path) if "STALE" not in w and "checked" not in w], day)
            line = next((x for x in path.read_text(encoding="utf-8").splitlines() if x.startswith("- **Settled on")), None)
            self.assertEqual(bool(line), dropped, day)
            if line:
                self.assertIn("open matters of the last snapshot: gone without an outcome: A lawsuit" + (" (outcome)" if day > "2026-12-30" else ""), self.wrong(path, (line + "\n", "")))

    def test_nothing_new_is_said_when_it_is_so_and_only_then(self):
        self.s.run(notes={"news": [ts.NEWS], "thesis": [{"id": 1, "date": ts.NEWS["date"], "effect": "supports", "en": "a", "zh": "好"}]})
        path = self.snapshot()
        self.assertEqual(self.wrong(path), [])
        said = "Nothing new was found in this run: the items below were in earlier snapshots.\n\n"
        self.assertTrue(self.wrong(path, ("- [Supports]", said + "- [Supports]"), "en"))
        self.assertTrue(self.wrong(path, ("by the news of 2026-12-29", "by the news of 2026-12-28"), "en"))
        self.s.run(when="2026-12-30T09:33-05:00", notes={"news": [ts.NEWS]})
        path = self.snapshot()
        self.assertEqual(self.wrong(path), [])
        self.assertTrue(self.wrong(path, (said, ""), "en"))

    def test_an_unchecked_file_is_stale(self):
        self.s.matters(ts.SUIT, checked="2026-12-21")
        self.assertEqual(self.wrong(self.snapshot()), ["open_matters.json: checked 8 days before the snapshot"])

    def test_old_news_in_the_message_needs_its_day(self):
        today = dict(ts.NEWS, url="https://example.com/b", push_zh="AAA 换了总裁", material=False)
        self.s.run(notes={"news": [dict(ts.NEWS, date="2026-12-17"), dict(today, date="2026-12-18"), today]})
        en, zh = self.s.write().split("\n---\n")
        message = self.s.call("--notify")
        for text, ok in ((message, True), (message.replace("12-17", "12-16"), False), (message.replace("12-17 的消息：", "").replace("\n\n", " ｜ AAA 换了总裁\n\n"), False)):
            cr.results.clear()
            cr.check_message(text, "AAA", en.strip(), zh.strip())
            self.assertEqual([r[1] for r in cr.results if r[0] == "WRONG"], [] if ok else ["message news"], text)      # one item is from today, and only one
        cr.results.clear()
        cr.check_message(message.replace("12-17 的消息：", ""), "AAA", en.replace("] 2026-12-29", "] 2026-12-28").strip(), zh.strip())
        self.assertIn("message news", [r[1] for r in cr.results if r[0] == "WRONG"])                               # none is from today


    def test_the_message_has_the_verdict_the_rank_and_what_they_compare(self):
        self.s.run()
        en, zh = self.s.write().split("\n---\n")
        message = self.s.call("--notify")
        for change, wrong in (((), []), (("正常", "偏低"), ["message verdict"]), (("（把握低）", " "), ["message verdict"]), (("和自己两年来比，相对营收：", ""), ["message measure"]),
                              (("56%", "57%"), ["message rank"]), (("日子贵", "日子便宜"), ["message rank"]), (("比 56% 的日子贵", "两年里最贵"), ["message rank"]), (("（把握低）", "（把握低，可能有原因）"), ["message verdict"]), (("+0.8%", "+0.9%"), ["message, change on the day"]),
                              (("\n\n", "，结论从偏低变为正常\n\n"), ["message, change of verdict"]), (("\n\n", " ｜ BBB 偏低 $1.00\n\n"), ["message order"]), (("\nAAA 比 56% 的日子贵", ""), ["message rank"]), (("$214.14", "$214.15"), ["message price"])):
            cr.results.clear()
            cr.check_message(message.replace(*change) if change else message, "AAA", en.strip(), zh.strip())
            self.assertEqual([r[1] for r in cr.results if r[0] == "WRONG"], wrong, change)


def tagged(values: dict, unit="USD", kind="us-gaap") -> dict:
    """Five quarters of each tag, the latest last. A single number is a balance at the end of the last quarter."""
    ends = [("2025-07-01", "2025-09-30"), ("2025-10-01", "2025-12-31"), ("2026-01-01", "2026-03-31"), ("2026-04-01", "2026-06-30"), ("2026-07-01", "2026-09-30")]
    row = lambda s, e, v: {"start": s, "end": e, "val": v, "filed": e[:8] + "30" if e[5:7] != "12" else "2026-01-30", "form": "10-Q"}  # noqa: E731
    out = {}
    for tag, v in values.items():
        rows = [{"end": "2026-09-30", "val": v, "filed": "2026-10-22", "form": "10-Q"}] if not isinstance(v, list) else [row(s, e, x) for (s, e), x in zip(ends, v)]
        out[tag] = {"units": {"shares" if "Shares" in tag else unit: rows}}
    return out


class Prices(unittest.TestCase):
    def test_the_newest_close_can_come_from_the_last_trade(self):
        start = 1798554600                      # 2026-12-29 9:30 in New York
        def last(trade, close=None):
            chart = {"meta": {"gmtoffset": -18000, "regularMarketTime": trade, "regularMarketPrice": 9.5}, "timestamp": [start - 86400 * n for n in range(5, -1, -1)],
                     "indicators": {"quote": [{"open": [9.0] * 6, "high": [10.0] * 6, "low": [8.0] * 6, "close": [9.0] * 5 + [close]}]}}
            with mock.patch.object(cr, "get", return_value={"chart": {"result": [chart]}}):
                bar = cr.prices("X")[0][-1]
            return bar["d"], bar["c"]
        self.assertEqual(last(start + 23400), ("2026-12-29", 9.5))
        self.assertEqual(last(start + 23400, 9.4), ("2026-12-29", 9.4))
        self.assertEqual(last(start - 86400), ("2026-12-28", 9.0))

    def test_an_older_close_comes_from_a_chart_of_that_day(self):
        start = 1798554600
        chart = lambda days, closes: {"chart": {"result": [{"meta": {"gmtoffset": -18000}, "timestamp": [start - 86400 * n for n in days],  # noqa: E731
                                                            "indicators": {"quote": [{"open": [9.0] * len(days), "high": [10.0] * len(days), "low": [8.0] * len(days), "close": closes}]}}]}}
        with mock.patch.object(cr, "get", side_effect=[chart(range(5, -1, -1), [9.0] * 4 + [None, 9.2]), chart([1], [9.1])]):
            self.assertEqual([b["c"] for b in cr.prices("X")[0]][-3:], [9.0, 9.1, 9.2])


class Links(unittest.TestCase):
    def test_a_missing_page_is_wrong_unless_the_site_says_so_to_every_program(self):
        gone = lambda request, timeout: (_ for _ in ()).throw(cr.urllib.error.HTTPError(request.full_url, 404, "Not Found", None, None))  # noqa: E731
        cr.results.clear()
        with mock.patch.object(cr.urllib.request, "urlopen", side_effect=gone):
            cr.check_links("[a](https://a.example/x) [b](https://www.ftc.gov/x)")
        self.assertEqual([r[0] for r in cr.results], ["WRONG", "NOT CHECKED"])


class Revenue(unittest.TestCase):
    ROWS = [(0, "2024-01-01", "2024-12-31", 100, "2025-02-01"), (1, "2024-01-01", "2024-03-31", 20, "2024-05-01"), (1, "2025-01-01", "2025-03-31", 30, "2025-05-01"),
            (0, "2024-01-01", "2024-06-30", 45, "2024-08-01"), (0, "2025-01-01", "2025-06-30", 65, "2025-08-01")]

    def total(self, day, *tags):
        rows = [{"r": r, "s": s, "e": e, "n": (cr.day(e) - cr.day(s)).days, "v": v, "f": f} for r, s, e, v, f in self.ROWS if r in tags]
        return cr.four_quarters(rows, day)

    def test_a_company_may_change_the_tag_from_one_report_to_the_next(self):
        self.assertEqual(self.total("2025-03-01", 0, 1), ("2024-12-31", 100))
        cr.results.clear()
        self.assertEqual(self.total("2025-06-01", 0, 1), ("2025-03-31", 110))               # the quarters have one tag, the year another
        self.assertEqual([r[0] for r in cr.results], ["ODD"])                                # a person has to look at it
        self.assertEqual(self.total("2025-09-01", 0, 1), ("2025-06-30", 120))
        self.assertEqual(len(cr.results), 1)                                                # one tag was enough again

    def test_the_balance_sheet_counts_the_shares_if_nothing_else_does(self):
        gaap = {"Revenues": {"units": {"USD": [{"start": "2025-01-01", "end": "2025-12-31", "val": 400e6, "filed": "2026-01-30", "form": "10-K"}]}}}
        gaap["CommonStockSharesOutstanding"] = {"units": {"shares": [{"end": "2025-12-31", "val": 50e6, "filed": "2026-01-30"}, {"end": "2025-12-31", "val": 99e6, "filed": "2026-12-01"}]}}
        bars = [{"d": f"2026-08-{d:02d}", "c": 10.0, "l": 9.0, "h": 11.0} for d in range(1, 29)]
        stock = lambda facts: cr.Stock(bars, [], {"facts": {"us-gaap": facts}}, "2026-08-28", 10.0, False)  # noqa: E731
        self.assertEqual(stock(gaap).shares, 50e6)                                          # what was filed later isn't known yet
        self.assertEqual(stock({**gaap, **tagged({"WeightedAverageNumberOfSharesOutstandingBasic": [40e6] * 5})}).shares, 40e6)
        self.assertIsNone(self.total("2025-06-01", 1))

    def test_the_diluted_average_of_a_loss_is_not_taken(self):
        profit, loss = ({"start": s, "end": e, "filed": f, "form": "10-Q"} for s, e, f in (("2026-01-01", "2026-03-31", "2026-05-01"), ("2026-04-01", "2026-06-30", "2026-08-01")))
        gaap = {"Revenues": {"units": {"USD": [{"start": "2025-07-01", "end": "2026-06-30", "val": 400e6, "filed": "2026-08-01", "form": "10-K"}]}},
                "WeightedAverageNumberOfSharesOutstandingBasic": {"units": {"shares": [dict(profit, val=40e6), dict(loss, val=41e6)]}},
                "WeightedAverageNumberOfDilutedSharesOutstanding": {"units": {"shares": [dict(profit, val=45e6), dict(loss, val=41e6)]}}}
        bars = [{"d": f"2026-08-{d:02d}", "c": 10.0, "l": 9.0, "h": 11.0} for d in range(1, 29)]
        stock = lambda diluted: cr.Stock(bars, [], {"facts": {"us-gaap": gaap}}, "2026-08-28", 10.0, False, diluted)  # noqa: E731
        self.assertEqual((stock(True).shares, stock(False).shares), (45e6, 41e6))


class CompanyChecks(unittest.TestCase):
    """Growth, shares and promised payments, worked out from tagged data and the copied notes."""

    def wrong(self, listed="where the growth comes from, new shares, promised payments", own="Includes acquisitions: at most +25% without them, the real figure is lower", unchecked="", tags=None, pages=(), older=None, **notes):
        m = 1e6
        entry = {"growth": {"parts": [{"now": 139 * m, "ago": 100 * m}], "acquired": [{"name": "B", "usd": 14.5 * m}, {"name": "C", "usd": None}]}, "promises": {"total": 400 * m}, **notes}
        facts = {"facts": {"us-gaap": tagged({"Revenues": [100 * m, 110 * m, 120 * m, 130 * m, 139 * m], "OperatingIncomeLoss": [25 * m] * 5,
                                              "NetCashProvidedByUsedInOperatingActivities": [30 * m] * 5, "PaymentsToAcquirePropertyPlantAndEquipment": [5 * m] * 5,
                                              "WeightedAverageNumberOfSharesOutstandingBasic": [100 * m] * 4 + [106 * m], "CashAndCashEquivalentsAtCarryingValue": 50 * m,
                                              "LongTermDebtCurrent": 5 * m, **(tags or {})}),
                           "dei": {"EntityCommonStockSharesOutstanding": {"units": {"shares": [{"val": v, "filed": f, "form": "10-Q"} for v, f in pages]}}}}}
        with tempfile.TemporaryDirectory() as d:
            Path(d, "filing_notes.json").write_text(json.dumps({"quarters": {"2025-06-30": {"growth": {"acquired": [{"name": "A", "closed": older}]}} if older else {}, "2026-09-30": entry}}))
            cr.results.clear()
            cr.check_growth_shares_promises(f"| How fast does revenue grow? | +39% in the latest quarter, on a year earlier | {own} |\n**Latest quarterly report (to 2026-09-30):** 3 of 8 checks need a closer look: {listed}" + (f"; not checked yet: {unchecked}" if unchecked else ""),
                                            Path(d), facts)
        return [what for status, what, _ in cr.results if status == "WRONG"]

    def test_a_right_report_passes(self):
        self.assertEqual(self.wrong(), [])

    def test_each_check_is_missed_when_it_should_be_there(self):
        for name in ("where the growth comes from", "new shares", "promised payments"):
            listed = ", ".join(n for n in ("where the growth comes from", "new shares", "promised payments") if n != name)
            self.assertEqual(self.wrong(listed=listed), [name])

    def test_each_check_is_missed_when_it_should_not_be_there(self):
        self.assertEqual(self.wrong(growth={"parts": [{"now": 139e6, "ago": 100e6}], "acquired": [{"name": "B", "usd": 9e6}]}, own="Includes acquisitions: about +30% without them"),
                         ["where the growth comes from"])
        near = lambda usd: {"parts": [{"now": 139e6, "ago": 100e6}], "acquired": [{"name": "B", "usd": usd}]}  # noqa: E731
        self.assertEqual(self.wrong(growth=near(9.8e6), own="Includes acquisitions: about +29% without them"), [])               # a quarter of 39 is 9.75
        only_named = {"parts": [{"now": 139e6, "ago": 100e6}], "acquired": [{"name": "C", "usd": None}]}
        self.assertEqual(self.wrong(growth=only_named, own="Includes acquisitions; the company doesn't say how much"), [])
        self.assertEqual(self.wrong(growth=only_named, own="Includes acquisitions: at most +39% without them"), ["growth without acquisitions"])
        tiny = {"parts": only_named["parts"], "acquired": [{"name": "B", "usd": 0.4e6}, *only_named["acquired"]]}                # +38.6%: no lower than the +39% shown
        self.assertEqual(self.wrong(growth=tiny, own="Includes acquisitions; the company doesn't say how much"), [])
        self.assertEqual(self.wrong(growth=tiny, own="Includes acquisitions: at most +39% without them"), ["growth without acquisitions"])
        self.assertEqual(self.wrong(tags={"WeightedAverageNumberOfSharesOutstandingBasic": [100e6] * 4 + [104e6]}), ["new shares"])
        self.assertEqual(self.wrong(promises={"total": 390e6}), ["promised payments"])                 # costs are 499 - 100 = 399
        self.assertEqual(self.wrong(promises={"total": 100e6}, tags={"NetCashProvidedByUsedInOperatingActivities": [1e6] * 5}), [])      # burning cash
        self.assertEqual(self.wrong(promises={"total": 99e6}, tags={"NetCashProvidedByUsedInOperatingActivities": [1e6] * 5}), ["promised payments"])

    def test_a_split_between_two_reports_is_not_taken_for_new_shares(self):
        without = {"tags": {"WeightedAverageNumberOfSharesOutstandingBasic": 1.0}, "listed": "where the growth comes from, promised payments"}      # no averages
        both = lambda now: ((100e6, "2025-10-28"), (now, "2026-10-22"))  # noqa: E731
        self.assertEqual(self.wrong(**without, pages=both(103e6)), [])
        self.assertEqual(self.wrong(**without, pages=both(106e6)), ["new shares"])
        self.assertEqual(self.wrong(**without, pages=both(400e6)), ["new shares"])                      # "not checked" is what it has to say
        self.assertEqual(self.wrong(**without, pages=both(400e6), unchecked="new shares"), [])

    def test_wrong_figures_are_noticed(self):
        for own in ("Includes acquisitions: about +25% without them", "Includes acquisitions: at most +24% without them", "Includes acquisitions: at most +26% without them",
                    "The company names no purchase as a reason", "May include acquisitions: not looked into yet", "Includes acquisitions; the company doesn't say how much"):
            self.assertEqual(self.wrong(own=own), ["growth without acquisitions"], own)
        self.assertEqual(self.wrong(growth={"parts": [{"now": 130e6, "ago": 100e6}], "acquired": [{"name": "B", "usd": 14.5e6}, {"name": "C", "usd": None}]}), ["parts of revenue"])
        self.assertEqual(self.wrong(tags={"PurchaseObligation": 500e6}), ["promised payments, total"])
        self.assertEqual(self.wrong(tags={"PurchaseObligation": 401e6}), [])

    def test_each_way_to_say_what_was_bought(self):
        m, parts = 1e6, [{"now": 139e6, "ago": 100e6}]
        bought = lambda usd, **c: [{"name": "B", "closed": "2026-02-11", "usd": usd, **c}]  # noqa: E731
        for acquired, good, bad in ((bought(14 * m), "about +25%", "at most +25%"), (bought(24 * m, ago_usd=10 * m), "about +25%", "about +15%"),
                                    (bought(14 * m, at_least=True), "at most +25%", "about +25%"), (bought(42.4 * m, at_least=True), "down at least 3%", "down at least 4%")):
            g = {"parts": parts, "acquired": acquired}
            self.assertEqual(self.wrong(growth=g, own=f"Includes acquisitions: {good} without them"), [], good)
            self.assertEqual(self.wrong(growth=g, own=f"Includes acquisitions: {bad} without them"), ["growth without acquisitions"], bad)
        minor = {"parts": parts, "acquired": [{"name": "B", "closed": "2026-02-11", "usd": None, "reason": False}]}
        self.assertEqual(self.wrong("new shares, promised payments", growth=minor, own="It doesn't say how much revenue came with them, or name them as a reason for the growth"), [])
        self.assertEqual(self.wrong("new shares, promised payments", growth=minor, own="Includes acquisitions; the company doesn't say how much"), ["growth without acquisitions"])
        self.assertEqual(self.wrong("new shares, promised payments", growth=minor, own="The company names no purchase as a reason"), ["growth without acquisitions"])
        small = {"parts": parts, "acquired": [{**minor["acquired"][0], "small": True}]}
        self.assertEqual(self.wrong("new shares, promised payments", growth=small, own="It calls the revenue that came with them not significant, and doesn't name them as a reason for the growth"), [])
        self.assertEqual(self.wrong("new shares, promised payments", growth=small, own="It doesn't say how much revenue came with them, or name them as a reason for the growth"), ["growth without acquisitions"])
        none = {"parts": parts, "acquired": []}
        self.assertEqual(self.wrong("new shares, promised payments", growth=none, own="The company names no purchase as a reason"), [])
        self.assertEqual(self.wrong("new shares, promised payments", growth=none), ["growth without acquisitions"])

    def test_the_last_fiscal_year_with_the_bought_companies(self):
        ends = [f"{y}-{m}" for y in (2024, 2025, 2026) for m in ("03-31", "06-30", "09-30", "12-31")][2:11]
        rows = [{"start": (cr.day(e) - cr.dt.timedelta(days=90)).isoformat(), "end": e, "val": v * 1e6, "filed": e, "form": "10-Q"} for e, v in zip(ends, (20, 20, 20, 20, 100, 25, 25, 25, 139))]
        year = [{"start": s, "end": e, "val": v * 1e6, "filed": e, "form": "10-K"} for s, e, v in (("2024-07-01", "2025-06-30", 80), ("2025-07-01", "2026-06-30", 100))]
        tags = {"Revenues": 1.0}
        def wrong(closed, own, older=None, at_least=True, now=117e6):
            g = {"parts": [{"now": 139e6, "ago": 100e6}], "acquired": [{"name": "B", "closed": closed, "usd": 14e6, "at_least": at_least}],
                 "together": {"year_end": "2026-06-30", "names": ["B", "Other"], "now": now, "ago": 100e6}}
            with mock.patch(__name__ + ".tagged", side_effect=lambda v, real=tagged: {**real(v), "Revenues": {"units": {"USD": rows + year}}}):
                return self.wrong(growth=g, own=own, tags=tags, promises={"total": 0}, listed="where the growth comes from, new shares", older=older)
        said, most = "With B and Other in both years, the fiscal year to 2026-06 grew +17% (+25% as reported)", "Includes acquisitions: at most +25% without them"
        self.assertEqual(wrong("2026-02-11", said), [])
        for a, b in (("+25%", "+27%"), ("+17%", "+19%"), ("2026-06", "2025-06"), ("B and Other", "B")):
            self.assertEqual(wrong("2026-02-11", said.replace(a, b)), ["growth without acquisitions"], b)
        self.assertEqual(wrong("2026-02-11", said, older="2024-05-11"), [])
        self.assertEqual(wrong("2026-02-11", said, older="2025-02-11"), ["growth without acquisitions"])        # bought in the fiscal year before
        self.assertEqual(wrong("2026-02-11", most, older="2025-02-11"), [])
        self.assertEqual(wrong("2026-02-11", said, at_least=False), ["growth without acquisitions"])            # the quarter's own figure is exact
        self.assertEqual(wrong("2026-02-11", "about +25% without them", at_least=False), [])
        self.assertEqual(wrong("2026-02-11", said.replace("+17%", "+26%"), now=126e6), ["growth without acquisitions"])      # the quarter's limit is lower
        self.assertEqual(wrong("2026-02-11", most, now=126e6), [])
        for day in ("2025-09-30", "2026-07-01"):                                                        # in the quarter a year ago, or bought after that year
            self.assertEqual(wrong(day, said), ["growth without acquisitions"])
            self.assertEqual(wrong(day, most), [])

    def test_company_data_from_before_these_checks_is_not_called_wrong(self):
        self.assertEqual(self.wrong(own="Whether it includes acquisitions can't be said"), [])
        self.assertIn("STALE", [status for status, *_ in cr.results])
        with mock.patch.object(cr, "results", []):
            cr.check_growth_shares_promises("**Latest quarterly report (to 2026-09-30):** 1 of 5 checks need a closer look: x", Path("."), {})
            self.assertEqual([status for status, *_ in cr.results], ["NOT CHECKED"])

    def test_what_was_not_copied_has_to_be_named(self):
        both = "where the growth comes from, promised payments"
        self.assertEqual(self.wrong(listed="new shares", unchecked=both, growth=None, promises=None, own="May include acquisitions: not looked into yet"), [])
        self.assertEqual(self.wrong(listed="new shares", unchecked=both, growth=None, promises=None, own="The company names no purchase as a reason"), ["growth without acquisitions"])
        self.assertEqual(self.wrong(listed="new shares", growth=None, promises=None, own="May include acquisitions: not looked into yet"), ["where the growth comes from", "promised payments"])


if __name__ == "__main__":
    unittest.main()
