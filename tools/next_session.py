#!/usr/bin/env python3
"""Next-session odds: what a stock's own history says about the next trading day.

It answers "will it go further up tomorrow, down, or both, and if both, when does
it usually turn?" with frequencies from the stock's past, never with a forecast
of its own:

1. Today: the reference close (the live price while the market is open) and
   today's move, in % and in typical daily moves (sigma, 1-year).
2. Next session vs today's close, four outcomes: up all day (never trades
   below today's close), down all day (never above), both ways and closes up,
   both ways and closes down. For all days and for days like today, each with
   its sample size and a 95% interval.
3. A walk-forward test of whether "days like today" predict the next close
   better than the plain base rate. If they don't, the slices are noise.
4. How big: the next close's 5/25/50/75/95th percentiles, scaled to today's sigma.
5. With --config: the chance each of the owner's conditions is met next session.
6. With --intraday: from hourly bars (about 2 years) and 5-minute bars (60
   days), when the day's high and low happen, which comes first, and on days
   that trade both ways, when the turn happens.

This is information about past frequencies. It does not say whether to buy or
sell, and it is not a prediction.

Standard library only. Run from the project root, for example:
  python3 -I tools/next_session.py --ticker BE --data-dir data/yahoo --intraday \
      --config research/bloom-energy/watch_config.json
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

START = 252  # a year of history is needed for sigma
MIN_GROUP = 10  # intraday groups smaller than this are not reported
OUTCOMES = ("up_only", "down_only", "both_up", "both_down")
OUTCOME_TEXT = {"up_only": "up all day (never below the previous close)",
                "down_only": "down all day (never above the previous close)",
                "both_up": "both ways, closed higher", "both_down": "both ways, closed lower"}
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


def outcome(prev_close: float, high: float, low: float, close: float) -> str:
    if low >= prev_close:
        return "up_only"
    if high <= prev_close:
        return "down_only"
    return "both_up" if close > prev_close else "both_down"


def move_bucket(z: float) -> tuple[float, float]:
    for lo, hi in MOVE_BUCKETS:
        if lo <= z < hi:
            return lo, hi
    return MOVE_BUCKETS[-1]


def bucket_text(b: tuple[float, float]) -> str:
    lo, hi = b
    if lo == -math.inf:
        return f"a down day of {-hi:g} sigma or more"
    if hi == math.inf:
        return f"an up day of {lo:g} sigma or more"
    return f"a day between {lo:+g} and {hi:+g} sigma"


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
            row.update(next_ret=nb["close"] / C[t] - 1, next_up=nb["close"] > C[t], next_gap_up=nb["open"] > C[t],
                       next_outcome=outcome(C[t], nb["high"], nb["low"], nb["close"]),
                       next_low_z=(nb["low"] / C[t] - 1) / sig[t] if sig[t] else None,
                       next_z=(nb["close"] / C[t] - 1) / sig[t] if sig[t] else None)
        rows.append(row)
    return rows, sig


def slice_stats(rows: list[dict]) -> dict:
    n = len(rows)
    out = {"n": n}
    if not n:
        return out
    ups = sum(r["next_up"] for r in rows)
    both = sum(r["next_outcome"].startswith("both") for r in rows)
    out.update(up_close=ups / n, up_close_ci=wilson(ups, n), both=both / n, both_ci=wilson(both, n),
               gap_up=sum(r["next_gap_up"] for r in rows) / n,
               median_next_ret=st.median(r["next_ret"] for r in rows),
               outcomes={o: sum(r["next_outcome"] == o for r in rows) / n for o in OUTCOMES})
    return out


def walk_forward(rows: list[dict], feature, min_history: int = 500) -> dict:
    """Predict 'next close higher' from the frequency in the same feature group, using only earlier days.
    Compared with the plain running base rate (climatology) and a coin flip, by Brier score (lower is better)."""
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


# ------------------------------------------------------------- intraday

def fetch_intraday(ticker: str, interval: str, rng: str, data_dir: str | None, max_age_s: int = 6 * 3600) -> dict:
    path = os.path.join(data_dir, f"{ticker}_{interval}_{rng}.json") if data_dir else None
    if path and os.path.exists(path) and time.time() - os.path.getmtime(path) < max_age_s:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    url = (f"https://query1.finance.yahoo.com/v8/finance/chart/{urllib.parse.quote(ticker)}"
           f"?interval={interval}&range={rng}&includePrePost=false")
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        payload = json.load(resp)
    if path:
        os.makedirs(data_dir, exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(payload, fh)
    return payload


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


def session_path(bars: list[dict], prev_close: float) -> dict:
    hi_i = max(range(len(bars)), key=lambda i: (bars[i]["high"], -i))
    lo_i = min(range(len(bars)), key=lambda i: (bars[i]["low"], i))
    high, low, close, open_ = bars[hi_i]["high"], bars[lo_i]["low"], bars[-1]["close"], bars[0]["open"]
    kind = outcome(prev_close, high, low, close)
    order = "up_first" if hi_i < lo_i else "down_first" if lo_i < hi_i else "same_bar"
    cross = None
    if kind.startswith("both"):
        if open_ > prev_close:  # opened above: first time it traded back down through the previous close
            cross = next((b["t"] for b in bars if b["low"] <= prev_close), None)
        else:                   # opened at or below: first time it traded back up through it
            cross = next((b["t"] for b in bars if b["high"] > prev_close), None)
    return {"kind": kind, "order": order, "high_t": bars[hi_i]["t"], "low_t": bars[lo_i]["t"],
            "turn_t": bars[hi_i]["t"] if order == "up_first" else bars[lo_i]["t"] if order == "down_first" else None,
            "cross_t": cross, "opened_above": open_ > prev_close}


def bucket_label(t: dt.datetime, minutes: int) -> str:
    """Bucket of `minutes` starting 9:30, e.g. '9:30-10:30' (the last one ends at 16:00)."""
    m = (t.hour * 60 + t.minute) - (9 * 60 + 30)
    k = max(0, m // minutes)
    a = 9 * 60 + 30 + k * minutes
    b = min(a + minutes, 16 * 60)
    return f"{a // 60}:{a % 60:02d}-{b // 60}:{b % 60:02d}"


def timing_table(paths: list[dict], minutes: int) -> dict:
    """Share of sessions whose high / low / turn fell in each time bucket."""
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
            "cross_back": dist(p["cross_t"] for p in both)}


def intraday_report(payload: dict, closes_by_date: dict, minutes: int, like_today: set | None) -> dict:
    sessions = intraday_sessions(payload)
    dates = sorted(sessions)
    today = dt.datetime.now(ET).date().isoformat()
    paths, paths_like, done = [], [], []
    for d in dates:
        if d == today and market_open(payload["chart"]["result"][0]["meta"]):
            continue  # today's session is not finished
        done.append(d)
        prev = max((x for x in closes_by_date if x < d), default=None)
        if prev is None:
            continue
        p = session_path(sessions[d], closes_by_date[prev])
        paths.append(p)
        if like_today is not None and prev in like_today:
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
            out["order_in_both"] = {o: sum(p["order"] == o for p in both) / nb for o in ("up_first", "down_first", "same_bar")}
        out["timing"] = timing_table(ps, minutes)
        return out
    rep = {"sessions": len(paths), "first": done[0] if done else None, "last": done[-1] if done else None,
           "all": summary(paths)}
    if like_today is not None:
        rep["like_today"] = summary(paths_like)
    return rep


# -------------------------------------------------------------- report

def build(ticker: str, meta: dict, bars: list[dict], cfg: dict | None = None, intraday: dict | None = None,
          now: float | None = None) -> dict:
    today_et = dt.datetime.fromtimestamp(now if now is not None else time.time(), ET).date().isoformat()
    partial = market_open(meta, now) and bars[-1]["date"] == today_et
    rows, sig = daily_rows(bars)
    ref = rows[-1]
    # While today's session is running, the session before it has no finished "next session" yet.
    hist_end = len(rows) - 2 if partial else len(rows) - 1
    hist = [r for r in rows[START:hist_end] if "next_outcome" in r and r["z"] is not None]
    bucket = move_bucket(ref["z"])
    like = {
        "move": [r for r in hist if move_bucket(r["z"]) == bucket],
        "position": [r for r in hist if r["position"] == ref["position"]],
        "rsi": [r for r in hist if r["rsi_zone"] == ref["rsi_zone"]],
    }
    # an opposite move of 1.5 sigma or more in the 3 sessions before, as today (a rebound or a reversal pattern)
    idx = {r["date"]: i for i, r in enumerate(rows)}

    def opposite_recent(i):
        z = rows[i]["z"]
        prev = [rows[j]["z"] for j in range(max(1, i - 3), i) if rows[j]["z"] is not None]
        return bool(prev) and ((z >= 1.5 and min(prev) <= -1.5) or (z <= -1.5 and max(prev) >= 1.5))
    pattern = opposite_recent(len(rows) - 1)
    if pattern:
        like["pattern"] = [r for r in hist if move_bucket(r["z"]) == bucket and opposite_recent(idx[r["date"]])]

    stats = {"all": slice_stats(hist), **{k: slice_stats(v) for k, v in like.items()}}
    analogs = [{"date": r["date"], "move": r["ret"], "next": r["next_ret"], "outcome": r["next_outcome"]}
               for r in like.get("pattern", like["move"])][-8:]

    wf = {"move": walk_forward(hist, lambda r: move_bucket(r["z"])),
          "position": walk_forward(hist, lambda r: r["position"]),
          "rsi": walk_forward(hist, lambda r: r["rsi_zone"]),
          "move_and_position": walk_forward(hist, lambda r: (move_bucket(r["z"]), r["position"]))}

    s_now = sig[-1]

    def price_quantiles(rs):
        zs = sorted(r["next_z"] for r in rs if r.get("next_z") is not None)
        if len(zs) < 20:
            return None
        return {q: ref["close"] * (1 + quantile(zs, q) * s_now) for q in (0.05, 0.25, 0.5, 0.75, 0.95)}
    ranges = {"all": price_quantiles(hist), "move": price_quantiles(like["move"])}

    cond = []
    if cfg:
        closes = [b["close"] for b in bars]
        zs_all = [r["next_z"] for r in hist if r.get("next_z") is not None]
        zl_all = [r["next_low_z"] for r in hist if r.get("next_low_z") is not None]
        zs_like = [r["next_z"] for r in like["move"]]
        zl_like = [r["next_low_z"] for r in like["move"]]

        def share(vals, test):
            return sum(1 for v in vals if test(v)) / len(vals) if vals else None
        for c in cfg.get("conditions", []):
            if c.get("ticker") not in (None, ticker):
                continue
            kind, label = c["type"], c["label"].replace("{k}", f"{float(c.get('k', 0)):g}")
            item = {"label": label}
            if kind == "dip_below_prev_close":
                lv = ref["close"] * (1 - float(c["k"]) * s_now)
                cut = -float(c["k"])
                item.update(level=lv, all=share(zl_all, lambda v: v <= cut), like=share(zl_like, lambda v: v <= cut),
                            what=f"trades at or below {lv:,.2f}")
            elif kind == "day_change_at_or_below":
                cut = float(c["value"]) / 100 / s_now
                item.update(all=share(zs_all, lambda v: v <= cut), like=share(zs_like, lambda v: v <= cut),
                            what=f"closes {abs(c['value']):g}% or more below today's close (at or below {ref['close'] * (1 + c['value'] / 100):,.2f})")
            elif kind == "close_above_sma":
                k = int(c["sma"])
                need = sum(closes[-(k - 1):]) / (k - 1)
                cut = (need / ref["close"] - 1) / s_now
                item.update(level=need, all=share(zs_all, lambda v: v > cut), like=share(zs_like, lambda v: v > cut),
                            what=f"closes above {need:,.2f}, the level that puts it above its {k}-day average")
            elif kind == "rsi_below":
                th = rsi_close_threshold(closes, float(c["value"]))
                if th is None or th <= 0:
                    item.update(all=0.0, like=0.0, what="cannot happen at the next close")
                else:
                    cut = (th / ref["close"] - 1) / s_now
                    item.update(level=th, all=share(zs_all, lambda v: v <= cut), like=share(zs_like, lambda v: v <= cut),
                                what=f"closes at or below {th:,.2f}")
            elif kind == "price_at_or_below":
                cut = (float(c["value"]) / ref["close"] - 1) / s_now
                item.update(level=float(c["value"]), all=share(zl_all, lambda v: v <= cut),
                            like=share(zl_like, lambda v: v <= cut), what=f"trades at or below {float(c['value']):,.2f}")
            else:
                item.update(what=f"no estimate for condition type '{kind}'")
            cond.append(item)

    intr = {}
    if intraday:
        closes_by_date = {b["date"]: b["close"] for b in (bars[:-1] if partial else bars)}
        like_dates = {r["date"] for r in like["move"]}
        for key, (payload, minutes) in intraday.items():
            intr[key] = intraday_report(payload, closes_by_date, minutes, like_dates)

    return {"ticker": ticker, "generated_at": dt.datetime.now(ET).isoformat(timespec="minutes"),
            "reference": {"date": ref["date"], "close": ref["close"], "partial": partial, "move": ref["ret"],
                          "move_sigma": ref["z"], "sigma": s_now, "position": ref["position"], "rsi_zone": ref["rsi_zone"],
                          "bucket": bucket_text(bucket), "opposite_move_recently": pattern},
            "history": {"from": hist[0]["date"] if hist else None, "to": hist[-1]["date"] if hist else None},
            "stats": stats, "analogs": analogs, "walk_forward": wf, "ranges": ranges, "conditions": cond,
            "intraday": intr}


def _p(x, nd=0):
    return "n/a" if x is None else f"{100 * x:.{nd}f}%"


def _ci(ci):
    return "" if not ci else f" ({100 * ci[0]:.0f}-{100 * ci[1]:.0f}%)"


def print_report(r: dict) -> None:
    ref, tk = r["reference"], r["ticker"]
    when = "live price, today's session not finished" if ref["partial"] else "close"
    print(f"{tk} next-session odds - reference: {ref['date']} {when} US${ref['close']:,.2f} "
          f"({100 * ref['move']:+.1f}% today = {ref['move_sigma']:+.1f} typical moves; 1 typical move = {100 * ref['sigma']:.1f}%)")
    print(f"History used: next sessions after {r['history']['from']} to {r['history']['to']}. "
          "Shares are of past sessions; ranges in brackets are 95% intervals. Not a forecast.")
    names = {"all": "All days", "move": f"After {ref['bucket']}", "position": f"Same position vs 5/10/20-day averages ({ref['position']})",
             "rsi": f"Same RSI zone ({ref['rsi_zone']})",
             "pattern": f"After {ref['bucket']} with an opposite move of 1.5 sigma or more in the 3 sessions before"}
    print("\nNext session vs the reference close:")
    print(f"  {'group':<74} {'n':>5} | {'closed higher':>17} | {'traded both ways':>18} | up all day | down all day "
          f"| both, closed up | both, closed down | gap up")
    for key, s in r["stats"].items():
        if not s.get("n"):
            continue
        o = s["outcomes"]
        print(f"  {names.get(key, key):<74} {s['n']:>5} | {_p(s['up_close']):>4}{_ci(s['up_close_ci']):<13} | "
              f"{_p(s['both']):>4}{_ci(s['both_ci']):<14} | {_p(o['up_only']):>10} | {_p(o['down_only']):>12} | "
              f"{_p(o['both_up']):>15} | {_p(o['both_down']):>17} | {_p(s['gap_up']):>6}")
    if r["analogs"]:
        print("\n  Most recent similar days: " + "; ".join(
            f"{a['date']} {100 * a['move']:+.1f}% -> next {100 * a['next']:+.1f}%" for a in r["analogs"]))
    print("\nDoes today's setup predict the next close? Walk-forward test (each day predicted only from earlier days):")
    for key, w in r["walk_forward"].items():
        if not w.get("n"):
            continue
        print(f"  {key:<18} {w['n']:>5} days | right {_p(w['accuracy'])}{_ci(w['accuracy_ci'])} | Brier {w['brier']:.4f} vs "
              f"base rate {w['brier_base_rate']:.4f} vs coin 0.2500 | skill vs base rate {100 * w['skill_vs_base_rate']:+.1f}%")
    print("  (Skill near 0% or negative means the setup adds nothing beyond the base rate.)")
    for key, q in r["ranges"].items():
        if q:
            print(f"\nNext close, {names[key].lower() if key != 'all' else 'all days'} (scaled to today's typical move): "
                  + ", ".join(f"{int(100 * k)}th percentile US${v:,.2f}" for k, v in q.items()))
    if r["conditions"]:
        print("\nYour conditions at the next session (share of past next sessions that met it; days like today in brackets):")
        for c in r["conditions"]:
            print(f"  {c['label']}: {c['what']} -> all days {_p(c.get('all'))}, after {ref['bucket']} {_p(c.get('like'))}")
    for key, rep in r["intraday"].items():
        a = rep["all"]
        if not a.get("n"):
            continue
        print(f"\nIntraday, {key} bars ({rep['sessions']} finished sessions, {rep['first']} to {rep['last']}):")
        for label, s in (("all sessions", a), (f"after {ref['bucket']}", rep.get("like_today", {}))):
            if not s.get("n"):
                continue
            if s["n"] < MIN_GROUP:
                print(f"  {label}: only {s['n']} session(s), too few to report")
                continue
            ob = s.get("order_in_both", {})
            print(f"  {label} (n={s['n']}): traded both ways {_p(s['both'])}{_ci(s['both_ci'])}; on those days "
                  f"high came first {_p(ob.get('up_first'))}, low came first {_p(ob.get('down_first'))}, same bar {_p(ob.get('same_bar'))}")
            tm = s["timing"]
            for name, text in (("high", "time of the day's high"), ("low", "time of the day's low"),
                               ("turn_after_rise", "turn down after rising first (time of the high)"),
                               ("turn_after_fall", "turn up after falling first (time of the low)"),
                               ("cross_back", "first cross back through the previous close")):
                d = tm[name]
                if d.get("n"):
                    print(f"    {text} (n={d['n']}): " + ", ".join(f"{k} {_p(v)}" for k, v in d["shares"].items()))


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ticker", required=True)
    ap.add_argument("--data-dir", default=None)
    ap.add_argument("--config", default=None, help="watch_config.json: estimate each condition for the next session")
    ap.add_argument("--intraday", action="store_true", help="add timing from hourly (2 years) and 5-minute (60 days) bars")
    ap.add_argument("--out", default=None, help="write the full result as JSON here")
    a = ap.parse_args()
    meta, bars = parse_chart(load_chart(a.ticker, a.data_dir))
    cfg = None
    if a.config:
        with open(a.config, encoding="utf-8") as fh:
            cfg = json.load(fh)
    intraday = None
    if a.intraday:
        intraday = {}
        for interval, rng, minutes in (("60m", "730d", 60), ("5m", "60d", 30)):
            try:
                intraday[f"{interval} ({rng})"] = (fetch_intraday(a.ticker, interval, rng, a.data_dir), minutes)
            except Exception as exc:  # intraday data is optional
                print(f"(intraday {interval} unavailable: {exc})")
    report = build(a.ticker, meta, bars, cfg, intraday)
    print_report(report)
    if a.out:
        with open(a.out, "w", encoding="utf-8") as fh:
            json.dump(report, fh, indent=1, default=str)


if __name__ == "__main__":
    main()
