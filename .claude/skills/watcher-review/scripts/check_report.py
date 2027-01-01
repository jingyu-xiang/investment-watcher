#!/usr/bin/env python3
"""Second opinion on a snapshot: work its numbers out again from the raw data and compare.

It imports nothing from tools/ on purpose. A mistake shared by the tool and its check
would otherwise pass. Prices come from Yahoo's daily bars; company figures come from the
SEC's tagged data, using only what had been filed before the snapshot's day, and with
four-quarter totals built another way (full year + this year so far - last year so far).

Every line of output is one of
  OK           the report agrees with the recomputed value
  WRONG        it doesn't, or something that must be there is missing
  STALE        newer data existed when the report was written, or it says so itself
  ODD          looks off; a person or model has to judge it
  NOT CHECKED  and why
The exit code is 1 if anything is WRONG.

From the repository root:
  python3 -I .claude/skills/watcher-review/scripts/check_report.py research/bloom-energy/snapshots/2026-12-29_1531.md
--message FILE also checks the phone message sent with it.
"""
from __future__ import annotations

import argparse
import bisect
import datetime as dt
import gzip
import json
import math
import re
import statistics as st
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

BROWSER = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
SCRIPT = "investment-watcher/1.0 (personal research script)"
REVENUE = ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet")     # total revenue first
DILUTED = ("WeightedAverageNumberOfDilutedSharesOutstanding", "WeightedAverageNumberOfShareOutstandingBasicAndDiluted")
SHARES = ("WeightedAverageNumberOfSharesOutstandingBasic", "WeightedAverageNumberOfShareOutstandingBasicAndDiluted")
CASH_FLOW = ("NetCashProvidedByUsedInOperatingActivities",)
CAPEX = ("PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets")
WORDS = {"on the low side": "low", "normal": "normal", "on the high side": "high", "not enough data": None}
WORDS_ZH = {"偏低": "low", "正常": "normal", "偏高": "high", "数据不足": None}
ADVICE = (r"\b(buy now|sell now|should (buy|sell)|(good|bad) time to (buy|sell)|we recommend)\b"
          r"|建议(买入|卖出|持有)|应该(买|卖)|可以(买入|入手)|抄底|目标价")

results: list[tuple[str, str, str]] = []


def say(status: str, what: str, detail: str = "") -> None:
    results.append((status, what, detail))


def compare(what: str, printed: float | None, found: float | None, tolerance: float, unit: str = "") -> None:
    if printed is None:
        say("WRONG", what, "not found in the report")
    elif found is None:
        say("NOT CHECKED", what, f"report says {printed:g}{unit}; couldn't be recomputed")
    else:
        say("OK" if abs(printed - found) <= tolerance else "WRONG", what, f"report {printed:g}{unit}, recomputed {found:.4g}{unit}")


# ---------------------------------------------------------------- raw data

def get(url: str, agent: str = BROWSER) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": agent, "Accept-Encoding": "gzip"})
    with urllib.request.urlopen(req, timeout=60) as r:
        body = r.read()
        return json.loads(gzip.decompress(body) if r.headers.get("Content-Encoding") == "gzip" else body)


def day(s: str) -> dt.date:
    return dt.date.fromisoformat(s)


def prices(symbol: str) -> tuple[list[dict], list[tuple[str, float]]]:
    """(daily bars, splits) for the whole history."""
    j = get(f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?period1=0&period2={int(time.time()) + 86400}"
            "&interval=1d&events=split")["chart"]["result"][0]
    local = lambda t: dt.datetime.fromtimestamp(t + j["meta"]["gmtoffset"], dt.timezone.utc).date().isoformat()  # noqa: E731
    q = j["indicators"]["quote"][0]
    rows = {}
    for i in range(max(0, len(j["timestamp"]) - 10), len(j["timestamp"]) - 1):      # an older one: a chart of that day alone has it
        if q["close"][i] is None and q["low"][i] is not None:
            alone = get(f"https://query1.finance.yahoo.com/v8/finance/chart/{symbol}?period1={j['timestamp'][i] - 3600}&period2={j['timestamp'][i] + 3600 * 8}&interval=1d")
            q["close"][i] = alone["chart"]["result"][0]["indicators"]["quote"][0]["close"][0]
    final = j["meta"].get("regularMarketTime")
    if final and q["low"] and q["close"][-1] is None and q["low"][-1] is not None and local(final) == local(j["timestamp"][-1]):
        q["close"][-1] = j["meta"]["regularMarketPrice"]        # Yahoo sometimes has the newest close only here
    for i, t in enumerate(j["timestamp"]):
        if q["close"][i] is not None and q["low"][i] is not None:
            rows[local(t)] = {"d": local(t), "o": q["open"][i], "c": q["close"][i], "l": q["low"][i], "h": q["high"][i]}
    dates = [day(d) for d in sorted(rows)][-30:]
    if st.median((b - a).days for a, b in zip(dates, dates[1:])) > 2:
        raise ValueError(f"{symbol}: Yahoo didn't return daily bars")
    splits = [(local(s["date"]), s["numerator"] / s["denominator"]) for s in (j.get("events", {}).get("splits") or {}).values()]
    return [rows[d] for d in sorted(rows)], sorted(splits)


def periods(facts: dict, tags: tuple[str, ...], unit: str = "USD") -> list[dict]:
    """Every tagged amount for a period: start, end, days, value, filed, and the tag's place in the list."""
    out = []
    for rank, tag in enumerate(tags):
        for x in facts["facts"]["us-gaap"].get(tag, {}).get("units", {}).get(unit, []):
            if "start" in x:
                out.append({"s": x["start"], "e": x["end"], "n": (day(x["end"]) - day(x["start"])).days, "v": x["val"], "f": x["filed"], "r": rank})
    return out


def pick(rows: list[dict]) -> float | None:
    """The preferred tag, and of that the latest filing."""
    return max(rows, key=lambda x: (-x["r"], x["f"]))["v"] if rows else None


def four_quarters(rows: list[dict], filed_by: str) -> tuple[str, float] | None:
    """(quarter end, total of the four quarters up to it), from what was filed by a day. One tag at a time, so that
    different kinds of revenue are never mixed; the newest quarter wins, then the preferred tag. Only if no single tag
    reaches the newest quarter are they joined: a company can change the tag from one report to the next."""
    totals = [(t[0], -tag, t[1]) for tag in {x["r"] for x in rows} if (t := one_tag([x for x in rows if x["r"] == tag], filed_by))]
    best = max(totals, default=None)
    newest = max((x["e"] for x in rows if x["f"] <= filed_by), default="")
    joined = one_tag(rows, filed_by) if len({x["r"] for x in rows}) > 1 and (not best or best[0] < newest) else None
    if joined and (not best or joined[0] > best[0]):
        say("ODD", "revenue over four quarters", f"no single tag reaches {joined[0]} in what was filed by {filed_by}; joined from several ({joined[1] / 1e6:,.0f}M): are they the same kind of revenue?")
        return joined
    return (best[0], best[2]) if best else None


def one_tag(rows: list[dict], filed_by: str) -> tuple[str, float] | None:
    known = [x for x in rows if x["f"] <= filed_by]
    if not known:
        return None
    end = max(x["e"] for x in known)
    longest = max(x["n"] for x in known if x["e"] == end)
    so_far = [x for x in known if x["e"] == end and x["n"] >= longest - 7]
    if longest >= 350:
        return end, pick(so_far)
    start = min(day(x["s"]) for x in so_far)
    year = [x for x in known if x["n"] >= 350 and 0 <= (start - day(x["e"])).days <= 7]
    before = [x for x in known if abs(x["n"] - longest) <= 10 and 350 <= (day(end) - day(x["e"])).days <= 380]
    if not year or not before:
        return None
    return end, pick(year) + pick(so_far) - pick(before)


def one_quarter(rows: list[dict], end: str) -> float | None:
    """Revenue of the single quarter ending on a day."""
    here = [x for x in rows if x["e"] == end]
    single = pick([x for x in here if 75 <= x["n"] <= 105])
    if single is not None or not here:
        return single
    whole = [x for x in here if x["n"] >= 350]
    rest = [x for x in rows if whole and x["s"] == whole[0]["s"] and 250 <= x["n"] <= 290]
    return pick(whole) - pick(rest) if whole and rest else None


def average_shares(rows: list[dict], end: str, filed_by: str, oldest: int = 200) -> tuple[float, str] | None:
    known = [x for x in rows if x["f"] <= filed_by and 0 <= (day(end) - day(x["e"])).days <= oldest and x["v"]]
    use = [x for x in known if 75 <= x["n"] <= 105] or [x for x in known if 75 <= x["n"] <= 380]
    if not use:
        return None
    best = max(use, key=lambda x: (x["e"], x["f"]))
    return best["v"], best["f"]


# --------------------------------------------------------------- recomputing

class Stock:
    """One stock as it looked at the moment of the snapshot."""

    def __init__(self, bars, splits, facts, today: str, price: float, is_open: bool, diluted: bool = False):
        self.before = [b for b in bars if b["d"] < today]
        self.bar = next((b for b in bars if b["d"] == today), None)
        self.price, self.today, self.open = price, today, is_open
        self.late_split = any(d > today for d, _ in splits)
        self.done = self.before if is_open or not self.bar else self.before + [self.bar]    # completed sessions
        self.closes = [b["c"] for b in self.before] + [price]
        revenue = periods(facts, REVENUE)
        shares = periods(facts, DILUTED if diluted else SHARES, "shares")
        cover = {x["filed"]: x["val"] for x in facts["facts"].get("dei", {}).get("EntityCommonStockSharesOutstanding", {})
                 .get("units", {}).get("shares", [])}
        cover = {} if diluted else cover                                     # the settings say that it has shares nobody has earned
        if diluted:         # in a loss the diluted average is the plain one: take the last quarter that had a profit, for up to 400 days
            plain = {(x["s"], x["e"], x["v"]) for x in periods(facts, SHARES[:1], "shares")}
            profit = [x for x in shares if (x["s"], x["e"], x["v"]) not in plain]
        sheet = [] if diluted else facts["facts"]["us-gaap"].get("CommonStockSharesOutstanding", {}).get("units", {}).get("shares", [])
        # Two sources for the share count: the reports' covers (missing with two share classes) and the averages. Where
        # they are far apart, one of them is wrong or the company issued many shares.
        self.odd_shares, self.covers = [], 0
        known: list[tuple[str, str, float, float]] = []        # (filed, quarter end, sales per share, shares)
        for filed in sorted({x["f"] for x in revenue}):
            total = four_quarters(revenue, filed)
            count = average_shares(profit, total[0], filed, 400) if total and diluted else None
            count = count or (average_shares(shares, total[0], filed) if total else None)
            if total and not count and not cover.get(filed):         # neither an average nor a cover: the balance sheet
                held = [x for x in sheet if x["filed"] <= filed and 0 <= (day(total[0]) - day(x["end"])).days <= 200]
                count = max(((x["end"], x["filed"], x["val"]) for x in held), default=None)
                count = (count[2], count[1]) if count else None
            adjusted = count[0] * math.prod(r for d, r in splits if d > count[1]) if count else None
            if total and cover.get(filed):
                self.covers += 1
                on_cover = cover[filed] * math.prod(r for d, r in splits if d > filed)
                if adjusted and abs(on_cover / adjusted - 1) > 0.12:
                    self.odd_shares.append(f"{filed}: average {adjusted / 1e6:.0f}M, cover {on_cover / 1e6:.0f}M")
                adjusted = on_cover if not adjusted or 0.7 < on_cover / adjusted < 1.4 else adjusted
            if adjusted and total[1] > 0:
                known.append((filed, total[0], total[1] / adjusted, adjusted))
        self.ps, newest, i = [], None, 0
        for d, c in zip([b["d"] for b in self.before] + [today], self.closes):
            while i < len(known) and known[i][0] < d:
                newest = known[i] if newest is None or known[i][1] >= newest[1] else newest
                i += 1
            self.ps.append(c / newest[2] if newest and (day(d) - day(newest[1])).days <= 200 else None)
        self.per_share, self.quarter = (newest[2], newest[1]) if newest else (None, None)
        self.shares = newest[3] if newest else None

    def if_closed_now(self) -> "Stock":
        other = object.__new__(Stock)
        now = {"d": self.today, "c": self.price, "l": min(self.price, self.bar["l"]) if self.bar else self.price}
        other.__dict__.update(self.__dict__, done=self.before + [now], open=False)
        return other

    def window(self, i: int, n: int) -> list[float]:
        return sorted(v for v in self.ps[max(0, i - n):i] if v is not None)

    def rank(self, i: int, n: int) -> float | None:
        w = self.window(i, n)
        return None if self.ps[i] is None or len(w) < 200 else bisect.bisect_left(w, self.ps[i]) / len(w)


def band(r: float | None) -> str | None:
    return None if r is None else "low" if r <= 1 / 3 else "high" if r >= 2 / 3 else "normal"


def sigma(closes: list[float]) -> float:
    return st.stdev(b / a - 1 for a, b in zip(closes[-253:], closes[-252:]))


def rsi(closes: list[float]) -> float:
    up = down = 0.0
    moves = [b - a for a, b in zip(closes, closes[1:])]
    up, down = (sum(max(s * m, 0) for m in moves[:14]) / 14 for s in (1, -1))
    for m in moves[14:]:
        up, down = (13 * up + max(m, 0)) / 14, (13 * down + max(-m, 0)) / 14
    return 100 * up / (up + down) if up + down else 50.0


def dip_history(done: list[dict], k: float) -> tuple[float, float] | None:
    """(% of past days after which the dip came within 20 days, average % paid above the close by waiting for it).
    A gap below the level is bought at the open; if the dip never comes, at the close of the 20th day."""
    closes, hits, cost = [b["c"] for b in done], [], []
    for t in range(252, len(done) - 20):
        level = closes[t] * (1 - k * sigma(closes[:t + 1]))
        paid = next((min(b["o"], level) for b in done[t + 1:t + 21] if b["l"] <= level), None)
        hits.append(paid is not None)
        cost.append((closes[t + 20] if paid is None else paid) / closes[t] - 1)
    return (100 * st.fmean(hits), 100 * st.fmean(cost)) if hits else None


def condition_met(c: dict, s: Stock) -> bool | None:
    closes = [b["c"] for b in s.done]
    if c["type"] == "rsi_below":
        return rsi(closes) < c["value"]
    if c["type"] == "day_change_at_or_below":
        return 100 * (closes[-1] / closes[-2] - 1) <= c["value"]
    if c["type"] in ("close_above_sma", "close_crosses_above_sma"):
        above = [closes[i] > st.fmean(closes[i - c["sma"] + 1:i + 1 or None]) for i in (-1, -2)]
        return above[0] and (c["type"] == "close_above_sma" or not above[1])
    if c["type"] == "dip_below_prev_close":
        before = [b["c"] for b in s.before]
        level = before[-1] * (1 - c["k"] * sigma(before))
        if s.bar is None or s.price <= level:
            return s.price <= level
        return None if s.open and s.bar["l"] <= level else s.bar["l"] <= level     # the day's low may have come later
    return None


def growth_that_fits(value: float, revenue: float, margin: float, target: float, rate: float) -> float | None:
    """Yearly growth for 10 years, then 3%, at which the discounted cash flows add up to `value`."""
    def worth(g):
        flows = [revenue * (1 + g) ** y * (margin + (target - margin) * min(y / 5, 1)) for y in range(1, 11)]
        return sum(f / (1 + rate) ** y for y, f in enumerate(flows, 1)) + flows[-1] * 1.03 / (rate - 0.03) / (1 + rate) ** 10
    lo, hi = -0.5, 2.0
    if not worth(lo) <= value <= worth(hi):
        return None
    for _ in range(80):
        mid = (lo + hi) / 2
        lo, hi = (mid, hi) if worth(mid) < value else (lo, mid)
    return lo


# ------------------------------------------------------------------ report

def number(text: str | None, pattern: str) -> float | None:
    m = re.search(pattern, text or "")
    return float(m[1].replace(",", "")) if m else None


def table(half: str) -> dict[str, tuple[str, str]]:
    rows = [[c.strip() for c in x.strip().strip("|").split("|")] for x in half.splitlines() if x.startswith("| ")]
    return {r[0]: (r[1], r[2] if len(r) > 2 else "") for r in rows[1:]}


def check_numbers(en: str, folder: Path, cfg: dict, s: Stock, cdr_bars: list[dict] | None, facts: dict, market: dict) -> None:
    rows = table(en)

    def row(words: str) -> tuple[str, str] | None:
        found = next((v for q, v in rows.items() if words in q), None)
        if found is None:
            say("WRONG", f"row \"{words}\"", "missing from the table (if the layout changed, update this script)")
        elif found[0] == "Not available":
            say("NOT CHECKED", f"row \"{words}\"", "the report says it had no data")
            return None
        return found
    title, line = en.splitlines()[0], next(x for x in en.splitlines() if " · " in x)
    last = len(s.ps) - 1

    if s.late_split:
        say("NOT CHECKED", "all prices", "the stock split after this report, so past prices were restated")
        return
    if s.bar is None:
        say("WRONG", "price", f"Yahoo has no session on {s.today}")
    elif s.open:
        say("OK" if s.bar["l"] - 0.01 <= s.price <= s.bar["h"] + 0.01 else "WRONG", "price during the session",
            f"report {s.price}, that day's range {s.bar['l']:.2f} to {s.bar['h']:.2f}")
    else:
        compare("closing price", s.price, s.bar["c"], 0.006)
    compare("day change", number(line, r"US\$[\d,.]+ \(([+-][\d.]+)%"), 100 * (s.price / s.before[-1]["c"] - 1), 0.06, "%")
    cad, ratio = number(line, r"CDR C\$([\d,.]+)"), None
    if cdr_bars and "CDR not available" in line:
        say("NOT CHECKED", "CDR price", "the report says it had none")
    elif cdr_bars:
        cdr_day = (re.search(r"CDR C\$[\d,.]+ \(on ([\d-]+)\)", line) or [None, s.today])[1]
        bar = next((b for b in cdr_bars if b["d"] == cdr_day), None)
        if cad is None or bar is None:
            say("WRONG" if cad is None else "NOT CHECKED", "CDR price", f"report {cad}, Yahoo has {'no session' if bar is None else 'one'} on {cdr_day}")
        elif s.open and cdr_day == s.today:
            say("OK" if bar["l"] - 0.01 <= cad <= bar["h"] + 0.01 else "WRONG", "CDR price", f"report {cad}, range {bar['l']:.2f} to {bar['h']:.2f}")
        else:
            compare("CDR price", cad, bar["c"], 0.006)
        # Conversions use the last day both markets traded.
        mine = {b["d"]: b["c"] for b in s.before} | {s.today: s.price}
        theirs = {b["d"]: b["c"] for b in cdr_bars if b["d"] <= s.today} | ({cdr_day: cad} if cad else {})
        both = max(mine.keys() & theirs.keys(), default=None)
        ratio = theirs[both] / mine[both] if both else None

    ranks = {n: s.rank(last, d) for n, d in (("1y", 252), ("2y", 504), ("3y", 756))}
    r = row("Expensive")
    if r:
        compare("price-to-sales", number(r[0], r"([\d.]+)x"), s.ps[last], 0.15)
        cheaper = "cheaper than" in r[1]
        for name, pattern in (("2y", r"than on (\d+)% of days"), ("1y", r"1 year: (\d+)%"), ("3y", r"3 years: (\d+)%")):
            printed = number(r[1], pattern)
            printed = 100 - printed if cheaper and printed is not None else printed
            if printed is None and ranks[name] is None:
                say("OK", f"rank {name}", "too little history, and the report says so")
            else:
                compare(f"rank {name}", printed, None if ranks[name] is None else 100 * ranks[name], 1.5, "%")
        split = len({band(v) for v in ranks.values() if v is not None}) > 1
        say("OK" if split == ("don't agree" in r[1]) else "WRONG", "windows disagree", f"recomputed bands {[band(v) for v in ranks.values()]}")
    w = s.window(last, 504)
    limits = [w[len(w) // 3], w[math.ceil(2 * len(w) / 3) - 1]] if len(w) >= 200 else None
    r = row("verdict change")
    if r and limits:
        for name, printed, found in zip(("low", "high"), re.findall(r"US\$([\d,]+)", r[0]), limits):
            found *= s.per_share
            compare(f"price limit ({name})", float(printed.replace(",", "")), found, max(1, 0.015 * found), " US$")
        for us, ca in re.findall(r"US\$([\d,]+) \(C\$([\d.,]+)\)", r[0]):
            us, ca = float(us.replace(",", "")), float(ca.replace(",", ""))
            compare(f"CDR price for US${us:g}", ca, us * ratio if ratio else None, max(0.006, 0.6 / us * ca))
    say("ODD" if s.odd_shares else "OK" if s.covers else "NOT CHECKED", "share counts, reports' covers against averages",
        "; ".join(s.odd_shares[-3:]) + " (did the company issue shares then?)" if s.odd_shares else f"{s.covers} reports compared")
    gaps = sum(v is None for v in s.ps[-756:])
    say("OK" if not gaps or len(s.ps) < 1000 else "ODD", "price-to-sales history", f"{gaps} of the last {len(s.ps[-756:])} days have no value; "
        f"the first is from {next((b['d'] for b, v in zip(s.before, s.ps) if v), 'never')}")
    printed_band = next((b for words, b in WORDS.items() if words in title.split(": ", 1)[1]), "?")
    say("OK" if printed_band == band(ranks["2y"]) else "WRONG", "verdict", f"report {printed_band}, recomputed {band(ranks['2y'])}")
    if ranks["2y"] is not None:
        gap = cfg.get("fundamentals", {}).get("purchase_gap")
        skewed = bool(gap) and band(ranks["2y"]) != "high" and any(gap["from"] <= b["d"] <= gap["to"] for b in s.before[-756:])
        doubt = len({band(v) for v in ranks.values()}) > 1 or skewed
        say("OK" if doubt == ("low confidence" in title) else "WRONG", "low confidence mark", f"recomputed {doubt}")
        distance = min(abs(ranks["2y"] - 1 / 3), abs(ranks["2y"] - 2 / 3))
        if abs(distance - 0.05) > 0.01:
            say("OK" if (distance < 0.05) == ("close to a limit" in title) else "WRONG", "close to a limit mark", f"{100 * distance:.0f} points from a limit")

    revenue = periods(facts, REVENUE)
    revenue = [x for x in revenue if x["f"] < s.today]
    year_sales = four_quarters(revenue, s.today)
    old_sales = four_quarters([x for x in revenue if x["e"] <= (day(year_sales[0]) - dt.timedelta(days=350)).isoformat()], s.today) if year_sales else None
    risen = 100 * (s.price / s.before[-252]["c"] - 1) if len(s.before) >= 252 else None
    grown = 100 * (year_sales[1] / old_sales[1] - 1) if old_sales else None
    told = re.search(r"the price is ([+-]?\d+)% from a year ago, but revenue over four quarters is ([+-]?\d+)%", en)
    if risen is not None and grown is not None:
        should = band(ranks["2y"]) == "low" and 0 <= risen < grown
        if told:
            compare("price in a year", float(told[1]), risen, 1.1, "%")
            compare("four-quarter revenue in a year", float(told[2]), grown, 1.6, "%")
        if bool(told) != should and min(abs(risen), abs(risen - grown)) > 1:
            say("WRONG", "a low verdict without a fall", f"report {'says' if told else 'does not say'} that the price rose less than revenue; price {risen:+.1f}%, revenue {grown:+.1f}%")
    r = row("must revenue grow")
    if r and s.quarter:
        ago = max((x["e"] for x in revenue if 350 <= (day(s.quarter) - day(x["e"])).days <= 380), default=None)
        now, then = one_quarter(revenue, s.quarter), one_quarter(revenue, ago) if ago else None
        actual = row("does revenue grow")                   # a row of its own since the end of December 2026
        compare("latest quarter's growth", number(actual[0], r"([+-]?\d+)%") if actual else number(r[1], r"Latest quarter: ([+-]\d+)%"), 100 * (now / then - 1) if now and then else None, 1.1, "%")
        inputs = (json.loads(next(folder.glob("technicals/*_price_level_latest.json")).read_text(encoding="utf-8"))
                  if list(folder.glob("technicals/*_price_level_latest.json")) else {})
        g, setting = inputs.get("growth_inputs"), cfg.get("fundamentals", {})
        notes_file = folder / "filing_notes.json"
        quarters = json.loads(notes_file.read_text(encoding="utf-8"))["quarters"] if notes_file.exists() else {}
        note = quarters.get(max((e for e in quarters if e <= s.quarter), default=""), {}).get("guidance")
        cash, spent, sales = (four_quarters([x for x in periods(facts, t) if x["f"] < s.today], s.today) for t in (CASH_FLOW, CAPEX, REVENUE))
        fits = same = None
        if g and inputs.get("quarter_end") == s.quarter and cash and spent and sales and cash[0] == spent[0] == sales[0]:
            start = (note["low"] + note["high"]) / 2 if note else sales[1]
            margin, value = (cash[1] - spent[1]) / sales[1], s.price * s.shares + g["net_debt"]
            target, rate = st.median(setting["fcf_margins"]), st.median(setting["discount_rates"])
            fits, same = growth_that_fits(value, start, margin, target, rate), growth_that_fits(value, start, margin, margin, rate) if margin > 0 else None
            compare("cash margin today", number(r[1], r"from (-?\d+)% (?:\([^)]*\) )?to"), 100 * margin, 0.6, "%")
            if actual and "Company figures downloaded on" not in en:         # older data may not have the start
                year = re.search(r"\b20\d\d\b", note["label"]) if note else None
                want = f"guidance for fiscal {year[0]}, " if year else "revenue of the last four quarters. "
                say("OK" if want in r[1] else "WRONG", "start of the growth in the price", f"expected \"{want}\"")
            compare("cash margin assumed", number(r[1], r"to (\d+)% of revenue"), 100 * target, 0.6, "%")
            if "if it stays" in r[1]:
                compare("growth at today's margin", number(r[1], r"about (-?\d+)% a year if"), None if same is None else 100 * same, 1.1, "%")
        compare("growth in the price", number(r[0], r"about (-?\d+)%"), None if fits is None else 100 * fits, 1.1, "%")
        told = re.search(r"^> The verdict only compares .*? about (-?\d+)% a year .*? the change was ([+-]?\d+)%", en, re.M)
        if fits is not None and now and then:
            latest = now / then - 1
            once = [i for i in quarters.get(s.quarter, {}).get("one_offs") or [] if i.get("in_revenue")]
            other = (now - sum(i["usd"] for i in once if i["quarter"] == s.quarter)) / (then - sum(i["usd"] for i in once if i["quarter"] != s.quarter)) - 1
            gap = fits - max(latest, other)
            should = band(s.rank(len(s.ps) - 1, 504)) in ("low", "normal") and gap >= 0.10
            right = bool(told) == should and (not told or abs(int(told[1]) - 100 * fits) <= 1.1 and abs(int(told[2]) - 100 * latest) <= 0.51)
            say("OK" if right or bool(told) != should and abs(gap - 0.10) < 0.012 else "WRONG", "growth far above the company's own", f"report {'says so' if told else 'is silent'}, recomputed {100 * gap:+.0f} points")

    r = row("1-year price range")
    if r:
        year = s.before[-251:]
        lo, hi = min(b["l"] for b in year), max(b["h"] for b in year)
        if s.bar and s.open and (s.bar["l"] < lo or s.bar["h"] > hi):
            say("NOT CHECKED", "1-year range", "that day set a new high or low, maybe after the report")
        else:
            lo, hi = (min(lo, s.bar["l"]), max(hi, s.bar["h"])) if s.bar else (lo, hi)
            compare("1-year low", number(r[1], r"Lowest US\$([\d,.]+)"), lo, 0.006)
            compare("1-year high", number(r[1], r"highest US\$([\d,.]+)"), hi, 0.006)
            compare("place in the range", number(r[0], r"(\d+)%"), 100 * (s.price - lo) / (hi - lo), 1, "%")

    r = row("further fall")
    if r:
        k = float(re.search(r"further fall \(([\d.]+)x", " ".join(rows))[1])
        done = [b["c"] for b in s.done]
        level = done[-1] * (1 - k * sigma(done))
        compare("dip level", number(r[0], r"US\$([\d,.]+)"), level, 0.002 * level)
        compare("dip depth", number(r[0], r"([\d.]+)% below"), 100 * k * sigma(done), 0.06, "%")
        reached, cost = dip_history(s.done, k) or (None, None)
        compare("dip reached within 20 days", number(r[1], r"in (\d+)% of"), reached, 1, "%")
        printed = number(r[1], r"cost ([\d.]+)% (?:more|less)")
        compare("cost of waiting", -printed if printed is not None and "% less" in r[1] else printed, cost, 0.15, "%")

    r = row("Your conditions")
    if r:
        met = [condition_met(c, s) for c in cfg["conditions"]]
        printed, sure = number(r[0], r"(\d+) of"), sum(m is True for m in met)
        say("OK" if printed is not None and sure <= printed <= sure + met.count(None) else "WRONG", "conditions met",
            f"report {printed:g}, recomputed {sure}" + (f" to {sure + met.count(None)}" if None in met else ""))
        if s.open:
            now = [condition_met(c, s.if_closed_now()) for c in cfg["conditions"]]
            extra = sum(b is True and a is not True for a, b in zip(met, now))
            names = re.search(r"a close now would also meet: (.*?)(?:\. |$)", r[1])
            say("OK" if (len(names[1].split(", ")) if names else 0) == extra else "WRONG", "conditions at today's price",
                f"report names {names[1] if names else 'none'}, recomputed {extra}")
        compare("number of conditions", number(r[0], r"of (\d+)"), len(met), 0)

    r = row("Market")
    if r:
        for symbol, bars in market.items():
            i = next((i for i, b in enumerate(bars) if b["d"] == s.today), None)
            found = 100 * (bars[i]["c"] / bars[i - 1]["c"] - 1) if i else None
            compare(f"{symbol} day change", number(r[0], symbol + r" ([+-][\d.]+)%"), None if s.open else found, 0.06, "%")


def check_profit_source(en: str, folder: Path, facts: dict) -> None:
    """Whether the report should ask to look closer at where the profit comes from: other items of 25% of operating
    income, a tax rate outside 0 to 40%, or a noted one-off in operating income; each from 2% of revenue."""
    printed = re.search(r"Latest quarterly report \(to ([\d-]+)\):\*\* (.*)", en)
    if not printed:
        return
    tags = {"revenue": ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax", "RevenueFromContractWithCustomerIncludingAssessedTax"),
            "operating": ("OperatingIncomeLoss",), "tax": ("IncomeTaxExpenseBenefit",),
            "net": ("NetIncomeLoss", "NetIncomeLossAvailableToCommonStockholdersBasic", "ProfitLoss")}
    rows = {k: periods(facts, t) for k, t in tags.items()}
    end = printed[1]
    ago = next((x["e"] for x in rows["revenue"] if 350 <= (day(end) - day(x["e"])).days <= 380), None)
    quarters = {e: {k: one_quarter(r, e) for k, r in rows.items()} for e in (end, ago) if e}
    now = quarters[end]
    if None in now.values():
        say("NOT CHECKED", "where the profit comes from", "the SEC data lacks a figure for the quarter")
        return
    notes = folder / "filing_notes.json"
    noted = json.loads(notes.read_text(encoding="utf-8"))["quarters"].get(end, {}).get("one_offs") or [] if notes.exists() else []
    expected, detail = False, []
    for e, x in quarters.items():
        if None in x.values():
            continue
        floor = 0.02 * max(x["revenue"], now["revenue"])
        earned = abs(x["operating"]) if e == end else max(abs(x["operating"]), abs(now["operating"]))
        before_tax = x["net"] + x["tax"]
        elsewhere = before_tax - x["operating"]
        odd_rate = not 0 <= x["tax"] / before_tax <= 0.4 if before_tax > 0 else x["tax"] != 0
        expected |= abs(elsewhere) >= max(0.25 * earned, floor)
        expected |= odd_rate and abs(x["tax"] - 0.21 * before_tax) >= floor
        expected |= any(i["line"] == "operating" and i["quarter"] == e and abs(i["usd"]) >= floor for i in noted)
        detail.append(f"{e}: operating {x['operating'] / 1e6:,.0f}M, elsewhere {elsewhere / 1e6:,.0f}M, tax {x['tax'] / 1e6:,.0f}M, profit {x['net'] / 1e6:,.0f}M")
    shown = "where the profit comes from" in re.split("; not checked|; the filing doesn't say", printed[2])[0]
    say("OK" if shown == expected else "WRONG", "where the profit comes from",
        f"report {'asks' if shown else 'does not ask'} to look closer, recomputed {'yes' if expected else 'no'} ({'; '.join(detail)})")


def check_growth_shares_promises(en: str, folder: Path, facts: dict) -> None:
    """The three checks whose facts are copied by hand or compare share counts. The rules: a quarter of the added revenue
    was bought, or an acquisition is named without its revenue; 5% more shares than a year ago; promised payments of a
    year's costs, or of a quarter of them while cash is burnt."""
    printed = re.search(r"Latest quarterly report \(to ([\d-]+)\):\*\* (.*)", en)
    if not printed:
        return
    if " of 8 checks" not in printed[2]:
        return say("NOT CHECKED", "growth, shares and promised payments", "the snapshot, or the company data it had to fall back on, is from before these checks")
    end, listed = printed[1], re.split("; not checked|; the filing doesn't say", printed[2])[0]
    path = folder / "filing_notes.json"
    entries = json.loads(path.read_text(encoding="utf-8"))["quarters"] if path.exists() else {}
    noted = entries.get(end, {})
    closed = {a["closed"] for e in entries.values() for a in (e.get("growth") or {}).get("acquired", []) if a.get("closed")}      # every purchase ever noted

    def verdict(name: str, expected: bool | None, detail: str) -> None:
        if expected is None:
            say("OK" if name in printed[2] and name not in listed else "WRONG", name, "nothing to check it with, so the report has to say \"not checked\"")
        else:
            say("OK" if (name in listed) == expected else "WRONG", name, f"report {'asks' if name in listed else 'does not ask'} to look closer, recomputed {'yes' if expected else 'no'} ({detail})")

    flows = {k: periods(facts, t) for k, t in {"revenue": REVENUE, "operating": ("OperatingIncomeLoss",), "cash in": ("NetCashProvidedByUsedInOperatingActivities",),
                                               "invested": ("PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets")}.items()}
    ago = next((x["e"] for x in flows["revenue"] if 350 <= (day(end) - day(x["e"])).days <= 380), None)
    now, then = (one_quarter(flows["revenue"], e) if e else None for e in (end, ago))

    g = noted.get("growth")
    if g and now and then:
        for key, reported in (("now", now), ("ago", then)):
            parts = sum(p[key] for p in g["parts"])
            say("OK" if abs(parts / reported - 1) <= 0.005 else "WRONG", "parts of revenue", f"add up to {parts / 1e6:,.0f}M, reported {reported / 1e6:,.0f}M ({'this quarter' if key == 'now' else 'a year ago'})")
        bought, unknown = sum((a["usd"] or 0) - a.get("ago_usd", 0) for a in g["acquired"]), [a["name"] for a in g["acquired"] if a["usd"] is None and a.get("reason") is not False]
        verdict("where the growth comes from", bool(unknown) or bought > 0 and bought >= 0.25 * (now - then), f"{bought / 1e6:,.0f}M of {(now - then) / 1e6:,.0f}M added was bought, not given: {unknown or 'none'}")
        words = (re.search(r"\| How fast does revenue grow\? \|[^|]*\| (.*?) \|", en) or ["", "nothing"])[1]
        words, _, rest = words.partition(". Without one-off items in the revenue: ")
        here, there = (sum(i["usd"] for i in noted.get("one_offs") or [] if i.get("in_revenue") and (i["quarter"] == end) == this) for this in (True, False))
        if here or there or rest:
            plain = 100 * ((now - here) / (then - there) - 1)
            say("OK" if re.match(r"[+-]?\d+%", rest) and abs(int(rest[:rest.index("%")]) - plain) <= 0.51 else "WRONG", "growth without one-off items", f"report \"{rest}\", recomputed {plain:+.1f}%")
        exact, figures = 100 * ((now - bought) / then - 1), [int(x) for x in re.findall(r"([+-]?\d+)%", words)]
        partly, t = any(a["usd"] is None or a.get("at_least") for a in g["acquired"]), g.get("together")
        near = lambda i, v, up=0.51, down=0.51: len(figures) > i and -down <= figures[i] - v <= up  # noqa: E731
        # The company's figures for its last fiscal year count while none of what it bought is in the quarter a year ago, and
        # only if it bought nothing in the fiscal year before: that would be in one of the two years for a part only.
        if t and any(365 <= (day(t["year_end"]) - day(c)).days < 730 for c in closed):
            t = None
        whole = {}
        for key, until in (("now", t["year_end"]), ("ago", (day(t["year_end"]) - dt.timedelta(days=364)).isoformat())) if t else ():
            total = four_quarters([x for x in flows["revenue"] if day(x["e"]) <= day(until) + dt.timedelta(days=5)], "9999")
            whole[key] = total[1] if total else None
        if t and g["acquired"] and all(ago < a["closed"] <= t["year_end"] for a in g["acquired"]) and None not in whole.values():
            reported, rate = 100 * (whole["now"] / whole["ago"] - 1), 100 * (t["now"] / t["ago"] - 1)
            if not partly or exact < rate:                  # the quarter's own figure is exact, or lower
                t = None
        else:
            t = None
        if t:
            right = t["year_end"][:7] in words and near(0, rate) and near(1, reported) and "in both years" in words and all(n in words for n in t["names"])
            want = f"{rate:+.1f}% with {t['names']} in both years, {reported:+.1f}% as reported"
        elif g["acquired"] and all(a.get("reason") is False for a in g["acquired"]):
            small = all(a.get("small") for a in g["acquired"])
            right = ("not significant" in words and "doesn't name them as a reason" in words) if small else "or name them as a reason" in words
            want = "that the purchases aren't named as a reason" + (" and their revenue isn't significant" if small else "")
        elif not g["acquired"]:
            right, want = round(100 * (now / then - 1)) <= 0 and words == "One quarter only" or "names no purchase as a reason" in words or "No recently bought company in it" in words, "that no purchase is named as a reason"
        elif not bought or partly and math.ceil(exact) >= round(100 * (now / then - 1)):
            right, want = "doesn't say how much" in words, "that the amount isn't given"
        elif not partly:
            right, want = "about" in words and near(0, exact), f"about {exact:+.1f}%"
        elif math.ceil(exact) < 0:
            right, want = "down at least" in words and near(0, -exact, 0, 1), f"down at least {-exact:.1f}%"
        else:
            right, want = "at most" in words and near(0, exact, 1, 0), f"at most {exact:+.1f}%"
        if "can't be said" in words:
            say("STALE", "growth without acquisitions", "the company data is an old download without it; the report says so")
        else:
            say("OK" if right else "WRONG", "growth without acquisitions", f"report \"{words}\", expected {want}")
    else:
        verdict("where the growth comes from", None, "")
        if "How fast does revenue grow?" in en:
            say("OK" if "not looked into yet" in en else "WRONG", "growth without acquisitions", "nobody has looked into it, and the report has to say so")

    averages = periods(facts, SHARES, "shares")
    cover = [x for x in facts["facts"].get("dei", {}).get("EntityCommonStockSharesOutstanding", {}).get("units", {}).get("shares", []) if x["form"] in ("10-Q", "10-K")]
    first_page = {e: next((x["val"] for x in sorted(cover, key=lambda x: x["filed"]) if 0 < (day(x["filed"]) - day(e)).days <= 100), None) for e in (end, ago) if e}

    def average(e: str | None) -> float | None:
        """The quarter's own average, or for the last quarter of a fiscal year 4 x the year's - 3 x that of its first nine months."""
        here = [x for x in averages if x["e"] == e]
        single, year = pick([x for x in here if 75 <= x["n"] <= 105]), [x for x in here if x["n"] >= 350]
        if single or not year:
            return single
        nine = pick([x for x in averages if x["s"] == year[0]["s"] and 250 <= x["n"] <= 290])
        fourth = 4 * pick(year) - 3 * nine if nine else None
        return fourth if fourth and first_page[e] and 0.8 < fourth / first_page[e] < 1.25 else None
    a, b = average(end), average(ago)
    if not (a and b):
        a, b = first_page.get(end), first_page.get(ago)
    if not any(x["e"] == end and 75 <= x["n"] <= 105 for x in averages) and a and b and not 1 / 1.8 < a / b < 1.8:
        a = None                                        # put together from older reports: more likely a split than new shares
    verdict("new shares", a / b >= 1.05 if a and b else None, f"{a / 1e6:,.1f}M against {b / 1e6:,.1f}M, {100 * (a / b - 1):+.1f}%" if a and b else "")

    p = noted.get("promises")
    if p and p["total"] is not None:
        filed_by = (day(end) + dt.timedelta(days=100)).isoformat()                  # full year + this year so far - last year so far
        year = {k: four_quarters([x for x in rows if x["e"] <= end], filed_by) for k, rows in flows.items()}
        total = {k: v[1] if v and v[0] == end else None for k, v in year.items()}
        ends = sorted({x["e"] for x in flows["revenue"] if x["e"] <= end and one_quarter(flows["revenue"], x["e"]) is not None})[-4:]
        for k in [k for k, v in total.items() if v is None]:                         # a tag that was changed within the year
            single = [one_quarter(flows[k], e) for e in ends]
            total[k] = sum(single) if len(single) == 4 and None not in single else None
        costs = total["revenue"] - total["operating"] if None not in (total["revenue"], total["operating"]) else None
        free = total["cash in"] - total["invested"] if None not in (total["cash in"], total["invested"]) else None

        def balance(*tags: str) -> float | None:
            for tag in tags:
                rows = [x for x in facts["facts"]["us-gaap"].get(tag, {}).get("units", {}).get("USD", []) if x["end"] == end]
                if rows:
                    return max(rows, key=lambda x: x["filed"])["val"]
            return None
        expected = p["total"] > 0 and bool(costs) and (p["total"] >= costs or free is not None and free < 0 and p["total"] >= 0.25 * costs)
        verdict("promised payments", expected, f"{p['total'] / 1e6:,.0f}M promised, costs {(costs or 0) / 1e6:,.0f}M a year, free cash flow {(free or 0) / 1e6:,.0f}M")
        tagged = balance("PurchaseObligation", "UnrecordedUnconditionalPurchaseObligationBalanceSheetAmount", "ContractualObligation")
        if tagged:
            say("OK" if abs(p["total"] / tagged - 1) <= 0.01 else "WRONG", "promised payments, total", f"noted {p['total'] / 1e6:,.0f}M, tagged in the filing {tagged / 1e6:,.0f}M")
    else:
        verdict("promised payments", None, "")


def check_freshness(en: str, path: Path, folder: Path, s: Stock, submissions: dict, market: dict) -> None:
    written = dt.datetime.strptime(path.stem[:15], "%Y-%m-%d_%H%M")
    sessions = [b["d"] for b in next(iter(market.values()))]
    expected = [d for d in sessions if d < written.date().isoformat() or (d == written.date().isoformat() and written.time() >= dt.time(9, 35))][-1]
    say("OK" if s.today == expected else "STALE", "trading day", f"report {s.today}, the last session when it was written was {expected}")
    r = submissions["filings"]["recent"]
    filed = [(r["reportDate"][i], r["filingDate"][i]) for i, f in enumerate(r["form"]) if f in ("10-Q", "10-K")]
    newest = max(q for q, f in filed if f < s.today)
    printed = re.search(r"Latest quarterly report \(to ([\d-]+)\)", en)
    if printed:
        say("OK" if printed[1] >= newest else "STALE", "quarterly figures", f"report uses {printed[1]}, newest filing before that day covers {newest}")
    if s.quarter and s.quarter < newest:
        say("ODD", "SEC data", f"the tagged data stops at {s.quarter}, though a filing covers {newest}")
    old = re.search(r"Company figures downloaded on ([\d-]+)", en)
    if old:
        say("STALE", "company figures", f"downloaded on {old[1]}; the report says so")
    late = re.search(r"CDR C\$[\d,.]+ \(on ([\d-]+)\)", en)
    if late:
        gap = sum(late[1] < d <= s.today for d in sessions)
        say("STALE" if gap > 1 else "OK", "CDR price", f"from {late[1]}, {gap} session(s) older than the stock's; the report says so")
    coming = re.search(r"\*\*Coming up:\*\* (.*)", en)
    for d in re.findall(r"^- \[\w+\] (.*?): ", en, re.M):
        try:
            age = (written.date() - day(d)).days
            say("OK" if 0 <= age <= 14 else "STALE", "news event", f"{d}, {age} days old")
        except ValueError:
            say("WRONG", "news event", f"no date: {d[:60]}")
    for d in re.findall(r"(?:^|; )(\d{4}-\d{2}(?:-\d{2})?),", coming[1] if coming else ""):
        say("OK" if d >= written.date().isoformat()[:len(d)] else "STALE", "coming date", d)
    calendar = folder / "dates.json"
    if calendar.exists():
        checked = json.loads(calendar.read_text(encoding="utf-8")).get("checked", "0001-01-01")
        age = (written.date() - day(checked)).days
        say("OK" if age <= 7 else "STALE", "dates.json", f"last checked {checked}")


MATTER = {"en": r"^- \*\*(?P<title>.+?)\*\* \(since (?P<since>\S+)\): (?P<text>.+) For the company: (?P<means>.+)\. Settled when (?P<ends>.+)\. "
                r"\(\[(?P<source>[^\]]+)\]\((?P<url>\S+)\), (?P<latest>[\d-]+)(?:; also \[(?P<also>[^\]]+)\]\((?P<also_url>\S+)\))?\)$",
          "zh": r"^- \*\*(?P<title>.+?)\*\*（(?P<since>\S+) 起）：(?P<text>.+)对公司意味着：(?P<means>.+)。怎样算有结果：(?P<ends>.+)。"
                r"（(?P<latest>\S+) 的报道：\[(?P<source>[^\]]+)\]\((?P<url>[^\s，]+)\)(?:，另见 \[(?P<also>[^\]]+)\]\((?P<also_url>\S+)\))?）$"}
SETTLED = {"en": r"^- \*\*Settled on (?P<date>\S+): (?P<title>.+?)\.\*\* (?P<text>.+) \(\[(?P<source>[^\]]+)\]\((?P<url>\S+)\)\)$",
           "zh": r"^- \*\*(?P<date>\S+) 有结果了：(?P<title>.+?)。\*\*(?P<text>.+)（\[(?P<source>[^\]]+)\]\((?P<url>\S+)\)）$"}

RELATED = {"en": ("; still open and related: ", "; settled and related: ", ", "), "zh": ("；有关的事还没了结：", "；有关的事刚有结果：", "、")}


def check_news(en: str, path: Path) -> None:
    """Whether "nothing new" is said when it is so, and whether each reason on the thesis has its news item."""
    items = re.findall(r"^- \[\w+\] (\d{4}-\d{2}-\d{2}): .*\]\((https://[^\s)]+)\)\)$", en, re.M)
    earlier = [p.read_text(encoding="utf-8") for p in sorted(path.parent.glob("*.md")) if p.name < path.name]
    said = "Nothing new was found in this run" in en
    unseen = [url for _, url in items if not any(url in t for t in earlier)]
    repeated = items and earlier and all(url in earlier[-1] for _, url in items) and "didn't work in this run" not in en
    if said or repeated:
        say("WRONG" if said and (unseen or not items) or repeated and not said else "OK", "nothing new",
            f"said, but no earlier snapshot has {', '.join(unseen) or 'any item'}" if said and (unseen or not items) else
            "not said, though the last snapshot has every item" if not said else "every item was in an earlier snapshot")
    for d in re.findall(r"^\d+\. .*\*\*(?:supported|weakened)\*\* by the news of (\S+),", en, re.M):
        say("OK" if d in {x for x, _ in items} else "WRONG", "thesis reason", f"rests on the news of {d}")


def check_matters(en: str, zh: str, path: Path, folder: Path) -> None:
    """The open matters: in the newest snapshot every word must be the file's, in both languages. In any snapshot, a
    matter of the one before must still be there, open or with its outcome, and so must the thesis points it bears on."""
    halves = {"en": en, "zh": zh}
    found = {lang: [m.groupdict() for m in re.finditer(MATTER[lang], t, re.M)] for lang, t in halves.items()}
    ended = {lang: [m.groupdict() for m in re.finditer(SETTLED[lang], t, re.M)] for lang, t in halves.items()}
    keys = lambda rows, *names: [[r[n] for n in names] for r in rows]  # noqa: E731
    same = keys(found["en"], "since", "latest", "url") == keys(found["zh"], "since", "latest", "url") and keys(ended["en"], "date", "url") == keys(ended["zh"], "date", "url")
    say("OK" if same else "WRONG", "open matters", f"{len(found['en'])} open and {len(ended['en'])} settled in English, {len(found['zh'])} and {len(ended['zh'])} in Chinese")
    for r in found["en"]:
        try:
            say("OK" if day(r["since"]) <= day(r["latest"]) <= day(path.stem[:10]) else "WRONG", "open matter", f"{r['title']}: since {r['since']}, latest report {r['latest']}")
        except ValueError:
            say("WRONG", "open matter", f"{r['title']}: not a day: {r['since']} or {r['latest']}")
    names = sorted(p.name for p in path.parent.glob("*.md"))
    if path.name in names[1:]:
        earlier = (path.parent / names[names.index(path.name) - 1]).read_text(encoding="utf-8").split("\n---\n")[0]
        now = {r["title"] for r in found["en"] + ended["en"]}
        lost = [m["title"] for m in re.finditer(MATTER["en"], earlier, re.M) if m["title"] not in now]
        first = {}                                                            # an outcome is shown for two weeks from its first snapshot on
        for name in names[:names.index(path.name)]:
            for m in re.finditer(SETTLED["en"], (path.parent / name).read_text(encoding="utf-8"), re.M):
                first.setdefault(m["title"], day(name[:10]))
        lost += [f"{title} (outcome)" for title, since in first.items() if title not in now and (day(path.stem[:10]) - since).days <= 14]
        say("WRONG" if lost else "OK", "open matters of the last snapshot", f"gone without an outcome: {', '.join(lost)}" if lost else "all still there or settled")
    source = folder / "open_matters.json"
    if not source.exists() or path.name != names[-1]:
        return
    data = json.loads(source.read_text(encoding="utf-8"))
    strip = lambda v: v.strip().rstrip(".。")  # noqa: E731
    link = lambda x: {"source": x["source"].strip(), "url": x["url"].replace(")", "%29")}  # noqa: E731
    for lang in halves:
        expected = [{"title": m[f"title_{lang}"], "since": m["since"], "text": m[lang].strip(), "means": strip(m[f"means_{lang}"]), "ends": strip(m[f"ends_{lang}"]),
                     "latest": m["latest"], **link(m), "also": m["also"]["source"].strip() if "also" in m else None,
                     "also_url": m["also"]["url"].replace(")", "%29") if "also" in m else None} for m in data["matters"] if not m.get("ended")]
        differ = [f"{e['title']} ({', '.join(k for k in e if not f or f[k] != e[k])})" for e in expected
                  for f in [next((f for f in found[lang] if f["title"] == e["title"]), None)] if f != e]
        extra = [f["title"] for f in found[lang] if f["title"] not in {e["title"] for e in expected}]
        outcomes = {m[f"title_{lang}"]: {"date": m["ended"]["date"], "title": m[f"title_{lang}"], "text": m["ended"][lang].strip(), **link(m["ended"])}
                    for m in data["matters"] if m.get("ended")}
        differ += [f"{e['title']} (outcome)" for e in ended[lang] if outcomes.get(e["title"]) != e]
        say("WRONG" if differ or extra else "OK", f"open matters against the file, {lang}", f"not the same: {', '.join(differ + extra)}" if differ or extra else f"{len(expected)} open")
        for point in (json.loads((folder / "thesis.json").read_text(encoding="utf-8"))["points"] if (folder / "thesis.json").exists() else []):
            line = next((x for x in halves[lang].splitlines() if x.startswith(f"{point['id']}. {point[lang]}")), "")
            outcomes_shown = {e["title"] for e in ended[lang]}
            tail = ""
            for lead, rows in ((RELATED[lang][0], [m for m in data["matters"] if not m.get("ended")]),
                               (RELATED[lang][1], [m for m in data["matters"] if m.get("ended") and m[f"title_{lang}"] in outcomes_shown])):
                titles = [m[f"title_{lang}"] for m in rows if point["id"] in m["thesis"]]
                tail += lead + RELATED[lang][2].join(titles) if titles else ""
            printed = min((line.find(lead) for lead in RELATED[lang][:2] if lead in line), default=len(line))
            if line[printed:] != tail:
                say("WRONG", f"thesis point {point['id']}, {lang}", f"should end with \"{tail}\", ends with \"{line[printed:]}\"")
    say("OK" if f"last checked on {data['checked']}" in en and data["checked"] in zh else "WRONG", "open_matters.json", f"last checked {data['checked']}")
    age = (day(path.stem[:10]) - day(data["checked"])).days
    if age > 7:
        say("STALE", "open_matters.json", f"checked {age} days before the snapshot")


def check_text(en: str, zh: str) -> None:
    count = lambda t: sorted(re.findall(r"\d[\d,.]*\d|\d", re.sub(r"\]\([^)]*\)", "]", t)))  # noqa: E731
    a, b = en.splitlines(), zh.splitlines()
    say("OK" if len(a) == len(b) else "WRONG", "same layout in both languages", f"{len(a)} and {len(b)} lines")
    for x, y in zip(a, b):
        if count(x) != count(y):
            # Text a person or model wrote can say "Q4" and "第 4 季", or "$14.5 billion" and "145 亿".
            own_words = x.startswith(("- [", "- **", "**Coming up")) or re.match(r"\d+\. ", x)
            say("ODD" if own_words else "WRONG", "different numbers in the two languages", " / ".join(re.sub(r"\]\([^)]*\)", "]", t)[:200] for t in (x, y)))
    bands = [next((v for k, v in words.items() if k in t.splitlines()[0]), "?") for words, t in ((WORDS, en), (WORDS_ZH, zh))]
    say("OK" if bands[0] == bands[1] else "WRONG", "same verdict in both languages", f"{bands[0]} and {bands[1]}")
    filled = [len([x for x in t if x.strip()]) for t in (a, b)]
    say("OK" if max(filled) <= 40 else "ODD", "length", f"{filled[0]} and {filled[1]} lines with text")
    for name, half in (("English", en), ("Chinese", zh)):
        own = "\n".join(x for x in half.splitlines() if not x.startswith("- ["))        # news may quote others
        for m in re.finditer(ADVICE, own, re.I):
            say("WRONG", "advice", f"{name}: \"{m[0]}\"")
        for m in re.finditer(r"\b(None|nan|NaN|inf|null)\b|\{\w*\}", half):
            say("WRONG", "unfilled value", f"{name}: \"{m[0]}\"")
        for x in half.splitlines():
            cells = [c for c in x.split("|") if len(re.sub(r"\]\([^)]*\)", "]", c)) > (150 if name == "English" else 80)] if x.startswith("| ") else []
            for c in cells:
                say("ODD", "long table cell", f"{name}: {c.strip()[:80]}...")
    plain = re.sub(r"\]\([^)\s]*\)", "]", zh)
    for m in re.finditer(r"[\u4e00-\u9fff]\([^)]*\)|\([^)]*[\u4e00-\u9fff][^)]*\)", plain):
        say("ODD", "half-width brackets in Chinese text", m[0][:60])


SAYS_404_TO_PROGRAMS = ("www.ftc.gov",)       # even for its front page: open these by hand


def check_links(text: str) -> None:
    urls = sorted(u for u in set(re.findall(r"\]\((https://[^)\s]+)\)", text)) if "//example.com/" not in u)     # stand-ins

    def status(url: str) -> tuple[str, str]:
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": BROWSER}), timeout=15) as r:
                return "OK", str(r.status)
        except urllib.error.HTTPError as exc:
            refuses = urllib.parse.urlsplit(url).hostname in SAYS_404_TO_PROGRAMS
            return ("WRONG" if exc.code in (404, 410) and not refuses else "NOT CHECKED"), f"HTTP {exc.code}"
        except Exception as exc:
            return "NOT CHECKED", type(exc).__name__
    with ThreadPoolExecutor(6) as pool:
        for url, (result, why) in zip(urls, pool.map(status, urls)):
            say(result, "link", f"{url} ({why})")


def check_message(message: str, ticker: str, en: str, zh: str) -> None:
    message, _, ranks = message.partition("\n\n")                                  # the phone's part, and the e-mail's ranks below it
    say("OK" if len(message) <= 200 else "WRONG", "message length", f"{len(message)} characters")
    measure = "和自己两年来比，相对营收："
    said, message = message.startswith(measure), message.removeprefix(measure)
    mine = next((p for p in message.split(" ｜ ") if p.startswith(ticker + " ")), None)
    if mine is None:
        say("WRONG", "message", f"{ticker} isn't in it")
        return
    verdict = zh.splitlines()[0].split("：", 1)[1]
    words, _, marks = verdict.partition("（")                                    # the message has the first word and the marks
    short = words if words.startswith("数据不足") else words.split("，")[0]
    marks = [x for x in marks.rstrip("）").split("，") if x] + (["可能有原因"] if "> 便宜可能有原因：" in zh else [])
    begin = f"{ticker} {short}" + (f"（{'，'.join(marks)}）" if marks else "")
    right = mine == begin or mine.startswith(begin) and mine[len(begin)] in ("，" if marks else " ，") + ("$" if marks else "")
    say("OK" if right else "WRONG", "message verdict", f"snapshot \"{verdict}\", message \"{mine}\"")
    say("OK" if said or short == words else "WRONG", "message measure", "says what the verdicts compare" if said else "doesn't say what the verdicts compare")
    price = re.search(r"\$([\d,.]+)", mine)
    if price:
        say("OK" if f"US${price[1]} " in en else "WRONG", "message price", price[0])
    day_change = re.search(r"\$[\d,.]+ ([+-]?[\d.]+%)", mine)
    if day_change:
        say("OK" if f"（当天 {day_change[1]}）" in zh else "WRONG", "message, change on the day", day_change[1])
    moves = [re.search(r"结论从\S+?变为(?:偏低|正常|偏高)", x) for x in (mine, next((x for x in zh.splitlines() if x.startswith("**和上一份快照")), ""))]
    if any(moves):
        say("OK" if all(moves) and moves[0][0] == moves[1][0] else "WRONG", "message, change of verdict", f"message {moves[0] and moves[0][0]}, snapshot {moves[1] and moves[1][0]}")
    lows = [bool(re.match(r"[A-Z.]+ 偏低", p)) for p in message.split(" ｜ ")]
    say("OK" if lows == sorted(lows, reverse=True) else "WRONG", "message order", "a low verdict comes first")
    rank = re.search(rf"^{re.escape(ticker)} (?:比 (\d+)% 的日子(便宜|贵)|两年里最(便宜|贵))$", ranks, re.M)
    if not rank and not words.startswith("数据不足"):
        say("WRONG", "message rank", f"{ticker}'s rank isn't below the message")
    if rank:
        side = "cheaper" if "便宜" in rank[0] else "dearer"
        say("OK" if f"{side} than on {rank[1] or 100}% of days" in en else "WRONG", "message rank", rank[0])
    today = re.search(r"^\d{4}-\d{2}-\d{2}", en, re.M)[0]
    events = re.findall(r"^- \[\w+\] (\d{4}-\d{2}-\d{2}): ", en, re.M)
    left = [d[5:] if d < today else "" for d in events]                         # one headline per item, with its day unless it is today's
    met = re.search(r"\| 你的条件 \| \d+ 个里满足 (\d+) 个", zh)
    if met and int(met[1]) and "满足条件：" not in mine:
        say("OK" if "还有条件满足，见快照" in message else "WRONG", "message, conditions", f"{met[1]} met, and the message doesn't name them")
    for story in (p for p in message.split(" ｜ ") if ticker in p and p != mine):
        dated = re.match(r"(\d\d-\d\d) 的消息：", story)
        ok = (dated[1] if dated else "") in left
        say("OK" if ok else "WRONG", "message news", f"\"{story}\"" + ("" if ok else ": no item of that day in the snapshot, or old news without its day"))
        if ok:
            left.remove(dated[1] if dated else "")


def check(path: Path, message: str | None) -> None:
    text = path.read_text(encoding="utf-8")
    if "\n---\n" not in text:
        say("NOT CHECKED", "report", "not a two-part snapshot: " + text.strip()[:100])
        return
    en, zh = (half.strip() for half in text.split("\n---\n", 1))
    folder = path.resolve().parent.parent
    cfg = json.loads((folder / "watch_config.json").read_text(encoding="utf-8"))
    head = re.search(r"^(\d{4}-\d{2}-\d{2})( \d\d:\d\d ET, market open| close) · US\$([\d,.]+)", en, re.M)
    if not head:
        say("WRONG", "price line", "not found (if the layout changed, update this script)")
        return
    today, is_open, price = head[1], "open" in head[2], float(head[3].replace(",", ""))
    tk, cdr = cfg["underlying"], cfg.get("cdr_yahoo_symbol")
    cik = json.loads((folder.parent.parent / "tools" / "sec_ciks.json").read_text(encoding="utf-8"))[tk]
    benches = [b.strip() for b in cfg.get("benchmarks", "SPY,QQQ").split(",")]
    with ThreadPoolExecutor(6) as pool:
        own, other = pool.submit(prices, tk), pool.submit(prices, cdr) if cdr else None
        market = {b: pool.submit(prices, b) for b in benches}
        facts = pool.submit(get, f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik:010d}.json", SCRIPT)
        filings = pool.submit(get, f"https://data.sec.gov/submissions/CIK{cik:010d}.json", SCRIPT)
        links = pool.submit(check_links, text)
        s = Stock(*own.result(), facts.result(), today, price, is_open, cfg.get("fundamentals", {}).get("share_count") == "diluted")
        days = {b: f.result()[0] for b, f in market.items()}
        check_numbers(en, folder, cfg, s, other.result()[0] if other else None, facts.result(), days)
        check_profit_source(en, folder, facts.result())
        check_growth_shares_promises(en, folder, facts.result())
        check_freshness(en, path, folder, s, filings.result(), days)
        check_news(en, path)
        check_matters(en, zh, path, folder)
        check_text(en, zh)
        links.result()
    if message is not None:
        check_message(message, tk, en, zh)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("reports", nargs="+", help="research/<slug>/snapshots/<name>.md")
    ap.add_argument("--message", default=None, help="a file with the phone message of the same run")
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    message = Path(a.message).read_text(encoding="utf-8").strip() if a.message else None
    wrong = 0
    for name in a.reports:
        results.clear()
        check(Path(name), message)
        print(f"== {name}")
        for status, what, detail in sorted(results, key=lambda r: ("WRONG", "STALE", "ODD", "NOT CHECKED", "OK").index(r[0])):
            print(f"{status:12}{what}: {detail}" if detail else f"{status:12}{what}")
        tally = {k: sum(r[0] == k for r in results) for k in ("WRONG", "STALE", "ODD", "NOT CHECKED", "OK")}
        print("   " + ", ".join(f"{v} {k}" for k, v in tally.items()) + "\n")
        wrong += tally["WRONG"]
    sys.exit(1 if wrong else 0)


if __name__ == "__main__":
    main()
