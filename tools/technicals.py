#!/usr/bin/env python3
"""Daily technical snapshot for one stock.

Covers: candlesticks, moving averages (5/10/20/50/100/200), crossovers,
momentum (RSI, MACD, stochastic), volatility (ATR, realized vol, Bollinger),
volume, drawdowns, beta, candlestick patterns, and historical base rates
("after days that looked like today, how often was the stock higher N days later?").

Standard library only. Data: Yahoo Finance public chart endpoint (daily bars).
During market hours the last bar is partial (live price used as today's close).

Example, run from the project root:
  python -I tools/technicals.py --ticker BE --data-dir data/yahoo --out-dir research/bloom-energy/technicals --log
"""
from __future__ import annotations

import argparse
import csv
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


# ----------------------------------------------------------------- data

def fetch_chart(ticker: str, interval: str = "1d") -> dict:
    # Explicit period1/period2: with range=max Yahoo silently downsamples to weekly bars.
    p2 = int(time.time()) + 86400
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/"
           f"{urllib.parse.quote(ticker)}?period1=0&period2={p2}&interval={interval}&includePrePost=false&events=split")
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def parse_chart(payload: dict, interval: str = "1d") -> tuple[dict, list[dict]]:
    result = payload["chart"]["result"][0]
    meta = result["meta"]
    if meta.get("dataGranularity") != interval:
        raise ValueError(f"expected {interval} bars, Yahoo returned {meta.get('dataGranularity')}")
    stamps = result.get("timestamp") or []
    quote = result["indicators"]["quote"][0]
    offset = meta.get("gmtoffset", 0)
    by_date: dict[str, dict] = {}
    for i, ts in enumerate(stamps):
        o, h, l, c = (quote[k][i] for k in ("open", "high", "low", "close"))
        if None in (o, h, l, c):
            continue
        day = dt.datetime.fromtimestamp(ts + offset, dt.timezone.utc).date().isoformat()
        by_date[day] = {"date": day, "open": o, "high": h, "low": l, "close": c,
                        "volume": quote["volume"][i] or 0}
    return meta, [by_date[d] for d in sorted(by_date)]


def load_bars(ticker: str, data_dir: str | None) -> tuple[dict, list[dict]]:
    payload = fetch_chart(ticker)
    if data_dir:
        os.makedirs(data_dir, exist_ok=True)
        safe = ticker.replace("^", "_").replace("/", "_")
        with open(os.path.join(data_dir, f"{safe}_1d_max.json"), "w", encoding="utf-8") as fh:
            json.dump(payload, fh)
    return parse_chart(payload)


# ----------------------------------------------------------- indicators

def sma(vals: list, n: int) -> list:
    out = [None] * len(vals)
    window_sum = 0.0
    for i, v in enumerate(vals):
        window_sum += v
        if i >= n:
            window_sum -= vals[i - n]
        if i >= n - 1:
            out[i] = window_sum / n
    return out


def ema(vals: list, n: int) -> list:
    """EMA over a list that may start with None values (seeded with an SMA)."""
    out = [None] * len(vals)
    first = next((i for i, v in enumerate(vals) if v is not None), None)
    if first is None or len(vals) - first < n:
        return out
    k = 2.0 / (n + 1)
    e = sum(vals[first:first + n]) / n
    out[first + n - 1] = e
    for i in range(first + n, len(vals)):
        e = vals[i] * k + e * (1 - k)
        out[i] = e
    return out


def sma_partial(vals: list, n: int) -> list:
    out = [None] * len(vals)
    for i in range(n - 1, len(vals)):
        window = vals[i - n + 1:i + 1]
        if None not in window:
            out[i] = sum(window) / n
    return out


def rsi(closes: list, n: int = 14) -> list:
    out = [None] * len(closes)
    if len(closes) <= n:
        return out
    gains = losses = 0.0
    for i in range(1, n + 1):
        ch = closes[i] - closes[i - 1]
        gains += max(ch, 0.0)
        losses += max(-ch, 0.0)
    ag, al = gains / n, losses / n
    out[n] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    for i in range(n + 1, len(closes)):
        ch = closes[i] - closes[i - 1]
        ag = (ag * (n - 1) + max(ch, 0.0)) / n
        al = (al * (n - 1) + max(-ch, 0.0)) / n
        out[i] = 100.0 if al == 0 else 100 - 100 / (1 + ag / al)
    return out


def atr(bars: list, n: int = 14) -> list:
    trs = []
    for i, b in enumerate(bars):
        if i == 0:
            trs.append(b["high"] - b["low"])
        else:
            pc = bars[i - 1]["close"]
            trs.append(max(b["high"] - b["low"], abs(b["high"] - pc), abs(b["low"] - pc)))
    out = [None] * len(bars)
    if len(bars) <= n:
        return out
    a = sum(trs[1:n + 1]) / n
    out[n] = a
    for i in range(n + 1, len(bars)):
        a = (a * (n - 1) + trs[i]) / n
        out[i] = a
    return out


def bollinger(closes: list, n: int = 20, k: float = 2.0):
    mid = sma(closes, n)
    up, lo = [None] * len(closes), [None] * len(closes)
    for i in range(n - 1, len(closes)):
        sd = statistics.pstdev(closes[i - n + 1:i + 1])
        up[i], lo[i] = mid[i] + k * sd, mid[i] - k * sd
    return mid, up, lo


def stochastic(bars: list, n: int = 14, d: int = 3):
    k = [None] * len(bars)
    for i in range(n - 1, len(bars)):
        window = bars[i - n + 1:i + 1]
        hh = max(b["high"] for b in window)
        ll = min(b["low"] for b in window)
        k[i] = (bars[i]["close"] - ll) / (hh - ll) * 100 if hh > ll else 50.0
    return k, sma_partial(k, d)


def realized_vol(closes: list, window: int) -> float:
    rets = [math.log(closes[i] / closes[i - 1]) for i in range(len(closes) - window, len(closes))]
    return statistics.stdev(rets) * math.sqrt(252) * 100


def pct(a: float, b: float) -> float:
    return (a / b - 1.0) * 100.0 if b else float("nan")


# -------------------------------------------------------------- events

def crosses(a: list, b: list, dates: list, lookback: int) -> list:
    events = []
    for i in range(max(1, len(a) - lookback), len(a)):
        a0, b0, a1, b1 = a[i - 1], b[i - 1], a[i], b[i]
        if None in (a0, b0, a1, b1):
            continue
        if a0 <= b0 and a1 > b1:
            events.append({"date": dates[i], "dir": "up"})
        elif a0 >= b0 and a1 < b1:
            events.append({"date": dates[i], "dir": "down"})
    return events


def streak_vs(closes: list, ma: list) -> tuple[str, int]:
    """Consecutive sessions the close has been above (or below) the MA."""
    i = len(closes) - 1
    side = "above" if closes[i] > ma[i] else "below"
    count = 0
    while i >= 0 and ma[i] is not None and ((closes[i] > ma[i]) == (side == "above")):
        count += 1
        i -= 1
    return side, count


def candle_flags(bars: list, i: int, atr_val: float | None, trend_ref: float | None) -> list:
    b = bars[i]
    o, h, l, c = b["open"], b["high"], b["low"], b["close"]
    rng = max(h - l, 1e-9)
    body = abs(c - o)
    upper = h - max(o, c)
    lower = min(o, c) - l
    flags = []
    rising = trend_ref is not None and c > trend_ref
    if body <= 0.1 * rng:
        flags.append("doji")
    elif lower >= 2 * body and upper <= 0.15 * rng:
        flags.append("hanging-man shape (after rise)" if rising else "hammer (after decline)")
    elif upper >= 2 * body and lower <= 0.15 * rng:
        flags.append("shooting star (after rise)" if rising else "inverted hammer (after decline)")
    if body >= 0.9 * rng:
        flags.append("marubozu")
    if i > 0:
        p = bars[i - 1]
        po, pc = p["open"], p["close"]
        if pc < po and c > o and o <= pc and c >= po and body > abs(pc - po):
            flags.append("bullish engulfing")
        if pc > po and c < o and o >= pc and c <= po and body > abs(pc - po):
            flags.append("bearish engulfing")
        if h <= p["high"] and l >= p["low"]:
            flags.append("inside bar")
        elif h > p["high"] and l < p["low"]:
            flags.append("outside bar")
        if l > p["high"]:
            flags.append("gap up (unfilled)")
        elif h < p["low"]:
            flags.append("gap down (unfilled)")
        gap = pct(o, pc)
        if abs(gap) >= 2 and not any(f.startswith("gap") for f in flags):
            flags.append(f"opening gap {gap:+.1f}%")
    if atr_val and rng > 1.5 * atr_val:
        flags.append("wide-range day (>1.5x ATR)")
    return flags


def drawdown_episodes(bars: list, threshold: float = -25.0) -> list:
    """Peak-to-trough declines deeper than `threshold` %, with recovery date if any."""
    episodes = []
    peak_i = 0
    trough_i = 0
    in_dd = False
    for i, b in enumerate(bars):
        if b["close"] >= bars[peak_i]["close"]:
            if in_dd:
                depth = pct(bars[trough_i]["close"], bars[peak_i]["close"])
                if depth <= threshold:
                    episodes.append({"peak": bars[peak_i]["date"], "peak_px": bars[peak_i]["close"],
                                     "trough": bars[trough_i]["date"], "trough_px": bars[trough_i]["close"],
                                     "depth_pct": depth, "recovered": b["date"]})
            peak_i = trough_i = i
            in_dd = False
        else:
            in_dd = True
            if b["close"] < bars[trough_i]["close"]:
                trough_i = i
    if in_dd:
        depth = pct(bars[trough_i]["close"], bars[peak_i]["close"])
        if depth <= threshold:
            episodes.append({"peak": bars[peak_i]["date"], "peak_px": bars[peak_i]["close"],
                             "trough": bars[trough_i]["date"], "trough_px": bars[trough_i]["close"],
                             "depth_pct": depth, "recovered": None})
    return episodes


def beta_corr(bars: list, bench: list, days: int):
    bmap = {b["date"]: b["close"] for b in bench}
    common = [b for b in bars if b["date"] in bmap][-(days + 1):]
    rs, rb = [], []
    for i in range(1, len(common)):
        rs.append(common[i]["close"] / common[i - 1]["close"] - 1)
        rb.append(bmap[common[i]["date"]] / bmap[common[i - 1]["date"]] - 1)
    if len(rs) < 30:
        return None, None
    return statistics.covariance(rs, rb) / statistics.variance(rb), statistics.correlation(rs, rb)


# ---------------------------------------------------------- base rates

def state_key(c, a5, a10, a20):
    return ("above" if c > a5 else "below") + "5/" + ("above" if c > a10 else "below") + \
        "10/" + ("above" if c > a20 else "below") + "20"


def stack_key(c, a5, a10, a20):
    if c > a5 > a10 > a20:
        return "bull stack (close>5>10>20)"
    if c < a5 < a10 < a20:
        return "bear stack (close<5<10<20)"
    return "mixed"


def rsi_bucket(v):
    return ">=70 overbought" if v >= 70 else "50-70" if v >= 50 else "30-50" if v >= 30 else "<30 oversold"


def ext_bucket(x):
    x *= 100
    if x > 15:
        return ">+15% above SMA20"
    if x > 5:
        return "+5..+15% above SMA20"
    if x >= -5:
        return "within 5% of SMA20"
    if x >= -15:
        return "-5..-15% below SMA20"
    return "<-15% below SMA20"


def summarize(fwd: list, h: int) -> dict | None:
    if not fwd:
        return None
    s = sorted(fwd)
    m = len(s)

    def q(p):
        idx = p * (m - 1)
        lo, hi = math.floor(idx), math.ceil(idx)
        return s[lo] + (s[hi] - s[lo]) * (idx - lo)

    p_up = sum(1 for x in fwd if x > 0) / m
    eff_n = max(m / h, 1)  # overlapping windows -> fewer independent observations
    ci = 1.96 * math.sqrt(max(p_up * (1 - p_up), 1e-9) / eff_n) * 100
    return {"n": m, "p_up": p_up * 100, "p_up_ci95": ci, "mean": statistics.fmean(fwd) * 100,
            "median": q(0.5) * 100, "p25": q(0.25) * 100, "p75": q(0.75) * 100}


def base_rates(closes, s5, s10, s20, rsi_vals, start_idx, horizons=(1, 3, 5, 10)):
    cur = len(closes) - 1
    keyers = {
        "position vs 5/10/20-day SMAs": lambda i: state_key(closes[i], s5[i], s10[i], s20[i]),
        "moving-average stack": lambda i: stack_key(closes[i], s5[i], s10[i], s20[i]),
        "RSI(14) zone": lambda i: rsi_bucket(rsi_vals[i]),
        "distance from SMA20": lambda i: ext_bucket(closes[i] / s20[i] - 1),
    }
    first = max(start_idx, 20)
    out = {}
    for name, fn in keyers.items():
        cur_key = fn(cur)
        block = {"current": cur_key, "horizons": {}}
        for h in horizons:
            cond, uncond = [], []
            for i in range(first, len(closes) - h):
                if s20[i] is None or rsi_vals[i] is None:
                    continue
                f = closes[i + h] / closes[i] - 1
                uncond.append(f)
                if fn(i) == cur_key:
                    cond.append(f)
            block["horizons"][str(h)] = {"when_like_today": summarize(cond, h),
                                         "all_days": summarize(uncond, h)}
        out[name] = block
    return out


# ------------------------------------------------------------- report

def build(ticker: str, meta: dict, bars: list, benches: dict, chart_bars: int) -> dict:
    closes = [b["close"] for b in bars]
    dates = [b["date"] for b in bars]
    n = len(bars)
    last = n - 1
    mas = {k: sma(closes, k) for k in (5, 10, 20, 50, 100, 200)}
    rsi14 = rsi(closes, 14)
    atr14 = atr(bars, 14)
    e12, e26 = ema(closes, 12), ema(closes, 26)
    macd = [x - y if x is not None and y is not None else None for x, y in zip(e12, e26)]
    signal = ema(macd, 9)
    _, bb_up, bb_lo = bollinger(closes)
    st_k, st_d = stochastic(bars)
    vol20 = sma([float(b["volume"]) for b in bars], 20)

    now = time.time()
    reg = (meta.get("currentTradingPeriod") or {}).get("regular") or {}
    market_open = bool(reg) and reg.get("start", 0) <= now < reg.get("end", 0)
    live_px = meta.get("regularMarketPrice")
    # In the first minutes after the open Yahoo may not have a bar for today yet. The last one is then yesterday's, and
    # complete: treating it as live would judge every condition on the day before it.
    today = dt.datetime.fromtimestamp(now + meta.get("gmtoffset", 0), dt.timezone.utc).date().isoformat()
    partial = market_open and dates[last] == today

    ma_rows = {}
    for k, series in mas.items():
        if series[last] is None:
            continue
        prev = series[last - 5] if last >= 5 else None
        ma_rows[f"SMA{k}"] = {"value": series[last], "price_vs_ma_pct": pct(closes[last], series[last]),
                              "slope_5d_pct": pct(series[last], prev) if prev else None}

    # Close needed at the next completed session to finish above each SMA:
    # P > (S + P) / k  <=>  P > S / (k - 1), with S = the k-1 closes before that session.
    prior = closes[:-1] if partial else closes
    reclaim = {f"SMA{k}": sum(prior[-(k - 1):]) / (k - 1) for k in (5, 10, 20, 50) if len(prior) >= k - 1}

    cross_pairs = {
        "close x SMA5": (closes, mas[5], 20), "close x SMA10": (closes, mas[10], 20),
        "close x SMA20": (closes, mas[20], 20), "SMA5 x SMA10": (mas[5], mas[10], 20),
        "SMA5 x SMA20": (mas[5], mas[20], 20), "SMA10 x SMA20": (mas[10], mas[20], 20),
        "close x SMA50": (closes, mas[50], 60), "SMA50 x SMA200": (mas[50], mas[200], 120),
    }
    crossovers = {name: crosses(a, b, dates, lb) for name, (a, b, lb) in cross_pairs.items()}
    streaks = {f"SMA{k}": streak_vs(closes, mas[k]) for k in (5, 10, 20, 50) if mas[k][last] is not None}
    full = all(mas[k][last] is not None for k in (5, 10, 20))

    last_year = bars[-252:]
    hi52 = max(last_year, key=lambda b: b["high"])
    lo52 = min(last_year, key=lambda b: b["low"])
    hi20 = max(b["high"] for b in bars[-20:])
    lo20 = min(b["low"] for b in bars[-20:])

    candles = []
    for i in range(max(1, n - 10), n):
        candles.append({"date": dates[i], "open": bars[i]["open"], "high": bars[i]["high"],
                        "low": bars[i]["low"], "close": closes[i],
                        "chg_pct": pct(closes[i], closes[i - 1]),
                        "vol_x_avg20": bars[i]["volume"] / vol20[i - 1] if vol20[i - 1] else None,
                        "flags": candle_flags(bars, i, atr14[i - 1], mas[10][i - 1])})

    rets = [closes[i] / closes[i - 1] - 1 for i in range(1, n)]
    rets_1y = rets[-252:]
    daily_sd = statistics.stdev(rets_1y) if len(rets_1y) >= 2 else None

    def rv(window):
        return realized_vol(closes, window) if n > window else None

    risk = {
        "history_sessions": n,
        "realized_vol_20d_pct": rv(20),
        "realized_vol_60d_pct": rv(60),
        "realized_vol_1y_pct": rv(252),
        "atr14": atr14[last], "atr14_pct_of_price": atr14[last] / closes[last] * 100 if atr14[last] else None,
        "one_sigma_move_1d_pct": daily_sd * 100 if daily_sd else None,
        "one_sigma_move_5d_pct": daily_sd * math.sqrt(5) * 100 if daily_sd else None,
        "share_of_days_abs_move_gt_5pct_1y": sum(1 for r in rets_1y if abs(r) > 0.05) / len(rets_1y) * 100 if rets_1y else None,
        "worst_day_1y_pct": min(rets_1y) * 100 if rets_1y else None,
        "best_day_1y_pct": max(rets_1y) * 100 if rets_1y else None,
        "drawdown_from_52w_high_pct": pct(closes[last], hi52["high"]),
        "drawdown_episodes_gt25pct_since_2023": [e for e in drawdown_episodes(bars)
                                                 if (e["recovered"] or "9999") >= "2023-01-01"],
    }
    for name, bench in benches.items():
        b1, c1 = beta_corr(bars, bench, 252)
        b2, c2 = beta_corr(bars, bench, 504)
        risk[f"beta_vs_{name}_1y"], risk[f"corr_vs_{name}_1y"] = b1, c1
        risk[f"beta_vs_{name}_2y"], risk[f"corr_vs_{name}_2y"] = b2, c2

    perf = {}
    for label, back in (("5d", 5), ("1m", 21), ("3m", 63), ("6m", 126), ("1y", 252), ("3y", 756)):
        if last - back >= 0:
            perf[label] = pct(closes[last], closes[last - back])
    ytd_base = [b for b in bars if b["date"] < f"{dates[last][:4]}-01-01"]
    if ytd_base:
        perf["ytd"] = pct(closes[last], ytd_base[-1]["close"])

    enough = full and n >= 300  # base rates need a long history to mean anything
    rates_full = base_rates(closes, mas[5], mas[10], mas[20], rsi14, 0) if enough else {}
    rates_2y = base_rates(closes, mas[5], mas[10], mas[20], rsi14, max(0, n - 504)) if enough else {}

    chart = []
    for i in range(max(0, n - chart_bars), n):
        chart.append({"d": dates[i], "o": round(bars[i]["open"], 4), "h": round(bars[i]["high"], 4),
                      "l": round(bars[i]["low"], 4), "c": round(closes[i], 4), "v": bars[i]["volume"],
                      "r": round(rsi14[i], 2) if rsi14[i] is not None else None,
                      **{f"s{k}": (round(mas[k][i], 4) if mas[k][i] is not None else None)
                         for k in (5, 10, 20, 50, 200)}})

    return {
        "ticker": ticker, "currency": meta.get("currency"), "exchange": meta.get("fullExchangeName") or meta.get("exchangeName"),
        "generated_at": dt.datetime.now().astimezone().isoformat(timespec="minutes"),
        "last_bar_date": dates[last], "market_open_now": market_open,
        "last_bar_is_partial": partial, "live_price": live_px,
        "first_bar_date": dates[0], "bars": n,
        "last": {"open": bars[last]["open"], "high": bars[last]["high"], "low": bars[last]["low"],
                 "close": closes[last], "volume": bars[last]["volume"],
                 "chg_pct": pct(closes[last], closes[last - 1]),
                 "vol_x_avg20": bars[last]["volume"] / vol20[last - 1] if vol20[last - 1] else None},
        "moving_averages": ma_rows,
        "alignment": stack_key(closes[last], mas[5][last], mas[10][last], mas[20][last]) if full
        else f"n/a (only {n} sessions of history)",
        "position": state_key(closes[last], mas[5][last], mas[10][last], mas[20][last]) if full
        else f"n/a (only {n} sessions of history)",
        "streaks": {k: {"side": s, "sessions": c} for k, (s, c) in streaks.items()},
        "close_needed_to_finish_above": {"session": "today" if market_open else "next session",
                                         "levels": reclaim},
        "crossovers": crossovers,
        "momentum": {"rsi14": rsi14[last], "rsi14_5d_ago": rsi14[last - 5] if last >= 5 else None,
                     "macd": macd[last], "macd_signal": signal[last],
                     "macd_hist": macd[last] - signal[last] if macd[last] is not None and signal[last] is not None else None,
                     "stoch_k": st_k[last], "stoch_d": st_d[last],
                     "bollinger_upper": bb_up[last], "bollinger_lower": bb_lo[last],
                     "bollinger_pct_b": (closes[last] - bb_lo[last]) / (bb_up[last] - bb_lo[last]) * 100
                     if bb_up[last] != bb_lo[last] else None},
        "range": {"high_52w": hi52["high"], "high_52w_date": hi52["date"], "low_52w": lo52["low"],
                  "low_52w_date": lo52["date"], "high_20d": hi20, "low_20d": lo20},
        "performance_pct": perf,
        "risk": risk,
        "recent_candles": candles,
        "base_rates_since_ipo": rates_full,
        "base_rates_last_2y": rates_2y,
        "chart": chart,
    }


def fmt(x, nd=2, suffix=""):
    if x is None or (isinstance(x, float) and math.isnan(x)):
        return "n/a"
    return f"{x:,.{nd}f}{suffix}"


def print_report(r: dict) -> None:
    cur = r["currency"] or ""
    L = r["last"]
    status = "PARTIAL bar - market open, live price used as today's close" if r["last_bar_is_partial"] else "bar complete"
    print(f"{r['ticker']} ({r['exchange']}) technical snapshot - data through {r['last_bar_date']} ({status})")
    print(f"Generated {r['generated_at']} | source: Yahoo Finance daily bars, {r['bars']} sessions since {r['first_bar_date']}")
    print(f"Last: {fmt(L['close'])} {cur} ({fmt(L['chg_pct'], 2, '%')} d/d) | O {fmt(L['open'])} H {fmt(L['high'])} "
          f"L {fmt(L['low'])} | volume {L['volume']:,} ({fmt(L['vol_x_avg20'], 2, 'x')} 20-day avg)")
    print("\nMoving averages      value   price vs MA   MA slope (5 sessions)")
    for k, v in r["moving_averages"].items():
        print(f"  {k:<8} {fmt(v['value']):>14} {fmt(v['price_vs_ma_pct'], 1, '%'):>12} {fmt(v['slope_5d_pct'], 1, '%'):>14}")
    print(f"Position: {r['position']} | alignment: {r['alignment']}")
    print("Streaks: " + "; ".join(f"{k} {v['side']} for {v['sessions']} sessions" for k, v in r["streaks"].items()))
    cn = r["close_needed_to_finish_above"]
    print(f"Close needed {cn['session']} to finish above: " + ", ".join(
        f"{k} {fmt(v)} ({fmt(pct(v, L['close']), 1, '%')} vs last)" for k, v in cn["levels"].items()))
    print("Crossovers (5/10/20 pairs: last 20 sessions; SMA50: 60; SMA50xSMA200: 120):")
    for k, ev in r["crossovers"].items():
        if ev:
            print(f"  {k:<15} " + ", ".join(f"{e['date']} {e['dir']}" for e in ev))
    m = r["momentum"]
    print(f"\nMomentum: RSI14 {fmt(m['rsi14'], 1)} (5 sessions ago {fmt(m['rsi14_5d_ago'], 1)}) | MACD {fmt(m['macd'])} "
          f"signal {fmt(m['macd_signal'])} hist {fmt(m['macd_hist'])} | Stoch %K {fmt(m['stoch_k'], 1)} %D {fmt(m['stoch_d'], 1)}")
    print(f"Bollinger(20,2): upper {fmt(m['bollinger_upper'])} lower {fmt(m['bollinger_lower'])} %B {fmt(m['bollinger_pct_b'], 0, '%')}")
    g = r["range"]
    print(f"Range: 52w high {fmt(g['high_52w'])} ({g['high_52w_date']}), 52w low {fmt(g['low_52w'])} ({g['low_52w_date']}); "
          f"20-day high {fmt(g['high_20d'])}, low {fmt(g['low_20d'])}")
    print("Performance: " + ", ".join(f"{k} {fmt(v, 1, '%')}" for k, v in r["performance_pct"].items()))
    k = r["risk"]
    print(f"\nRisk: realized vol 20d {fmt(k['realized_vol_20d_pct'], 0, '%')}, 60d {fmt(k['realized_vol_60d_pct'], 0, '%')}, "
          f"1y {fmt(k['realized_vol_1y_pct'], 0, '%')} (annualized) | ATR14 {fmt(k['atr14'])} ({fmt(k['atr14_pct_of_price'], 1, '%')} of price)")
    print(f"  1-sigma move: 1 day {fmt(k['one_sigma_move_1d_pct'], 1, '%')}, 5 days {fmt(k['one_sigma_move_5d_pct'], 1, '%')} | "
          f"days with |move|>5% in last year: {fmt(k['share_of_days_abs_move_gt_5pct_1y'], 0, '%')} | "
          f"worst/best day 1y: {fmt(k['worst_day_1y_pct'], 1, '%')} / {fmt(k['best_day_1y_pct'], 1, '%')}")
    betas = [f"{key[8:]}: {fmt(val)}" for key, val in k.items() if key.startswith("beta_vs_")]
    print("  Beta " + ", ".join(betas) + f" | from 52w high: {fmt(k['drawdown_from_52w_high_pct'], 1, '%')}")
    for e in k["drawdown_episodes_gt25pct_since_2023"]:
        print(f"  Drawdown {fmt(e['depth_pct'], 0, '%')}: peak {e['peak']} ({fmt(e['peak_px'])}) -> trough {e['trough']} "
              f"({fmt(e['trough_px'])}), recovered {e['recovered'] or 'not yet'}")
    print("\nLast 10 candles  date        open     high      low    close    chg   vol/avg  flags")
    for c in r["recent_candles"]:
        print(f"  {c['date']}  {fmt(c['open']):>8} {fmt(c['high']):>8} {fmt(c['low']):>8} {fmt(c['close']):>8} "
              f"{fmt(c['chg_pct'], 1, '%'):>7} {fmt(c['vol_x_avg20'], 2, 'x'):>7}  {', '.join(c['flags'])}")
    for label, rates in (("since IPO", r["base_rates_since_ipo"]), ("last 2 years", r["base_rates_last_2y"])):
        print(f"\nBase rates ({label}): share of days followed by a HIGHER close N sessions later")
        for name, block in rates.items():
            print(f"  {name}: today = {block['current']}")
            for h, row in block["horizons"].items():
                w, a = row["when_like_today"], row["all_days"]
                if w is None or a is None:
                    print(f"    {h:>2}d: no similar days")
                    continue
                print(f"    {h:>2}d: like today {fmt(w['p_up'], 0, '%')} +/-{fmt(w['p_up_ci95'], 0)} (n={w['n']}, median {fmt(w['median'], 1, '%')}, "
                      f"IQR {fmt(w['p25'], 1)}..{fmt(w['p75'], 1)}%) vs all days {fmt(a['p_up'], 0, '%')} (median {fmt(a['median'], 1, '%')})")


def append_log(path: str, r: dict) -> None:
    exists = os.path.exists(path)
    ma = r["moving_averages"]

    def get(k, field):
        v = ma.get(k, {}).get(field)
        return round(v, 4) if v is not None else ""

    rsi_now = r["momentum"]["rsi14"]
    row = {"generated_at": r["generated_at"], "last_bar_date": r["last_bar_date"], "partial": r["last_bar_is_partial"],
           "price": round(r["last"]["close"], 4), "chg_pct": round(r["last"]["chg_pct"], 2),
           "sma5": get("SMA5", "value"), "sma10": get("SMA10", "value"), "sma20": get("SMA20", "value"),
           "vs5_pct": get("SMA5", "price_vs_ma_pct"), "vs10_pct": get("SMA10", "price_vs_ma_pct"),
           "vs20_pct": get("SMA20", "price_vs_ma_pct"), "rsi14": round(rsi_now, 1) if rsi_now is not None else "",
           "position": r["position"], "alignment": r["alignment"]}
    with open(path, "a", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(row))
        if not exists:
            w.writeheader()
        w.writerow(row)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ticker", default="BE")
    ap.add_argument("--bench", default="SPY,QQQ", help="comma-separated benchmark tickers for beta")
    ap.add_argument("--data-dir", default=None, help="where to cache the raw Yahoo JSON")
    ap.add_argument("--out-dir", default=None, help="where to write the JSON summary")
    ap.add_argument("--chart-bars", type=int, default=260)
    ap.add_argument("--log", action="store_true", help="append a row to <out-dir>/snapshot_log.csv")
    args = ap.parse_args()

    meta, bars = load_bars(args.ticker, args.data_dir)
    benches = {}
    for b in [x.strip() for x in args.bench.split(",") if x.strip()]:
        try:
            benches[b] = load_bars(b, args.data_dir)[1]
        except Exception as exc:  # benchmark failure should not stop the snapshot
            print(f"(benchmark {b} unavailable: {exc})")
    report = build(args.ticker, meta, bars, benches, args.chart_bars)
    print_report(report)
    if args.out_dir:
        os.makedirs(args.out_dir, exist_ok=True)
        safe = args.ticker.replace("^", "_").replace("/", "_").replace(".", "_")
        with open(os.path.join(args.out_dir, f"{safe}_technicals_latest.json"), "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=1)
        if args.log:
            append_log(os.path.join(args.out_dir, f"{safe}_snapshot_log.csv"), report)


if __name__ == "__main__":
    main()
