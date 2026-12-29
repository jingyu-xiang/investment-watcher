#!/usr/bin/env python3
"""Next-session odds against a price you choose, from the stock's own history.

The question it answers: "Take price P (in CAD, the CDR's price). How likely is
the next session to trade above P all day, below P all day, or on both sides of
it, and if both, when does it usually cross?" Frequencies from the past, never
a forecast of its own.

How the price is placed:
- P in CAD is turned into the stock's US price with the CDR/stock price ratio at
  the same minute: the CDR's last trade at or before the reference time, and the
  stock's price in that minute. (--price takes a US price directly.)
- Its distance from the stock's reference price (the price at --at, e.g. 15:30,
  otherwise the latest price) is measured in typical daily moves (1-year
  sigma). For every past day, the same distance in typical moves is applied to
  that day's close, so a level 3% away counts for more on a calm day than on a
  wild one. Without a price, P is the CDR's own price at the reference time.

Sections:
1. Summary, ready to copy into a snapshot.
2. Next session vs P: up all day (never trades below P), down all day (never
   above), both ways and closes above, both ways and closes below; for all days
   and for days like today, each with its sample size and a 95% interval.
3. A walk-forward test of whether "days like today" predict the next close
   better than the base rate. If they don't, those slices are noise.
4. The next close's 5/25/50/75/95th percentiles in US$ and C$.
5. With --config: the chance each of the owner's conditions is met next session.
6. With --intraday: from hourly bars (about 2 years) and 5-minute bars (60
   days), how often the next session crosses P, from which side, and when.

This is information about past frequencies. It does not say whether to buy or
sell, and it is not a prediction.

Standard library only. Run from the project root, for example:
  python3 -I tools/next_session.py --ticker BE --cdr BE.TO --price-cad 15.20 --intraday \
      --config research/bloom-energy/watch_config.json
  python3 -I tools/next_session.py --ticker BE --at 15:30 --intraday --config research/bloom-energy/watch_config.json
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import os
import statistics as st
import sys
import time
import urllib.parse
import urllib.request
from collections import defaultdict

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from entry_levels import UA, load_chart, market_open, parse_chart, rolling_sigma  # noqa: E402
from technicals import rsi as rsi_series, rsi_bucket, sma, state_key  # noqa: E402

try:
    from zoneinfo import ZoneInfo
    ET = ZoneInfo("America/New_York")
except Exception:  # no time-zone database: fixed Eastern Standard Time
    ET = dt.timezone(dt.timedelta(hours=-5))

START = 252     # a year of history is needed for sigma
MIN_GROUP = 10  # groups smaller than this are not reported
OUTCOMES = ("up_only", "down_only", "both_up", "both_down")
MOVE_BUCKETS = ((-math.inf, -1.5), (-1.5, -0.5), (-0.5, 0.5), (0.5, 1.5), (1.5, math.inf))


# ---------------------------------------------------------------- helpers

def wilson(k: int, n: int, z: float = 1.96) -> tuple[float, float] | None:
    """95% Wilson interval for a share k/n."""
    if n == 0:
        return None
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return c - h, c + h


def outcome(level: float, high: float, low: float, close: float) -> str:
    """A session relative to a price level: up_only, down_only, both_up (ended above) or both_down."""
    if low >= level:
        return "up_only"
    if high <= level:
        return "down_only"
    return "both_up" if close > level else "both_down"


def move_bucket(z: float) -> tuple[float, float]:
    for lo, hi in MOVE_BUCKETS:
        if lo <= z < hi:
            return lo, hi
    return MOVE_BUCKETS[-1]


def bucket_text(b: tuple[float, float]) -> str:
    lo, hi = b
    if lo == -math.inf:
        return f"a down day of {-hi:g} typical moves or more"
    if hi == math.inf:
        return f"an up day of {lo:g} typical moves or more"
    return f"a day between {lo:+g} and {hi:+g} typical moves"


def wilder_state(closes: list[float], n: int = 14) -> tuple[float, float]:
    """Average gain and loss of Wilder's RSI after the last close (same maths as technicals.rsi)."""
    gains = losses = 0.0
    for i in range(1, n + 1):
        ch = closes[i] - closes[i - 1]
        gains += max(ch, 0.0)
        losses += max(-ch, 0.0)
    ag, al = gains / n, losses / n
    for i in range(n + 1, len(closes)):
        ch = closes[i] - closes[i - 1]
        ag = (ag * (n - 1) + max(ch, 0.0)) / n
        al = (al * (n - 1) + max(-ch, 0.0)) / n
    return ag, al


def rsi_close_threshold(closes: list[float], level: float, n: int = 14) -> float | None:
    """The next close at or below which RSI(n) ends below `level` (None if no close can do it)."""
    ag, al = wilder_state(closes, n)
    ag2 = ag * (n - 1) / n
    if ag2 == 0:
        return None
    # RSI < level  <=>  al' > ag' * (100 - level) / level, with al' = (al*(n-1) + drop) / n
    drop = n * ag2 * (100 - level) / level - al * (n - 1)
    if drop <= 0:
        return closes[-1]  # already low enough: any close at or below today's keeps it below
    return closes[-1] - drop


def quantile(sorted_vals: list[float], q: float) -> float:
    i = q * (len(sorted_vals) - 1)
    lo, hi = math.floor(i), math.ceil(i)
    return sorted_vals[lo] + (sorted_vals[hi] - sorted_vals[lo]) * (i - lo)


# ------------------------------------------------------------- daily data

def daily_rows(bars: list[dict]) -> tuple[list[dict], list[float | None]]:
    """Per-session features. Row t describes session t and, when known, the session after it."""
    C = [b["close"] for b in bars]
    sig = rolling_sigma(C)
    s5, s10, s20 = sma(C, 5), sma(C, 10), sma(C, 20)
    r14 = rsi_series(C, 14)
    rows = []
    for t in range(len(bars)):
        row = {"date": bars[t]["date"], "close": C[t], "ret": C[t] / C[t - 1] - 1 if t else None,
               "z": (C[t] / C[t - 1] - 1) / sig[t - 1] if t and sig[t - 1] else None,
               "sigma": sig[t], "position": state_key(C[t], s5[t], s10[t], s20[t]) if s20[t] else None,
               "rsi_zone": rsi_bucket(r14[t]) if r14[t] is not None else None}
        if t + 1 < len(bars):
            nb = bars[t + 1]
            row.update(next=nb, next_ret=nb["close"] / C[t] - 1, next_up=nb["close"] > C[t],
                       next_low_z=(nb["low"] / C[t] - 1) / sig[t] if sig[t] else None,
                       next_z=(nb["close"] / C[t] - 1) / sig[t] if sig[t] else None)
        rows.append(row)
    return rows, sig


def level_of(row: dict, x: float) -> float:
    """The price x typical moves away from this day's close."""
    return row["close"] * (1 + x * row["sigma"])


def slice_stats(rows: list[dict], x: float) -> dict:
    """The next session relative to a level x typical moves from each day's close."""
    n = len(rows)
    out = {"n": n}
    if not n:
        return out
    kinds, above, gap = defaultdict(int), 0, 0
    for r in rows:
        lv, nb = level_of(r, x), r["next"]
        kinds[outcome(lv, nb["high"], nb["low"], nb["close"])] += 1
        above += nb["close"] > lv
        gap += nb["open"] > lv
    both = kinds["both_up"] + kinds["both_down"]
    out.update(close_above=above / n, close_above_ci=wilson(above, n), both=both / n, both_ci=wilson(both, n),
               open_above=gap / n, outcomes={o: kinds[o] / n for o in OUTCOMES})
    return out


def walk_forward(rows: list[dict], feature, min_history: int = 500) -> dict:
    """Predict 'next close higher' from the frequency in the same feature group, using only earlier days.
    Compared with the plain running base rate and a coin flip, by Brier score (lower is better)."""
    counts = defaultdict(lambda: [1, 1])  # Laplace start: one up, one down
    total = [1, 1]
    bm, bc, hits = [], [], []
    for i, r in enumerate(rows):
        f = feature(r)
        if f is None:
            continue
        y = 1 if r["next_up"] else 0
        if i >= min_history:
            u, d = counts[f]
            p, pc = u / (u + d), total[0] / sum(total)
            bm.append((p - y) ** 2)
            bc.append((pc - y) ** 2)
            hits.append((p > 0.5) == bool(y))
        counts[f][0 if y else 1] += 1
        total[0 if y else 1] += 1
    if not bm:
        return {"n": 0}
    b_model, b_clim = st.fmean(bm), st.fmean(bc)
    return {"n": len(bm), "brier": b_model, "brier_base_rate": b_clim, "brier_coin": 0.25,
            "skill_vs_base_rate": 1 - b_model / b_clim, "accuracy": st.fmean(hits),
            "accuracy_ci": wilson(sum(hits), len(hits))}


# ------------------------------------------------------------- price data

def _get(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.load(resp)


def chart_url(ticker: str, interval: str, rng: str) -> str:
    return (f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(ticker)}"
            f"?interval={interval}&range={rng}&includePrePost=false")


def fetch_intraday(ticker: str, interval: str, rng: str, data_dir: str | None, max_age_s: int = 6 * 3600) -> dict:
    path = os.path.join(data_dir, f"{ticker}_{interval}_{rng}.json") if data_dir else None
    if path and os.path.exists(path) and time.time() - os.path.getmtime(path) < max_age_s:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    payload = _get(chart_url(ticker, interval, rng))
    if path:
        os.makedirs(data_dir, exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh)
    return payload


def minute_bars(payload: dict, day: str) -> list[tuple[dt.datetime, float]]:
    """(start time in New York, close) of each 1-minute bar on `day`."""
    res = payload["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    out = []
    for i, ts in enumerate(res.get("timestamp") or []):
        c = q["close"][i]
        t = dt.datetime.fromtimestamp(ts, ET)
        if c is not None and t.date().isoformat() == day:
            out.append((t, c))
    return out


def last_before(bars: list[tuple[dt.datetime, float]], cutoff: dt.datetime | None) -> tuple[dt.datetime, float] | None:
    """The last bar starting before `cutoff` (the price as of that time), or the last bar if no cutoff."""
    eligible = [b for b in bars if cutoff is None or b[0] < cutoff]
    return eligible[-1] if eligible else None


def price_at_minute(bars: list[tuple[dt.datetime, float]], when: dt.datetime) -> float | None:
    """The stock's price in the minute of `when` (the last bar starting at or before it)."""
    eligible = [b for b in bars if b[0] <= when]
    return eligible[-1][1] if eligible else None


def resolve_reference(stock_live: float, stock_1m: list, cdr_1m: list, at: str | None, today: str,
                      price_cad: float | None, price_usd: float | None, fallback_ratio: float | None) -> dict:
    """Reference stock price, the CDR/stock ratio at the same minute, and the input level in US$ and C$."""
    notes = []
    cutoff = None
    if at:
        h, m = (int(v) for v in at.split(":"))
        cutoff = dt.datetime.fromisoformat(today).replace(hour=h, minute=m, tzinfo=ET)
    s = last_before(stock_1m, cutoff)
    if s:
        ref_time, stock_ref = s
        if cutoff and s[0] < cutoff - dt.timedelta(minutes=2):
            notes.append(f"{at} has not been reached yet today; using the latest price ({s[0]:%H:%M})")
    else:
        ref_time, stock_ref = None, stock_live
        notes.append("no minute prices for today; using the latest price")
    ratio, cdr_ref, cdr_time = None, None, None
    c = last_before(cdr_1m, cutoff)
    if c:
        cdr_time, cdr_ref = c
        same = price_at_minute(stock_1m, cdr_time)
        if same:
            ratio = cdr_ref / same
    if ratio is None and fallback_ratio:
        ratio = fallback_ratio
        notes.append("no CDR trade today before the reference time; ratio from the last closes")
    if price_cad is not None:
        if ratio is None:
            raise SystemExit("a CAD price needs the CDR's price; give --cdr (or a config with cdr_yahoo_symbol)")
        level_usd, level_cad, source = price_cad / ratio, price_cad, "your price"
    elif price_usd is not None:
        level_usd, level_cad, source = price_usd, price_usd * ratio if ratio else None, "your price"
    elif cdr_ref is not None and ratio:
        level_cad, level_usd = cdr_ref, cdr_ref / ratio
        source = f"the CDR's last trade before {at}" if at else "the CDR's latest trade"
    else:
        level_usd, level_cad, source = stock_ref, stock_ref * ratio if ratio else None, "the stock's reference price"
    return {"stock_ref": stock_ref, "ref_time": ref_time.strftime("%H:%M") if ref_time else None, "at": at,
            "cdr_ref": cdr_ref, "cdr_time": cdr_time.strftime("%H:%M") if cdr_time else None, "ratio": ratio,
            "level_usd": level_usd, "level_cad": level_cad, "source": source, "notes": notes}


# ------------------------------------------------------------- intraday

def intraday_sessions(payload: dict) -> dict[str, list[dict]]:
    """{date: [bars...]} with each bar's start time in New York time."""
    res = payload["chart"]["result"][0]
    q = res["indicators"]["quote"][0]
    out: dict[str, list[dict]] = defaultdict(list)
    for i, ts in enumerate(res.get("timestamp") or []):
        o, h, l, c = (q[k][i] for k in ("open", "high", "low", "close"))
        if None in (o, h, l, c):
            continue
        t = dt.datetime.fromtimestamp(ts, ET)
        out[t.date().isoformat()].append({"t": t, "open": o, "high": h, "low": l, "close": c})
    return dict(out)


def session_path(bars: list[dict], level: float) -> dict:
    """A session relative to a price level: outcome, which extreme came first, and when it crossed the level."""
    hi_i = max(range(len(bars)), key=lambda i: (bars[i]["high"], -i))
    lo_i = min(range(len(bars)), key=lambda i: (bars[i]["low"], i))
    high, low, close, open_ = bars[hi_i]["high"], bars[lo_i]["low"], bars[-1]["close"], bars[0]["open"]
    kind = outcome(level, high, low, close)
    order = "up_first" if hi_i < lo_i else "down_first" if lo_i < hi_i else "same_bar"
    cross = None
    if kind.startswith("both"):
        if open_ > level:   # opened above: first time it traded down to the level
            cross = next((b["t"] for b in bars if b["low"] <= level), None)
        else:               # opened at or below: first time it traded above it
            cross = next((b["t"] for b in bars if b["high"] > level), None)
    return {"kind": kind, "order": order, "high_t": bars[hi_i]["t"], "low_t": bars[lo_i]["t"],
            "turn_t": bars[hi_i]["t"] if order == "up_first" else bars[lo_i]["t"] if order == "down_first" else None,
            "cross_t": cross, "opened_above": open_ > level}


def bucket_label(t: dt.datetime, minutes: int) -> str:
    """Bucket of `minutes` starting 9:30, e.g. '9:30-10:30' (the last one ends at 16:00)."""
    m = (t.hour * 60 + t.minute) - (9 * 60 + 30)
    k = max(0, m // minutes)
    a = 9 * 60 + 30 + k * minutes
    b = min(a + minutes, 16 * 60)
    return f"{a // 60}:{a % 60:02d}-{b // 60}:{b % 60:02d}"


def first_bucket_share(shares: dict) -> float | None:
    return next(iter(shares.values()), None) if shares else None


def timing_table(paths: list[dict], minutes: int) -> dict:
    """Share of sessions whose high / low / turn / cross of the level fell in each time bucket."""
    def dist(times):
        times = [t for t in times if t is not None]
        n = len(times)
        d = defaultdict(int)
        for t in times:
            d[bucket_label(t, minutes)] += 1
        return {"n": n, "shares": {k: v / n for k, v in sorted(d.items(), key=lambda kv: kv[0].zfill(11))}} if n else {"n": 0}
    both = [p for p in paths if p["kind"].startswith("both")]
    return {"high": dist(p["high_t"] for p in paths), "low": dist(p["low_t"] for p in paths),
            "turn_after_rise": dist(p["turn_t"] for p in both if p["order"] == "up_first"),
            "turn_after_fall": dist(p["turn_t"] for p in both if p["order"] == "down_first"),
            "cross": dist(p["cross_t"] for p in both)}


def intraday_report(payload: dict, rows_by_date: dict, x: float, minutes: int, like_dates: set) -> dict:
    sessions = intraday_sessions(payload)
    today = dt.datetime.now(ET).date().isoformat()
    meta = payload["chart"]["result"][0].get("meta", {})
    paths, paths_like, done = [], [], []
    for d in sorted(sessions):
        if d == today and market_open(meta):
            continue  # today's session is not finished
        prev = max((p for p in rows_by_date if p < d), default=None)
        if prev is None or not rows_by_date[prev]["sigma"]:
            continue
        done.append(d)
        p = session_path(sessions[d], level_of(rows_by_date[prev], x))
        paths.append(p)
        if prev in like_dates:
            paths_like.append(p)

    def summary(ps):
        n = len(ps)
        if not n:
            return {"n": 0}
        both = [p for p in ps if p["kind"].startswith("both")]
        nb = len(both)
        out = {"n": n, "kinds": {o: sum(p["kind"] == o for p in ps) / n for o in OUTCOMES},
               "both": nb / n, "both_ci": wilson(nb, n)}
        if nb:
            out["opened_above_in_both"] = sum(p["opened_above"] for p in both) / nb
            out["order_in_both"] = {o: sum(p["order"] == o for p in both) / nb for o in ("up_first", "down_first", "same_bar")}
        out["timing"] = timing_table(ps, minutes)
        return out
    return {"sessions": len(paths), "first": done[0] if done else None, "last": done[-1] if done else None,
            "all": summary(paths), "like_today": summary(paths_like)}


# -------------------------------------------------------------- report

def build(ticker: str, meta: dict, bars: list[dict], cfg: dict | None = None, intraday: dict | None = None,
          reference: dict | None = None, now: float | None = None) -> dict:
    today_et = dt.datetime.fromtimestamp(now if now is not None else time.time(), ET).date().isoformat()
    partial = market_open(meta, now) and bars[-1]["date"] == today_et
    rows, sig = daily_rows(bars)
    ref = rows[-1]
    s_now = sig[-1]
    reference = reference or {"stock_ref": ref["close"], "level_usd": ref["close"], "level_cad": None, "ratio": None,
                              "source": "the latest price", "notes": [], "at": None, "ref_time": None,
                              "cdr_ref": None, "cdr_time": None}
    x = (reference["level_usd"] / reference["stock_ref"] - 1) / s_now
    # While today's session is running, the session before it has no finished "next session" yet.
    hist_end = len(rows) - 2 if partial else len(rows) - 1
    hist = [r for r in rows[START:hist_end] if "next" in r and r["z"] is not None and r["sigma"]]
    bucket = move_bucket(ref["z"])
    idx = {r["date"]: i for i, r in enumerate(rows)}

    def opposite_recent(i):
        z = rows[i]["z"]
        prev = [rows[j]["z"] for j in range(max(1, i - 3), i) if rows[j]["z"] is not None]
        return bool(prev) and ((z >= 1.5 and min(prev) <= -1.5) or (z <= -1.5 and max(prev) >= 1.5))
    like = {"move": [r for r in hist if move_bucket(r["z"]) == bucket],
            "position": [r for r in hist if r["position"] == ref["position"]],
            "rsi": [r for r in hist if r["rsi_zone"] == ref["rsi_zone"]]}
    pattern = opposite_recent(len(rows) - 1)
    if pattern:
        like["pattern"] = [r for r in hist if move_bucket(r["z"]) == bucket and opposite_recent(idx[r["date"]])]
    stats = {"all": slice_stats(hist, x), **{k: slice_stats(v, x) for k, v in like.items()}}
    analogs = [{"date": r["date"], "move": r["ret"], "next": r["next_ret"]} for r in like.get("pattern", like["move"])][-8:]
    wf = {"move": walk_forward(hist, lambda r: move_bucket(r["z"])),
          "position": walk_forward(hist, lambda r: r["position"]),
          "rsi": walk_forward(hist, lambda r: r["rsi_zone"]),
          "move_and_position": walk_forward(hist, lambda r: (move_bucket(r["z"]), r["position"]))}

    ratio = reference.get("ratio")

    def price_quantiles(rs):
        zs = sorted(r["next_z"] for r in rs if r.get("next_z") is not None)
        if len(zs) < 20:
            return None
        usd = {q: reference["stock_ref"] * (1 + quantile(zs, q) * s_now) for q in (0.05, 0.25, 0.5, 0.75, 0.95)}
        return {"usd": usd, "cad": {q: v * ratio for q, v in usd.items()} if ratio else None}
    ranges = {"all": price_quantiles(hist), "move": price_quantiles(like["move"])}

    cond = []
    if cfg:
        closes = [b["close"] for b in bars]
        pools = {"all": hist, "like": like["move"]}

        def share(pool, key, test):
            vals = [r[key] for r in pools[pool] if r.get(key) is not None]
            return sum(1 for v in vals if test(v)) / len(vals) if vals else None
        for c in cfg.get("conditions", []):
            if c.get("ticker") not in (None, ticker):
                continue
            kind, label = c["type"], c["label"].replace("{k}", f"{float(c.get('k', 0)):g}")
            item = {"label": label}
            if kind == "dip_below_prev_close":
                lv, cut = ref["close"] * (1 - float(c["k"]) * s_now), -float(c["k"])
                item.update(level=lv, what=f"trades at or below US${lv:,.2f}",
                            **{p: share(p, "next_low_z", lambda v: v <= cut) for p in pools})
            elif kind == "day_change_at_or_below":
                cut = float(c["value"]) / 100 / s_now
                item.update(what=f"closes {abs(c['value']):g}% or more below today's close (at or below US${ref['close'] * (1 + c['value'] / 100):,.2f})",
                            **{p: share(p, "next_z", lambda v: v <= cut) for p in pools})
            elif kind == "close_crosses_above_sma" and ref["close"] > sum(closes[-int(c["sma"]):]) / int(c["sma"]):
                item.update(all=0.0, like=0.0, what=f"cannot happen at the next close unless today closes at or below its {int(c['sma'])}-day average")
            elif kind in ("close_above_sma", "close_crosses_above_sma"):
                k = int(c["sma"])
                need = sum(closes[-(k - 1):]) / (k - 1)
                cut = (need / ref["close"] - 1) / s_now
                item.update(level=need, what=f"closes above US${need:,.2f}, which puts it above its {k}-day average",
                            **{p: share(p, "next_z", lambda v: v > cut) for p in pools})
            elif kind == "rsi_below":
                th = rsi_close_threshold(closes, float(c["value"]))
                if th is None or th <= 0:
                    item.update(all=0.0, like=0.0, what="cannot happen at the next close")
                else:
                    cut = (th / ref["close"] - 1) / s_now
                    item.update(level=th, what=f"closes at or below US${th:,.2f}",
                                **{p: share(p, "next_z", lambda v: v <= cut) for p in pools})
            else:
                item.update(what=f"no estimate for condition type '{kind}'")
            cond.append(item)

    intr = {}
    if intraday:
        rows_by_date = {r["date"]: r for r in (rows[:-1] if partial else rows)}
        like_dates = {r["date"] for r in like["move"]}
        for key, (payload, minutes) in intraday.items():
            intr[key] = intraday_report(payload, rows_by_date, x, minutes, like_dates)

    return {"ticker": ticker, "generated_at": dt.datetime.now(ET).isoformat(timespec="minutes"),
            "today": {"date": ref["date"], "price": ref["close"], "partial": partial, "move": ref["ret"],
                      "move_sigma": ref["z"], "sigma": s_now, "position": ref["position"], "rsi_zone": ref["rsi_zone"],
                      "bucket": bucket_text(bucket), "opposite_move_recently": pattern},
            "reference": reference, "level_sigma": x,
            "history": {"from": hist[0]["date"] if hist else None, "to": hist[-1]["date"] if hist else None},
            "stats": stats, "analogs": analogs, "walk_forward": wf, "ranges": ranges, "conditions": cond,
            "intraday": intr}


def _p(x, nd=0):
    return "n/a" if x is None else f"{100 * x:.{nd}f}%"


def _ci(ci):
    return "" if not ci else f" ({100 * ci[0]:.0f}-{100 * ci[1]:.0f}%)"


def level_text(r: dict) -> str:
    ref = r["reference"]
    cad = f"C${ref['level_cad']:,.2f} = " if ref.get("level_cad") else ""
    return f"{cad}US${ref['level_usd']:,.2f}"


def summary_lines(r: dict) -> list[str]:
    ref, tk, s, t = r["reference"], r["ticker"], r["stats"]["all"], r["today"]
    o = s["outcomes"]
    when = f"at {ref['ref_time']}" if ref.get("ref_time") else "now"
    lines = [f"Price checked: {level_text(r)} ({ref['source']}); {tk} {when}: US${ref['stock_ref']:,.2f}, so the price is "
             f"{100 * (ref['level_usd'] / ref['stock_ref'] - 1):+.1f}% from it ({r['level_sigma']:+.2f} typical moves).",
             f"Next session vs that price, from {tk}'s history ({s['n']} sessions since {r['history']['from'][:4]}): "
             f"above it all day {_p(o['up_only'])}, below it all day {_p(o['down_only'])}, on both sides {_p(s['both'])} "
             f"(ended above {_p(o['both_up'])}, ended below {_p(o['both_down'])}).",
             f"Closed above it: {_p(s['close_above'])}{_ci(s['close_above_ci'])} of all days"]
    m = r["stats"].get("move", {})
    if m.get("n", 0) >= MIN_GROUP:
        lines[-1] += f"; {_p(m['close_above'])}{_ci(m['close_above_ci'])} after {t['bucket']} (n={m['n']})."
    else:
        lines[-1] += "."
    skills = [w["skill_vs_base_rate"] for w in r["walk_forward"].values() if w.get("n")]
    if skills:
        verdict = "none of today's setups predicted the next close better than the base rate" if max(skills) <= 0.01 \
            else "at least one setup predicted the next close slightly better than the base rate"
        lines.append(f"Setup check: {verdict} (walk-forward skill {100 * min(skills):+.1f}% to {100 * max(skills):+.1f}%).")
    hourly = next((v for k, v in r["intraday"].items() if k.startswith("60m")), None)
    if hourly and hourly["all"].get("n"):
        a = hourly["all"]
        cr = a["timing"]["cross"]
        if cr.get("n"):
            lines.append(f"On days that traded on both sides of it, the first cross came at "
                         f"{next(iter(cr['shares']))} in {_p(first_bucket_share(cr['shares']))} of cases "
                         f"(hourly bars, {a['n']} sessions).")
    rg = r["ranges"].get("all")
    if rg:
        cad = f"C${rg['cad'][0.05]:,.2f} to C${rg['cad'][0.95]:,.2f} (" if rg.get("cad") else ""
        lines.append(f"Next close, 90% of past cases: {cad}US${rg['usd'][0.05]:,.2f} to US${rg['usd'][0.95]:,.2f}"
                     + (")" if cad else "") + ".")
    lines.append("These are frequencies from the past, not a forecast.")
    return lines


def print_report(r: dict) -> None:
    t, ref = r["today"], r["reference"]
    when = "live price, today's session not finished" if t["partial"] else "close"
    print(f"{r['ticker']} next-session odds - today {t['date']} ({when}) US${t['price']:,.2f}, "
          f"{100 * t['move']:+.1f}% = {t['move_sigma']:+.1f} typical moves (1 typical move = {100 * t['sigma']:.1f}%)")
    if ref.get("ratio"):
        print(f"CDR/stock ratio {ref['ratio']:.5f}" + (f" (CDR last trade C${ref['cdr_ref']:,.2f} at {ref['cdr_time']}, "
              f"stock price in that minute)" if ref.get("cdr_time") else ""))
    for n in ref.get("notes", []):
        print(f"Note: {n}")
    print("\nSummary")
    for line in summary_lines(r):
        print("  " + line)
    names = {"all": "All days", "move": f"After {t['bucket']}",
             "position": f"Same position vs 5/10/20-day averages ({t['position']})",
             "rsi": f"Same RSI zone ({t['rsi_zone']})",
             "pattern": f"After {t['bucket']} with an opposite move of 1.5 or more in the 3 sessions before"}
    print(f"\nNext session vs {level_text(r)} (history {r['history']['from']} to {r['history']['to']}; 95% intervals in brackets):")
    print(f"  {'group':<78} {'n':>5} | {'closed above':>17} | {'both sides':>17} | above all day | below all day "
          f"| both, ended above | both, ended below | opened above")
    for key, s in r["stats"].items():
        if not s.get("n"):
            continue
        if s["n"] < MIN_GROUP:
            print(f"  {names.get(key, key):<78} {s['n']:>5} | too few to report")
            continue
        o = s["outcomes"]
        print(f"  {names.get(key, key):<78} {s['n']:>5} | {_p(s['close_above']):>4}{_ci(s['close_above_ci']):<13} | "
              f"{_p(s['both']):>4}{_ci(s['both_ci']):<13} | {_p(o['up_only']):>13} | {_p(o['down_only']):>13} | "
              f"{_p(o['both_up']):>17} | {_p(o['both_down']):>17} | {_p(s['open_above']):>12}")
    if r["analogs"]:
        print("\n  Most recent similar days (close to close): " + "; ".join(
            f"{a['date']} {100 * a['move']:+.1f}% -> next {100 * a['next']:+.1f}%" for a in r["analogs"]))
    print("\nDoes today's setup predict the next close? Walk-forward test (each day predicted only from earlier days):")
    for key, w in r["walk_forward"].items():
        if w.get("n"):
            print(f"  {key:<18} {w['n']:>5} days | right {_p(w['accuracy'])}{_ci(w['accuracy_ci'])} | Brier {w['brier']:.4f} vs "
                  f"base rate {w['brier_base_rate']:.4f} vs coin 0.2500 | skill vs base rate {100 * w['skill_vs_base_rate']:+.1f}%")
    print("  (Skill near 0% or negative means the setup adds nothing beyond the base rate.)")
    for key, q in r["ranges"].items():
        if q:
            print(f"\nNext close, {names[key].lower() if key != 'all' else 'all days'} (scaled to today's typical move): "
                  + ", ".join(f"{int(100 * k)}th US${v:,.2f}" + (f" / C${q['cad'][k]:,.2f}" if q.get("cad") else "")
                              for k, v in q["usd"].items()))
    if r["conditions"]:
        print("\nYour conditions at the next session (share of past next sessions that met it; after days like today second):")
        for c in r["conditions"]:
            print(f"  {c['label']}: {c['what']} -> all days {_p(c.get('all'))}, after {t['bucket']} {_p(c.get('like'))}")
    for key, rep in r["intraday"].items():
        a = rep["all"]
        if not a.get("n"):
            continue
        print(f"\nIntraday vs the price, {key} bars ({rep['sessions']} finished sessions, {rep['first']} to {rep['last']}):")
        for label, s in (("all sessions", a), (f"after {t['bucket']}", rep.get("like_today", {}))):
            if not s.get("n"):
                continue
            if s["n"] < MIN_GROUP:
                print(f"  {label}: only {s['n']} session(s), too few to report")
                continue
            ob = s.get("order_in_both", {})
            print(f"  {label} (n={s['n']}): traded on both sides {_p(s['both'])}{_ci(s['both_ci'])}; on those days it opened "
                  f"above the price {_p(s.get('opened_above_in_both'))}; the day's high came first {_p(ob.get('up_first'))}, "
                  f"low first {_p(ob.get('down_first'))}, same bar {_p(ob.get('same_bar'))}")
            tm = s["timing"]
            for name, text in (("cross", "first cross of the price"), ("high", "time of the day's high"),
                               ("low", "time of the day's low"), ("turn_after_rise", "turn down after rising first"),
                               ("turn_after_fall", "turn up after falling first")):
                d = tm[name]
                if d.get("n"):
                    print(f"    {text} (n={d['n']}): " + ", ".join(f"{k} {_p(v)}" for k, v in d["shares"].items()))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ticker", required=True)
    ap.add_argument("--cdr", default=None, help="the CDR's Yahoo symbol (default: cdr_yahoo_symbol in --config)")
    ap.add_argument("--price-cad", type=float, default=None, help="the price to check, in CAD (a CDR price)")
    ap.add_argument("--price", type=float, default=None, help="the price to check, in the stock's own currency")
    ap.add_argument("--at", default=None, help="New York time HH:MM to take today's prices at, e.g. 15:30")
    ap.add_argument("--data-dir", default=None)
    ap.add_argument("--config", default=None, help="watch_config.json: also estimate each condition for the next session")
    ap.add_argument("--intraday", action="store_true", help="add timing from hourly (2 years) and 5-minute (60 days) bars")
    ap.add_argument("--out", default=None, help="write the full result as JSON here")
    a = ap.parse_args()
    cfg = None
    if a.config:
        with open(a.config, encoding="utf-8") as fh:
            cfg = json.load(fh)
    cdr = a.cdr or (cfg or {}).get("cdr_yahoo_symbol")
    meta, bars = parse_chart(load_chart(a.ticker, a.data_dir, max_age_s=300))  # today's price must be current
    today = dt.datetime.now(ET).date().isoformat()

    def minutes(tk):
        try:
            return minute_bars(_get(chart_url(tk, "1m", "1d")), today)
        except Exception as exc:  # minute prices are optional
            print(f"(1-minute prices for {tk} unavailable: {exc})")
            return []
    stock_1m = minutes(a.ticker)
    cdr_1m, fallback = [], None
    if cdr:
        cdr_1m = minutes(cdr)
        try:
            cdr_bars = parse_chart(load_chart(cdr, a.data_dir))[1]
            common = sorted(set(b["date"] for b in cdr_bars) & set(b["date"] for b in bars))
            if common:
                cd = {b["date"]: b["close"] for b in cdr_bars}
                sd = {b["date"]: b["close"] for b in bars}
                fallback = cd[common[-1]] / sd[common[-1]]
        except Exception as exc:
            print(f"(daily prices for {cdr} unavailable: {exc})")
    reference = resolve_reference(bars[-1]["close"], stock_1m, cdr_1m, a.at, today, a.price_cad, a.price, fallback)
    intraday = None
    if a.intraday:
        intraday = {}
        for interval, rng, mins in (("60m", "730d", 60), ("5m", "60d", 30)):
            try:
                intraday[f"{interval} ({rng})"] = (fetch_intraday(a.ticker, interval, rng, a.data_dir), mins)
            except Exception as exc:  # intraday data is optional
                print(f"(intraday {interval} unavailable: {exc})")
    report = build(a.ticker, meta, bars, cfg, intraday, reference)
    print_report(report)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=1, default=str)


if __name__ == "__main__":
    main()
