#!/usr/bin/env python3
"""Valuation context: size, peer multiples and a reverse DCF.

This gives context, not a price target or a rating.

- Size: market value, debt, cash, enterprise value (EV), revenue, margins, free cash flow (FCF)
- Peers: EV / last-4-quarter revenue, latest-quarter revenue growth, operating margin
- Reverse DCF: the yearly revenue growth over the next N years that makes the
  present value of future free cash flow equal today's EV, for a grid of
  discount rates and steady-state FCF margins. The FCF margin moves from
  today's level to the steady-state level over --ramp years; growth after year
  N is --terminal-growth.

Where the figures come from: revenue, profit and cash flow from the companies' own
SEC reports (tools/sec_facts.py); debt, cash and the share count from Yahoo
Finance, which counts them the same way for every company, or from the SEC if Yahoo
has none for that quarter; prices from Yahoo. Operating income also falls back to
Yahoo, because some companies (Eaton) don't tag it. Companies that report to the
SEC only once a year (Check Point) are skipped.

Standard library only. Run from the project root, for example:
  python3 -I tools/valuation.py --ticker BE --peers VRT,ETN,GEV,PLUG,FCEL \
      --base-revenue 4.5e9 --base-label "2026 guidance midpoint" --fcf-margins 0.15,0.20,0.25
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import sys
import time
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sec_facts  # noqa: E402

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
SAME_SHARES = 0.1        # further apart, one of the two misses a split or a class of shares
YAHOO_TYPES = ("quarterlyOperatingIncome", "quarterlyTotalDebt", "quarterlyCashCashEquivalentsAndShortTermInvestments",
               "quarterlyOrdinarySharesNumber")


# ----------------------------------------------------------------- data

def _get(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def fetch_yahoo(ticker: str) -> dict[str, dict[str, float]]:
    """{type: {quarter end: value}} for YAHOO_TYPES, quarters of roughly the last three years."""
    p2 = int(time.time())
    p1 = p2 - 3 * 366 * 86400
    url = ("https://query1.finance.yahoo.com/ws/fundamentals-timeseries/v1/finance/timeseries/"
           f"{urllib.parse.quote(ticker)}?symbol={urllib.parse.quote(ticker)}&type={','.join(YAHOO_TYPES)}&period1={p1}&period2={p2}")
    out: dict[str, dict[str, float]] = {}
    for r in _get(url)["timeseries"]["result"]:
        ty = r["meta"]["type"][0]
        out[ty] = {v["asOfDate"]: float(v["reportedValue"]["raw"]) for v in r.get(ty, []) if v}
    return out


def combine(q: dict[str, dict[str, float]], yahoo: dict[str, dict[str, float]], diluted: bool = False) -> dict[str, list[tuple[str, float]]]:
    """The series company_figures() needs, oldest first, from SEC quarters (sec_facts.quarterly) and Yahoo's.
    diluted: the market value is worked out with the diluted average (price_level.diluted_count)."""
    ends = sec_facts.quarter_ends(q)
    series = lambda values: sorted((e, v) for e, v in values.items() if e in ends)  # noqa: E731
    debt, cash = dict(yahoo.get("quarterlyTotalDebt", {})), dict(yahoo.get("quarterlyCashCashEquivalentsAndShortTermInvestments", {}))
    for e in ends:
        parts = [q["long_term_debt"].get(e), q["current_debt"].get(e)]
        if e not in debt and any(v is not None for v in parts):
            debt[e] = sum(v or 0 for v in parts)
        if e not in cash and e in q["cash"]:
            cash[e] = q["cash"][e] + q["short_term_investments"].get(e, 0)
    shares, yahoo_shares, newest = {}, yahoo.get("quarterlyOrdinarySharesNumber", {}), None
    for e in ends:  # a 10-K has no fourth-quarter share average, so the one before it is carried over
        newest = yahoo_shares.get(e) or q["shares"].get(e) or newest
        cover = q.get("cover_shares", {}).get(e)        # the report's first page is newer: Yahoo can be a quarter behind a buyback
        if cover and newest and abs(cover / newest - 1) < SAME_SHARES:
            newest = cover
        if diluted:
            count, before = q["diluted_shares"].get(e), shares.get(ends[ends.index(e) - 1]) if e != ends[0] else None
            loss = count == q["shares"].get(e)              # then it leaves out the options and awards (price_level.without_losses)
            newest = before or count if loss or not count else count
        if newest:
            shares[e] = newest
    return {
        "revenue": series(q["revenue"]),
        "operating_income": series({**yahoo.get("quarterlyOperatingIncome", {}), **q["operating_income"]}),
        "free_cash_flow": series({e: v - q["capex"][e] for e, v in q["operating_cash_flow"].items() if e in q["capex"]}),
        "shares": series(shares), "diluted_shares": series(q["diluted_shares"]),
        "debt": series(debt), "cash": series(cash),
    }


def fetch_fundamentals(ticker: str, facts: dict | None = None, diluted: bool = False) -> dict[str, list[tuple[str, float]]]:
    try:
        yahoo = fetch_yahoo(ticker)
    except Exception:  # the SEC figures are enough without it
        yahoo = {}
    return combine(sec_facts.quarterly(facts or sec_facts.fetch_company_facts(ticker)), yahoo, diluted)


def fetch_price(ticker: str) -> tuple[float, str]:
    j = _get(f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(ticker)}?range=5d&interval=1d")
    meta = j["chart"]["result"][0]["meta"]
    day = dt.datetime.fromtimestamp(meta["regularMarketTime"], dt.timezone.utc).date().isoformat()
    return float(meta["regularMarketPrice"]), day


# ------------------------------------------------------------- figures

def company_figures(ticker: str, f: dict, price: float, price_date: str) -> dict:
    rev = f.get("revenue", [])
    if len(rev) < 4 or not sec_facts.consecutive([d for d, _ in rev[-4:]]):
        raise ValueError(f"{ticker}: fewer than 4 quarters of revenue in a row")
    last = rev[-1][0]

    def last4(key: str) -> list[float] | None:
        """The same four quarters as revenue, or None if one is missing."""
        have = dict(f.get(key, []))
        return [have[d] for d, _ in rev[-4:]] if all(d in have for d, _ in rev[-4:]) else None

    def balance(key: str) -> float | None:
        return dict(f.get(key, [])).get(last)
    ttm = sum(v for _, v in rev[-4:])
    oi, fcf = last4("operating_income"), last4("free_cash_flow")
    shares, debt, cash = balance("shares"), balance("debt"), balance("cash")
    if not shares:
        raise ValueError(f"{ticker}: no share count")
    mcap = price * shares
    year_ago = dict(rev).get(sec_facts.year_before(last, [d for d, _ in rev]))
    return {
        "ticker": ticker, "price": price, "price_date": price_date, "last_quarter": last,
        "shares": shares, "diluted_shares": balance("diluted_shares"),
        "market_cap": mcap, "debt": debt, "cash": cash, "ev": mcap + (debt or 0) - (cash or 0),
        "ttm_revenue": ttm, "latest_q_revenue": rev[-1][1],
        "latest_q_growth": rev[-1][1] / year_ago - 1 if year_ago else None,
        "ttm_op_margin": sum(oi) / ttm if oi else None,
        "ttm_fcf": sum(fcf) if fcf else None, "ttm_fcf_margin": sum(fcf) / ttm if fcf else None,
    }


def dcf_value(g: float, r0: float, m0: float, m_ss: float, wacc: float, tg: float, years: int = 10, ramp: int = 5) -> float:
    """Present value of FCF for revenue growing at g a year from r0, margin m0 -> m_ss over `ramp` years."""
    v, r = 0.0, r0
    for y in range(1, years + 1):
        r *= 1 + g
        m = m0 + (m_ss - m0) * min(y, ramp) / ramp if ramp else m_ss
        v += r * m / (1 + wacc) ** y
    return v + r * (1 + tg) * m_ss / (wacc - tg) / (1 + wacc) ** years


def implied_growth(ev: float, r0: float, m0: float, m_ss: float, wacc: float, tg: float,
                   years: int = 10, ramp: int = 5) -> float | None:
    lo, hi = -0.5, 2.0
    if not dcf_value(lo, r0, m0, m_ss, wacc, tg, years, ramp) <= ev <= dcf_value(hi, r0, m0, m_ss, wacc, tg, years, ramp):
        return None
    for _ in range(200):
        mid = (lo + hi) / 2
        if dcf_value(mid, r0, m0, m_ss, wacc, tg, years, ramp) < ev:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


# ------------------------------------------------------------- report

def money_b(v: float | None) -> str:
    return "n/a" if v is None else f"US${v / 1e9:,.2f}B"


def pct(v: float | None, signed: bool = False) -> str:
    return "n/a" if v is None else (f"{100 * v:+.1f}%" if signed else f"{100 * v:.1f}%")


def report(main: dict, peers: list[dict], base_revenue: float, base_label: str, margins, rates,
           tg: float, years: int, ramp: int) -> str:
    out = [f"## {main['ticker']} size (price US${main['price']:,.2f} on {main['price_date']}; quarters to {main['last_quarter']})", "",
           "| Item | Value |", "|---|---|",
           f"| Shares | {main['shares'] / 1e6:,.1f}M" + (f" ({main['diluted_shares'] / 1e6:,.1f}M diluted, latest quarter average)" if main.get("diluted_shares") else "") + " |",
           f"| Market value | {money_b(main['market_cap'])} |",
           f"| Debt / cash and short-term investments | {money_b(main['debt'])} / {money_b(main['cash'])} |",
           f"| Enterprise value (EV) | {money_b(main['ev'])} |",
           f"| Revenue, last 4 quarters | {money_b(main['ttm_revenue'])} (latest quarter {money_b(main['latest_q_revenue'])}, {pct(main['latest_q_growth'], True)} y/y) |",
           f"| Operating margin, last 4 quarters | {pct(main['ttm_op_margin'])} |",
           f"| Free cash flow, last 4 quarters | {money_b(main['ttm_fcf'])} ({pct(main['ttm_fcf_margin'])} of revenue) |",
           "", "## Peers", "",
           "| Company | EV | EV / last-4-quarter revenue | Latest quarter revenue growth | Operating margin | Latest quarter |",
           "|---|---|---|---|---|---|"]
    for c in [main] + peers:
        out.append(f"| {c['ticker']} | {money_b(c['ev'])} | {c['ev'] / c['ttm_revenue']:.1f}x | {pct(c['latest_q_growth'], True)} | "
                   f"{pct(c['ttm_op_margin'], True)} | {c['last_quarter']} |")
    m0 = main["ttm_fcf_margin"] or 0.0
    out += ["", "Operating margins are as reported, so a one-off gain or charge in the last four quarters is in them, also for the peers."]
    out += ["", f"## Reverse DCF: yearly revenue growth that today's EV implies", "",
            f"Start: {base_label} ({money_b(base_revenue)}); FCF margin moves from {pct(m0)} today to the steady level over {ramp} years; "
            f"{years} years, then {pct(tg)} growth.", "",
            "| Discount rate | " + " | ".join(f"FCF margin {pct(m)}" for m in margins) + " |",
            "|---|" + "---|" * len(margins)]
    for w in rates:
        cells = []
        for m in margins:
            g = implied_growth(main["ev"], base_revenue, m0, m, w, tg, years, ramp)
            if g is None:
                cells.append("out of range")
            else:
                cells.append(f"{100 * g:.1f}% a year (year-{years} revenue {money_b(base_revenue * (1 + g) ** years)})")
        out.append(f"| {pct(w)} | " + " | ".join(cells) + " |")
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ticker", required=True)
    ap.add_argument("--peers", default="")
    ap.add_argument("--base-revenue", type=float, default=None, help="starting revenue for the DCF (default: last 4 quarters)")
    ap.add_argument("--base-label", default=None)
    ap.add_argument("--fcf-margins", default="0.15,0.20,0.25")
    ap.add_argument("--discount-rates", default="0.09,0.11,0.13")
    ap.add_argument("--terminal-growth", type=float, default=0.03)
    ap.add_argument("--years", type=int, default=10)
    ap.add_argument("--ramp", type=int, default=5)
    a = ap.parse_args()

    def load(tk):
        price, day = fetch_price(tk)
        return company_figures(tk, fetch_fundamentals(tk), price, day)
    main_fig = load(a.ticker)
    peers = []
    for tk in [p.strip() for p in a.peers.split(",") if p.strip()]:
        try:
            peers.append(load(tk))
        except Exception as exc:  # a missing peer should not stop the report
            print(f"(peer {tk} skipped: {exc})")
    base = a.base_revenue or main_fig["ttm_revenue"]
    label = a.base_label or "revenue over the last 4 quarters"
    print(report(main_fig, peers, base, label, [float(x) for x in a.fcf_margins.split(",")],
                 [float(x) for x in a.discount_rates.split(",")], a.terminal_growth, a.years, a.ramp))


if __name__ == "__main__":
    main()
