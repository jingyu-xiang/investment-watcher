#!/usr/bin/env python3
"""Backtest behind tools/price_level.py: did a low or high P/S reading say anything about later gains?

For 44 large US stocks, once a week over the last ten years, today's P/S is ranked
against the stock's own past 1, 2 and 3 years with the same functions the routine
uses. Then it looks at the gain over the next 60, 90 and 120 trading days and
compares it with that stock's own average over the same weeks, so a stock that
simply rose a lot doesn't count as evidence.

It prints:
  1. for each window and holding time, how many stocks did better than their own
     average after a low reading, and after a high one
  2. whether it helps to choose a different window for each stock: the window that
     was best up to a date, against the window that was best after it
  3. the track record of the stocks in watchlist.json

Results and their limits: research/price-level/README.md.

Standard library only. It downloads about 200 MB the first time and keeps it in
--cache-dir, so later runs take under a minute:
  python3 -I tools/price_level_backtest.py --cache-dir data/backtest
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import statistics
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import price_level as pl  # noqa: E402
import sec_facts  # noqa: E402
from entry_levels import load_chart, parse_chart  # noqa: E402

STOCKS = ("BE PANW VRT ETN GEV CRWD FTNT ZS NET OKTA S PLUG NVDA AAPL MSFT AMZN GOOGL META TSLA AMD AVGO CRM ADBE NOW SNOW "
          "DDOG MDB ENPH SEDG FSLR RUN NFLX INTU QCOM MU TXN ANET CSCO WDAY PWR EMR HON CMI ROK").split()
HOLDS = (60, 90, 120)
CUTS = ("2022-07-01", "2023-01-01", "2023-07-01")
MIN_IN_BAND, MIN_TOTAL = 10, 40     # samples a stock needs to be counted


def load(ticker: str, cache: Path) -> tuple[list[dict], list[float | None]]:
    """Daily bars and the P/S known on each day."""
    path = cache / f"facts_{ticker}.json"
    if not path.exists():
        path.write_text(json.dumps(sec_facts.fetch_company_facts(ticker)), encoding="utf-8")
    facts = json.loads(path.read_text(encoding="utf-8"))
    payload = load_chart(ticker, str(cache), max_age_s=7 * 86400)
    bars = parse_chart(payload)[1]
    return bars, pl.ps_series(bars, pl.filings_from(facts, sec_facts.quarterly(facts)["revenue"]), pl.splits_from(payload))


def samples(bars: list[dict], ps: list[float | None], since: str) -> list[dict]:
    """One row a week: the date, the P/S rank in each window and the later gain for each holding time."""
    closes, out = [b["close"] for b in bars], []
    for i in range(0, len(bars) - min(HOLDS), pl.STEP):
        if bars[i]["date"] >= since:
            out.append({"date": bars[i]["date"], "rank": {w: pl.rank_at(ps, i, days) for w, days in pl.WINDOWS.items()},
                        "gain": {h: closes[i + h] / closes[i] - 1 if i + h < len(bars) else None for h in HOLDS}})
    return out


def edge(rows: list[dict], window: str, hold: int, wanted: str) -> float | None:
    """Average gain after `wanted` readings minus the stock's own average gain."""
    known = [r for r in rows if r["rank"][window] is not None and r["gain"][hold] is not None]
    picked = [r["gain"][hold] for r in known if pl.band(r["rank"][window]) == wanted]
    if len(picked) < MIN_IN_BAND or len(known) < MIN_TOTAL:
        return None
    return statistics.fmean(picked) - statistics.fmean(r["gain"][hold] for r in known)


def low_minus_high(rows: list[dict], window: str, hold: int) -> float | None:
    gains = {b: [r["gain"][hold] for r in rows if pl.band(r["rank"][window]) == b] for b in ("low", "high")}
    if min(len(g) for g in gains.values()) < pl.MIN_SAMPLES:
        return None
    return statistics.fmean(gains["low"]) - statistics.fmean(gains["high"])


def own_window(data: dict[str, list[dict]], cut: str, hold: int = pl.HOLD) -> tuple[int, int]:
    """(stocks whose best window before `cut` was also best after it, stocks that could be compared)."""
    same = total = 0
    for rows in data.values():
        full = [r for r in rows if r["gain"][hold] is not None and None not in r["rank"].values()]
        # The last half year before the cut is left out: its gains fall after the cut.
        early = [r for r in full if r["date"] < cut][:-hold // pl.STEP]
        late = [r for r in full if r["date"] >= cut]
        best = []
        for part in (early, late):
            spread = {w: low_minus_high(part, w, hold) for w in pl.WINDOWS}
            best.append(None if None in spread.values() else max(spread, key=spread.get))
        if None not in best:
            total += 1
            same += best[0] == best[1]
    return same, total


def report(data: dict[str, list[dict]]) -> str:
    out = ["Gain after a reading, compared with the stock's own average", "",
           "| Reading | Window | Trading days later | Stocks that did better | Median difference |", "|---|---|---|---|---|"]
    for wanted in ("low", "high"):
        for w in pl.WINDOWS:
            for h in HOLDS:
                edges = [e for e in (edge(rows, w, h, wanted) for rows in data.values()) if e is not None]
                if edges:
                    out.append(f"| {wanted} | {w} | {h} | {sum(e > 0 for e in edges)} of {len(edges)} | "
                               f"{100 * statistics.median(edges):+.1f} points |")
    out += ["", "Choosing a window for each stock", ""]
    for cut in CUTS:
        same, total = own_window(data, cut)
        out.append(f"- Best window before {cut} was still best afterwards: {same} of {total} stocks (by luck: about {total / 3:.0f})")
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cache-dir", default="data/backtest")
    ap.add_argument("--years", type=int, default=10)
    ap.add_argument("--watchlist", default="watchlist.json")
    ap.add_argument("--research-dir", default="research")
    a = ap.parse_args()
    cache = Path(a.cache_dir)
    cache.mkdir(parents=True, exist_ok=True)
    since = (dt.date.today() - dt.timedelta(days=round(365.25 * a.years))).isoformat()

    def one(ticker: str):
        try:
            return ticker, load(ticker, cache)
        except Exception as exc:  # one missing stock should not stop the test
            print(f"({ticker} skipped: {exc})")
            return ticker, None
    with ThreadPoolExecutor(4) as pool:
        loaded = {t: v for t, v in pool.map(one, STOCKS) if v}
    data = {t: samples(bars, ps, since) for t, (bars, ps) in loaded.items()}
    print(f"{len(data)} stocks, weekly samples from {since}\n")
    print(report(data))
    print("\nTrack record used in the snapshots (all the history there is)\n")
    for s in json.loads(Path(a.watchlist).read_text(encoding="utf-8"))["stocks"]:
        tk = json.loads((Path(a.research_dir) / s["slug"] / "watch_config.json").read_text(encoding="utf-8"))["underlying"]
        if tk in loaded:
            t = pl.track_record([b["close"] for b in loaded[tk][0]], loaded[tk][1])
            pct = lambda v: "n/a" if v is None else f"{100 * v:+.0f}%"  # noqa: E731
            print(f"- {tk}: {t['result']}; {pct(t['low_mean'])} after a low reading (n={t['n_low']}), "
                  f"{pct(t['high_mean'])} after a high one (n={t['n_high']})")


if __name__ == "__main__":
    main()
