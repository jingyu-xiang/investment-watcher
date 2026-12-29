#!/usr/bin/env python3
"""Price level: is the stock cheap or expensive compared with its own recent past?

The measure is price-to-sales (P/S): what the whole company costs, divided by its
revenue over the last four quarters. Today's P/S is ranked against each of the past
504 trading days (about 2 years):
  low     it was cheaper on at most 1/3 of those days
  high    it was cheaper on at least 2/3 of them
  normal  in between
The same rank over 1 and 3 years is reported too. The result is marked "low
confidence" when the three windows disagree, or when this measure hasn't worked on
this stock before: half a year after a low reading it should have gained more than
half a year after a high one.

Why this measure and this window: research/price-level/README.md. It compares the
stock with itself. It doesn't say what the stock is worth and it isn't advice.

Where the figures come from: daily closes and splits from Yahoo Finance, revenue
and share counts from the company's SEC reports (tools/sec_facts.py). A report
counts from the day after it was filed, so past ranks only use what was known then.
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
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import quarterly_report  # noqa: E402
import sec_facts  # noqa: E402
import valuation  # noqa: E402
from entry_levels import load_chart, market_open, parse_chart  # noqa: E402

WINDOWS = {"1y": 252, "2y": 504, "3y": 756}   # trading days
MAIN = "2y"                                   # the window that decides the band
MIN_VALUES = 200                              # fewer P/S values than this in a window: no answer
LOW, HIGH = 1 / 3, 2 / 3
NEAR_EDGE = 0.05                              # this close to a limit counts as near it
HOLD, STEP, MIN_SAMPLES = 120, 5, 8           # track record: half a year ahead, sampled weekly
STALE_DAYS = 200                              # four-quarter revenue older than this is not used
TERMINAL_GROWTH, YEARS, RAMP = 0.03, 10, 5    # the same as the quarterly report's reverse DCF


# ------------------------------------------------------------- company

def first_filed(facts: dict) -> dict[str, str]:
    """{quarter end: the day a revenue figure up to that date was first filed}."""
    out: dict[str, str] = {}
    for tag in sec_facts.CONCEPTS["revenue"][1]:
        for x in sec_facts._rows(facts, tag):
            if "start" in x and x["filed"] < out.get(x["end"], "9999"):
                out[x["end"]] = x["filed"]
    return out


def share_counts(facts: dict) -> list[tuple[str, int, float, str]]:
    """[(period end, days covered, average shares, the day it was filed)], oldest period first. For each period end the
    shortest period wins (a quarter over the year so far), then the latest filing."""
    best: dict[str, tuple[int, float, str]] = {}
    for x in sec_facts._rows(facts, sec_facts.SHARE_TAGS["shares"]):  # oldest filing first
        if "start" not in x or not x["val"]:
            continue
        days = (sec_facts._day(x["end"]) - sec_facts._day(x["start"])).days
        if 75 <= days <= 380 and (x["end"] not in best or days <= best[x["end"]][0]):
            best[x["end"]] = (days, float(x["val"]), x["filed"])
    return [(end, *best[end]) for end in sorted(best)]


def shares_for(counts: list[tuple[str, int, float, str]], end: str) -> tuple[float, str] | None:
    """The newest quarterly average up to a quarter end. A 10-K only gives the average of the whole year, which lags when
    the count is growing, so the quarter before is used instead; a longer average only when there is no recent quarter."""
    known = [c for c in counts if c[0] <= end]
    recent = [c for c in known if c[1] <= 105 and (sec_facts._day(end) - sec_facts._day(c[0])).days <= STALE_DAYS]
    pick = (recent or known)[-1:]
    return (pick[0][2], pick[0][3]) if pick else None


def filings_from(facts: dict, revenue: dict[str, float]) -> list[dict]:
    """One row per quarter: revenue over its last four quarters, the share count, and when all of it was public."""
    ends, filed, counts = sorted(revenue), first_filed(facts), share_counts(facts)
    out = []
    for i in range(3, len(ends)):
        four, end = ends[i - 3:i + 1], ends[i]
        total = sum(revenue[e] for e in four)
        shares = shares_for(counts, end)
        if not sec_facts.consecutive(four) or total <= 0 or not shares or any(e not in filed for e in four):
            continue
        out.append({"quarter_end": end, "filed": max(filed[e] for e in four), "revenue_4q": total,
                    "shares": shares[0], "shares_filed": shares[1]})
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


def ps_series(bars: list[dict], filings: list[dict], splits: list[tuple[str, float]]) -> list[float | None]:
    """Each day's close divided by the sales per share known before that day."""
    todo = sorted(filings, key=lambda f: f["filed"])
    out, newest, per_share, i = [], None, None, 0
    for b in bars:
        while i < len(todo) and todo[i]["filed"] < b["date"]:
            if newest is None or todo[i]["quarter_end"] > newest["quarter_end"]:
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


def track_record(closes: list[float], ps: list[float | None], window: int = WINDOWS[MAIN], hold: int = HOLD) -> dict:
    """What the stock did half a year after past low and high readings."""
    gains: dict[str, list[float]] = {"low": [], "high": [], "normal": []}
    for i in range(0, len(closes) - hold, STEP):
        b = band(rank_at(ps, i, window))
        if b:
            gains[b].append(closes[i + hold] / closes[i] - 1)
    low, high = gains["low"], gains["high"]
    mean = lambda v: statistics.fmean(v) if v else None  # noqa: E731
    if min(len(low), len(high)) < MIN_SAMPLES:
        result = "unknown"
    else:
        result = "worked" if mean(low) > mean(high) else "backwards"
    return {"result": result, "low_mean": mean(low), "high_mean": mean(high), "n_low": len(low), "n_high": len(high)}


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
            "revenue": (guidance["low"] + guidance["high"]) / 2 if guidance else figures["ttm_revenue"],
            "fcf_margin_now": figures["ttm_fcf_margin"] or 0.0,
            "fcf_margin": statistics.median(settings.get("fcf_margins", [0.15, 0.20, 0.25])),
            "discount_rate": statistics.median(settings.get("discount_rates", [0.09, 0.11, 0.13]))}


def growth_in_price(price: float, g: dict | None) -> float | None:
    """The yearly revenue growth over 10 years that makes today's price add up."""
    if not g:
        return None
    return valuation.implied_growth(price * g["shares"] + g["net_debt"], g["revenue"], g["fcf_margin_now"], g["fcf_margin"],
                                    g["discount_rate"], TERMINAL_GROWTH, YEARS, RAMP)


def company_part(cfg: dict, notes_path: Path, price: float, day: str, facts: dict) -> dict:
    """Everything taken from the SEC (and debt and cash from Yahoo), saved so a later run can fall back on it."""
    tk, q = cfg["underlying"], sec_facts.quarterly(facts)
    ends = sec_facts.quarter_ends(q)
    last = ends[-1]
    ago = q["revenue"].get(sec_facts.year_before(last, ends))
    part = {"sec_date": day, "filings": filings_from(facts, q["revenue"]), "quarter_end": last,
            "latest_growth": q["revenue"][last] / ago - 1 if ago else None}
    checks = quarterly_report.run_checks(q, ends, quarterly_report.notes_for(notes_path, last))
    part["checks"] = [{"short": quarterly_report.SHORT[c["name"]], "status": c["status"]} for c in checks]
    try:
        figures = valuation.company_figures(tk, valuation.fetch_fundamentals(tk, facts), price, day)
        part["growth_inputs"] = growth_inputs(cfg, notes_path, figures)
    except Exception as exc:  # the band doesn't need it
        part["growth_inputs"], part["growth_error"] = None, str(exc)
    return part


# -------------------------------------------------------------- result

COMPANY_KEYS = ("sec_date", "filings", "quarter_end", "latest_growth", "checks", "growth_inputs")


def build(ticker: str, bars: list[dict], splits: list[tuple[str, float]], company: dict, partial: bool = False) -> dict:
    closes = [b["close"] for b in bars]
    ps, price = ps_series(bars, company.get("filings") or [], splits), closes[-1]
    last = len(ps) - 1
    pct = {name: rank_at(ps, last, days) for name, days in WINDOWS.items()}
    bands = {name: band(p) for name, p in pct.items()}
    limits = edges(ps[max(0, last - WINDOWS[MAIN]):last]) if pct[MAIN] is not None else None
    per_ps = price / ps[-1] if ps[-1] else None
    track = track_record(closes, ps)
    year = bars[-WINDOWS["1y"]:]
    low, high = min(b["low"] for b in year), max(b["high"] for b in year)
    return {
        "ticker": ticker, "generated_at": dt.datetime.now().astimezone().isoformat(timespec="minutes"),
        "date": bars[-1]["date"], "price": price, "partial": partial, "ps": ps[-1], "pct": pct,
        "band": bands[MAIN], "bands": bands,
        "near_edge": pct[MAIN] is not None and min(abs(pct[MAIN] - LOW), abs(pct[MAIN] - HIGH)) < NEAR_EDGE,
        "low_below": limits[0] * per_ps if limits else None, "high_above": limits[1] * per_ps if limits else None,
        "track": track, "low_confidence": len(set(bands.values())) > 1 or bands[MAIN] is None or track["result"] != "worked",
        "implied_growth": growth_in_price(price, company.get("growth_inputs")),
        "range_52w": {"low": low, "high": high, "pos": (price - low) / (high - low) if high > low else None},
        **{k: company.get(k) for k in COMPANY_KEYS},
    }


def day_share(p: float) -> int:
    """A rank as a whole percentage. 100 and 0 are kept for "every day" and "no day"."""
    n = round(100 * p)
    return 99 if n == 100 and p < 1 else 1 if n == 0 and p > 0 else n


def text(r: dict) -> str:
    p = lambda v, sign=False: "n/a" if v is None else f"{100 * v:{'+' if sign else ''}.0f}%"  # noqa: E731
    usd = lambda v: "n/a" if v is None else f"US${v:,.2f}"  # noqa: E731
    marks = [m for m, on in (("low confidence", r["low_confidence"]), ("near a limit", r["near_edge"])) if on and r["band"]]
    t = r["track"]
    look = [c["short"] for c in r["checks"] or [] if c["status"] == quarterly_report.LOOK]
    return "\n".join([
        f"{r['ticker']} price level on {r['date']}: {(r['band'] or 'not enough history').upper()}" + (f" ({', '.join(marks)})" if marks else ""),
        f"  Price {usd(r['price'])}, P/S {'n/a' if r['ps'] is None else format(r['ps'], '.1f')}, dearer than on "
        f"{' / '.join('n/a' if v is None else f'{day_share(v)}%' for v in r['pct'].values())} of days in the past 1 / 2 / 3 years",
        f"  Low at or below {usd(r['low_below'])}, high above {usd(r['high_above'])}",
        f"  Track record: {t['result']} (half a year later, on average: {p(t['low_mean'], True)} after a low reading, n={t['n_low']}; "
        f"{p(t['high_mean'], True)} after a high one, n={t['n_high']})",
        f"  Growth in the price: {p(r['implied_growth'])} a year for {YEARS} years; latest quarter {p(r['latest_growth'], True)}",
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
        company = {k: saved.get(k) for k in COMPANY_KEYS}
        print(f"(company figures unavailable: {exc}; " + (f"using the figures saved on {company['sec_date']})" if company["sec_date"]
                                                    else "nothing saved to fall back on)"))
    if company.get("growth_error"):
        print(f"(growth in the price unavailable: {company['growth_error']})")
    r = build(tk, bars, splits_from(payload), company, market_open(meta))
    print(text(r))
    if a.out:
        Path(a.out).parent.mkdir(parents=True, exist_ok=True)
        Path(a.out).write_text(json.dumps(r, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
