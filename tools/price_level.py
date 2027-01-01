#!/usr/bin/env python3
"""Price level: is the stock cheap or expensive compared with its own recent past?

The measure is price-to-sales (P/S): what the whole company costs, divided by its
revenue over the last four quarters. Today's P/S is ranked against each of the past
504 trading days (about 2 years):
  low     it was cheaper on at most 1/3 of those days
  high    it was cheaper on at least 2/3 of them
  normal  in between
The same rank over 1 and 3 years is reported too, and the result is marked "low
confidence" when the three windows disagree.

This describes the price; it doesn't predict it. In a test on 44 stocks, low readings
were followed by no better gains than chance gives (research/price-level/README.md).
It compares the stock with itself, doesn't say what it is worth, and isn't advice.

Where the figures come from: daily closes and splits from Yahoo Finance, revenue
and share counts from the company's SEC reports (tools/sec_facts.py). A report
counts from the day after it was filed, with the figures it had then, so past ranks
only use what was known at the time.
If the SEC can't be reached, the figures saved by the last run are used and the
output says from which day they are.

Usually run by tools/run_watch.py. By hand, from the project root:
  python3 -I tools/price_level.py --config research/bloom-energy/watch_config.json
Add --data-dir to use the prices cached by tools/technicals.py, and --out to save
the result as JSON.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import statistics
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import quarterly_report  # noqa: E402
import sec_facts  # noqa: E402
import valuation  # noqa: E402
from entry_levels import load_chart, market_open, parse_chart  # noqa: E402

WINDOWS = {"1y": 252, "2y": 504, "3y": 756}   # trading days
MAIN = "2y"                                   # the window that decides the band
MIN_VALUES = 200                              # fewer P/S values than this (about ten months) in a window: no answer
LOW, HIGH = 1 / 3, 2 / 3
NEAR_EDGE = 0.05                              # this close to a limit counts as near it: a few ordinary days can move the rank that far
STALE_DAYS = 200                              # revenue and share counts older than this are not used
LOSS_DAYS = 400                               # how long the diluted average of the last quarter with a profit stands in during losses
TERMINAL_GROWTH, YEARS, RAMP = 0.03, 10, 5    # the same as the quarterly report's reverse DCF


# ------------------------------------------------------------- company

def average_shares(rows: list[dict], end: str, oldest: int = STALE_DAYS) -> tuple[float, str] | None:
    """(average shares, the day that was filed) for the newest quarter up to a quarter end. A 10-K only gives the average
    of the whole year, which lags when the count is growing, so the quarter before is used instead; a longer average only
    when there is no recent quarter. A count that is too old is not used at all: the P/S would be wrong, not just late."""
    best: dict[str, tuple[int, float, str]] = {}
    for x in rows:  # oldest filing first, so the latest one wins; for the same end, the shortest period
        if "start" not in x or not x["val"] or not 0 <= (sec_facts._day(end) - sec_facts._day(x["end"])).days <= oldest:
            continue
        days = (sec_facts._day(x["end"]) - sec_facts._day(x["start"])).days
        if 75 <= days <= 380 and (x["end"] not in best or days <= best[x["end"]][0]):
            best[x["end"]] = (days, float(x["val"]), x["filed"])
    pick = max([e for e, (days, _, _) in best.items() if days <= 105] or best, default=None)
    return best[pick][1:] if pick else None


def cover_shares(facts: dict) -> dict[str, float]:
    """{filing day: shares outstanding, from the first page of the report}. Companies with two share classes don't have it."""
    rows = facts["facts"].get("dei", {}).get("EntityCommonStockSharesOutstanding", {}).get("units", {}).get("shares", [])
    return {x["filed"]: float(x["val"]) for x in rows if x["form"].split("/")[0] in sec_facts.REPORT_FORMS and x["val"]}


def balance_shares(facts: dict, end: str, day: str) -> tuple[float, str] | None:
    """(shares outstanding on the balance sheet, the day that was filed), for a company that gives neither an average nor
    a count on the first page for all its shares together: Alphabet, with three share classes, until July 2024."""
    known = [x for x in sec_facts._rows(facts, "CommonStockSharesOutstanding") if x["filed"] <= day and x["val"]
             and 0 <= (sec_facts._day(end) - sec_facts._day(x["end"])).days <= STALE_DAYS]
    best = max(known, key=lambda x: (x["end"], x["filed"]), default=None)
    return (float(best["val"]), best["filed"]) if best else None


def without_losses(facts: dict, averages: list[dict]) -> list[dict]:
    """The diluted averages of periods with a profit. In a period with a loss the rules leave out options and awards, so the
    diluted average falls to the plain one, and the stock would look cheaper overnight though nothing happened to its shares."""
    plain = {(x.get("start"), x["end"], x["val"]) for x in sec_facts._rows(facts, sec_facts.SHARE_TAGS["shares"][0])}
    return [x for x in averages if (x.get("start"), x["end"], x["val"]) not in plain]


def filings_from(facts: dict, diluted: bool = False) -> list[dict]:
    """What each report made known: revenue over the last four quarters and the share count, using only figures filed by
    that day. Later restatements therefore don't change earlier readings (Bloom restated 2018 and 2019, for example).
    The share count is the one on the report's first page, or the average if that is missing or can't be right, or else
    the one on the balance sheet.
    diluted: take the diluted average instead (see diluted_count)."""
    tags = [sec_facts._rows(facts, tag) for tag in sec_facts.CONCEPTS["revenue"][1]]
    averages = sorted((x for tag in sec_facts.SHARE_TAGS["diluted_shares" if diluted else "shares"] for x in sec_facts._rows(facts, tag)), key=lambda x: x["filed"])
    profitable = without_losses(facts, averages) if diluted else []
    covers, out = {} if diluted else cover_shares(facts), []
    for day in sorted({x["filed"] for rows in tags for x in rows if "start" in x}):
        revenue: dict[str, float] = {}
        for rows in reversed(tags):  # the first tag that has a quarter wins
            revenue.update(sec_facts.flow_values([x for x in rows if x["filed"] <= day]))
        four = sorted(revenue)[-4:]
        total = sum(revenue[e] for e in four)
        if len(four) < 4 or not sec_facts.consecutive(four) or total <= 0:
            continue
        count = average_shares([x for x in profitable if x["filed"] <= day], four[-1], LOSS_DAYS) if diluted else None
        count = count or average_shares([x for x in averages if x["filed"] <= day], four[-1])
        if day in covers and (count is None or 0.7 < covers[day] / count[0] < 1.4):
            count = covers[day], day
        count = count or (None if diluted else balance_shares(facts, four[-1], day))
        if count:
            row = {"quarter_end": four[-1], "filed": day, "revenue_4q": total, "shares": count[0], "shares_filed": count[1]}
            if not out or any(row[k] != out[-1][k] for k in ("quarter_end", "revenue_4q", "shares")):
                out.append(row)
    return out


def splits_from(payload: dict) -> list[tuple[str, float]]:
    """[(date, new shares per old share)] from a Yahoo chart downloaded with events=split."""
    result = payload["chart"]["result"][0]
    offset = result["meta"].get("gmtoffset", 0)
    rows = ((result.get("events") or {}).get("splits") or {}).values()
    return sorted((dt.datetime.fromtimestamp(s["date"] + offset, dt.timezone.utc).date().isoformat(),
                   s["numerator"] / s["denominator"]) for s in rows)


# ----------------------------------------------------------- P/S ranks

def sales_per_share(filing: dict, splits: list[tuple[str, float]]) -> float:
    """Four-quarter revenue per share, counted in today's shares, as Yahoo's past prices are."""
    shares = filing["shares"]
    for day, ratio in splits:
        if day > filing["shares_filed"]:
            shares *= ratio
    return filing["revenue_4q"] / shares


def shares_today(filings: list[dict], splits: list[tuple[str, float]]) -> float | None:
    """The newest share count, in today's shares."""
    return filings[-1]["revenue_4q"] / sales_per_share(filings[-1], splits) if filings else None


def ps_series(bars: list[dict], filings: list[dict], splits: list[tuple[str, float]]) -> list[float | None]:
    """Each day's close divided by the sales per share known before that day."""
    todo = sorted(filings, key=lambda f: f["filed"])
    out, newest, per_share, i = [], None, None, 0
    for b in bars:
        while i < len(todo) and todo[i]["filed"] < b["date"]:
            if newest is None or todo[i]["quarter_end"] >= newest["quarter_end"]:
                newest = todo[i]
                per_share = sales_per_share(newest, splits)
            i += 1
        fresh = newest and (dt.date.fromisoformat(b["date"]) - dt.date.fromisoformat(newest["quarter_end"])).days <= STALE_DAYS
        out.append(b["close"] / per_share if fresh else None)
    return out


def percentile(history: list[float | None], now: float | None) -> float | None:
    """The share of past values below now, from 0 to 1."""
    known = [v for v in history if v is not None]
    if now is None or len(known) < MIN_VALUES:
        return None
    return sum(v < now for v in known) / len(known)


def band(pct: float | None) -> str | None:
    if pct is None:
        return None
    return "low" if pct <= LOW else "high" if pct >= HIGH else "normal"


def edges(history: list[float | None]) -> tuple[float, float] | None:
    """The P/S limits: low at or below the first, high above the second (the same rule as band())."""
    known = sorted(v for v in history if v is not None)
    n = len(known)
    return None if n < MIN_VALUES else (known[n // 3], known[(2 * n + 2) // 3 - 1])


def rank_at(ps: list[float | None], i: int, window: int) -> float | None:
    """Day i's P/S ranked against the `window` days before it."""
    return percentile(ps[max(0, i - window):i], ps[i])


# -------------------------------------------------------------- growth

def growth_inputs(cfg: dict, notes_path: Path, figures: dict) -> dict:
    """What the reverse DCF needs besides the price. It starts from the latest guidance, or else from four-quarter revenue."""
    settings = cfg.get("fundamentals", {})
    guidance = None
    if notes_path.exists():
        quarters = [e for e in json.loads(notes_path.read_text(encoding="utf-8"))["quarters"] if e <= figures["last_quarter"]]
        if quarters:
            guidance = (quarterly_report.notes_for(notes_path, max(quarters)) or {}).get("guidance")
    return {"shares": figures["shares"], "net_debt": (figures["debt"] or 0) - (figures["cash"] or 0),
            "revenue": (guidance["low"] + guidance["high"]) / 2 if guidance else figures["ttm_revenue"], "start": guidance["label"] if guidance else "four quarters",
            "fcf_margin_now": figures["ttm_fcf_margin"] or 0.0,
            "fcf_margin": statistics.median(settings.get("fcf_margins", [0.15, 0.20, 0.25])),
            "discount_rate": statistics.median(settings.get("discount_rates", [0.09, 0.11, 0.13]))}


def growth_in_price(price: float, g: dict | None, margin: float | None = None) -> float | None:
    """The yearly revenue growth over 10 years that makes today's price add up, when free cash flow moves to the usual
    margin in the settings, or to `margin`."""
    margin = g["fcf_margin"] if g and margin is None else margin
    if not g or margin <= 0:
        return None
    return valuation.implied_growth(price * g["shares"] + g["net_debt"], g["revenue"], g["fcf_margin_now"], margin,
                                    g["discount_rate"], TERMINAL_GROWTH, YEARS, RAMP)


def diluted_count(cfg: dict) -> bool:
    """True if the settings ask for the diluted average. For a company that counts shares it has promised but that nobody has
    earned yet: Tesla's first page has the 424 million of its chief executive's 2025 award. The diluted average has the
    options and awards that can really turn into shares, and no jump on the day when such an award is granted."""
    return cfg.get("fundamentals", {}).get("share_count") == "diluted"


def company_part(cfg: dict, notes_path: Path, price: float, day: str, facts: dict) -> dict:
    """Everything taken from the SEC (and debt and cash from Yahoo), saved so a later run can fall back on it."""
    tk, q = cfg["underlying"], sec_facts.quarterly(facts)
    ends = sec_facts.quarter_ends(q)
    last = ends[-1]
    ago = q["revenue"].get(sec_facts.year_before(last, ends))
    part = {"sec_date": day, "filings": filings_from(facts, diluted_count(cfg)), "quarter_end": last,
            "latest_growth": q["revenue"][last] / ago - 1 if ago else None}
    notes = quarterly_report.notes_for(notes_path, last)
    checks, own = quarterly_report.run_checks(q, ends, notes), quarterly_report.own_growth(q, ends, notes)
    part["own_growth"] = {k: own[k] for k in ("any", "own", "open", "bought", "together", "minor", "small")} if own else None       # None: nobody has looked yet
    part["checks"] = [{"short": quarterly_report.SHORT[c["name"]], "status": c["status"], "year_ago_only": c.get("year_ago_only", False), "silent": c.get("silent", False)} for c in checks]
    part["one_offs"] = quarterly_report.one_offs_in(notes, last)
    part["growth_without_one_offs"] = quarterly_report.growth_without_one_offs(q["revenue"][last], ago, notes, last)
    try:
        figures = valuation.company_figures(tk, valuation.fetch_fundamentals(tk, facts, diluted_count(cfg)), price, day)
        part["growth_inputs"] = growth_inputs(cfg, notes_path, figures)
    except Exception as exc:  # the band doesn't need it
        part["growth_inputs"], part["growth_error"] = None, str(exc)
    return part


# -------------------------------------------------------------- result

COMPANY_KEYS = ("sec_date", "filings", "quarter_end", "latest_growth", "own_growth", "checks", "one_offs", "growth_without_one_offs", "growth_inputs")


def sales_change(filings: list[dict]) -> float | None:
    """How much larger the four-quarter revenue is than a year earlier, both as first reported."""
    now = filings[-1] if filings else None
    ago = [f for f in filings if 350 <= (dt.date.fromisoformat(now["quarter_end"]) - dt.date.fromisoformat(f["quarter_end"])).days <= 380] if now else []
    return now["revenue_4q"] / ago[0]["revenue_4q"] - 1 if ago else None


def build(ticker: str, bars: list[dict], splits: list[tuple[str, float]], company: dict, partial: bool = False, gap: dict | None = None) -> dict:
    """gap: the days ("from", "to") on which the share count had the shares paid for a purchase ("name") but the
    four-quarter revenue didn't have all of its sales yet. They look too expensive, so today looks too cheap next to them."""
    filings, price = company.get("filings") or [], bars[-1]["close"]
    ps = ps_series(bars, filings, splits)
    last = len(ps) - 1
    pct = {name: rank_at(ps, last, days) for name, days in WINDOWS.items()}
    bands = {name: band(p) for name, p in pct.items()}
    limits = edges(ps[max(0, last - WINDOWS[MAIN]):last]) if pct[MAIN] is not None else None
    per_ps = price / ps[-1] if ps[-1] else None
    growth = dict(company["growth_inputs"], shares=shares_today(filings, splits)) if company.get("growth_inputs") and filings else None
    problem = None
    if pct[MAIN] is None:
        problem = "no company data" if not filings else "old report" if ps[-1] is None else "short history"
    year = bars[-WINDOWS["1y"]:]
    # A high verdict is reached in spite of those days, so they are no reason to doubt it.
    skewed = gap["name"] if gap and bands[MAIN] != "high" and any(gap["from"] <= b["date"] <= gap["to"] for b in bars[max(0, last - WINDOWS["3y"]):]) else None
    low, high = min(b["low"] for b in year), max(b["high"] for b in year)
    return {
        "ticker": ticker, "generated_at": dt.datetime.now().astimezone().isoformat(timespec="minutes"),
        "date": bars[-1]["date"], "price": price, "partial": partial, "ps": ps[-1], "pct": pct, "problem": problem,
        "band": bands[MAIN], "bands": bands,
        "near_edge": pct[MAIN] is not None and min(abs(pct[MAIN] - LOW), abs(pct[MAIN] - HIGH)) < NEAR_EDGE,
        "low_below": limits[0] * per_ps if limits else None, "high_above": limits[1] * per_ps if limits else None,
        "low_confidence": len(set(bands.values())) > 1 or bool(skewed), "purchase_gap": skewed,
        "price_1y": price / bars[last - WINDOWS["1y"]]["close"] - 1 if last >= WINDOWS["1y"] else None, "sales_1y": sales_change(filings), "splits": [list(x) for x in splits[-3:]],
        "implied_growth": growth_in_price(price, growth),
        "implied_growth_same_margin": growth_in_price(price, growth, growth["fcf_margin_now"]) if growth else None,
        "range_52w": {"low": low, "high": high, "pos": (price - low) / (high - low) if high > low else None},
        **{k: company.get(k) for k in COMPANY_KEYS}, "growth_inputs": growth,
        "own_growth": company.get("own_growth", {"missing": True}),             # data saved before 2027 doesn't have it
    }


def day_share(p: float) -> int:
    """A rank as a whole percentage. 100 and 0 are kept for "every day" and "no day"."""
    n = round(100 * p)
    return 99 if n == 100 and p < 1 else 1 if n == 0 and p > 0 else n


def text(r: dict) -> str:
    p = lambda v, sign=False: "n/a" if v is None else f"{100 * v:{'+' if sign else ''}.0f}%"  # noqa: E731
    usd = lambda v: "n/a" if v is None else f"US${v:,.2f}"  # noqa: E731
    marks = [m for m, on in (("low confidence", r["low_confidence"]), ("near a limit", r["near_edge"])) if on and r["band"]]
    look = [c["short"] for c in r["checks"] or [] if c["status"] == quarterly_report.LOOK]
    return "\n".join([
        f"{r['ticker']} price level on {r['date']}: {(r['band'] or 'no verdict, ' + r['problem']).upper()}" + (f" ({', '.join(marks)})" if marks else ""),
        f"  Price {usd(r['price'])}, P/S {'n/a' if r['ps'] is None else format(r['ps'], '.1f')}, dearer than on "
        f"{' / '.join('n/a' if v is None else f'{day_share(v)}%' for v in r['pct'].values())} of days in the past 1 / 2 / 3 years",
        f"  Low at or below {usd(r['low_below'])}, high above {usd(r['high_above'])}",
        f"  Growth in the price: {p(r['implied_growth'])} a year for {YEARS} years, or {p(r['implied_growth_same_margin'])} at today's "
        f"cash margin; latest quarter {p(r['latest_growth'], True)}",
        f"  1-year range: {usd(r['range_52w']['low'])} to {usd(r['range_52w']['high'])}, now at {p(r['range_52w']['pos'])}",
        f"  Quarter to {r['quarter_end']}: {len(look)} of {len(r['checks'] or [])} checks need a closer look" + (f" ({', '.join(look)})" if look else ""),
        f"  SEC figures from {r['sec_date']}"])


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", required=True, help="the stock's watch_config.json")
    ap.add_argument("--data-dir", default=None, help="Yahoo JSON cache written by tools/technicals.py")
    ap.add_argument("--out", default=None, help="write the result as JSON here; also where the fallback figures are read from")
    a = ap.parse_args()
    cfg = json.loads(Path(a.config).read_text(encoding="utf-8"))
    tk = cfg["underlying"]
    payload = load_chart(tk, a.data_dir)
    meta, bars = parse_chart(payload)
    try:
        company = company_part(cfg, Path(a.config).with_name("filing_notes.json"), bars[-1]["close"], bars[-1]["date"],
                               sec_facts.fetch_company_facts(tk))
    except Exception as exc:
        saved = json.loads(Path(a.out).read_text(encoding="utf-8")) if a.out and Path(a.out).exists() else {}
        company = {k: saved[k] for k in COMPANY_KEYS if k in saved}
        print(f"(company figures unavailable: {exc}; " + (f"using the figures saved on {company['sec_date']})" if company.get("sec_date")
                                                    else "nothing saved to fall back on)"))
    if company.get("growth_error"):
        print(f"(growth in the price unavailable: {company['growth_error']})")
    today = dt.datetime.fromtimestamp(time.time() + meta.get("gmtoffset", 0), dt.timezone.utc).date().isoformat()
    r = build(tk, bars, splits_from(payload), company, market_open(meta) and bars[-1]["date"] == today,
              cfg.get("fundamentals", {}).get("purchase_gap"))
    print(text(r))
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps(r, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
