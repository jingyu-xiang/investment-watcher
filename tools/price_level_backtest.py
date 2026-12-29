#!/usr/bin/env python3
"""Does a low or high reading from tools/price_level.py say anything about later gains? So far: no.

For 44 large US stocks, once a week, the stock's P/S is ranked against its own past 1, 2
and 3 years with the routine's own figures. Then the gain over the next 60, 90 and 120
trading days is compared with that stock's average gain over the same weeks.

That comparison is not fair by itself. A low reading tends to sit in a dip of the very
path it is compared with, so low readings come out ahead even when nothing predicts
anything. The test is therefore repeated on shuffled prices: every stock keeps its own
daily moves, put in a random order (blocks of 20 days, in the same order for all stocks).
Only a result well outside the range of the shuffled ones would mean something.

Results: research/price-level/README.md. Standard library only. It downloads about
200 MB the first time and keeps it in --cache-dir, so later runs take under a minute:
  python3 -I tools/price_level_backtest.py --cache-dir data/backtest
"""
from __future__ import annotations

import argparse
import bisect
import datetime as dt
import json
import os
import random
import statistics
import sys
from concurrent.futures import ProcessPoolExecutor, ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import price_level as pl  # noqa: E402
import sec_facts  # noqa: E402
from entry_levels import load_chart, parse_chart  # noqa: E402

STOCKS = ("BE PANW VRT ETN GEV CRWD FTNT ZS NET OKTA S PLUG NVDA AAPL MSFT AMZN GOOGL META TSLA AMD AVGO CRM ADBE NOW SNOW "
          "DDOG MDB ENPH SEDG FSLR RUN NFLX INTU QCOM MU TXN ANET CSCO WDAY PWR EMR HON CMI ROK").split()
HOLDS = (60, 90, 120)               # trading days; 120 is about half a year
STEP = 5                            # one sample a week
BLOCK = 20                          # days kept together when shuffling
MIN_IN_BAND, MIN_TOTAL = 10, 40     # samples a stock needs to be counted


def load(ticker: str, cache: Path) -> dict:
    """{dates, closes, per_share}: per_share is the sales per share known on each day, or None."""
    path = cache / f"facts_{ticker}.json"
    if not path.exists():
        path.write_text(json.dumps(sec_facts.fetch_company_facts(ticker)), encoding="utf-8")
    payload = load_chart(ticker, str(cache), max_age_s=7 * 86400)
    bars = parse_chart(payload)[1]
    ps = pl.ps_series(bars, pl.filings_from(json.loads(path.read_text(encoding="utf-8"))), pl.splits_from(payload))
    return {"dates": [b["date"] for b in bars], "closes": [b["close"] for b in bars],
            "per_share": [b["close"] / p if p else None for b, p in zip(bars, ps)]}


def ranks(ps: list[float | None], window: int) -> list[float | None]:
    """price_level.rank_at() for every day, in one pass."""
    out, past = [], []
    for i, v in enumerate(ps):
        out.append(bisect.bisect_left(past, v) / len(past) if v is not None and len(past) >= pl.MIN_VALUES else None)
        if v is not None:
            bisect.insort(past, v)
        if i >= window and ps[i - window] is not None:
            past.pop(bisect.bisect_left(past, ps[i - window]))
    return out


def edges(stock: dict, since: str) -> dict[tuple[str, str, int], float]:
    """{(reading, window, days later): average gain after such readings minus the stock's own average gain}."""
    closes, out = stock["closes"], {}
    ps = [c / s if s else None for c, s in zip(closes, stock["per_share"])]
    first = bisect.bisect_left(stock["dates"], since)
    for name, window in pl.WINDOWS.items():
        rank = ranks(ps, window)
        for hold in HOLDS:
            rows = [(pl.band(rank[i]), closes[i + hold] / closes[i] - 1) for i in range(first, len(closes) - hold, STEP) if rank[i] is not None]
            if len(rows) < MIN_TOTAL:
                continue
            average = statistics.fmean(gain for _, gain in rows)
            for reading in ("low", "high"):
                gains = [gain for b, gain in rows if b == reading]
                if len(gains) >= MIN_IN_BAND:
                    out[reading, name, hold] = statistics.fmean(gains) - average
    return out


def summary(stocks: list[dict], since: str) -> dict[tuple, tuple[int, int, float]]:
    """{(reading, window, days later): (stocks that did better than their average, stocks counted, median difference)}."""
    found: dict[tuple, list[float]] = {}
    for stock in stocks:
        for key, value in edges(stock, since).items():
            found.setdefault(key, []).append(value)
    return {key: (sum(v > 0 for v in values), len(values), statistics.median(values)) for key, values in found.items()}


def shuffled(stocks: list[dict], seed: int) -> list[dict]:
    """The same daily moves in another order. Blocks of days stay together, and all stocks get the same order, so they
    still rise and fall together."""
    calendar = sorted({d for s in stocks for d in s["dates"]})
    pick = random.Random(seed)
    order = [pick.random() for _ in range(len(calendar) // BLOCK + 1)]
    place = {d: (order[i // BLOCK], i) for i, d in enumerate(calendar)}
    out = []
    for s in stocks:
        moves = {d: b / a for d, a, b in zip(s["dates"][1:], s["closes"], s["closes"][1:])}
        closes = s["closes"][:1]
        for d in sorted(moves, key=place.get):
            closes.append(closes[-1] * moves[d])
        out.append(dict(s, closes=closes))
    return out


_stocks: list[dict] = []


def _share(stocks: list[dict]) -> None:
    global _stocks
    _stocks = stocks


def _run(job: tuple[int, str]) -> dict:
    return summary(shuffled(_stocks, job[0]), job[1])


def report(real: dict, chance: list[dict]) -> str:
    out = ["| Reading | Window | Trading days later | Stocks that did better than their average | Shuffled prices | Median difference | Shuffled prices |",
           "|---|---|---|---|---|---|---|"]
    for key, (better, count, median) in sorted(real.items(), key=lambda x: (x[0][0] == "high", x[0][1], x[0][2])):
        shares, medians = (sorted(v) for v in zip(*((r[key][0] / r[key][1], r[key][2]) for r in chance if key in r)))
        middle = lambda v: (statistics.median(v), v[len(v) // 20], v[-1 - len(v) // 20])  # noqa: E731
        out.append(f"| {key[0]} | {key[1]} | {key[2]} | {better} of {count} ({100 * better / count:.0f}%) | "
                   "{:.0f}% ({:.0f} to {:.0f}%) | ".format(*(100 * x for x in middle(shares)))
                   + f"{100 * median:+.1f} points | " + "{:+.1f} ({:+.1f} to {:+.1f}) |".format(*(100 * x for x in middle(medians))))
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--cache-dir", default="data/backtest")
    ap.add_argument("--years", type=int, default=10)
    ap.add_argument("--shuffles", type=int, default=200)
    a = ap.parse_args()
    cache = Path(a.cache_dir)
    cache.mkdir(parents=True, exist_ok=True)
    since = (dt.date.today() - dt.timedelta(days=round(365.25 * a.years))).isoformat()

    def one(ticker: str) -> dict | None:
        try:
            return load(ticker, cache)
        except Exception as exc:  # one missing stock should not stop the test
            print(f"({ticker} skipped: {exc})")
            return None
    with ThreadPoolExecutor(4) as pool:
        stocks = [s for s in pool.map(one, STOCKS) if s]
    usable = []
    for s in stocks:
        rank = ranks([c / p if p else None for c, p in zip(s["closes"], s["per_share"])], pl.WINDOWS[pl.MAIN])
        usable.append(sum(r is not None and d >= since for d, r in zip(s["dates"], rank)) / 252)
    print(f"{len(stocks)} stocks, one sample a week from {since}. Years with a {pl.MAIN} reading per stock: "
          f"median {statistics.median(usable):.1f}, and nine or more for {sum(u >= 9 for u in usable)} stocks.")
    print(f"Shuffled prices: the middle of {a.shuffles} runs, and in brackets the range that holds 90% of them.\n")
    with ProcessPoolExecutor(max(1, (os.cpu_count() or 2) // 2), initializer=_share, initargs=(stocks,)) as pool:
        chance = list(pool.map(_run, [(seed, since) for seed in range(a.shuffles)], chunksize=5))
    print(report(summary(stocks, since), chance))


if __name__ == "__main__":
    main()
