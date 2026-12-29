#!/usr/bin/env python3
"""Research backtest: which rule for setting a buy level gave the lowest cost?

Question: "If I have decided to buy within the next W sessions, which rule for
placing the order gave the lowest average cost per share, compared with simply
buying at today's close?"

Every rule ends the window fully invested: a limit order that never fills is
replaced by a market buy at the window's last close. So cost per share is a
fair comparison (it is the same as comparing what each investor holds at the
end of the window).

Rules tested: buying every day (DCA), limits set k typical daily moves below the
close (1-year volatility, as in tools/entry_levels.py), fixed % limits, ATR,
recent lows, Bollinger lower band, 20-day VWAP, 20-day average, 3-step ladders,
a limit re-set every day, the user's signal conditions as triggers, and a
hindsight bound (the lowest close in the window).

Statistics: mean, median, share of windows cheaper than buying now, fill rate,
and a 95% block-bootstrap interval for the mean (blocks of W sessions, because
overlapping windows are not independent). In-sample = windows starting before
--split, out-of-sample = from --split; nothing was tuned on either period.

Optional sections for researching a stock:
  --calibration   how often limits k typical daily moves below the close were
                  reached (vs the random-walk formula, before/after --split), and
                  how often the daily re-set dip rule was met
  --config FILE   how often each condition in a watch_config.json was met; the
                  signal rules also use that config's RSI, drop and average settings

Standard library only. Run from the project root:
  python3 -I tools/entry_backtest.py --ticker BE --data-dir data/yahoo --windows 10,20,60 \
      --calibration --config research/bloom-energy/watch_config.json
"""
from __future__ import annotations

import argparse
import json
import math
import os
import random
import statistics as st
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from conditions import label as condition_label  # noqa: E402
from entry_levels import (fill_limit, load_chart, market_open, model_touch_prob, parse_chart,  # noqa: E402
                          reset_stats, rolling_sigma)

START = 252  # first window needs a year of history for the 1-year volatility


def indicators(bars):
    n = len(bars)
    C = [b["close"] for b in bars]
    H = [b["high"] for b in bars]
    L = [b["low"] for b in bars]
    V = [b.get("volume", 0) or 0 for b in bars]
    s1y = rolling_sigma(C)
    ind = [dict(s1y=s1y[i]) for i in range(n)]
    # Wilder RSI(14), same as tools/technicals.py
    ag = al = None
    for i in range(1, n):
        ch = C[i] - C[i - 1]
        g, l_ = max(ch, 0.0), max(-ch, 0.0)
        if i < 14:
            continue
        if i == 14:
            ag = sum(max(C[j] - C[j - 1], 0.0) for j in range(1, 15)) / 14
            al = sum(max(C[j - 1] - C[j], 0.0) for j in range(1, 15)) / 14
        else:
            ag, al = (ag * 13 + g) / 14, (al * 13 + l_) / 14
        ind[i]["rsi"] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    tr = [H[0] - L[0]] + [max(H[i] - L[i], abs(H[i] - C[i - 1]), abs(L[i] - C[i - 1])) for i in range(1, n)]
    for i in range(n):
        if i >= 4:
            ind[i]["sma5"] = sum(C[i - 4:i + 1]) / 5
        if i >= 19:
            ind[i]["sma20"] = sum(C[i - 19:i + 1]) / 20
            ind[i]["bb_lo"] = ind[i]["sma20"] - 2 * st.pstdev(C[i - 19:i + 1])
            ind[i]["low20"] = min(L[i - 19:i + 1])
            tp = [(H[k] + L[k] + C[k]) / 3 for k in range(i - 19, i + 1)]
            vv = V[i - 19:i + 1]
            ind[i]["vwap20"] = sum(a * b for a, b in zip(tp, vv)) / sum(vv) if sum(vv) else None
        if i >= 59:
            ind[i]["low60"] = min(L[i - 59:i + 1])
        if i >= 14:
            ind[i]["atr14"] = sum(tr[i - 13:i + 1]) / 14
        ind[i]["chg"] = None if i == 0 else C[i] / C[i - 1] - 1
    return ind


def rolling_mean(values: list[float], k: int) -> list[float | None]:
    """k-session simple moving average; None until k values exist."""
    out: list[float | None] = [None] * len(values)
    total = 0.0
    for i, v in enumerate(values):
        total += v
        if i >= k:
            total -= values[i - k]
        if i >= k - 1:
            out[i] = total / k
    return out


def crossed_above(C: list[float], sma: list, s: int) -> bool:
    """Close moved from at-or-below its average to above it on session s (False while the average is unknown)."""
    return s >= 1 and None not in (sma[s], sma[s - 1]) and C[s] > sma[s] and C[s - 1] <= sma[s - 1]


def signal_thresholds(cfg: dict | None) -> tuple[float, float, int]:
    """RSI level, one-day drop (%) and average length for the signal rules: from the config's
    conditions when one is given, else 30, -10 and 5 (the BE conditions the rules were first built for)."""
    rsi, drop, sma = 30.0, -10.0, 5
    for c in (cfg or {}).get("conditions", []):
        if c["type"] == "rsi_below":
            rsi = float(c["value"])
        elif c["type"] == "day_change_at_or_below":
            drop = float(c["value"])
        elif c["type"] in ("close_above_sma", "close_crosses_above_sma"):
            sma = int(c["sma"])
    return rsi, drop, sma


def strategies(bars, ind, cfg: dict | None = None):
    C = [b["close"] for b in bars]
    S = {}
    S["buy at today's close (reference)"] = lambda t, W: (C[t], 1.0)
    S["DCA: equal buys over the window"] = lambda t, W: (W / sum(1 / C[s] for s in range(t + 1, t + W + 1)), 1.0)

    def lim(fn):
        def run(t, W):
            lv = fn(t)
            if lv is None:
                return None
            p, s = fill_limit(bars, t, W, min(lv, C[t]))
            return p, float(s is not None)
        return run

    for k in (0.5, 1, 1.5, 2, 3):
        S[f"limit: close - {k:g} sigma (1y)"] = lim(lambda t, k=k: C[t] * (1 - k * ind[t]["s1y"]))
    for k in (1, 2):
        S[f"limit: close - {k} ATR14"] = lim(lambda t, k=k: C[t] - k * ind[t]["atr14"])
    for x in (5, 10, 15, 20):
        S[f"limit: close - {x}% (fixed)"] = lim(lambda t, x=x: C[t] * (1 - x / 100))
    S["limit: 20-day low"] = lim(lambda t: ind[t]["low20"])
    S["limit: 60-day low"] = lim(lambda t: ind[t]["low60"])
    S["limit: Bollinger lower band"] = lim(lambda t: ind[t]["bb_lo"])
    S["limit: 20-day VWAP"] = lim(lambda t: ind[t]["vwap20"])
    S["limit: 20-day average"] = lim(lambda t: ind[t]["sma20"])

    def ladder(ks):
        def run(t, W):
            prices, fills = [], 0
            for k in ks:
                p, s = fill_limit(bars, t, W, C[t] * (1 - k * ind[t]["s1y"]))
                prices.append(p)
                fills += s is not None
            return len(prices) / sum(1 / p for p in prices), fills / len(ks)
        return run
    S["ladder: thirds at 0.5/1/1.5 sigma"] = ladder((0.5, 1, 1.5))
    S["ladder: thirds at 1/2/3 sigma"] = ladder((1, 2, 3))

    def reset(k):
        def run(t, W):
            for s in range(t + 1, t + W + 1):
                lv = C[s - 1] * (1 - k * ind[s - 1]["s1y"])
                if bars[s]["open"] <= lv:
                    return bars[s]["open"], 1.0
                if bars[s]["low"] <= lv:
                    return lv, 1.0
            return C[t + W], 0.0
        return run
    for k in (1, 1.5, 2):
        S[f"re-set daily: prev close - {k:g} sigma"] = reset(k)

    def signal(test):
        def run(t, W):
            for s in range(t + 1, t + W + 1):
                if test(s):
                    return C[s], 1.0
            return C[t + W], 0.0
        return run
    rsi, drop, k = signal_thresholds(cfg)
    sma = rolling_mean(C, k)
    S[f"signal: RSI(14) closes below {rsi:g}"] = signal(lambda s: ind[s].get("rsi", 50) < rsi)
    S[f"signal: one-day drop of {-drop:g}%+"] = signal(lambda s: (ind[s]["chg"] or 0) <= drop / 100)
    S[f"signal: close crosses above {k}-day avg"] = signal(lambda s: crossed_above(C, sma, s))
    S["hindsight: lowest close in window"] = lambda t, W: (min(C[t + 1:t + W + 1]), 1.0)
    return S


def block_ci(x, block, reps, rng):
    n = len(x)
    if n < 2 * block:
        return None
    means = []
    for _ in range(reps):
        acc = []
        while len(acc) < n:
            s = rng.randrange(0, n - block + 1)
            acc.extend(x[s:s + block])
        means.append(sum(acc[:n]) / n)
    means.sort()
    return means[int(0.025 * reps)], means[int(0.975 * reps) - 1]


def evaluate(bars, W, split, reps, seed=7, cfg: dict | None = None):
    ind = indicators(bars)
    C = [b["close"] for b in bars]
    rng = random.Random(seed)
    rows = []
    for name, fn in strategies(bars, ind, cfg).items():
        parts = {"all": ([], []), "in": ([], []), "out": ([], [])}
        for t in range(START, len(bars) - W):
            r = fn(t, W)
            if r is None:
                continue
            v = 100 * (r[0] / C[t] - 1)
            per = "in" if bars[t]["date"] < split else "out"
            for key in ("all", per):
                parts[key][0].append(v)
                parts[key][1].append(r[1])
        row = {"rule": name}
        for key, (x, f) in parts.items():
            if not x:
                continue
            row[key] = {"n": len(x), "mean": st.fmean(x), "median": st.median(x),
                        "cheaper": 100 * sum(v < 0 for v in x) / len(x), "fill": 100 * st.fmean(f),
                        "ci": block_ci(x, W, reps, rng) if reps and key != "in" else None}
        rows.append(row)
    return rows


def report(rows, W, split, bars):
    out = [f"Window: {W} sessions. Cost per share vs buying at the close on the start day, in % (negative = cheaper).",
           f"Start days {bars[START]['date']} to {bars[-W - 1]['date']}; in-sample before {split}, out-of-sample from {split}.",
           f"95% CI = block bootstrap of the mean (block {W} sessions).", ""]
    hdr = (f"{'rule':40s} | {'mean':>6s} {'95% CI':>15s} {'median':>7s} {'cheaper':>7s} {'filled':>6s} | "
           f"{'in mean':>7s} | {'out mean':>8s} {'out 95% CI':>15s} {'out fill':>8s}")
    out += [hdr, "-" * len(hdr)]
    ci = lambda d: f"[{d['ci'][0]:+5.1f},{d['ci'][1]:+5.1f}]" if d.get("ci") else ""
    for r in rows:
        a, i, o = r["all"], r.get("in", {}), r.get("out", {})
        out.append(f"{r['rule']:40s} | {a['mean']:+6.2f} {ci(a):>15s} {a['median']:+7.2f} {a['cheaper']:6.0f}% {a['fill']:5.0f}% | "
                   f"{i.get('mean', float('nan')):+7.2f} | {o.get('mean', float('nan')):+8.2f} {ci(o):>15s} {o.get('fill', float('nan')):7.0f}%")
    return "\n".join(out)


def pct_of(flags) -> str:
    return f"{100 * sum(flags) / len(flags):.0f}%" if flags else "n/a"


def calibration_report(bars, split, ks=(0.5, 1, 1.5, 2, 3), windows=(10, 20, 60)) -> str:
    """Fixed limits k sigma below the close: how often reached, vs the random-walk model; and the daily re-set rule."""
    C = [b["close"] for b in bars]
    sig = rolling_sigma(C)
    out = [f"Fill-rate check: a buy limit k typical daily moves (1-year sigma) below the close, kept for the window.",
           f"Share of start days from {bars[START]['date']} when it was reached; model = random-walk formula; "
           f"before/from = start days before/from {split}, 20-session window. "
           f"Windows: reached within {' / '.join(map(str, windows))} sessions.", ""]
    for k in ks:
        hits = {w: [fill_limit(bars, t, w, C[t] * (1 - k * sig[t]))[1] is not None for t in range(START, len(bars) - w)]
                for w in sorted(set(windows) | {20})}
        reached = [pct_of(hits[w]) for w in windows]
        starts = range(START, len(bars) - 20)
        before = [h for t, h in zip(starts, hits[20]) if bars[t]["date"] < split]
        after = [h for t, h in zip(starts, hits[20]) if bars[t]["date"] >= split]
        model = [model_touch_prob(k * sig[t], sig[t], 20) for t in starts]
        out.append(f"k={k:g} (now {100 * k * sig[-1]:.1f}% below): reached within {' / '.join(reached)} | "
                   f"model {100 * st.fmean(model):.0f}% | before {pct_of(before)}, from {pct_of(after)}")
    out += ["", "Daily re-set dip rule (level = previous close x (1 - k sigma)): how often it was met",
            f"{'k':>4s} | {'sessions':>8s} | {'a month':>7s} | met at least once within " + " / ".join(map(str, windows)) + " sessions"]
    for k in ks:
        rr = reset_stats(bars, sig, k, windows)
        within = " / ".join(f"{rr['within'][str(w)]:.0f}%" for w in windows)
        out.append(f"{k:4g} | {rr['per_session_pct']:7.1f}% | {rr['per_session_pct'] * 21 / 100:7.1f} | {within}")
    return "\n".join(out)


def condition_report(bars, cfg: dict) -> str:
    """How often each condition in a watch_config.json was met over the stock's history."""
    C = [b["close"] for b in bars]
    ind, sig = indicators(bars), rolling_sigma(C)
    span = range(START, len(bars))
    years = len(span) / 252
    out = [f"How often each condition was met, sessions {bars[START]['date']} to {bars[-1]['date']} ({years:.1f} years)"]
    for c in cfg.get("conditions", []):
        kind, name = c["type"], condition_label(c)
        if kind == "rsi_below":
            met = [ind[s].get("rsi", 50) < c["value"] for s in span]
            spells = sum(1 for i, m in enumerate(met) if m and (i == 0 or not met[i - 1]))
            out.append(f"- {name}: on {pct_of(met)} of sessions, in {spells} separate spells (about {spells / years:.1f} a year)")
        elif kind == "day_change_at_or_below":
            days = [s for s in span if ind[s]["chg"] is not None and 100 * ind[s]["chg"] <= c["value"]]
            recent = ", ".join(bars[s]["date"] for s in days[-3:]) or "none"
            out.append(f"- {name}: {len(days)} sessions ({100 * len(days) / len(span):.1f}%, about {len(days) / years:.1f} a year); "
                       f"most recent: {recent}")
        elif kind == "close_above_sma":
            sma = rolling_mean(C, int(c["sma"]))
            above = [sma[s] is not None and C[s] > sma[s] for s in span]
            ups = sum(1 for s in span if crossed_above(C, sma, s))
            out.append(f"- {name}: closed above it on {pct_of(above)} of sessions; closed back above it about "
                       f"{ups / (len(span) / 21):.1f} times a month")
        elif kind == "close_crosses_above_sma":
            sma = rolling_mean(C, int(c["sma"]))
            met = [crossed_above(C, sma, s) for s in span]
            out.append(f"- {name}: met on {pct_of(met)} of sessions (about {sum(met) / (len(span) / 21):.1f} times a month)")
        elif kind == "dip_below_prev_close":
            rr = reset_stats(bars, sig, float(c["k"]), (10, 20, 60))
            within = " / ".join(f"{rr['within'][w]:.0f}%" for w in ("10", "20", "60"))
            out.append(f"- {name}: met on {rr['per_session_pct']:.1f}% of sessions (about {rr['per_session_pct'] * 21 / 100:.1f} "
                       f"a month); at least once within 10 / 20 / 60 sessions in {within} of cases")
        else:
            out.append(f"- {name}: no history check for condition type '{kind}'")
    return "\n".join(out)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ticker", default="BE")
    ap.add_argument("--data-dir", default=None)
    ap.add_argument("--windows", default="10,20,60")
    ap.add_argument("--split", default="2023-01-01")
    ap.add_argument("--reps", type=int, default=500)
    ap.add_argument("--calibration", action="store_true", help="add the fill-rate and dip-rule frequency tables")
    ap.add_argument("--config", default=None, help="watch_config.json: add how often each condition was met")
    a = ap.parse_args()
    meta, bars = parse_chart(load_chart(a.ticker, a.data_dir, max_age_s=10 ** 9))
    if market_open(meta):
        bars = bars[:-1]  # today's bar is partial; the backtest uses completed sessions only
    C = [b["close"] for b in bars]
    fwd = [C[t + 20] / C[t] - 1 for t in range(START, len(C) - 20)]
    print(f"{a.ticker}: {len(bars)} sessions {bars[0]['date']} to {bars[-1]['date']}. "
          f"20-session return: mean {100 * st.fmean(fwd):+.1f}%, median {100 * st.median(fwd):+.1f}%, "
          f"up in {100 * sum(x > 0 for x in fwd) / len(fwd):.0f}% of windows.")
    cfg = None
    if a.config:
        with open(a.config, encoding="utf-8") as fh:
            cfg = json.load(fh)
    windows = [int(w) for w in a.windows.split(",")]
    for W in windows:
        print()
        print(report(evaluate(bars, W, a.split, a.reps, cfg=cfg), W, a.split, bars))
    if a.calibration:
        print()
        print(calibration_report(bars, a.split, windows=tuple(windows)))
    if cfg:
        print()
        print(condition_report(bars, cfg))


if __name__ == "__main__":
    main()
