#!/usr/bin/env python3
"""Dip levels: buy-limit levels set a fixed number of typical daily moves below
the last completed close, with the chance that each one trades within the next
10, 20 and 60 sessions, measured on the stock's own history.

Why this design (see research/<slug>/entry-levels/README.md for each stock):
- In the backtests (tools/entry_backtest.py) no level rule reliably lowered the
  AVERAGE purchase cost versus buying at the close: the rallies missed were
  larger than the dips caught. What the history does pin down well is HOW OFTEN
  a level below the price gets reached. So this tool reports levels together
  with their historical fill rates and what the price did when a level was
  missed, and leaves the choice to the user.
- "Typical daily move" (sigma) is the standard deviation of daily returns over
  the last 252 sessions, the same number tools/technicals.py prints as the
  1-sigma move. On BE, levels built on it filled at similar rates in calm and
  stormy periods and in 2019-2022 vs 2023-2026; levels built on 20-day
  volatility filled much less often than expected right after volatile spells.

This tool reports facts and historical frequencies. It does not say whether to
buy, and it gives no price targets.

Run from the project root (after tools/technicals.py has cached the bars):
  python3 -I tools/entry_levels.py --ticker BE --cdr BE.TO --data-dir data/yahoo \
      --config research/bloom-energy/watch_config.json \
      --out research/bloom-energy/technicals/BE_entry_levels_latest.json
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import statistics
import time
import urllib.parse
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
KS = (0.5, 1.0, 1.5, 2.0, 3.0)
WINDOWS = (10, 20, 60)
SIGMA_LOOKBACK = 252


# ----------------------------------------------------------------- data

def cache_path(data_dir: str, ticker: str) -> str:
    """File name tools/technicals.py uses for its raw Yahoo cache (dots kept)."""
    return os.path.join(data_dir, ticker.replace("^", "_").replace("/", "_") + "_1d_max.json")


def download(ticker: str, start: int = 0, end: int | None = None) -> dict:
    """Yahoo's daily chart. With explicit days, because range=max silently returns weekly bars."""
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/"
           f"{urllib.parse.quote(ticker)}?period1={start}&period2={end or int(time.time()) + 86400}&interval=1d&includePrePost=false&events=split")
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def load_chart(ticker: str, data_dir: str | None, max_age_s: int = 6 * 3600) -> dict:
    """Use the JSON cached by tools/technicals.py when it is fresh, else download."""
    if data_dir:
        p = cache_path(data_dir, ticker)
        if os.path.exists(p) and time.time() - os.path.getmtime(p) < max_age_s:
            with open(p, encoding="utf-8") as fh:
                return json.load(fh)
    payload = download(ticker)
    fill_closes(payload, lambda start, end: download(ticker, start, end))
    if data_dir:
        os.makedirs(data_dir, exist_ok=True)
        with open(cache_path(data_dir, ticker), "w", encoding="utf-8") as fh:
            json.dump(payload, fh)
    return payload


NO_CLOSE = "Yahoo has no closing price for"
RECENT = 10  # sessions; a gap further back hardly changes a figure


def believable(close: float | None, low: float, high: float) -> bool:
    """A close belongs into its day's range. A little outside is rounding; far outside is another day, or another split."""
    return bool(close) and 0.98 * low <= close <= 1.02 * high


def fill_closes(payload: dict, one_day) -> None:
    """On the evening of 2026-12-29 Yahoo's long charts had that day's open, high, low and volume, but no close, for every
    US stock. A chart of the one day had it. So ask for such a day on its own; one_day(start, end) downloads it."""
    result = payload["chart"]["result"][0]
    stamps, quote = result.get("timestamp") or [], result["indicators"]["quote"][0]
    offset = result["meta"].get("gmtoffset", 0)
    for i in range(max(0, len(stamps) - RECENT - 1), len(stamps)):
        if quote["close"][i] is not None or None in (quote["low"][i], quote["high"][i]):
            continue
        midnight = stamps[i] - (stamps[i] + offset) % 86400
        try:
            day = one_day(midnight, midnight + 86400 - 1)["chart"]["result"][0]
            close = next(c for t, c in zip(day["timestamp"], day["indicators"]["quote"][0]["close"]) if midnight <= t < midnight + 86400 and c)
        except Exception as exc:  # parse_chart says what is missing
            print(f"(asking for one day's close failed: {exc!r})")
            continue
        if believable(close, quote["low"][i], quote["high"][i]):
            quote["close"][i], quote["low"][i], quote["high"][i] = close, min(close, quote["low"][i]), max(close, quote["high"][i])


def last_trade_date(meta: dict) -> str | None:
    """The day of the last regular trade, on the exchange's calendar."""
    t = meta.get("regularMarketTime")
    return dt.datetime.fromtimestamp(t + meta.get("gmtoffset", 0), dt.timezone.utc).date().isoformat() if t else None


def parse_chart(payload: dict) -> tuple[dict, list[dict]]:
    """(meta, complete daily bars). If the newest day has no close, the last trade's price is used, since that is the close
    once the day is over. If a recent day has some prices but its close can't be known, this raises: without that day, the
    day before it would pass for the last session, and changes would span two days."""
    result = payload["chart"]["result"][0]
    meta = result["meta"]
    if meta.get("dataGranularity") not in (None, "1d"):
        raise ValueError(f"expected daily bars, Yahoo returned {meta.get('dataGranularity')}")
    quote = result["indicators"]["quote"][0]
    offset = meta.get("gmtoffset", 0)
    by_date: dict[str, dict] = {}
    broken = set()
    for i, ts in enumerate(result.get("timestamp") or []):
        o, h, l, c = (quote[k][i] for k in ("open", "high", "low", "close"))
        day = dt.datetime.fromtimestamp(ts + offset, dt.timezone.utc).date().isoformat()
        if c is None and None not in (o, h, l) and day == last_trade_date(meta) and believable(meta.get("regularMarketPrice"), l, h):
            c = meta["regularMarketPrice"]
            h, l = max(h, c), min(l, c)
        if None in (o, h, l, c):
            if any((o, h, l, c)):       # a row without any price is a day without trades
                broken.add(day)
            continue
        vol = (quote.get("volume") or [None] * (i + 1))[i]
        by_date[day] = {"date": day, "open": o, "high": h, "low": l, "close": c, "volume": vol or 0}
    recent = sorted(by_date)[-RECENT:]
    gaps = [d for d in broken - by_date.keys() if not recent or d > recent[0]]
    if gaps:
        raise ValueError(f"{NO_CLOSE} {max(gaps)}")
    return meta, [by_date[d] for d in sorted(by_date)]


def market_open(meta: dict, now: float | None = None) -> bool:
    reg = (meta.get("currentTradingPeriod") or {}).get("regular") or {}
    now = time.time() if now is None else now
    return bool(reg) and reg.get("start", 0) <= now < reg.get("end", 0)


def shared_ratio(stock: dict[str, float], cdr: dict[str, float]) -> float | None:
    """CDR price per US$ of the stock, from {date: close}. Both prices are from the last day on which both traded: on a
    holiday in one country the other one's price moves alone, and dividing them would mix two days."""
    both = max(stock.keys() & cdr.keys(), default=None)
    return cdr[both] / stock[both] if both else None


# ----------------------------------------------------------- statistics

def normal_cdf(z: float) -> float:
    return 0.5 * (1.0 + math.erf(z / math.sqrt(2.0)))


def model_touch_prob(depth: float, sigma: float, sessions: int) -> float:
    """Chance a level `depth` (fraction, e.g. 0.10) below the price is touched
    within `sessions` days if the price were a driftless random walk with daily
    log-volatility `sigma` (reflection principle). A cross-check only: on BE it
    has run about 5 points above the actual fill rate."""
    if depth <= 0:
        return 1.0
    if depth >= 1 or sigma <= 0:
        return 0.0
    return min(1.0, 2.0 * normal_cdf(math.log(1.0 - depth) / (sigma * math.sqrt(sessions))))


def rolling_sigma(closes: list[float], lookback: int = SIGMA_LOOKBACK) -> list[float | None]:
    """Sample st.dev. of simple daily returns over the `lookback` returns ending at i."""
    rets = [None] + [closes[i] / closes[i - 1] - 1.0 for i in range(1, len(closes))]
    out: list[float | None] = [None] * len(closes)
    s = s2 = 0.0
    for i in range(1, len(closes)):
        r = rets[i]
        s += r
        s2 += r * r
        if i > lookback:
            old = rets[i - lookback]
            s -= old
            s2 -= old * old
        if i >= lookback:
            var = (s2 - s * s / lookback) / (lookback - 1)
            out[i] = math.sqrt(max(var, 0.0))
    return out


def fill_limit(bars: list[dict], t: int, window: int, level: float) -> tuple[float, int | None]:
    """A buy limit at `level` placed after the close of session t.
    Returns (price paid, session index of the fill or None). An unfilled order
    falls back to a market buy at the close of session t + window."""
    for s in range(t + 1, t + window + 1):
        if bars[s]["open"] <= level:
            return bars[s]["open"], s       # gapped through the level: filled at the open
        if bars[s]["low"] <= level:
            return level, s
    return bars[t + window]["close"], None


def history_stats(bars: list[dict], depth_fn, windows=WINDOWS, start: int = SIGMA_LOOKBACK) -> dict:
    """For every past session t, place a limit at depth_fn(t) (fraction below
    close t) and record what happened over each window."""
    closes = [b["close"] for b in bars]
    out = {}
    for w in windows:
        fills, costs, miss_moves, next_day = [], [], [], []
        for t in range(start, len(bars) - w):
            d = depth_fn(t)
            if d is None:
                continue
            level = closes[t] * (1.0 - d)
            paid, s = fill_limit(bars, t, w, level)
            fills.append(s is not None)
            costs.append(paid / closes[t] - 1.0)
            if s is None:
                miss_moves.append(closes[t + w] / closes[t] - 1.0)
            next_day.append(bars[t + 1]["low"] <= level)
        n = len(fills)
        if not n:
            continue
        out[str(w)] = {
            "cases": n,
            "fill_pct": 100.0 * sum(fills) / n,
            "next_session_touch_pct": 100.0 * sum(next_day) / n,
            "median_move_if_missed_pct": 100.0 * statistics.median(miss_moves) if miss_moves else None,
            "avg_cost_vs_close_pct": 100.0 * statistics.fmean(costs),
            "median_cost_vs_close_pct": 100.0 * statistics.median(costs),
            "cheaper_than_close_pct": 100.0 * sum(c < 0 for c in costs) / n,
        }
    return out


def reset_stats(bars: list[dict], sig: list, k: float, windows=WINDOWS, start: int = SIGMA_LOOKBACK) -> dict:
    """The user's dip rule re-sets every session: level_s = close_(s-1) x (1 - k sigma_(s-1)).
    Returns how often a session met it, and how often it was met within N sessions."""
    closes = [b["close"] for b in bars]
    hit = [False] * len(bars)
    for s in range(start + 1, len(bars)):
        if sig[s - 1]:
            hit[s] = bars[s]["low"] <= closes[s - 1] * (1.0 - k * sig[s - 1])
    sessions = len(bars) - start - 1
    out = {"per_session_pct": 100.0 * sum(hit) / sessions if sessions > 0 else None, "within": {}}
    for w in windows:
        starts = range(start, len(bars) - w)
        got = [any(hit[t + 1:t + w + 1]) for t in starts]
        out["within"][str(w)] = 100.0 * sum(got) / len(got) if got else None
    return out


# ------------------------------------------------------------- report

def build(be_meta: dict, be_bars: list[dict], cdr_meta: dict | None, config: dict | None,
          ks=KS, windows=WINDOWS, now: float | None = None, cdr_bars: list[dict] | None = None) -> dict:
    is_open = market_open(be_meta, now)
    today = dt.datetime.now().astimezone().date().isoformat() if now is None else \
        dt.datetime.fromtimestamp(now).astimezone().date().isoformat()
    # Levels are anchored on the last COMPLETED session, so they stay fixed during the day.
    partial = is_open and be_bars[-1]["date"] == today
    done = be_bars[:-1] if partial else be_bars
    closes = [b["close"] for b in done]
    sig = rolling_sigma(closes)
    ref = closes[-1]
    sigma = sig[-1]
    if sigma is None:
        raise ValueError(f"need at least {SIGMA_LOOKBACK + 1} sessions of history, have {len(closes)}")
    live = be_meta.get("regularMarketPrice") if partial else None

    ratio = shared_ratio({b["date"]: b["close"] for b in be_bars}, {b["date"]: b["close"] for b in cdr_bars or []})

    # k values used by the user's own dip conditions are always shown (and marked)
    user_ks = {float(c["k"]) for c in (config or {}).get("conditions", [])
               if c.get("type") == "dip_below_prev_close" and c.get("ticker") == be_meta.get("symbol", "BE")}
    ks = sorted(set(ks) | user_ks)
    levels = []
    for k in ks:
        depth = k * sigma
        lv = ref * (1.0 - depth)
        hist = history_stats(done, lambda t, k=k: k * sig[t] if sig[t] else None, windows)
        levels.append({
            "k_sigma": k, "is_user_condition": k in user_ks, "depth_pct": 100.0 * depth, "be_level": lv,
            "cdr_level": lv * ratio if ratio else None,
            "model_touch_pct": {str(w): 100.0 * model_touch_prob(depth, sigma, w) for w in windows},
            "history": hist,
            "reset_rule": reset_stats(done, sig, k, windows) if k in user_ks else None,
        })

    user_levels = []
    for cond in (config or {}).get("conditions", []):
        if cond.get("type") != "price_at_or_below":
            continue
        value = float(cond["value"])
        if cond["ticker"] == be_meta.get("symbol", "BE"):
            be_equiv = value
        elif ratio:
            be_equiv = value / ratio      # a CDR level expressed in BE dollars
        else:
            continue
        depth = 1.0 - be_equiv / ref
        # history at the same depth in typical-move units (k * sigma at each past date)
        k_user = depth / sigma
        hist = history_stats(done, lambda t, k=k_user: k * sig[t] if sig[t] else None, windows) if depth > 0 else {}
        user_levels.append({
            "id": cond["id"], "label": cond["label"], "ticker": cond["ticker"], "value": value,
            "be_equivalent": be_equiv, "depth_pct": 100.0 * depth,
            "depth_in_sigma": depth / sigma,
            "model_touch_pct": {str(w): 100.0 * model_touch_prob(depth, sigma, w) for w in windows},
            "history": hist,
        })

    return {
        "ticker": be_meta.get("symbol", "BE"),
        "generated_at": dt.datetime.now().astimezone().isoformat(timespec="minutes"),
        "market_open_now": is_open,
        "reference": {"date": done[-1]["date"], "close": ref,
                      "why": "last completed session" + (" (today's bar is still partial)" if partial else "")},
        "live_price": live,
        "sigma_1d_pct": 100.0 * sigma,
        "sigma_lookback_sessions": SIGMA_LOOKBACK,
        "cdr": {"symbol": cdr_meta.get("symbol") if cdr_meta else None,
                "price": cdr_meta.get("regularMarketPrice") if cdr_meta else None,
                "ratio_cdr_per_be": ratio},
        "history_span": {"from": done[SIGMA_LOOKBACK]["date"], "to": done[-1]["date"]},
        "levels": levels,
        "user_levels": user_levels,
    }


def _f(x, nd=0, suf="%", sign=False):
    if x is None:
        return "n/a"
    return f"{x:+.{nd}f}{suf}" if sign else f"{x:.{nd}f}{suf}"


def print_report(r: dict) -> None:
    ref = r["reference"]
    w = list(r["levels"][0]["history"].keys())
    print(f"{r['ticker']} dip levels - anchored on {ref['why']}: {ref['date']} close US${ref['close']:,.2f}"
          + (f" | live US${r['live_price']:,.2f}" if r["live_price"] else ""))
    cdr = r["cdr"]
    print(f"Typical daily move (1 sigma, last {r['sigma_lookback_sessions']} sessions): {r['sigma_1d_pct']:.1f}%"
          + (f" | CDR {cdr['symbol']} C${cdr['price']:,.2f}, ratio {cdr['ratio_cdr_per_be']:.5f} C$ per US$ of {r['ticker']}"
             if cdr["ratio_cdr_per_be"] else " | CDR price not available"))
    hs = r["history_span"]
    print(f"Chance figures = share of past sessions ({hs['from']} to {hs['to']}) when a level that deep "
          f"was reached within N sessions; model = random-walk cross-check.")
    print()
    head = " / ".join(w)
    print(f"  {'level':<12} {r['ticker'] + ' US$':>9} {'CDR C$':>8} {'below':>6} | reached within {head} sessions | model {w[1]}d"
          f" | next session | if missed: price {w[1]} sessions later (median)")
    for lv in r["levels"]:
        h = lv["history"]
        reach = " / ".join(_f(h[x]["fill_pct"]) for x in w)
        cdr_txt = "n/a" if lv["cdr_level"] is None else f"{lv['cdr_level']:,.2f}"
        name = f"{lv['k_sigma']:g} sigma"
        mark = "  <- your condition" if lv.get("is_user_condition") else ""
        print(f"  {name:<12} {lv['be_level']:9,.2f} {cdr_txt:>8} {lv['depth_pct']:5.1f}% | "
              f"{reach:>25} | {_f(lv['model_touch_pct'][w[1]]):>8} | {_f(h[w[1]]['next_session_touch_pct']):>12} | "
              f"{_f(h[w[1]]['median_move_if_missed_pct'], 1, sign=True):>8}{mark}")
    for lv in r["levels"]:
        rr = lv.get("reset_rule")
        if rr:
            within = " / ".join(_f(rr["within"][x]) for x in w)
            print(f"\n  Your dip rule (k={lv['k_sigma']:g}) re-sets every session from the previous close, so it is met more "
                  f"often than a fixed level: on {_f(rr['per_session_pct'])} of past sessions (about "
                  f"{rr['per_session_pct'] * 21 / 100:.0f} a month), and at least once within {head} sessions in {within} of cases.")
    for u in r["user_levels"]:
        h = u["history"]
        if not h:
            print(f"\n  Your level {u['label']}: already at or above the reference price.")
            continue
        reach = " / ".join(_f(h[x]["fill_pct"]) for x in w)
        print(f"\n  Your level '{u['label']}': {u['ticker']} {u['value']:,.2f} = {r['ticker']} US${u['be_equivalent']:,.2f}, "
              f"{u['depth_pct']:.1f}% below ({u['depth_in_sigma']:.2f} sigma). Reached within {head} sessions: {reach} "
              f"(model {_f(u['model_touch_pct'][w[1]])} for {w[1]}).")
    costs = [lv["history"][w[1]] for lv in r["levels"]]
    print(f"\nBase rate ({w[1]}-session window, unfilled orders bought at the market at the end): versus buying at the "
          f"reference close, waiting for these levels was cheaper in {min(c['cheaper_than_close_pct'] for c in costs):.0f}-"
          f"{max(c['cheaper_than_close_pct'] for c in costs):.0f}% of cases, but cost "
          f"{min(c['avg_cost_vs_close_pct'] for c in costs):+.1f}% to {max(c['avg_cost_vs_close_pct'] for c in costs):+.1f}% "
          f"on average, because the missed rallies were bigger than the dips. This is information, not a recommendation.")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ticker", default="BE")
    ap.add_argument("--cdr", default=None, help="Yahoo symbol of a CDR/second listing, e.g. BE.TO")
    ap.add_argument("--data-dir", default=None, help="Yahoo JSON cache written by tools/technicals.py")
    ap.add_argument("--config", default=None, help="watch_config.json, to evaluate price_at_or_below conditions")
    ap.add_argument("--out", default=None, help="write the full result as JSON here")
    a = ap.parse_args()

    be_meta, be_bars = parse_chart(load_chart(a.ticker, a.data_dir))
    cdr_meta = cdr_bars = None
    if a.cdr:
        try:
            cdr_meta, cdr_bars = parse_chart(load_chart(a.cdr, a.data_dir))
        except Exception as exc:  # the CDR is optional
            print(f"(CDR {a.cdr} unavailable: {exc})")
    config = None
    if a.config:
        with open(a.config, encoding="utf-8") as fh:
            config = json.load(fh)
    report = build(be_meta, be_bars, cdr_meta, config, cdr_bars=cdr_bars)
    print_report(report)
    if a.out:
        os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
        with open(a.out, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=1)


if __name__ == "__main__":
    main()
