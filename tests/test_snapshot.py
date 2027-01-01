"""Tests for tools/snapshot.py. Run from the project root:
    python3 -m unittest discover -s tests -v
"""
import contextlib
import copy
import datetime as dt
import io
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "tools"))
import quarterly_report  # noqa: E402
import snapshot as sn  # noqa: E402

NAMES = {"rsi": {"short": "RSI<30", "short_zh": "RSI 低于 30", "value": "28.4", "session": "2026-12-28", "live": False},
         "drop": {"short": "10% drop day", "short_zh": "单日跌 10% 以上", "value": "-11.2%", "session": "2026-12-28", "live": False}}
LEVEL = {"ticker": "AAA", "date": "2026-12-29", "ps": 16.5, "pct": {"1y": 0.17, "2y": 0.56, "3y": 0.71},
         "band": "normal", "bands": {"1y": "low", "2y": "normal", "3y": "high"}, "near_edge": False, "low_confidence": True,
         "low_below": 93.0, "high_above": 245.0, "problem": None, "splits": [], "implied_growth": 0.269,
         "implied_growth_same_margin": 0.348, "growth_inputs": {"fcf_margin_now": 0.114, "fcf_margin": 0.2}, "latest_growth": 1.38, "range_52w": {"low": 84.14, "high": 351.28, "pos": 0.49},
         "checks": [{"short": "cash behind the profit", "status": "LOOK CLOSER"}, {"short": "cash left over", "status": "OK"},
                    {"short": "unpaid sales", "status": "OK"}, {"short": "customer concentration", "status": "NOT CHECKED"}],
         "quarter_end": "2026-09-30", "sec_date": "2026-12-29"}
NEWS = {"date": "2026-12-29", "effect": "supports", "en": "A large order came in.", "zh": "来了一笔大订单。", "source": "Reuters",
        "url": "https://example.com/a?utm_source=x", "material": True, "push_zh": "AAA 拿到大订单"}
SUIT = {"id": "big-lawsuit", "since": "2026-11-25", "latest": "2026-11-26", "title_en": "A lawsuit", "title_zh": "一场官司",
        "en": "A former manager is suing.", "zh": "一名前经理在起诉公司。", "means_en": "it may have to pay", "means_zh": "可能要赔钱",
        "ends_en": "the court rules", "ends_zh": "法院判决", "thesis": [2], "source": "Reuters", "url": "https://example.com/suit_(1)"}
ENDED = {"date": "2026-12-28", "en": "The case was dismissed.", "zh": "法院驳回了起诉。", "source": "Reuters", "url": "https://example.com/end"}


class Stock:
    """A research folder and a run folder for one stock, as tools/run_watch.py leaves them."""

    def __init__(self, root: Path, slug="alpha", ticker="AAA"):
        self.root, self.slug, self.ticker = root, slug, ticker
        self.folder, self.out = root / "research" / slug, root / "out" / slug
        self.tech = self.folder / "technicals"
        for d in (self.tech, self.folder / "quarterly", self.out):
            d.mkdir(parents=True, exist_ok=True)
        (self.folder / "quarterly" / "2026-09-30.md").write_text("x")
        self.put(self.folder / "watch_config.json", {"name": "Alpha", "underlying": ticker, "benchmarks": "SPY,QQQ"})
        self.put(self.folder / "thesis.json", {"status": "draft", "points": [
            {"id": 1, "en": "Demand grows", "zh": "需求增长", "broken_if_en": "it stops", "broken_if_zh": "停止增长"},
            {"id": 2, "en": "Cash follows", "zh": "现金跟上", "broken_if_en": "it does not", "broken_if_zh": "没有跟上"}]})
        self.put(self.folder / "dates.json", {"checked": "2026-12-29", "dates": [
            {"date": "2026-12-28", "confirmed": True, "en": "past", "zh": "过去", "source": "https://example.com/1"},
            {"date": "2027-02", "confirmed": False, "en": "results", "zh": "财报", "source": "https://example.com/2"},
            {"date": "2027-01-27", "confirmed": True, "en": "Fed decision", "zh": "美联储决定", "source": "https://example.com/3"},
            {"date": "2027-03-17", "confirmed": True, "en": "third", "zh": "第三个", "source": "https://example.com/4"}]})
        self.put(self.tech / f"{ticker}_entry_levels_latest.json", {"levels": [
            {"k_sigma": k, "is_user_condition": k == 2.0, "be_level": 100 * k, "cdr_level": 10 * k, "depth_pct": 5 * k,
             "history": {"20": {"fill_pct": 67.2, "avg_cost_vs_close_pct": 4.7}}} for k in (1.0, 1.5, 2.0)]})
        self.level = copy.deepcopy(LEVEL)
        self.run()

    def matters(self, *entries, checked="2026-12-29") -> None:
        self.put(self.folder / "open_matters.json", {"checked": checked, "matters": list(entries)})

    @staticmethod
    def put(path: Path, data) -> None:
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

    def run(self, when="2026-12-29T15:31-05:00", price=214.14, met=(), would=(), failed=(), notes=None, status="ok", partial=True, bar=None):
        """What one routine run leaves behind. bar is the last trading day, if that isn't the day of the run."""
        bar = bar or when[:10]
        self.put(self.tech / f"{self.ticker}_technicals_latest.json", {
            "generated_at": when, "last_bar_date": bar, "last_bar_is_partial": partial, "last": {"close": price, "chg_pct": 0.8},
            "chart": [{"d": "2026-12-24", "c": 200.0}, {"d": bar, "c": price}]})
        self.put(self.tech / f"{self.ticker}_TO_technicals_latest.json", {"last": {"close": 16.0}, "last_bar_date": "2026-12-24",
                                                                              "chart": [{"d": "2026-12-24", "c": 16.0}]})
        self.put(self.tech / f"{self.ticker}_price_level_latest.json", self.level)
        self.put(self.tech / "conditions_state.json", {
            "met": {i: i in met for i in NAMES}, "names": {i: dict(n, if_closed_now=i in met or i in would) for i, n in NAMES.items()}})
        self.put(self.out / "run.json", {
            "slug": self.slug, "ticker": self.ticker, "cdr": f"{self.ticker}.TO", "status": status,
            "steps": {s: int(s in failed) for s in ("underlying", "cdr", "levels", "conditions", "price_level")}})
        (self.out / "message.json").unlink(missing_ok=True)
        self.put(self.out / "notes.json", notes or {"news": []})

    def call(self, *args) -> str:
        out = io.StringIO()
        argv = ["snapshot.py", *args, "--out", str(self.root / "out"), "--research-dir", str(self.root / "research"),
                "--watchlist", str(self.root / "watchlist.json")]
        with mock.patch.object(sn, "bench_change", return_value=-0.0022), mock.patch.object(sys, "argv", argv), \
                contextlib.redirect_stdout(out):
            sn.main()
        return out.getvalue().strip()

    def write(self) -> str:
        said = self.call("--write", self.slug).splitlines()
        return Path(next(x for x in said if x.startswith("Wrote "))[len("Wrote "):]).read_text(encoding="utf-8")

    def snapshots(self) -> list[str]:
        return sorted(p.name for p in (self.folder / "snapshots").glob("*.md"))


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        Stock.put(self.root / "watchlist.json", {"stocks": [{"slug": "alpha"}, {"slug": "beta"}]})
        self.s = Stock(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def halves(self, text):
        en, zh = text.split("\n---\n")
        return en.strip(), zh.strip()


class Layout(Case):
    def test_every_check_of_the_quarterly_report_has_a_chinese_name(self):
        self.assertEqual(set(sn.TEXT["zh"]["checks"]), set(quarterly_report.SHORT.values()))

    def test_both_languages_have_the_same_lines_and_numbers(self):
        news = dict(NEWS, en="An order of 50 MW.", zh="一笔 50 MW 的订单。")
        for band in ("normal", "low"):
            self.s.level.update(band=band, near_edge=True, latest_growth=-0.05)
            self.s.run(met=("rsi",), notes={"news": [news], "thesis": [{"id": 2, "date": "2026-12-29", "effect": "against", "en": "late", "zh": "延后"}]})
            en, zh = self.halves(self.s.write())
            self.assertEqual(len(en.splitlines()), len(zh.splitlines()))
            numbers = lambda text: sorted(re.findall(r"\d[\d.,]*\d|\d", text))  # noqa: E731
            self.assertEqual(numbers(en), numbers(zh))
            self.assertEqual([x[:2] for x in en.splitlines()].count("| "), [x[:2] for x in zh.splitlines()].count("| "))
            self.s.run(when="2026-12-30T15:31-05:00")

    def test_title_price_and_main_rows(self):
        en, zh = self.halves(self.s.write())
        self.assertTrue(en.startswith("# Alpha (AAA): normal, keep watching (low confidence)\n\n"
                                      "2026-12-29 15:31 ET, market open · US$214.14 (+0.8% on the day) · CDR C$16.00 (on 2026-12-24)\n\n"
                                      "> Low confidence: the 1, 2 and 3-year comparisons don't agree.\n"))
        self.assertTrue(zh.startswith("# Alpha（AAA）：正常，继续观察（把握低）\n"))
        self.assertIn("By this measure, dearer than on 56% of days in the past 2 years (1 year: 17%, 3 years: 71%, so they don't agree) |", en)
        self.assertIn("about US$93 (C$7.44) and US$245 (C$19.60)", en)              # 16 / 200, the last day both traded
        self.assertIn("If free cash flow goes from 11% (the last four quarters) to 20% of revenue; about 35% a year if it stays at 11%", en)
        self.assertIn("（日常波动的 2 倍）？ | US$200.00（C$20.00），比上一个收盘价低 10.0% | 过去有 67% 的情况在 20 个交易日内跌到过。"
                      "但算上没等到的，等待比直接买平均贵 4.7% |", zh)                       # the owner's own dip size
        self.assertIn("It doesn't say the price will rise or fall", en)
        self.assertIn("| 2 个里满足 0 个 |", zh)
        self.assertIn("SPY -0.2%, QQQ -0.2%", en)
        self.assertIn("1 of 4 checks need a closer look: cash behind the profit; not checked yet: customer concentration "
                      "([report](../quarterly/2026-09-30.md))", en)
        self.assertIn("No important news found from the past 14 days.", en)
        self.assertIn("**Still open:** not looked into yet", en)                 # no file
        self.assertIn("**还没了结的事：** 还没有查过", zh)

    def test_only_the_next_two_dates_are_shown(self):
        en, _ = self.halves(self.s.write())
        line = next(x for x in en.splitlines() if x.startswith("**Coming up"))
        self.assertIn("2027-01-27, Fed decision ([source](https://example.com/3)); 2027-02, results, not confirmed yet", line)
        self.assertNotIn("past", line)
        self.assertNotIn("third", line)
        with tempfile.TemporaryDirectory() as d:
            Stock.put(Path(d, "dates.json"), {"checked": "2026-12-22", "dates": [{"date": "2026-12", "en": "a", "zh": "甲", "source": "https://x.y"}]})
            self.assertEqual([len(x or "") for x in sn.load_dates(Path(d), "2026-12-29")], [1, 0])      # the month isn't over
            self.assertEqual(sn.load_dates(Path(d), "2027-01-01"), ([], "2026-12-22"))
            Stock.put(Path(d, "dates.json"), {"checked": "2026-12-22", "dates": [
                {"date": day, "en": "a", "zh": "甲", "source": "https://x.y"} for day in ("2027-03-17", "2027-03", "2027-01-27")]})
            self.assertEqual([x["date"] for x in sn.load_dates(Path(d), "2026-12-29")[0]], ["2027-01-27", "2027-03"])      # results, day not known yet

    def test_an_open_matter_says_what_it_means_and_what_would_settle_it(self):
        self.s.matters(SUIT)
        en, zh = self.halves(self.s.write())
        self.assertIn("\n\n**Still open, until there is an outcome** (last checked on 2026-12-29)\n\n"
                      "- **A lawsuit** (since 2026-11-25): A former manager is suing. For the company: it may have to pay. Settled when the court rules. "
                      "([Reuters](https://example.com/suit_(1%29), 2026-11-26)\n\n**Latest quarterly report", en)
        self.assertIn("\n\n**还没了结的事，有结果才拿掉**（上次核对是 2026-12-29）\n\n"
                      "- **一场官司**（2026-11-25 起）：一名前经理在起诉公司。对公司意味着：可能要赔钱。怎样算有结果：法院判决。"
                      "（2026-11-26 的报道：[Reuters](https://example.com/suit_(1%29)）\n\n", zh)
        self.assertLess(en.index("No important news"), en.index("Still open"))
        self.s.matters(dict(SUIT, means_en="it may have to pay.", ends_zh="法院判决。", also={"source": "AP", "url": "https://example.com/more"}))
        en, zh = self.halves(self.s.write())
        self.assertIn("it may have to pay. Settled when the court rules. ([Reuters](https://example.com/suit_(1%29), 2026-11-26; also [AP](https://example.com/more))\n", en)
        self.assertIn("怎样算有结果：法院判决。（2026-11-26 的报道：[Reuters](https://example.com/suit_(1%29)，另见 [AP](https://example.com/more)）\n", zh)

    def test_thesis_points_name_the_open_matters_that_bear_on_them(self):
        self.s.matters(SUIT, dict(SUIT, id="second", title_en="A permit", title_zh="一张许可"), dict(SUIT, id="over", title_en="Over", ended=ENDED))
        en, zh = self.halves(self.s.write())
        self.assertIn("1. Demand grows: not touched by the news above\n", en)
        self.assertIn("2. Cash follows: not touched by the news above; still open and related: A lawsuit, A permit\n", en)
        self.assertIn("2. 现金跟上：上面的新闻没有涉及；有关的事还没了结：一场官司、一张许可\n", zh)
        self.s.run(when="2026-12-30T09:33-05:00", notes={"news": [NEWS], "thesis": [{"id": 2, "date": "2026-12-29", "effect": "supports", "en": "paid", "zh": "收到款"}]})
        en, zh = self.halves(self.s.write())
        self.assertIn("2. Cash follows: **supported** by the news of 2026-12-29, paid; still open and related: A lawsuit, A permit\n", en)
        self.assertIn("2. 现金跟上：**得到支持**（2026-12-29 的新闻），收到款；有关的事还没了结：一场官司、一张许可\n", zh)

    def test_an_outcome_is_shown_for_two_weeks_even_if_it_was_found_late(self):
        self.s.matters(SUIT)
        self.s.write()
        old = dict(ENDED, date="2026-12-01")                                  # too old for the news
        self.s.matters(dict(SUIT, ended=old))
        self.s.run(when="2026-12-30T09:33-05:00")
        en, zh = self.halves(self.s.write())
        line = "- **Settled on 2026-12-01: A lawsuit.** The case was dismissed. ([Reuters](https://example.com/end))\n"
        self.assertIn("**Still open:** nothing known (last checked on 2026-12-29)\n\n" + line, en)      # nothing else is open
        self.assertIn("- **2026-12-01 有结果了：一场官司。**法院驳回了起诉。（[Reuters](https://example.com/end)）\n", zh)
        self.assertIn("2. Cash follows: not touched by the news above; settled and related: A lawsuit\n", en)
        self.assertIn("2. 现金跟上：上面的新闻没有涉及；有关的事刚有结果：一场官司\n", zh)
        self.assertNotIn("still open and related", en)
        self.assertEqual(self.s.write().count("Settled on"), 1)               # the same run once more
        self.s.matters(checked="2026-12-30")
        self.s.run(when="2026-12-30T12:33-05:00")
        with self.assertRaises(SystemExit) as stop:                           # still shown, so it can't be deleted
            self.s.write()
        self.assertIn("big-lawsuit was in the last snapshot", str(stop.exception))
        self.s.matters(dict(SUIT, ended=old), checked="2026-12-30")
        for day, shown in (("2027-01-13", True), ("2027-01-14", False), ("2027-01-15", False)):
            self.s.run(when=f"{day}T09:33-05:00")
            self.assertEqual("Settled on" in self.s.write(), shown, day)
        self.s.matters()                                                      # long shown: now it may go
        self.s.run(when="2027-01-16T09:33-05:00")
        self.assertIn("**Still open:** nothing known (last checked on 2026-12-29, more than a week ago)", self.s.write())

    def test_a_matter_that_was_over_from_the_start_is_not_shown(self):
        self.s.matters(dict(SUIT, ended=ENDED))
        for when in ("2026-12-29T15:31-05:00", "2026-12-30T09:33-05:00"):
            self.s.run(when=when)
            text = self.s.write()
            self.assertIn("**Still open:** nothing known (last checked on 2026-12-29)", text)
            self.assertIn("**还没了结的事：** 目前没有发现（上次核对是 2026-12-29）", text)

    def test_an_open_matter_cannot_vanish(self):
        self.s.matters(SUIT)
        self.s.write()
        self.s.matters()
        for _ in range(2):                                                    # refused as often as it is tried
            self.s.run(when="2026-12-30T09:33-05:00")
            with self.assertRaises(SystemExit) as stop:
                self.s.write()
            self.assertIn("big-lawsuit was in the last snapshot and is missing now", str(stop.exception))
        self.assertEqual(self.s.snapshots(), ["2026-12-29_1531.md"])
        self.s.matters(SUIT)
        self.s.write()
        self.s.matters()                                                      # nor when the same run is written again
        with self.assertRaises(SystemExit):
            self.s.write()

    def test_a_matter_added_by_mistake_can_be_taken_out_in_the_same_run(self):
        self.s.write()
        self.s.run(when="2026-12-30T09:33-05:00")
        self.s.matters(SUIT)
        self.assertIn("A former manager", self.s.write())
        self.s.matters()
        self.assertNotIn("A former manager", self.s.write())

    def test_open_matters_not_checked_for_a_week_say_so(self):
        self.s.matters(SUIT, checked="2026-12-22")
        self.assertNotIn("more than a week ago", self.s.write())
        self.s.matters(SUIT, checked="2026-12-21")
        en, zh = self.halves(self.s.write())
        self.assertIn("**Still open, until there is an outcome** (last checked on 2026-12-21, more than a week ago)", en)
        self.assertIn("**还没了结的事，有结果才拿掉**（上次核对是 2026-12-21，已经超过一周）", zh)

    def test_growth_that_was_bought_is_named_below_the_growth_that_is_needed(self):
        def own(rate, bought=1e6, open_=False, reported=None, any_=True):
            return {"any": any_, "own": rate, "bought": bought, "open": open_, "together": reported and {"year_end": "2026-07-31", "names": ["C", "D"], "rate": 0.174, "reported": reported[0]}}
        most = ("at most +25% without them, the real figure is lower", "含收购来的；不算的话最多 +25%，实际更低")
        for given, en_text, zh_text in (
                (None, "May include acquisitions: not looked into yet", "可能含收购来的，还没查"),
                (dict(own(0.392, bought=0, open_=True), minor=True), "or name them as a reason", "带来多少营收没有说明，也没列为增长的原因"),
                (dict(own(0.392, bought=0, open_=True), minor=True, small=True), "not significant, and doesn't name them as a reason", "公司说带来的营收不多，也没列为增长的原因"),
                ({"missing": True}, "acquisitions can't be said: the new", "是不是含收购来的说不准"),
                (own(0.392, bought=0, any_=False), "One quarter only. The company names no purchase as a reason", "只是一个季度；公司没有把收购列为增长的原因"),
                (own(0.2498, open_=True, reported=[0.245]), "One quarter only, with acquisitions. With C and D in both years, the fiscal year to 2026-07 grew +17% (+24% as reported)",
                 "只是一个季度，含收购来的。把 C 和 D 两年都算进去，到 2026-07 的财年是 +17%（公布的是 +24%）"),
                (own(0.386, open_=True), "acquisitions; the company doesn't say how much", "公司没说有多少"),              # a limit of +39% says nothing next to +39%
                (own(0.379, open_=True), "at most +38% without", "最多 +38%"),
                (own(0.2498, open_=True, reported=[None]), "Includes acquisitions: " + most[0], most[1]),
                (own(0.2498), "Includes acquisitions: about +25% without them", "含收购来的；不算的话约 +25%"),
                (own(0.242, open_=True), "Includes acquisitions: " + most[0], most[1]),
                (own(-0.036, open_=True), "Includes acquisitions: down at least 3% without them", "含收购来的；不算的话至少下降 3%"),
                (own(-0.002, open_=True), "at most 0% without", "最多 0%"),
                (own(-0.034), "about -3% without them", "约 -3%"),
                (own(0.392, bought=0, open_=True), "Includes acquisitions; the company doesn't say how much", "含收购来的，公司没说有多少")):
            self.s.level.update(latest_growth=0.392, own_growth=given)
            self.s.run()
            en, zh = self.halves(self.s.write())
            row, row_zh = (next(x for x in half.splitlines() if x.startswith(q)) for half, q in ((en, "| How fast does revenue grow?"), (zh, "| 营收实际长多快？")))
            self.assertTrue(row.startswith("| How fast does revenue grow? | +39% in the latest quarter, on a year earlier | "))
            self.assertTrue(row_zh.startswith("| 营收实际长多快？ | 最近一季同比 +39% | "))
            self.assertIn(en_text, row)
            self.assertIn(zh_text, row_zh)
            self.assertIn("justify the price", en.splitlines()[en.splitlines().index(row) - 1])
        self.s.level.update(latest_growth=None)
        self.s.run()
        self.assertNotIn("How fast does revenue grow?", self.s.write())

    def test_checks_saved_before_the_new_ones_are_not_counted(self):
        self.s.level.update(own_growth={"missing": True})
        self.s.run()
        en, zh = self.halves(self.s.write())
        self.assertNotIn("need a closer look", en)
        self.assertIn("so see the report itself for its checks", en)
        self.assertIn("检查结果请直接看报告", zh)
        self.assertNotIn("项要细看", zh)

    def test_the_needed_growth_says_what_it_is_counted_from(self):
        needed = lambda text, q: next(x for x in text.splitlines() if x.startswith(q))  # noqa: E731
        inputs = self.s.level["growth_inputs"]
        for start, en_text, zh_text in (("2026 revenue guidance", "Counted from the company's revenue guidance for fiscal 2026, so growth up to then is in it already. If free", "从公司对 2026 财年的营收预期往后算，那年的增长已算在内。前提是"),
                                        ("four quarters", "Counted from the revenue of the last four quarters. If free", "从最近四季的营收往后算。前提是"),
                                        (None, " | If free cash flow", " | 前提是自由现金流")):
            self.s.level.update(growth_inputs={**inputs, "start": start})
            self.s.run()
            en, zh = self.halves(self.s.write())
            self.assertIn(en_text, needed(en, "| How fast must revenue grow"))
            self.assertIn(zh_text, needed(zh, "| 营收要长多快"))
        self.s.level.update(implied_growth=None)
        self.s.run()
        en, zh = self.halves(self.s.write())
        self.assertIn("A figure for it is missing", needed(en, "| How fast must revenue grow"))
        self.assertIn("缺少需要的数据", needed(zh, "| 营收要长多快"))

    def test_it_says_when_every_item_was_in_an_earlier_snapshot(self):
        said, said_zh = "Nothing new was found in this run: the items below were in earlier snapshots.\n\n- [", "这次没有找到新的，下面几条之前的快照都写过。\n\n- ["
        evening, morning = dict(NEWS, date="2026-12-29"), "2026-12-30T09:33-05:00"
        self.s.run(when=morning, notes={"news": [evening]})
        for _ in range(2):                                                    # last night's news is new this morning, also when written twice
            self.assertNotIn("Nothing new", self.s.write())
        self.assertIn(" ｜ 12-29 的消息：AAA 拿到大订单", self.s.call("--notify"))
        self.s.run(when="2026-12-30T12:33-05:00", notes={"news": [evening]})
        en, zh = self.halves(self.s.write())
        self.assertIn(said, en)
        self.assertIn(said_zh, zh)
        other = dict(NEWS, date="2026-12-20", url="https://example.com/b", material=False)
        self.s.run(when="2026-12-30T14:33-05:00", notes={"news": [evening, other]})
        self.assertNotIn("Nothing new", self.s.write())                       # one of them is new, though it is older
        self.s.run(when="2026-12-30T15:33-05:00", notes={"news": [evening, other], "news_unavailable": True})
        self.assertNotIn("Nothing new", self.s.write())                       # the search failed, which is said instead
        self.s.run(when="2026-12-30T15:45-05:00", notes={"news": []})
        self.assertNotIn("Nothing new", self.s.write())

    def test_the_day_of_a_headline_is_compared_with_the_trading_day(self):
        self.s.run(when="2026-12-30T00:53-05:00", bar="2026-12-29", partial=False, notes={"news": [NEWS]})
        self.s.write()
        self.assertIn(" ｜ AAA 拿到大订单", self.s.call("--notify"))              # after midnight the message is still about the 29th

    def test_dates_not_checked_for_a_week_say_so(self):
        self.assertNotIn("dates last checked", self.s.write())
        self.s.run(when="2027-01-06T15:31-05:00")
        self.assertIn("(dates last checked on 2026-12-29)", self.s.write())

    def test_a_fall_today_shows_before_the_condition_is_met(self):
        self.s.run(met=("rsi",), would=("rsi", "drop"))
        en, zh = self.halves(self.s.write())
        self.assertIn("1 of 2 met: RSI<30 (12-28 close) | At today's price, a close now would also meet: 10% drop day. Not met yet: 10% drop day |", en)
        self.assertIn("满足条件：RSI 低于 30（12-28 收盘），按现价收盘会满足：单日跌 10% 以上", self.s.call("--notify"))

    def test_a_split_is_not_reported_as_a_fall(self):
        self.s.write()
        self.s.level["splits"] = [["2026-12-30", 2.0]]
        self.s.run(when="2026-12-30T15:31-05:00", price=107.07)
        self.assertIn("same verdict, price +0.0%".replace("+0.0", "0.0"), self.s.write())

    def test_a_low_price_is_explained(self):
        for change, expected in (({"latest_growth": -0.05, "checks": []}, "revenue is -5% from a year earlier."),
                                 ({"latest_growth": 0.4}, "look closer at cash behind the profit."),
                                 ({"latest_growth": 0.4, "checks": []}, None), ({"band": "normal", "latest_growth": -0.05}, None)):
            self.s.level = dict(copy.deepcopy(LEVEL), **{"band": "low", **change})
            self.s.run()
            en, zh = self.halves(self.s.write())
            self.assertEqual("> It may be cheap for a reason" in en, expected is not None, change)
            self.assertEqual("> 便宜可能有原因" in zh, expected is not None, change)
            self.assertEqual("可能有原因" in self.s.call("--notify"), expected is not None, change)
            if expected:
                self.assertIn(expected, en)

    def test_one_off_items_behind_the_profit_are_named(self):
        look = [{"short": "where the profit comes from", "status": "LOOK CLOSER"}]
        for once, en_text, zh_text in ((-422.2e6, "lowered the quarter's profit by US$422M before tax.", "税前利润少了 US$422M。"),
                                       (1.5e9, "raised the quarter's profit by US$1.5B before tax.", "税前利润多了 US$1.5B。"), (0, None, None), (None, None, None)):
            self.s.level = dict(copy.deepcopy(LEVEL), band="low", latest_growth=0.4, checks=look, one_offs=once)
            self.s.run()
            en, zh = self.halves(self.s.write())
            self.assertEqual("one-off items" in en, bool(once), once)
            if once:
                self.assertIn(en_text, en)
                self.assertIn(zh_text, zh)

    def test_a_check_that_only_last_year_triggered_is_no_reason_to_be_cheap(self):
        look = [{"short": "where the profit comes from", "status": "LOOK CLOSER", "year_ago_only": True}, {"short": "customer concentration", "status": "LOOK CLOSER"}]
        self.s.level = dict(copy.deepcopy(LEVEL), band="low", latest_growth=0.4, checks=look)
        self.s.run()
        en, _ = self.halves(self.s.write())
        self.assertIn("> It may be cheap for a reason: the quarterly report says to look closer at customer concentration.", en)
        self.assertIn("2 of 2 checks need a closer look", en)

    def test_a_price_that_needs_far_more_growth_than_there_is_says_so(self):
        for change, said in (({"implied_growth": 0.36, "latest_growth": -0.002}, True), ({"implied_growth": 0.25, "latest_growth": 0.22}, False),
                             ({"implied_growth": 0.25, "latest_growth": 0.1, "growth_without_one_offs": 0.2}, False), ({"implied_growth": 0.36, "latest_growth": 0.0, "band": "high"}, False)):
            self.s.level = dict(copy.deepcopy(LEVEL), **change)
            self.s.run()
            en, zh = self.halves(self.s.write())
            self.assertEqual(("only compares the price with its own past" in en, "这个结论只是和自己的过去比" in zh), (said, said), change)
            if said:
                self.assertIn("about 36% a year for 10 years; in the latest quarter the change was 0%", en)

    def test_what_the_filing_does_not_say_is_not_called_unchecked(self):
        self.s.level = dict(copy.deepcopy(LEVEL), latest_growth=0.0, growth_without_one_offs=0.027, own_growth={"any": False, "own": 0.0, "bought": 0, "open": False, "together": None},
                            checks=[{"short": "promised payments", "status": "NOT CHECKED", "silent": True}, {"short": "customer concentration", "status": "NOT CHECKED"}])
        self.s.run()
        en, zh = self.halves(self.s.write())
        self.assertIn("; not checked yet: customer concentration; the filing doesn't say: promised payments", en)
        self.assertIn("；财报没有给出：答应要付的钱多不多", zh)
        self.assertIn("| One quarter only. Without one-off items in the revenue: +3% |", en)
        self.assertIn("| 只是一个季度；去掉营收里的一次性项目是 +3% |", zh)

    def test_a_low_verdict_without_a_fall_says_so(self):
        for change, expected in (({"price_1y": 0.13, "sales_1y": 0.667}, True), ({"price_1y": -0.01, "sales_1y": 0.667}, False),
                                 ({"price_1y": 0.13, "sales_1y": 0.1}, False), ({"price_1y": 0.13, "sales_1y": None}, False),
                                 ({"band": "normal", "price_1y": 0.13, "sales_1y": 0.667}, False), ({}, False)):
            self.s.level = dict(copy.deepcopy(LEVEL), **{"band": "low", **change})
            self.s.run()
            en, zh = self.halves(self.s.write())
            self.assertEqual("the price is +13% from a year ago, but revenue over four quarters is +67%." in en, expected, change)
            self.assertEqual("> Low for its sales" in en, expected, change)
            self.assertEqual("比一年前 +13%，但近四季的营收 +67%，涨得更快。" in zh, expected, change)

    def test_the_doubt_names_the_purchase_only_when_the_windows_agree(self):
        for bands, expected in ((dict.fromkeys(("1y", "2y", "3y"), "low"), "the shares paid for Bought Inc but not all of its sales"),
                                ({"1y": "low", "2y": "low", "3y": "normal"}, "comparisons don't agree")):
            self.s.level = dict(copy.deepcopy(LEVEL), band="low", bands=bands, purchase_gap="Bought Inc")
            self.s.run()
            self.assertIn(expected, self.halves(self.s.write())[0])

    def test_too_little_history_and_failed_steps(self):
        self.s.level.update(band=None, bands={"1y": None, "2y": None, "3y": None}, pct={"1y": None, "2y": None, "3y": None},
                            low_below=None, high_above=None, problem="short history", implied_growth=None)
        self.s.run()
        en, zh = self.halves(self.s.write())
        self.assertIn("not enough data to judge\n", en)
        self.assertIn("数据不足，无法判断\n", zh)
        self.assertIn("US$200.00", en)
        self.assertIn("算不出来 | 历史太短，没法比较", zh)
        self.s.run(when="2026-12-30T15:31-05:00", failed=("price_level", "levels", "conditions", "cdr"))
        en, zh = self.halves(self.s.write())
        self.assertEqual(en.count("A download or a calculation failed in this run"), 6)
        self.assertEqual(zh.count("这次下载或计算失败"), 6)
        self.assertIn("CDR not available in this run", en)
        self.assertIn("CDR 这次没有取到", zh)
        self.assertIn("the company's figures couldn't be downloaded in this run", en)

    def test_numbers_too_small_to_show_have_no_sign(self):
        self.assertEqual([sn.signed(v, 1) for v in (-0.0004, 0.0004, -0.004, None)], ["0.0%", "0.0%", "-0.4%", "n/a"])

    def test_old_company_figures_are_dated(self):
        self.s.level["sec_date"] = "2026-12-20"
        self.s.run()
        self.assertIn("Company figures downloaded on 2026-12-20", self.s.write())

    def test_a_rank_of_100_means_every_day(self):
        self.assertEqual([sn.day_share(p) for p in (1.0, 0.998, 0.56, 0.001, 0.0)], [100, 99, 56, 1, 0])
        self.assertEqual([sn.rank_zh(p) for p in (1.0, 0.998, 0.0)], ["两年里最贵", "比 99% 的日子贵", "两年里最便宜"])

    def test_thesis_follows_the_notes_and_the_owner(self):
        note = {"id": 2, "date": "2026-12-20", "effect": "against", "en": "payments are late", "zh": "收款推迟"}
        self.s.run(notes={"news": [NEWS, dict(NEWS, date="2026-12-20")], "thesis": [note]})
        en, zh = self.halves(self.s.write())
        self.assertIn("**Investment thesis (draft)**", en)
        self.assertIn("1. Demand grows: not touched by the news above", en)
        self.assertIn("2. Cash follows: **weakened** by the news of 2026-12-20, payments are late (wrong if it does not)", en)
        self.assertIn("2. 现金跟上：**受到冲击**（2026-12-20 的新闻），收款推迟（推翻条件：没有跟上）", zh)
        thesis = json.loads((self.s.folder / "thesis.json").read_text(encoding="utf-8"))
        Stock.put(self.s.folder / "thesis.json", dict(thesis, status="final"))
        self.assertIn("**Investment thesis**", self.s.write())
        (self.s.folder / "thesis.json").write_text("{oops")          # only the owner can fix it, so it must not stop the snapshot
        self.s.run(when="2026-12-30T15:31-05:00")
        self.assertIn("thesis.json can't be read", self.s.write())


class Comparison(Case):
    def test_with_the_last_snapshot(self):
        self.assertIn("the first one in this format", self.s.write())
        self.s.level.update(band="high")
        self.s.run(when="2026-12-29T15:55-05:00", price=235.554, met=("rsi",))
        en, zh = self.halves(self.s.write())
        self.assertIn("**Since the last snapshot (2026-12-29 15:31):** verdict changed from normal to high, price +10.0%", en)
        self.assertIn("**和上一份快照（2026-12-29 15:31）相比：** 结论从正常变为偏高，价格 +10.0%", zh)
        self.assertIn("| 1 of 2 met: RSI<30 (12-28 close) | Newly met: RSI<30. Not met yet: 10% drop day |", en)

    def test_a_snapshot_made_after_the_close_or_in_the_old_state_has_no_time(self):
        self.s.run(partial=False)
        self.s.write()
        self.s.run(when="2026-12-30T09:33-05:00")
        self.assertIn("**Since the last snapshot (2026-12-29):** same verdict", self.s.write())
        path = self.s.tech / "snapshot_state.json"
        state = json.loads(path.read_text(encoding="utf-8"))
        del state["latest"]["time"]
        Stock.put(path, state)
        self.s.run(when="2026-12-30T12:33-05:00")
        self.assertIn("**Since the last snapshot (2026-12-30):** same verdict", self.s.write())

    def test_writing_the_same_run_twice_replaces_the_file(self):
        self.s.write()
        self.s.run(when="2026-12-30T15:31-05:00", notes={"news": [NEWS]})
        first = self.s.write()
        message = self.s.call("--notify")
        self.assertEqual(self.s.write(), first)
        self.assertEqual(self.s.call("--notify"), message)
        self.assertIn("大订单", message)
        self.assertEqual(self.s.snapshots(), ["2026-12-29_1531.md", "2026-12-30_1531.md"])


class Notes(Case):
    def bad(self, notes, said):
        self.s.run(notes=notes)
        with self.assertRaises(SystemExit) as stop:
            self.s.call("--write", "alpha")
        self.assertIn(said, str(stop.exception))
        self.assertEqual(self.s.snapshots(), [])
        self.assertFalse((self.s.out / "message.json").exists())

    def test_bad_notes_are_refused_and_nothing_is_written(self):
        for change, said in (({"effect": "good"}, "news 1: effect"), ({"url": "http://example.com"}, "news 1: url"),
                             ({"zh": ""}, "news 1: zh is missing"), ({"zh": "English"}, "must be in Chinese"),
                             ({"date": None}, "news 1: date"), ({"date": "20261229"}, "news 1: date"), ({"date": "2026-12-30"}, "in the future"), ({"date": "2026-12-14"}, "more than 14 days ago"),
                             ({"en": "a\nb"}, "one line"), ({"push_zh": None}, "push_zh is missing"),
                             ({"push_zh": "长" * 41}, "at most 40"), ({"source": "a](b"}, "source")):
            self.bad({"news": [dict(NEWS, **change)]}, said)
        self.bad({"news": [NEWS] * 5}, "at most 4")
        self.bad({"news": [], "verdict": "low"}, "unknown: verdict")
        self.bad({"thesis": []}, "need \"news\"")
        point = {"id": 1, "date": "2026-12-29", "effect": "supports", "en": "a", "zh": "好"}
        self.bad({"news": [NEWS], "thesis": [dict(point, id=9)]}, "thesis 1: id")
        self.bad({"news": [NEWS], "thesis": [point, point]}, "thesis 2: id")
        self.bad({"news": [NEWS], "thesis": [dict(point, date="2026-12-28")]}, "thesis 1: date")     # no item of that day

    def test_news_of_the_past_14_days_is_accepted(self):
        self.s.run(notes={"news": [dict(NEWS, date="2026-12-15")]})
        self.assertIn("[Supports] 2026-12-15", self.s.write())

    def test_bad_open_matters_are_refused(self):
        for change, said in (({"id": "Big suit"}, "id must be short"), ({"since": "2026-11"}, "since must be a day"), ({"latest": None}, "latest must be a day"),
                             ({"since": "20261125"}, "since must be a day"), ({"latest": "2026-12-30"}, "in the future"), ({"since": "2026-11-27"}, "older than since"),
                             ({"zh": "English"}, "must be in Chinese"), ({"en": "No full stop"}, "en must end with a full stop"), ({"zh": "没有句号"}, "zh must end with"),
                             ({"title_zh": "长" * 25}, "title_zh must be one line of at most 24"), ({"en": "a" * 220 + "."}, "at most 220"), ({"zh": "长" * 90 + "。"}, "at most 90"),
                             ({"means_en": ""}, "means_en is missing"), ({"means_zh": "长" * 51}, "at most 50"), ({"ends_en": ""}, "ends_en is missing"),
                             ({"ends_zh": "长" * 31}, "at most 30"), ({"url": "http://x.y"}, "url must be"), ({"source": ""}, "source must be"),
                             ({"thesis": [3]}, "thesis must list points of thesis.json (1, 2)"), ({"thesis": 2}, "thesis must list"), ({"ended": "yes"}, "expected shape"), ({"also": {"source": "AP"}}, "also: url"),
                             ({"ended": dict(ENDED, date="2026-11-24")}, "before it began"), ({"ended": dict(ENDED, url=None)}, "ended: url"),
                             ({"ended": dict(ENDED, zh="")}, "ended: zh is missing"), ({"ended": dict(ENDED, en="No full stop")}, "ended: en must end")):
            self.s.matters(dict(SUIT, **change))
            self.bad({"news": []}, said)
        self.s.matters({k: v for k, v in SUIT.items() if k != "thesis"})
        self.bad({"news": []}, "expected shape")
        self.s.matters(SUIT, SUIT)
        self.bad({"news": []}, "used once")
        many = [dict(SUIT, id=f"case-{i}") for i in range(6)]
        self.s.matters(*many)
        self.bad({"news": []}, "at most 5 open matters, got 6")
        self.s.matters(*many[:5], dict(many[5], ended=ENDED))                 # settled ones don't count
        self.s.run()
        self.assertEqual(self.s.write().count("(since 2026-11-25)"), 5)
        self.s.matters(dict(SUIT, latest=SUIT["since"], ended=dict(ENDED, date=SUIT["since"])))      # all on one day
        self.s.write()
        self.s.run(when="2026-12-30T09:33-05:00")
        self.s.matters(dict(SUIT, thesis=[]))
        self.s.write()
        (self.s.folder / "thesis.json").write_text("{oops")                   # only the owner can fix that file
        self.s.matters(SUIT)
        self.s.write()

    def test_unreadable_open_matters(self):
        for text in ("[", "[]", '{"matters": []}', '{"checked": "2026-12-32", "matters": []}', '{"checked": "2026-12-30", "matters": []}',
                     '{"checked": "2026-12-29", "matters": [1]}'):
            (self.s.folder / "open_matters.json").write_text(text)
            self.bad({"news": []}, "open_matters.json")

    def test_bad_dates_and_missing_notes(self):
        Stock.put(self.s.folder / "dates.json", {"checked": "2026-12-29", "dates": [{"date": "2027-02", "confirmed": True, "en": "a", "zh": "甲", "source": "https://x.y"}]})
        self.bad({"news": []}, "a confirmed date needs the day")
        Stock.put(self.s.folder / "dates.json", {"checked": "2026-12-29", "dates": [{"date": "2027-02-30", "en": "a", "zh": "甲", "source": "https://x.y"}]})
        self.bad({"news": []}, "no such day")
        (self.s.folder / "dates.json").write_text("[")
        self.bad({"news": []}, "dates.json")
        (self.s.out / "notes.json").unlink()
        with self.assertRaises(SystemExit) as stop:
            self.s.call("--write", "alpha")
        self.assertIn("write the notes first", str(stop.exception))

    def test_a_failed_search_is_not_reported_as_no_news(self):
        self.s.run(notes={"news": [], "news_unavailable": True})
        text = self.s.write()
        self.assertIn("The news search didn't work", text)
        self.assertNotIn("No important news", text)
        self.assertIn("1. Demand grows: can't tell, the news search didn't work", text)


class WhatIsNew(Case):
    """Several runs a day send much the same message, so it has to name what changed."""

    def message(self, time="10:31", day="2026-12-30", **kw):
        self.s.run(when=f"{day}T{time}-05:00", **kw)
        self.s.write()
        return self.s.call("--notify")

    def test_every_run_writes_a_snapshot_and_sends_a_message(self):
        same = "和自己两年来比，相对营收：AAA 正常（把握低）$214.14 +0.8%\n\n排名，和自己过去两年的每一天比：\nAAA 比 56% 的日子贵"
        self.assertEqual([self.message(t) for t in ("09:33", "12:33", "14:33", "15:33")], [same] * 4)
        self.assertEqual(self.s.snapshots(), [f"2026-12-30_{t}.md" for t in ("0933", "1233", "1433", "1533")])

    def test_a_condition_is_called_new_once(self):
        self.assertIn("，满足条件：RSI 低于 30（12-28 收盘）", self.message("09:33", met=("rsi",)))      # nothing to compare with yet
        line = self.message("12:33", met=("rsi", "drop"))
        self.assertIn("，刚满足条件：单日跌 10% 以上（12-28 收盘），满足条件：RSI 低于 30（12-28 收盘）", line)
        self.assertEqual(line.count("单日跌"), 1)                                                       # not listed twice
        self.assertNotIn("刚满足", self.message("14:33", met=("rsi", "drop")))
        self.assertNotIn("满足条件", self.message("15:33"))
        self.assertIn("刚满足条件：RSI 低于 30", self.message("09:33", "2026-12-31", met=("rsi",)))
        self.message("12:33", "2026-12-31", failed=("conditions",))
        self.assertNotIn("刚满足", self.message("14:33", "2026-12-31", met=("rsi",)))                 # unknown before is not new

    def test_a_changed_verdict_is_named_once(self):
        self.assertNotIn("变为", self.message("09:33"))
        self.s.level["band"] = "high"
        self.assertIn("$214.14 +0.8%，结论从正常变为偏高\n", self.message("12:33"))
        self.assertNotIn("变为", self.message("14:33"))
        self.s.level.update(band=None, pct={"1y": None, "2y": None, "3y": None}, problem="short history", low_below=None, high_above=None)
        self.assertNotIn("变为", self.message("15:33"))                                                # no verdict is not a change of verdict

    def test_a_story_is_sent_once_while_it_can_be_in_the_news(self):
        again = dict(NEWS, url="https://EXAMPLE.com/a/")
        later = lambda day, **kw: {"news": [dict(NEWS, date=day, **kw)]}  # noqa: E731
        self.assertTrue(self.message(notes={"news": [NEWS]}).split("\n")[0].endswith(" ｜ 12-29 的消息：AAA 拿到大订单"))
        self.s.run(when="2026-12-30T12:31-05:00", notes={"news": [again]})
        self.assertIn("A large order came in.", self.s.write())                 # still in the snapshot
        self.assertNotIn("大订单", self.s.call("--notify"))                      # but not in the message again
        self.assertNotIn("大订单", self.message(day="2027-01-12", notes={"news": [NEWS]}))            # its last day in the news
        self.assertNotIn("大订单", self.message(day="2027-01-13", notes=later("2027-01-13")))       # 14 days after it was sent
        self.assertIn("大订单", self.message(day="2027-01-14", notes=later("2027-01-14")))
        self.assertNotIn("大订单", self.message(day="2027-01-15", notes=later("2027-01-15", url="https://example.com/b", material=False)))


class Message(Case):
    ONE = {"kind": "snapshot", "ticker": "AAA", "band": "normal", "verdict": "正常（把握低）", "price": "$214.14", "chg": "+0.8%",
            "rank": "比 56% 的日子贵", "moved": "", "new": [], "conditions": [], "would": [], "news": []}

    def test_one_line_for_all_stocks(self):
        beta = Stock(self.root, "beta", "BBB")
        beta.level.update(band="high", pct={"1y": 1.0, "2y": 1.0, "3y": 1.0}, low_confidence=False)
        beta.run(price=500.11, met=("drop",))
        self.s.run(notes={"news": [dict(NEWS, push_zh="拿到大订单")]})
        self.s.write()
        beta.write()
        self.assertEqual(self.s.call("--notify"),
                         "和自己两年来比，相对营收：AAA 正常（把握低）$214.14 +0.8% ｜ "
                         "BBB 偏高 $500.11 +0.8%，满足条件：单日跌 10% 以上（12-28 收盘） ｜ AAA 拿到大订单\n\n排名，和自己过去两年的每一天比：\nAAA 比 56% 的日子贵\nBBB 两年里最贵")

    def test_a_stock_without_a_snapshot_is_named_unless_the_market_is_closed(self):
        beta = Stock(self.root, "beta", "BBB")
        self.s.write()
        self.assertTrue(self.s.call("--notify").split("\n")[0].endswith(" ｜ BBB 这次的快照没写成"))
        beta.run(status="data failed")
        self.assertTrue(self.s.call("--notify").split("\n")[0].endswith(" ｜ BBB 这次没取到股价，没有快照"))
        beta.run(status="data failed")
        path = beta.out / "run.json"
        path.write_text(json.dumps({**json.loads(path.read_text()), "missing_close": "2026-12-29"}))
        self.assertTrue(self.s.call("--notify").split("\n")[0].endswith(" ｜ BBB 雅虎缺 12-29 的收盘价，这次没有快照"))
        beta.run(status="market closed today")
        self.assertNotIn("BBB", self.s.call("--notify"))
        self.s.run(status="market closed today")
        self.assertEqual(self.s.call("--notify"), "NOTHING TO SEND")

    def test_a_long_message_is_shortened_in_order(self):
        kept = []
        for n in range(1, 12):
            stocks = [dict(self.ONE, ticker=f"AA{i}", news=["新闻" * 10] if i == 0 else [], conditions=["RSI 低于 30"] if i == 0 else [])
                      for i in range(n)]
            line = sn.compose(stocks)
            self.assertLessEqual(len(line), sn.NOTIFY_MAX)
            kept.append(tuple(x in line for x in ("新闻新闻", "满足条件：", "$214.14", "+0.8%", "正常")))
            self.assertTrue(("满足条件：" in line) != ("还有条件满足，见快照" in line))            # never in silence
        self.assertEqual(kept[0], (True,) * 5)
        self.assertEqual(kept[-1], (False,) * 4 + (True,))
        for shorter, longer in zip(kept[1:], kept):                 # what is gone stays gone as stocks are added
            self.assertTrue(all(a <= b for a, b in zip(shorter[1:], longer[1:])))     # but the news can come back once the old conditions are gone
        for row in kept:                                            # and it goes in this order
            self.assertEqual(list(row[1:]), sorted(row[1:]))

    def test_a_changed_verdict_is_never_dropped(self):
        stocks = [dict(self.ONE, ticker=f"AA{i}", moved="结论从正常变为偏低", new=["RSI 低于 30"]) for i in range(5)]
        line = sn.compose(stocks)
        self.assertLessEqual(len(line), sn.NOTIFY_MAX)
        self.assertEqual((line.count("结论从正常变为偏低"), "刚满足" in line, "还有条件满足，见快照" in line), (5, False, True))

    def test_new_conditions_outlast_the_price_and_old_ones(self):
        stocks = [dict(self.ONE, ticker=f"AA{i}", new=["单日跌 10% 以上（12-28 收盘）"], conditions=["RSI 低于 30（12-28 收盘）"]) for i in range(4)]
        line = sn.compose(stocks)
        self.assertEqual((line.count("刚满足条件：单日跌 10% 以上"), "RSI" in line, line.endswith("还有条件满足，见快照")), (4, False, True))

    def test_when_everything_falls_the_fall_itself_is_in_the_message(self):
        new = ["单日跌 10% 以上（12-28 收盘）", "比前一天收盘低 1.5 个日常波动（12-28 收盘）"]
        line = sn.compose([dict(self.ONE, ticker=f"AA{i}", chg="-10.3%", new=new) for i in range(4)])
        self.assertEqual((line.count("$214.14 -10.3%"), line.count("刚满足"), line.endswith("还有条件满足，见快照")), (4, 0, True))

    def test_the_ranks_come_after_the_phone_message_whatever_its_length(self):
        stocks = [dict(self.ONE, ticker=f"AA{i}", band="low" if i == 7 else "normal", news=["新闻" * 20]) for i in range(8)]
        text = sn.notification(stocks + [{"kind": "problem", "ticker": "AAP", "text": "这次的快照没写成"}])
        phone, _, *ranks = text.split("\n")
        self.assertLessEqual(len(phone), sn.NOTIFY_MAX)
        self.assertNotIn("的日子", phone)
        self.assertEqual(ranks, [sn.RANKS, "AA7 比 56% 的日子贵"] + [f"AA{i} 比 56% 的日子贵" for i in range(7)])
        self.assertNotIn("\n", sn.notification([dict(self.ONE, rank="")]))      # no verdict, no rank
        self.assertIsNone(sn.notification([]))

    def test_left_out_news_is_counted(self):
        self.assertIn("另有 2 条新闻，见快照", sn.compose([dict(self.ONE, news=["新闻" * 40, "新闻" * 40, "短"])]))

    def test_a_low_verdict_comes_first_and_a_stock_without_one_last(self):
        gone = {"kind": "problem", "ticker": "AAD", "text": "这次没取到股价，没有快照"}
        none = dict(self.ONE, ticker="AAE", band=None, verdict="数据不足，无法判断", rank="")
        line = sn.compose([gone, none, self.ONE, dict(self.ONE, ticker="AAB", band="high"), dict(self.ONE, ticker="AAC", band="low", verdict="偏低", news=["AAC 新闻"])])
        self.assertTrue(line.startswith("和自己两年来比，相对营收：AAC 偏低 $214.14"))
        self.assertEqual([part.removeprefix("和自己两年来比，相对营收：")[:3] for part in line.split(sn.SEP)][:5], ["AAC", "AAA", "AAB", "AAD", "AAE"])
        self.assertTrue(sn.compose([gone, none]).startswith("AAD "))            # nothing is compared with anything

    def test_messages_too_long_are_cut(self):
        line = sn.compose([{"kind": "problem", "ticker": "AAA", "text": "长" * 240}])
        self.assertEqual((len(line), line[-1]), (sn.NOTIFY_MAX, "…"))
        self.assertIsNone(sn.compose([]))


class Benchmarks(unittest.TestCase):
    def test_day_change_and_old_prices(self):
        days = ["2026-12-28", "2026-12-29"]
        with tempfile.TemporaryDirectory() as d:
            self.assertIsNone(sn.bench_change("SPY", d, days))
            stamp = int(dt.datetime(2026, 12, 28, 15, tzinfo=dt.timezone.utc).timestamp())
            closes = [700.0, 707.0]
            path = Path(d, "SPY_1d_max.json")
            path.write_text(json.dumps({"chart": {"result": [{"meta": {}, "timestamp": [stamp, stamp + 86400], "indicators": {
                "quote": [{k: closes for k in ("open", "high", "low", "close", "volume")}]}}]}}))
            self.assertAlmostEqual(sn.bench_change("SPY", d, days), 0.01)
            for other in (["2026-12-29", "2026-12-30"], ["2026-12-24", "2026-12-29"]):          # the stock's days: never another day's change
                self.assertIsNone(sn.bench_change("SPY", d, other))
            import time
            for hours, known in ((5.9, True), (6.1, False)):
                os.utime(path, (time.time() - hours * 3600,) * 2)
                self.assertEqual(sn.bench_change("SPY", d, days) is not None, known)
            os.utime(path, (0, 0))
            self.assertIsNone(sn.bench_change("SPY", d, days))


if __name__ == "__main__":
    unittest.main()
