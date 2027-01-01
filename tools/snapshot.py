#!/usr/bin/env python3
"""Write the snapshots and the phone notification from one routine run.

A snapshot has two parts: what the data says, with a fixed verdict on whether the
price is low, normal or high (tools/price_level.py), and what lies beyond the data:
news, the latest quarterly report, the owner's investment thesis and coming dates.
Every number comes from the tools. The AI model that runs the routine only supplies
the news and says which thesis points it touches, in a notes file. It can't change
the verdict. Each snapshot is in English first, then the same in Chinese.

After tools/run_watch.py, from the project root:
  --write <slug>    check the notes, write the stock's snapshot
  --notify          the one phone message for this run, all stocks together, or
                    NOTHING TO SEND when the market is closed

The notes file is <out>/<slug>/notes.json:
  {"news": [{"date": "2026-12-28", "effect": "supports", "en": "...", "zh": "...",
             "source": "Reuters", "url": "https://...", "material": true, "push_zh": "..."}],
   "thesis": [{"id": 2, "date": "2026-12-28", "effect": "against", "en": "...", "zh": "..."}]}
date is the day the event happened, not the article's; events older than 14 days are
refused. effect is supports, against or neutral, always about the company's business. material
marks news worth a phone message; it needs push_zh, a headline of at most 40
characters; the message shows the day of an event that isn't today's. At most 4 news items. date in
"thesis" is the day of the news item that touches the point. Add "news_unavailable": true when the search failed,
so that the snapshot doesn't claim there was no news.

Every run sends the verdicts. There are several a day, so the message also says what is
new since the last snapshot: a changed verdict, a watch condition that has just been met,
and material news. No story is sent twice while it can still be in the news (alerts_state.json).

News drops out after 14 days, but a lawsuit or an unfinished purchase doesn't. Those are in
research/<slug>/open_matters.json, which the routine checks once a week:
  {"checked": "2026-12-29",
   "matters": [{"id": "big-lawsuit", "since": "2026-11-25", "latest": "2026-11-26", "title_en": "...", "title_zh": "...",
                "en": "...", "zh": "...", "means_en": "...", "means_zh": "...", "ends_en": "...", "ends_zh": "...",
                "thesis": [2], "source": "Reuters", "url": "https://..."}]}
since is the day of the event that left it open, latest the day of the newest report on it, means
what it could do to the company, ends what would settle it, thesis the points of thesis.json it bears
on. A matter stays in the snapshots until it has an outcome: then it gets "ended": {"date", "en", "zh",
"source", "url"}, and the snapshots show the outcome for two weeks. "also": {"source", "url"} is a
second page, for older facts that the newest report doesn't repeat. One that was in the last snapshot
can't just disappear from the file.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import re
import sys
import time
import urllib.parse
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from entry_levels import cache_path, parse_chart, shared_ratio  # noqa: E402
from price_level import YEARS, day_share  # noqa: E402
from quarterly_report import LOOK, NOT_CHECKED, SHORT  # noqa: E402
from run_watch import enabled_stocks, snapshot_path  # noqa: E402
from snapshot_facts import read_json, safe, to_et  # noqa: E402

STRETCH = 0.10        # the yearly growth in the price is this far above the latest quarter's: said below the title
NOTIFY_MAX = 200       # characters in the phone message
PUSH_ZH_MAX = 40
TEXT_MAX = 300
MAX_NEWS = 4
NEWS_MAX_AGE = 14      # days since the event. A story isn't sent again for as long, or it would come back while still in the news
MAX_MATTERS = 5        # open matters per stock: more would bury the ones that count
MATTER_TEXT = {"title": (60, 24), "text": (220, 90), "means": (130, 50), "ends": (90, 30)}      # characters in English and Chinese
CHECK_MAX_AGE = 7      # days since dates.json or open_matters.json was checked before the snapshot says so
DIP_WINDOW = "20"      # trading days, one of the windows in tools/entry_levels.py
DEFAULT_DIP = 1.5      # the dip shown when the owner has no dip condition
EFFECTS = ("supports", "against", "neutral")

TEXT = {
    "en": {
        "title": "# {name} ({ticker}): {verdict}{marks}", "mark_join": ", ", "marks": " ({})",
        "verdict": {"low": "on the low side, worth a serious look", "normal": "normal, keep watching",
                    "high": "on the high side, keep watching", None: "not enough data to judge"},
        "band": {"low": "low", "normal": "normal", "high": "high", None: "no verdict"},
        "low_confidence": "low confidence", "near_edge": "close to a limit", "cheap_mark": "there may be a reason",
        "open": "{date} {time} ET, market open", "closed": "{date} close",
        "price": "{when} · {price} ({chg} on the day) · CDR {cdr}", "price_no_cdr": "{when} · {price} ({chg} on the day)",
        "cdr_day": "{cdr} (on {date})", "cdr_missing": "not available in this run",
        "why": "> Low confidence: {}.", "why_split": "the 1, 2 and 3-year comparisons don't agree",
        "why_short": "there isn't enough history for all three comparisons",
        "why_gap": "for a while the past figures had the shares paid for {} but not all of its sales, so older days look too expensive",
        "risen_less": "> Low for its sales, not because the shares fell over the year: the price is {} from a year ago, but revenue over four quarters is {}.",
        "cheap": "> It may be cheap for a reason: {}.", "cheap_join": "; ",
        "cheap_revenue": "the latest quarter's revenue is {} from a year earlier", "cheap_checks": "the quarterly report says to look closer at {}",
        "cheap_one_offs": "one-off items {} the quarter's profit by US${} before tax", "one_offs_did": ("lowered", "raised"),
        "part1": "## 1. What the data says", "head": ["Question", "Data", "What it means"],
        "na": "Can't be worked out", "missing": ("Not available", "A download or a calculation failed in this run"), "not_available": "not available",
        "q_ps": "Expensive for its sales?", "ps": "{ps}x sales (company value ÷ revenue of the last 4 quarters)",
        "ps_means": "By this measure, {y2} of days in the past 2 years (1 year: {y1}, 3 years: {y3}{split})",
        "dearer": "dearer than on {}%", "cheaper": "cheaper than on {}%", "split": ", so they don't agree", "short_history": "too little history",
        "problem": {"no company data": "The company's figures couldn't be downloaded", "old report": "The newest report is overdue, and the one before is too old to use",
                    "short history": "Too little history to compare with"},
        "sec_date": ". Company figures downloaded on {}",
        "cad": " ({})", "q_limits": "Where does the verdict change?", "limits": "about {low} and {high}", "limits_means": "Low at the first price or below, high above the second",
        "q_growth": "How fast must revenue grow to justify the price?", "growth": "about {g}% a year for {n} years",
        "growth_if": "If free cash flow goes from {m0}% (the last four quarters) to {m1}% of revenue{same}. ", "growth_same": "; about {g}% a year if it stays at {m0}%",
        "growth_na": "A figure for it is missing, or can't be used for this calculation",
        "from_guidance": "Counted from the company's revenue guidance for fiscal {}, so growth up to then is in it already. ", "from_quarters": "Counted from the revenue of the last four quarters. ",
        "q_own": "How fast does revenue grow?", "own": "{} in the latest quarter, on a year earlier", "own_none": "One quarter only. The company names no purchase as a reason",
        "own_missing": "One quarter only. Whether it includes acquisitions can't be said: the new company figures couldn't be downloaded",
        "own_minor": "One quarter only. It bought companies in that time. It doesn't say how much revenue came with them, or name them as a reason for the growth",
        "own_flat": "One quarter only", "own_without": ". Without one-off items in the revenue: {}",
        "stretch": "> The verdict only compares the price with its own past. To justify the price, revenue would have to grow about {g}% a year for {n} years; in the latest quarter the change was {x}.",
        "own_small": "One quarter only. It bought companies in that time. It calls the revenue that came with them not significant, and doesn't name them as a reason for the growth",
        "own_unchecked": "One quarter only. May include acquisitions: not looked into yet", "own_unknown": "One quarter only. Includes acquisitions; the company doesn't say how much",
        "own_most": "One quarter only. Includes acquisitions: at most {} without them, the real figure is lower",
        "own_falling": "One quarter only. Includes acquisitions: down at least {} without them", "own_about": "One quarter only. Includes acquisitions: about {} without them",
        "own_together": "One quarter only, with acquisitions. With {names} in both years, the fiscal year to {month} grew {rate} ({reported} as reported)",
        "q_range": "Where in its 1-year price range?", "range_means": "Lowest {low}, highest {high}",
        "q_dip": "If you wait for a further fall ({}x a typical daily swing)?", "dip": "{level}, {depth}% below the last close",
        "dip_means": "Reached within {n} trading days in {p}% of past cases. Counting the misses, waiting cost {cost}% {side} on average than buying at once",
        "more": "more", "less": "less",
        "q_conditions": "Your conditions", "conditions": "{met} of {total} met", "names": ": {}", "join": ", ", "and": " and ", "met_on": "{name} ({day} close)", "met_live": "{name} ({day}, during the session)",
        "cond_new": "Newly met: {}", "cond_gone": "No longer met: {}", "cond_not": "Not met yet: {}", "cond_join": ". ",
        "cond_now": "At today's price, a close now would also meet: {}",
        "q_market": "Market on the day",
        "meaning": "The verdict compares the price with the stock's own past. It doesn't say the price will rise or fall: in a "
                   "[test on 44 stocks](../../price-level/README.md), low readings did no better than chance.",
        "part2": "## 2. Beyond the data", "news": "**News, and what it means for the company's business**", "no_news": "No important news found from the past 14 days.",
        "nothing_new": "Nothing new was found in this run: the items below were in earlier snapshots.",
        "news_unavailable": "The news search didn't work in this run, so there may be news missing here.",
        "effect": {"supports": "Supports", "against": "Against", "neutral": "Neutral"}, "item": "- [{effect}] {date}: {text} ([{source}]({url}))",
        "matters": "**Still open, until there is an outcome** (last checked on {checked}{old})", "matters_old": ", more than a week ago",
        "matters_none": "**Still open:** nothing known (last checked on {checked}{old})", "matters_unchecked": "**Still open:** not looked into yet",
        "matter": "- **{title}** (since {since}): {text} For the company: {means}. Settled when {ends}. ([{source}]({url}), {latest}{also})",
        "settled": "- **Settled on {date}: {title}.** {text} ([{source}]({url}))", "related": "; still open and related: {}", "decided": "; settled and related: {}", "also": "; also [{source}]({url})",
        "report_old": "**Latest quarterly report (to {end}):** the newest company figures couldn't be downloaded, so see the report itself for its checks{link}",
        "report": "**Latest quarterly report (to {end}):** {n} of {total} checks need a closer look{names}{link}",
        "report_clear": "**Latest quarterly report (to {end}):** none of the {total} checks needs a closer look{names}{link}", "report_link": " ([report]({}))",
        "report_unchecked": "; not checked yet: {}", "report_silent": "; the filing doesn't say: {}", "report_missing": "**Latest quarterly report:** the company's figures couldn't be downloaded in this run",
        "thesis": "**Investment thesis{draft}**", "draft": " (draft)", "point": "{id}. {text}: {state}", "unchanged": "not touched by the news above",
        "unsearched": "can't tell, the news search didn't work",
        "point_supports": "**supported** by the news of {date}, {why}", "point_against": "**weakened** by the news of {date}, {why} (wrong if {broken})",
        "thesis_broken": "**Investment thesis:** thesis.json can't be read",
        "dates": "**Coming up:** {}{old}", "dates_join": "; ", "date": "{date}, {text}{open} ([source]({url}))", "date_open": ", not confirmed yet",
        "dates_old": " (dates last checked on {})",
        "since": "**Since the last snapshot ({date}):** {verdict}, price {chg}", "same": "same verdict", "moved": "verdict changed from {} to {}",
        "first": "**Since the last snapshot:** this is the first one in this format, so there is nothing to compare with",
        "end": "*Information, not a recommendation.*",
        "checks": {},
    },
    "zh": {
        "title": "# {name}（{ticker}）：{verdict}{marks}", "mark_join": "，", "marks": "（{}）",
        "verdict": {"low": "偏低，值得认真研究", "normal": "正常，继续观察", "high": "偏高，继续观察", None: "数据不足，无法判断"},
        "band": {"low": "偏低", "normal": "正常", "high": "偏高", None: "无结论"},
        "low_confidence": "把握低", "near_edge": "接近分界", "cheap_mark": "可能有原因",
        "open": "{date} {time}（美东时间），盘中", "closed": "{date} 收盘",
        "price": "{when} · {price}（当天 {chg}） · CDR {cdr}", "price_no_cdr": "{when} · {price}（当天 {chg}）",
        "cdr_day": "{cdr}（{date}）", "cdr_missing": "这次没有取到",
        "why": "> 把握低：{}。", "why_split": "和 1 年、2 年、3 年比，结论不一致",
        "why_short": "历史太短，凑不齐三段比较",
        "why_gap": "收购 {} 之后有一段时间，股数算上了新发的股票，营收却还没算全，所以那段日子显得偏贵",
        "risen_less": "> 偏低不是因为这一年股价跌了：比一年前 {}，但近四季的营收 {}，涨得更快。",
        "cheap": "> 便宜可能有原因：{}。", "cheap_join": "；",
        "cheap_revenue": "最近一季营收同比 {}", "cheap_checks": "季度报告提醒要细看{}",
        "cheap_one_offs": "一次性的收支让那一季的税前利润{}了 US${}", "one_offs_did": ("少", "多"),
        "part1": "## 1. 数据怎么说", "head": ["问题", "数据", "说明"],
        "na": "算不出来", "missing": ("没有取到", "这次下载或计算失败"), "not_available": "没有取到",
        "q_ps": "相对营收，贵不贵？", "ps": "市销率 {ps} 倍（公司总市值 ÷ 近 4 季营收）",
        "ps_means": "按这个算，比过去 2 年里 {y2}（1 年：{y1}，3 年：{y3}{split}）",
        "dearer": "{}% 的日子贵", "cheaper": "{}% 的日子便宜", "split": "，三者不一致", "short_history": "历史太短",
        "problem": {"no company data": "公司的数据没有下载到", "old report": "最新的财报还没有公布，上一份又太旧", "short history": "历史太短，没法比较"},
        "sec_date": "。公司数据是 {} 下载的",
        "cad": "（{}）", "q_limits": "到什么价格结论会变？", "limits": "约 {low} 和 {high}", "limits_means": "跌到第一个价格算偏低，超过第二个算偏高",
        "q_growth": "营收要长多快，才配得上这个价格？", "growth": "每年约 {g}%，连续 {n} 年",
        "growth_if": "前提是自由现金流从营收的 {m0}%（最近四季）变为 {m1}%{same}。", "growth_same": "；如果一直是 {m0}%，要每年约 {g}%",
        "growth_na": "缺少需要的数据，或者数字不适合这样算",
        "from_guidance": "从公司对 {} 财年的营收预期往后算，那年的增长已算在内。", "from_quarters": "从最近四季的营收往后算。",
        "q_own": "营收实际长多快？", "own": "最近一季同比 {}", "own_none": "只是一个季度；公司没有把收购列为增长的原因",
        "own_missing": "只是一个季度；是不是含收购来的说不准，这次没下载到新的公司数据",
        "own_minor": "只是一个季度；这期间收购了公司，带来多少营收没有说明，也没列为增长的原因",
        "own_flat": "只是一个季度", "own_without": "；去掉营收里的一次性项目是 {}",
        "stretch": "> 这个结论只是和自己的过去比。要配得上现在的价格，营收得连续 {n} 年每年涨约 {g}%，最近一季是 {x}。",
        "own_small": "只是一个季度；这期间收购了公司，公司说带来的营收不多，也没列为增长的原因",
        "own_unchecked": "只是一个季度；可能含收购来的，还没查", "own_unknown": "只是一个季度；含收购来的，公司没说有多少",
        "own_most": "只是一个季度，含收购来的；不算的话最多 {}，实际更低",
        "own_falling": "只是一个季度，含收购来的；不算的话至少下降 {}", "own_about": "只是一个季度，含收购来的；不算的话约 {}",
        "own_together": "只是一个季度，含收购来的。把 {names} 两年都算进去，到 {month} 的财年是 {rate}（公布的是 {reported}）",
        "q_range": "股价在近 1 年区间的什么位置？", "range_means": "最低 {low}，最高 {high}",
        "q_dip": "如果等它再跌一截（日常波动的 {} 倍）？", "dip": "{level}，比上一个收盘价低 {depth}%",
        "dip_means": "过去有 {p}% 的情况在 {n} 个交易日内跌到过。但算上没等到的，等待比直接买平均{side} {cost}%",
        "more": "贵", "less": "便宜",
        "q_conditions": "你的条件", "conditions": "{total} 个里满足 {met} 个", "names": "：{}", "join": "、", "and": " 和 ", "met_on": "{name}（{day} 收盘）", "met_live": "{name}（{day} 盘中）",
        "cond_new": "新满足：{}", "cond_gone": "不再满足：{}", "cond_not": "还没满足：{}", "cond_join": "。",
        "cond_now": "如果按现价收盘，还会满足：{}",
        "q_market": "当天大盘",
        "meaning": "结论只说明现在的价格相对自己过去贵不贵，不预测涨跌：[44 只股票的检验](../../price-level/README.md)里，“偏低”之后的表现和碰运气差不多。",
        "part2": "## 2. 数据以外", "news": "**新闻，以及对公司业务的影响**", "no_news": "没有找到近 14 天的重要新闻。",
        "nothing_new": "这次没有找到新的，下面几条之前的快照都写过。",
        "news_unavailable": "这次新闻搜索没有成功，这里可能漏了新闻。",
        "effect": {"supports": "支持", "against": "不利", "neutral": "中性"}, "item": "- [{effect}] {date}：{text}（[{source}]({url})）",
        "matters": "**还没了结的事，有结果才拿掉**（上次核对是 {checked}{old}）", "matters_old": "，已经超过一周",
        "matters_none": "**还没了结的事：** 目前没有发现（上次核对是 {checked}{old}）", "matters_unchecked": "**还没了结的事：** 还没有查过",
        "matter": "- **{title}**（{since} 起）：{text}对公司意味着：{means}。怎样算有结果：{ends}。（{latest} 的报道：[{source}]({url}){also}）",
        "settled": "- **{date} 有结果了：{title}。**{text}（[{source}]({url})）", "related": "；有关的事还没了结：{}", "decided": "；有关的事刚有结果：{}", "also": "，另见 [{source}]({url})",
        "report_old": "**最近的季度报告（截至 {end}）：** 这次没下载到新的公司数据，检查结果请直接看报告{link}",
        "report": "**最近的季度报告（截至 {end}）：** {total} 项检查里有 {n} 项要细看{names}{link}",
        "report_clear": "**最近的季度报告（截至 {end}）：** {total} 项检查都没有触发提醒{names}{link}", "report_link": "（[报告]({})）",
        "report_unchecked": "；还没检查：{}", "report_silent": "；财报没有给出：{}", "report_missing": "**最近的季度报告：** 这次没有下载到公司的数据",
        "thesis": "**投资论点{draft}**", "draft": "（草稿）", "point": "{id}. {text}：{state}", "unchanged": "上面的新闻没有涉及",
        "unsearched": "新闻没查到，无法判断",
        "point_supports": "**得到支持**（{date} 的新闻），{why}", "point_against": "**受到冲击**（{date} 的新闻），{why}（推翻条件：{broken}）",
        "thesis_broken": "**投资论点：** 读不了 thesis.json",
        "dates": "**接下来：** {}{old}", "dates_join": "；", "date": "{date}，{text}{open}（[来源]({url})）", "date_open": "，未确认",
        "dates_old": "（这些日期上次核对是 {}）",
        "since": "**和上一份快照（{date}）相比：** {verdict}，价格 {chg}", "same": "结论不变", "moved": "结论从{}变为{}",
        "first": "**和上一份快照相比：** 这是新格式的第一份，没有可以比较的",
        "end": "*这是信息，不是投资建议。*",
        "checks": {"where the profit comes from": "利润是不是主业赚的", "where the growth comes from": "增长有多少是收购来的", "cash behind the profit": "利润有没有变成现金", "cash left over": "投资和股权激励之后还剩多少现金",
                   "unpaid sales": "客户还没付的钱", "customer concentration": "客户集中度", "new shares": "股数增加了多少", "promised payments": "答应要付的钱多不多"},
    },
}


# ------------------------------------------------------------- numbers

def usd(v: float | None, digits: int = 2) -> str:
    return "n/a" if v is None else f"US${v:,.{digits}f}"


def cad(v: float | None) -> str:
    return "n/a" if v is None else f"C${v:,.2f}"


def signed(share: float | None, digits: int = 0) -> str:
    """0.138 -> +14%. A change too small to show is 0, without a sign."""
    if share is None:
        return "n/a"
    text = f"{100 * share:+.{digits}f}"
    return (text if float(text) else text[1:]) + "%"


# --------------------------------------------------------------- inputs

def load_json(path: Path) -> dict:
    data = read_json(path)
    if data is None:
        raise SystemExit(f"{path.as_posix()} is missing; run tools/run_watch.py first")
    return data


def bench_change(symbol: str, data_dir: str, days: list[str]) -> float | None:
    """The change of SPY or QQQ from the prices tools/technicals.py cached in this run, if it is between the same two days."""
    path = Path(cache_path(data_dir, symbol))
    try:
        if time.time() - path.stat().st_mtime > 6 * 3600:
            return None
        bars = parse_chart(json.loads(path.read_text(encoding="utf-8")))[1]
        return bars[-1]["close"] / bars[-2]["close"] - 1 if [b["date"] for b in bars[-2:]] == days else None
    except (OSError, ValueError, KeyError, IndexError):
        return None


def load_thesis(folder: Path) -> dict | None:
    """The owner's thesis; {"broken": True} if the file can't be used, since only the owner may fix it."""
    path = folder / "thesis.json"
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        for p in data["points"]:
            if not all(isinstance(p[k], str) and p[k] for k in ("en", "zh", "broken_if_en", "broken_if_zh")):
                raise ValueError("empty text")
            int(p["id"])
        return data
    except (ValueError, KeyError, TypeError) as exc:
        print(f"Warning: {path.as_posix()} can't be used ({exc!r})")
        return {"broken": True, "points": []}


def load_dates(folder: Path, today: str) -> tuple[list[dict], str | None]:
    """The next two dates, and the day the file was last checked if that is too long ago. A date can be a month
    ("2027-02"); it counts as coming until that month is over."""
    path = folder / "dates.json"
    if not path.exists():
        return [], None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        rows, checked = data["dates"], dt.date.fromisoformat(data["checked"])
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError(f"{path.as_posix()}: not in the expected shape ({exc!r})") from exc
    try:
        for i, d in enumerate(rows, 1):
            where = f"{path.as_posix()}, date {i}"
            if not re.fullmatch(r"\d{4}-\d{2}(-\d{2})?", str(d.get("date"))):
                raise ValueError(f"{where}: date must be YYYY-MM-DD or YYYY-MM")
            try:
                dt.date.fromisoformat(d["date"] if len(d["date"]) == 10 else d["date"] + "-01")
            except ValueError:
                raise ValueError(f"{where}: there is no such day as {d['date']}") from None
            if len(d["date"]) == 7 and d.get("confirmed"):
                raise ValueError(f"{where}: a confirmed date needs the day")
            check_text(d, where)
            check_url(d.get("source"), where, "source")
    except (TypeError, AttributeError) as exc:
        raise ValueError(f"{path.as_posix()}: not in the expected shape ({exc!r})") from exc
    # A date with only its month comes first in that month: it may be any day of it, and it is usually the results.
    coming = sorted((d for d in rows if d["date"] >= today[:len(d["date"])]), key=lambda d: (d["date"] + "-00")[:10])[:2]
    return coming, checked.isoformat() if too_old(checked, today) else None


def too_old(checked: dt.date, today: str) -> bool:
    return (dt.date.fromisoformat(today) - checked).days > CHECK_MAX_AGE


def load_matters(folder: Path, today: str, thesis: dict | None) -> tuple[list[dict], str | None]:
    """Every matter in open_matters.json, ended or not, and the day the file was last checked, None if there is no file."""
    path = folder / "open_matters.json"
    if not path.exists():
        return [], None
    points = {int(p["id"]) for p in (thesis or {}).get("points", [])}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        rows, checked = data["matters"], past_day(data["checked"], f"{path.as_posix()}: checked", today)
        ids = [m["id"] for m in rows]
        for m in rows:
            where = f"{path.as_posix()}, {m['id']}"
            if not re.fullmatch(r"[a-z0-9-]{3,40}", m["id"]) or ids.count(m["id"]) > 1:
                raise ValueError(f"{where}: id must be short, in lower case with hyphens, and used once")
            since, latest = (past_day(m.get(k), f"{where}: {k}", today) for k in ("since", "latest"))
            if latest < since:
                raise ValueError(f"{where}: the latest report can't be older than since")
            for name, limits in MATTER_TEXT.items():
                for lang, limit in zip(("en", "zh"), limits):
                    check_text(m, where, (lang if name == "text" else f"{name}_{lang}",), limit)
            check_sentence(m, where)
            check_source(m, where)
            if "also" in m:
                check_source(m["also"], f"{where}, also")
            if not isinstance(m["thesis"], list) or not (thesis or {}).get("broken") and set(m["thesis"]) - points:
                raise ValueError(f"{where}: thesis must list points of thesis.json ({', '.join(map(str, sorted(points))) or 'none'}), or be empty")
            if "ended" in m:
                if past_day(m["ended"].get("date"), f"{where}: the date in ended", today) < since:
                    raise ValueError(f"{where}: it can't have ended before it began")
                check_text(m["ended"], f"{where}, ended")
                check_sentence(m["ended"], f"{where}, ended")
                check_source(m["ended"], f"{where}, ended")
    except (KeyError, TypeError, AttributeError, json.JSONDecodeError) as exc:
        raise ValueError(f"{path.as_posix()}: not in the expected shape ({exc!r})") from exc
    if len(still_open(rows)) > MAX_MATTERS:
        raise ValueError(f"{path.as_posix()}: at most {MAX_MATTERS} open matters, got {len(still_open(rows))}; leave out the new one "
                         "that matters least")
    return rows, checked.isoformat()


def still_open(matters: list[dict]) -> list[dict]:
    return [m for m in matters if "ended" not in m]


def settled_lately(matters: list[dict], before: dict | None, today: str) -> dict[str, str]:
    """Matters shown as open before that have an outcome now, by id, with the day the outcome was first shown. It counts
    from there and not from the outcome itself, which may have been found late."""
    shown, ended = dict((before or {}).get("settled", {})), {m["id"] for m in matters if "ended" in m}
    for i in (before or {}).get("open_matters", []):
        shown.setdefault(i, today)
    since = (dt.date.fromisoformat(today) - dt.timedelta(days=NEWS_MAX_AGE)).isoformat()
    return {i: day for i, day in shown.items() if i in ended and day >= since}


def gather(slug: str, research: Path, out_root: Path, data_dir: str) -> dict:
    """Everything one stock's snapshot needs. Whatever a failed step should have supplied is None."""
    folder, out = research / slug, out_root / slug
    run = load_json(out / "run.json")
    if not run["status"].startswith("ok"):
        raise SystemExit(f"{slug}: {run['status']}, so there is nothing to write for this stock")
    cfg, tech, tk = load_json(folder / "watch_config.json"), folder / "technicals", run["ticker"]
    worked = lambda step, path: read_json(path) if run["steps"].get(step) == 0 else None  # noqa: E731
    t = load_json(tech / f"{safe(tk)}_technicals_latest.json")
    cdr = worked("cdr", tech / f"{safe(run['cdr'])}_technicals_latest.json") if run.get("cdr") else None
    price, when = t["last"]["close"], to_et(dt.datetime.fromisoformat(t["generated_at"]))
    levels = worked("levels", tech / f"{safe(tk)}_entry_levels_latest.json")
    dip = None
    if levels:
        rows = levels["levels"]
        row = next((r for r in rows if r["is_user_condition"]), None) or next((r for r in rows if r["k_sigma"] == DEFAULT_DIP), None)
        if row:
            past = row["history"][DIP_WINDOW]
            dip = {"k": row["k_sigma"], "usd": row["be_level"], "cad": row["cdr_level"], "depth": row["depth_pct"],
                   "reached": past["fill_pct"], "cost": past["avg_cost_vs_close_pct"]}
    level = worked("price_level", tech / f"{safe(tk)}_price_level_latest.json")
    report = folder / "quarterly" / f"{level['quarter_end']}.md" if level and level.get("quarter_end") else None
    state = worked("conditions", tech / "conditions_state.json")
    ratio = shared_ratio({x["d"]: x["c"] for x in t["chart"]}, {x["d"]: x["c"] for x in cdr["chart"]}) if cdr else None
    return {
        "slug": slug, "folder": folder, "run": run, "run_id": t["generated_at"], "when": when, "name": cfg["name"], "ticker": tk,
        "date": t["last_bar_date"], "partial": bool(t.get("last_bar_is_partial")), "price": price,
        "chg": None if t["last"].get("chg_pct") is None else t["last"]["chg_pct"] / 100,
        "cdr": {"price": cdr["last"]["close"], "date": cdr["last_bar_date"], "ratio": ratio} if cdr else None,
        "level": level, "dip": dip, "conditions": state,
        "bench": [(b.strip(), bench_change(b.strip(), data_dir, [x["d"] for x in t["chart"][-2:]])) for b in cfg.get("benchmarks", "SPY,QQQ").split(",") if b.strip()],
        "report": f"../quarterly/{report.name}" if report and report.exists() else None,
        "thesis": load_thesis(folder),
    }


# ---------------------------------------------------------------- notes

def check_text(item: dict, where: str, keys=("en", "zh"), limit: int = TEXT_MAX) -> None:
    for k in keys:
        v = item.get(k)
        if not isinstance(v, str) or not v.strip():
            raise ValueError(f"{where}: {k} is missing")
        if "\n" in v or len(v) > limit:
            raise ValueError(f"{where}: {k} must be one line of at most {limit} characters")
        if k.endswith("zh") and not re.search(r"[\u4e00-\u9fff]", v):
            raise ValueError(f"{where}: {k} must be in Chinese")


def check_sentence(item: dict, where: str) -> None:
    for lang, ends in (("en", ".!?"), ("zh", "。！？")):
        if item[lang].strip()[-1] not in ends:
            raise ValueError(f"{where}: {lang} must end with a full stop")


def check_url(url, where: str, name: str = "url") -> None:
    if not isinstance(url, str) or not re.fullmatch(r"https://[^\s<>\"]+", url):
        raise ValueError(f"{where}: {name} must be an https address")


def check_source(item: dict, where: str) -> None:
    check_url(item.get("url"), where)
    if not isinstance(item.get("source"), str) or not re.fullmatch(r"[^\[\]\n]{1,60}", item["source"]):
        raise ValueError(f"{where}: source must be the publisher's name")


def to_day(value) -> dt.date | None:
    """The day written as YYYY-MM-DD, or None. fromisoformat alone would also take 20261228."""
    try:
        return dt.date.fromisoformat(value) if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value) else None
    except (TypeError, ValueError):
        return None


def past_day(value, where: str, today: str) -> dt.date:
    day = to_day(value)
    if not day:
        raise ValueError(f"{where} must be a day, YYYY-MM-DD")
    if value > today:
        raise ValueError(f"{where}: {value} is in the future")
    return day


def check_day(value, where: str, today: dt.date) -> None:
    """News needs the day the event happened. An old event in a new article would otherwise read as today's news."""
    day = to_day(value)
    if not day:
        raise ValueError(f"{where}: date must be the day of the event, YYYY-MM-DD")
    if day > today:
        raise ValueError(f"{where}: {value} is in the future")
    if (today - day).days > NEWS_MAX_AGE:
        raise ValueError(f"{where}: the event is from {value}, more than {NEWS_MAX_AGE} days ago. Leave it out, or describe "
                         "and date what is new about it")


def check_notes(notes, thesis: dict | None, today: dt.date) -> dict:
    """The model's notes, or a ValueError that says which entry is wrong."""
    if not isinstance(notes, dict):
        raise ValueError("the notes must be a JSON object with \"news\" and \"thesis\"")
    unknown = set(notes) - {"news", "thesis", "news_unavailable"}
    if unknown or not isinstance(notes.get("news"), list) or not isinstance(notes.get("thesis", []), list):
        raise ValueError("the notes need \"news\" (a list) and may have \"thesis\" (a list) and \"news_unavailable\""
                         + (f"; unknown: {', '.join(sorted(unknown))}" if unknown else ""))
    if len(notes["news"]) > MAX_NEWS:
        raise ValueError(f"at most {MAX_NEWS} news items, got {len(notes['news'])}; keep the most important")
    points = {int(p["id"]): p for p in (thesis or {}).get("points", [])}
    seen = set()
    for kind in ("news", "thesis"):
        for i, item in enumerate(notes.get(kind, []), 1):
            where = f"{kind} {i}"
            if not isinstance(item, dict):
                raise ValueError(f"{where}: must be an object")
            if item.get("effect") not in EFFECTS:
                raise ValueError(f"{where}: effect must be one of {', '.join(EFFECTS)}")
            check_text(item, where)
            if kind == "thesis":
                if item.get("id") not in points or item["id"] in seen:
                    raise ValueError(f"{where}: id must be one of the points in thesis.json ({', '.join(map(str, points)) or 'none'}), each once")
                if item.get("date") not in {n["date"] for n in notes["news"]}:
                    raise ValueError(f"{where}: date must be the date of the news item that touches this point")
                seen.add(item["id"])
                continue
            check_day(item.get("date"), where, today)
            check_source(item, where)
            if item.get("material"):
                check_text(item, where, ("push_zh",), PUSH_ZH_MAX)
    return notes


def read_notes(path: Path, thesis: dict | None, today: dt.date) -> dict:
    if not path.exists():
        raise SystemExit(f"{path.as_posix()} is missing; write the notes first (see the top of tools/snapshot.py)")
    try:
        return check_notes(json.loads(path.read_text(encoding="utf-8")), thesis, today)
    except ValueError as exc:  # includes JSON errors
        raise SystemExit(f"{path.as_posix()} was not accepted, nothing was written: {exc}") from exc


# --------------------------------------------------------------- layout

def check_names(level: dict, status: str, T: dict, now_only: bool = False) -> list[str]:
    """now_only leaves out a check that only the quarter a year ago triggered."""
    return [T["checks"].get(c["short"], c["short"]) for c in level.get("checks") or [] if c["status"] == status and not (now_only and c.get("year_ago_only"))]


def risen_less(d: dict, T: dict) -> str | None:
    """A low verdict sounds like a fall. If the price is up on the year, the verdict comes from revenue that grew faster."""
    level = d["level"]
    if not level or level["band"] != "low":
        return None
    price, sales = level.get("price_1y"), level.get("sales_1y")
    return T["risen_less"].format(signed(price), signed(sales)) if price is not None and sales is not None and 0 <= price < sales else None


def stretch(d: dict, T: dict) -> str | None:
    """"Normal" passes for a fair price. When the price needs far more growth than there is, that stands right below the verdict."""
    level = d["level"]
    if not level or level["band"] not in ("low", "normal") or level.get("implied_growth") is None or level.get("latest_growth") is None:
        return None
    best = max(level["latest_growth"], level.get("growth_without_one_offs") or level["latest_growth"])
    return T["stretch"].format(g=round(100 * level["implied_growth"]), n=YEARS, x=signed(level["latest_growth"])) if level["implied_growth"] - best >= STRETCH else None


def condition_names(d: dict, ids: list[str], lang: str, dated: bool = False) -> list[str]:
    """Short names; dated adds the session that met the condition, which for most is the one before today's."""
    out = []
    for i in ids:
        n = d["conditions"]["names"][i]
        name = n["short_zh" if lang == "zh" else "short"]
        out.append(TEXT[lang]["met_live" if n["live"] else "met_on"].format(name=name, day=n["session"][5:]) if dated and n["session"] else name)
    return out


def would_be_met(d: dict) -> list[str]:
    """Conditions that aren't met on the last completed close but would be if the market closed at today's price."""
    state = d["conditions"]
    return [i for i, on in state["met"].items() if not on and state["names"][i].get("if_closed_now")] if state else []


def verdict(d: dict) -> tuple[str | None, list[str]]:
    """The band and its marks (keys of TEXT)."""
    level = d["level"]
    if not level or level["band"] is None:
        return None, []
    return level["band"], [m for m in ("low_confidence", "near_edge") if level[m]]


def doubt(d: dict, T: dict) -> str | None:
    """Why the verdict is marked "low confidence"."""
    level = d["level"]
    if not level or level["band"] is None or not level["low_confidence"]:
        return None
    if len(set(level["bands"].values())) == 1:
        return T["why_gap"].format(level["purchase_gap"])
    return T["why_short" if None in level["bands"].values() else "why_split"]


PROFIT_CHECK = SHORT["Does the profit come from the main business?"]


def cheap_reasons(d: dict, T: dict) -> list[str]:
    """Why a low price may be deserved: shrinking revenue, or checks that need a closer look."""
    level = d["level"]
    if not level or level["band"] != "low":
        return []
    out = []
    if level.get("latest_growth") is not None and level["latest_growth"] < 0:
        out.append(T["cheap_revenue"].format(signed(level["latest_growth"])))
    closer = check_names(level, LOOK, T, now_only=True)
    if closer:
        out.append(T["cheap_checks"].format(T["join"].join(closer)))
        once = level.get("one_offs") or 0
        if once and T["checks"].get(PROFIT_CHECK, PROFIT_CHECK) in closer:      # "look closer at the profit" alone sounds like a weak main business
            amount = f"{abs(once) / 1e9:.1f}B" if abs(once) >= 1e9 else f"{abs(once) / 1e6:.0f}M"
            out.append(T["cheap_one_offs"].format(T["one_offs_did"][once > 0], amount))
    return out


def growth_start(start: str | None, T: dict) -> str:
    """The revenue that the needed growth is counted from. Growth up to there is in the price's sum already, so a reader who
    doesn't know the start takes one strong quarter for far more than is needed. Data saved before 2027 doesn't have it."""
    if not start:
        return ""
    year = re.search(r"\b20\d\d\b", start)
    return T["from_guidance"].format(year[0]) if year else T["from_quarters"]


def own_growth_text(growth: float, own: dict | None, T: dict) -> str:
    """How much of the latest growth is the company's own, from the best figure there is. Bought growth doesn't show how
    fast the company itself can grow, so it never stands next to the growth that the price needs without a word."""
    if own is None:
        return T["own_unchecked"]
    if own.get("missing"):
        return T["own_missing"]
    if own.get("minor"):
        return T["own_small" if own.get("small") else "own_minor"]
    if not own["any"]:
        return T["own_none" if round(100 * growth) > 0 else "own_flat"]
    t = own["together"]
    if t and t["reported"] is not None:
        return T["own_together"].format(names=T["and"].join(t["names"]), month=t["year_end"][:7], reported=signed(t["reported"]), rate=signed(t["rate"]))
    if own["open"] and math.ceil(100 * own["own"]) >= round(100 * growth):          # a limit no lower than the growth itself says nothing
        return T["own_unknown"]
    if not own["open"]:
        return T["own_about"].format(signed(own["own"]))
    if math.ceil(100 * own["own"]) < 0:
        return T["own_falling"].format(f"{math.floor(-100 * own['own'])}%")
    return T["own_most"].format(signed(math.ceil(100 * own["own"]) / 100))


def data_rows(d: dict, before: dict | None, lang: str) -> list[tuple[str, str, str]]:
    T, level, rows = TEXT[lang], d["level"], []
    ratio = d["cdr"]["ratio"] if d["cdr"] else None
    in_cad = lambda v: T["cad"].format(cad(v)) if v is not None else ""  # noqa: E731
    missing = T["missing"]

    if not level:
        rows += [(q, *missing) for q in (T["q_ps"], T["q_limits"], T["q_growth"], T["q_range"])]
    else:
        pct = level["pct"]
        ps = T["na"] if level["ps"] is None else T["ps"].format(ps=f"{level['ps']:.1f}")
        if pct["2y"] is None:
            means = T["problem"][level["problem"]]
        else:
            cheaper = pct["2y"] < 0.5
            say = lambda v: day_share(1 - v if cheaper else v)  # noqa: E731
            other = {w: T["short_history"] if pct[w] is None else f"{say(pct[w])}%" for w in ("1y", "3y")}
            split = T["split"] if len({b for b in level["bands"].values() if b}) > 1 else ""
            means = T["ps_means"].format(y2=T["cheaper" if cheaper else "dearer"].format(say(pct["2y"])), y1=other["1y"], y3=other["3y"], split=split)
        if level.get("sec_date") and level["sec_date"] != level["date"]:
            means += T["sec_date"].format(level["sec_date"])
        rows.append((T["q_ps"], ps, means))
        if level["low_below"] is None:
            rows.append((T["q_limits"], T["na"], T["problem"][level["problem"]]))
        else:
            low, high = (usd(v, 0) + in_cad(v * ratio if ratio else None) for v in (level["low_below"], level["high_above"]))
            rows.append((T["q_limits"], T["limits"].format(low=low, high=high), T["limits_means"]))
        g, means = level["implied_growth"], T["growth_na"]
        if g is not None:
            m0, m1, same = level["growth_inputs"]["fcf_margin_now"], level["growth_inputs"]["fcf_margin"], level["implied_growth_same_margin"]
            means = growth_start(level["growth_inputs"].get("start"), T)
            means += T["growth_if"].format(m0=f"{100 * m0:.0f}", m1=f"{100 * m1:.0f}", same="" if same is None or f"{same:.2f}" == f"{g:.2f}"
                                           else T["growth_same"].format(m0=f"{100 * m0:.0f}", g=f"{100 * same:.0f}"))
        rows.append((T["q_growth"], T["na"] if g is None else T["growth"].format(g=f"{100 * g:.0f}", n=YEARS), means))
        if level.get("latest_growth") is not None:
            rows.append((T["q_own"], T["own"].format(signed(level["latest_growth"])), own_growth_text(level["latest_growth"], level.get("own_growth"), T) + (T["own_without"].format(signed(level["growth_without_one_offs"])) if level.get("growth_without_one_offs") is not None else "")))
        r = level["range_52w"]
        rows.append((T["q_range"], T["na"] if r["pos"] is None else f"{100 * r['pos']:.0f}%",
                     T["range_means"].format(low=usd(r["low"]), high=usd(r["high"]))))

    dip = d["dip"]
    rows.append((T["q_dip"].format(f"{dip['k'] if dip else DEFAULT_DIP:g}"),
                 *((T["dip"].format(level=usd(dip["usd"]) + in_cad(dip["cad"]), depth=f"{dip['depth']:.1f}"),
                    T["dip_means"].format(n=DIP_WINDOW, p=f"{dip['reached']:.0f}", cost=f"{abs(dip['cost']):.1f}",
                                          side=T["more" if dip["cost"] >= 0 else "less"])) if dip else missing)))

    state = d["conditions"]
    if not state:
        rows.append((T["q_conditions"], *missing))
    else:
        met = [i for i, on in state["met"].items() if on]
        data = T["conditions"].format(met=len(met), total=len(state["met"]))
        if met:
            data += T["names"].format(T["join"].join(condition_names(d, met, lang, dated=True)))
        named = [("cond_not", [i for i, on in state["met"].items() if not on])]
        if before and before.get("conditions") is not None:
            old = before["conditions"]
            named = [("cond_new", [i for i in met if not old.get(i)]), ("cond_gone", [i for i, on in state["met"].items() if not on and old.get(i)])] + named
        named.insert(0, ("cond_now", would_be_met(d)))
        parts = [T[key].format(T["join"].join(condition_names(d, ids, lang))) for key, ids in named if ids]
        rows.append((T["q_conditions"], data, T["cond_join"].join(parts)))
    rows.append((T["q_market"], T["join"].join(f"{sym} {T['not_available'] if chg is None else signed(chg, 1)}" for sym, chg in d["bench"]), ""))
    if lang == "zh":  # no space after a full-width bracket
        rows = [tuple(cell.replace("） ", "）") for cell in row) for row in rows]
    return rows


def thesis_lines(d: dict, notes: dict, matters: list[dict], settled: dict[str, str], lang: str) -> list[str]:
    T, thesis = TEXT[lang], d["thesis"]
    if not thesis:
        return []
    if thesis.get("broken"):
        return ["", T["thesis_broken"]]
    said = {n["id"]: n for n in notes.get("thesis", [])}
    out = ["", T["thesis"].format(draft="" if thesis.get("status") == "final" else T["draft"]), ""]
    for p in thesis["points"]:
        n = said.get(int(p["id"]))
        if not n or n["effect"] == "neutral":
            state = T["unsearched" if notes.get("news_unavailable") and not notes["news"] else "unchanged"]
        elif n["effect"] == "supports":
            state = T["point_supports"].format(date=n["date"], why=n[lang])
        else:
            state = T["point_against"].format(date=n["date"], why=n[lang], broken=p[f"broken_if_{lang}"])
        for key, rows in (("related", still_open(matters)), ("decided", [m for m in matters if m["id"] in settled])):
            titles = [m[f"title_{lang}"] for m in rows if int(p["id"]) in m["thesis"]]
            state += T[key].format(T["join"].join(titles)) if titles else ""
        out.append(T["point"].format(id=p["id"], text=p[lang], state=state))
    return out


def matter_lines(matters: tuple[list[dict], str | None], settled: dict[str, str], today: str, lang: str) -> list[str]:
    """What is still open, and for two weeks the outcome of what no longer is."""
    T, (rows, checked) = TEXT[lang], matters
    if not checked:
        return ["", T["matters_unchecked"]]
    link = lambda x: {"source": x["source"].strip(), "url": x["url"].replace(")", "%29")}  # noqa: E731
    lines = [T["settled"].format(date=m["ended"]["date"], title=m[f"title_{lang}"], text=m["ended"][lang].strip(), **link(m["ended"]))
             for m in rows if m["id"] in settled]
    lines += [T["matter"].format(also=T["also"].format(**link(m["also"])) if "also" in m else "", title=m[f"title_{lang}"], since=m["since"], text=m[lang].strip(), means=m[f"means_{lang}"].strip().rstrip(".。"),
                                 ends=m[f"ends_{lang}"].strip().rstrip(".。"), latest=m["latest"], **link(m)) for m in still_open(rows)]
    old = T["matters_old"] if too_old(dt.date.fromisoformat(checked), today) else ""
    return ["", T["matters" if still_open(rows) else "matters_none"].format(checked=checked, old=old)] + ([""] + lines if lines else [])


def render(d: dict, notes: dict, dates: tuple[list[dict], str | None], matters: tuple[list[dict], str | None], settled: dict[str, str],
           nothing_new: bool, before: dict | None, lang: str) -> list[str]:
    """One language of the snapshot. Both languages go through here, so they can't drift apart."""
    T = TEXT[lang]
    band, marks = verdict(d)
    marks_text = T["marks"].format(T["mark_join"].join(T[m] for m in marks)) if marks else ""
    when = T["open"].format(date=d["date"], time=f"{d['when']:%H:%M}") if d["partial"] else T["closed"].format(date=d["date"])
    line = {"when": when, "price": usd(d["price"]), "chg": signed(d["chg"], 1), "cdr": T["cdr_missing"]}
    if d["cdr"]:
        text = cad(d["cdr"]["price"])
        line["cdr"] = text if d["cdr"]["date"] == d["date"] else T["cdr_day"].format(cdr=text, date=d["cdr"]["date"])
    out = [T["title"].format(name=d["name"], ticker=d["ticker"], verdict=T["verdict"][band], marks=marks_text), "",
           T["price" if d["run"].get("cdr") else "price_no_cdr"].format(**line)]
    why, reasons = doubt(d, T), cheap_reasons(d, T)
    if why:
        out += ["", T["why"].format(why)]
    if risen_less(d, T):
        out += ["", risen_less(d, T)]
    if stretch(d, T):
        out += ["", stretch(d, T)]
    if reasons:
        out += ["", T["cheap"].format(T["cheap_join"].join(reasons))]

    out += ["", T["part1"], "", "| " + " | ".join(T["head"]) + " |", "|---|---|---|"]
    out += [f"| {q} | {data} | {means} |" for q, data, means in data_rows(d, before, lang)]
    out += ["", T["meaning"]]

    out += ["", T["part2"], "", T["news"], ""]
    if nothing_new:
        out += [T["nothing_new"], ""]
    out += [T["item"].format(effect=T["effect"][n["effect"]], date=n["date"], text=n[lang].strip(), source=n["source"].strip(), url=n["url"].replace(")", "%29"))
            for n in notes["news"]]
    if not notes["news"]:
        out.append(T["news_unavailable"] if notes.get("news_unavailable") else T["no_news"])
    elif notes.get("news_unavailable"):
        out += ["", T["news_unavailable"]]
    out += matter_lines(matters, settled, d["when"].date().isoformat(), lang)

    level = d["level"]
    if level and level.get("checks") and (level.get("own_growth") or {}).get("missing"):        # saved before there were eight checks
        out += ["", T["report_old"].format(end=level["quarter_end"], link=T["report_link"].format(d["report"]) if d["report"] else "")]
    elif level and level.get("checks"):
        closer, unchecked = (check_names(level, s, T) for s in (LOOK, NOT_CHECKED))
        silent = check_names({"checks": [c for c in level["checks"] if c.get("silent")]}, NOT_CHECKED, T)
        unchecked = [n for n in unchecked if n not in silent]
        names = (T["names"].format(T["join"].join(closer)) if closer else "") + \
            (T["report_unchecked"].format(T["join"].join(unchecked)) if unchecked else "") + (T["report_silent"].format(T["join"].join(silent)) if silent else "")
        out += ["", T["report" if closer else "report_clear"].format(end=level["quarter_end"], n=len(closer), total=len(level["checks"]), names=names,
                                       link=T["report_link"].format(d["report"]) if d["report"] else "")]
    elif not level or level["problem"] == "no company data":
        out += ["", T["report_missing"]]
    out += thesis_lines(d, notes, matters[0], settled, lang)
    dates, old = dates
    if dates:
        out += ["", T["dates"].format(T["dates_join"].join(
            T["date"].format(date=x["date"], text=x[lang], open="" if x.get("confirmed") else T["date_open"], url=x["source"].replace(")", "%29"))
            for x in dates), old=T["dates_old"].format(old) if old else "")]
    if before:
        change = T["same"] if before["band"] == band else T["moved"].format(T["band"][before["band"]], T["band"][band])
        then = f"{before['date']} {before['time']}" if before.get("time") else before["date"]
        out += ["", T["since"].format(date=then, verdict=change, chg=signed(d["price"] / price_then(before, d) - 1, 1))]
    else:
        out += ["", T["first"]]
    return out + ["", T["end"]]


# ----------------------------------------------------- state and messages

def save(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def story(url: str) -> str:
    """An address without tracking codes, to recognise the same article."""
    u = urllib.parse.urlsplit(url)
    query = urllib.parse.urlencode([(k, v) for k, v in urllib.parse.parse_qsl(u.query) if not k.lower().startswith("utm_")])
    return urllib.parse.urlunsplit((u.scheme, u.netloc.lower(), u.path.rstrip("/"), query, ""))


def alerts_state(d: dict) -> dict:
    """The stories that the owner has already seen and that can still be in the news. Each remembers its run, so that doing the same
    run's step twice gives the same message."""
    state = read_json(d["folder"] / "technicals" / "alerts_state.json") or {}
    first = (d["when"].date() - dt.timedelta(days=NEWS_MAX_AGE)).isoformat()
    return {"news": [n for n in state.get("news", []) if n["date"] >= first]}


def new_stories(d: dict, notes: dict, state: dict) -> list[dict]:
    """What no earlier run had. An event of last night is new this morning, so its date doesn't tell."""
    told = {n["url"] for n in state["news"] if n["run"] != d["run_id"]}
    return [n for n in notes["news"] if story(n["url"]) not in told]


def remember_news(d: dict, items: list[dict], state: dict) -> None:
    known = {n["url"] for n in state["news"]}
    for n in items:
        if story(n["url"]) not in known:
            state["news"].append({"url": story(n["url"]), "date": d["when"].date().isoformat(), "run": d["run_id"], "zh": n["zh"]})


def headline(d: dict, n: dict) -> str:
    """A material story for the phone. Next to today's price it would pass for today's news, so an older one gets its day."""
    text = n["push_zh"].strip()
    text = text if d["ticker"] in text else f"{d['ticker']} {text}"
    return text if n["date"] >= d["date"] else f"{n['date'][5:]} 的消息：{text}"


def rank_zh(p: float | None) -> str:
    """The rank for the e-mail, below RANKS, which says what is compared with what."""
    if p is None:
        return ""
    if p in (0, 1):
        return "两年里最贵" if p else "两年里最便宜"
    return f"比 {day_share(p)}% 的日子贵" if p >= 0.5 else f"比 {day_share(1 - p)}% 的日子便宜"


def price_then(before: dict, d: dict) -> float:
    """The last snapshot's price in today's shares: after a split since then, the old price is divided by it."""
    price = before["price"]
    for day, ratio in (d["level"] or {}).get("splits") or []:
        if before["date"] < day <= d["date"]:
            price /= ratio
    return price


def write_snapshot(d: dict, notes: dict, dates: tuple[list[dict], str | None], matters: tuple[list[dict], str | None],
                   out: Path) -> tuple[Path, str]:
    """Write the snapshot, remember it for the next comparison, and leave the stock's part of the phone message."""
    tech = d["folder"] / "technicals"
    saved = read_json(tech / "snapshot_state.json") or {}
    again = (saved.get("latest") or {}).get("run") == d["run_id"]       # the same run, written a second time
    before = saved.get("before") if again else saved.get("latest")
    today = d["when"].date().isoformat()
    settled = settled_lately(matters[0], before, today)
    gone = sorted({*(before or {}).get("open_matters", []), *(before or {}).get("settled", {})} - {m["id"] for m in matters[0]})
    if gone:
        raise ValueError(f"{(d['folder'] / 'open_matters.json').as_posix()}: {', '.join(gone)} was in the last snapshot and is missing now. "
                         "Put it back; when it has an outcome, add \"ended\" to it")
    snaps = d["folder"] / "snapshots"
    path = snaps / saved["latest"]["file"] if again else snapshot_path(snaps, d["when"])
    state = alerts_state(d)
    new = new_stories(d, notes, state)
    nothing_new = bool(notes["news"]) and not new and not notes.get("news_unavailable")
    lines = render(d, notes, dates, matters, settled, nothing_new, before, "en") + ["", "---", ""] + \
        render(d, notes, dates, matters, settled, nothing_new, before, "zh")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    band, marks = verdict(d)
    met = d["conditions"]["met"] if d["conditions"] else None
    on, old = [i for i, yes in (met or {}).items() if yes], (before or {}).get("conditions")
    just_met = [i for i in on if not old.get(i)] if old is not None else []
    moved = before and before["band"] and band and before["band"] != band
    save(tech / "snapshot_state.json", {"latest": {"run": d["run_id"], "file": path.name, "date": d["date"],
                                                   "time": f"{d['when']:%H:%M}" if d["partial"] else None, "price": d["price"],
                                                   "band": band, "conditions": met, "open_matters": [m["id"] for m in still_open(matters[0])], "settled": settled},
                                        "before": before})
    T = TEXT["zh"]
    marks = [T[m] for m in marks] + ([T["cheap_mark"]] if cheap_reasons(d, T) else [])
    save(out / "message.json", {
        "kind": "snapshot", "ticker": d["ticker"], "band": band,
        "verdict": T["band" if band else "verdict"][band] + (T["marks"].format(T["mark_join"].join(marks)) if marks else ""),
        "price": f"${d['price']:,.2f}", "chg": "" if d["chg"] is None else signed(d["chg"], 1),
        "rank": rank_zh(d["level"]["pct"]["2y"] if band else None),
        "moved": T["moved"].format(T["band"][before["band"]], T["band"][band]) if moved else "",
        "new": condition_names(d, just_met, "zh", dated=True), "conditions": condition_names(d, [i for i in on if i not in just_met], "zh", dated=True),
        "would": condition_names(d, would_be_met(d), "zh"),
        "news": [headline(d, n) for n in new if n.get("material")]})
    remember_news(d, notes["news"], state)
    save(tech / "alerts_state.json", state)
    return path, lines[0][2:]


SEP = " ｜ "
MEASURE = "和自己两年来比，相对营收："      # without it, "cheaper than on 85% of days" passes for a low share price


# What the phone message still has when it is too long, in the order in which it is tried: conditions that were met
# before, change on the day, price, new conditions. On a day when many new ones don't fit, the fall itself comes back.
ROOM = ((1, 1, 1, 1), (0, 1, 1, 1), (0, 1, 0, 1), (0, 0, 0, 1), (0, 1, 1, 0), (0, 1, 0, 0), (0, 0, 0, 0))
RANKS = "排名，和自己过去两年的每一天比："


def in_order(messages: list[dict]) -> list[dict]:
    return sorted(messages, key=lambda m: 0 if m.get("band") == "low" else 1 if m.get("band") else 2)


def compose(messages: list[dict], limit: int = NOTIFY_MAX) -> str | None:
    """One line for all stocks, a low verdict first, and last what has no verdict. When it is too long, it drops the news first,
    then what ROOM says. The verdicts stay, and so does a change of verdict. Left-out conditions are never passed over in silence: a day without a word
    about them reads as a day on which none was met."""
    if not messages:
        return None
    messages = in_order(messages)
    measure = MEASURE if messages[0].get("band") else ""
    news = [n for m in messages for n in m.get("news", [])]

    def line(stories: int, room: tuple, hint: bool) -> str:
        before, chg, price, new = room
        parts, left_out = [], False
        for m in messages:
            if m["kind"] == "problem":
                parts.append(f"{m['ticker']} {m['text']}")
                continue
            head = " ".join(x for x in (m["ticker"], m["verdict"], m["price"] if price else "", m["chg"] if chg else "") if x)
            head = head.replace("） ", "）")
            tail = [m["moved"]] if m["moved"] else []
            for shown, words, names in ((new, "刚满足条件：", m["new"]), (before, "满足条件：", m["conditions"]), (before, "按现价收盘会满足：", m["would"])):
                if names and shown:
                    tail.append(words + "、".join(names))
                left_out = left_out or bool(names) and not shown
            parts.append("，".join([head] + tail))
        parts += news[:stories]
        if left_out:
            parts.append("还有条件满足，见快照")
        if hint and stories < len(news):
            parts.append(f"另有 {len(news) - stories} 条新闻，见快照")
        return measure + SEP.join(parts)
    tries = [line(n, room, hint) for room in ROOM for n in range(len(news), -1, -1) for hint in (True, False)]
    return next((t for t in tries if len(t) <= limit), tries[-1][:limit - 1] + "…")


def notification(messages: list[dict]) -> str | None:
    """The phone message, and after an empty line each stock's rank. The same text goes out as an e-mail: the phone cuts it after
    about NOTIFY_MAX characters, which is before the ranks, and the e-mail shows all of it."""
    text = compose(messages)
    ranks = [f"{m['ticker']} {m['rank']}" for m in in_order(messages) if m.get("rank")]
    return "\n".join([text, "", RANKS] + ranks) if text and ranks else text


def collect(slugs: list[str], out_root: Path) -> list[dict]:
    """This run's messages, in watchlist order. A stock without a snapshot is named, except when the market is closed."""
    out = []
    for slug in slugs:
        run, message = read_json(out_root / slug / "run.json"), read_json(out_root / slug / "message.json")
        if not run or run["status"] == "market closed today":
            continue
        if message:
            out.append(message)
        else:
            text = "这次没取到股价，没有快照" if run["status"] == "data failed" else "这次的快照没写成"
            if run.get("missing_close"):
                text = f"雅虎缺 {run['missing_close'][5:]} 的收盘价，这次没有快照"
            out.append({"kind": "problem", "ticker": run["ticker"], "text": text})
    return out


# ------------------------------------------------------------------ main

def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    what = ap.add_mutually_exclusive_group(required=True)
    what.add_argument("--write", metavar="SLUG", help="write one stock's snapshot")
    what.add_argument("--notify", action="store_true", help="print the phone message for this run, with the ranks for the e-mail below it")
    ap.add_argument("--out", default="/tmp/watch", help="the folder given to tools/run_watch.py")
    ap.add_argument("--notes", default=None, help="default: <out>/<slug>/notes.json")
    ap.add_argument("--research-dir", default="research")
    ap.add_argument("--data-dir", default="data/yahoo")
    ap.add_argument("--watchlist", default="watchlist.json")
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    out_root = Path(a.out)
    if a.notify:
        slugs = enabled_stocks(json.loads(Path(a.watchlist).read_text(encoding="utf-8")))
        print(notification(collect(slugs, out_root)) or "NOTHING TO SEND")
        return

    slug = a.write
    d = gather(slug, Path(a.research_dir), out_root, a.data_dir)
    notes = read_notes(Path(a.notes) if a.notes else out_root / slug / "notes.json", d["thesis"], d["when"].date())
    try:
        today = d["when"].date().isoformat()
        path, title = write_snapshot(d, notes, load_dates(d["folder"], today), load_matters(d["folder"], today, d["thesis"]), out_root / slug)
    except ValueError as exc:
        raise SystemExit(f"nothing was written: {exc}") from exc
    print(f"Wrote {path.as_posix()}\n{title}")


if __name__ == "__main__":
    main()
