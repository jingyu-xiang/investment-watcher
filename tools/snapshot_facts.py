#!/usr/bin/env python3
"""Snapshot facts: every number the snapshot needs that the other tools don't
print in final form, computed here so nothing in the report is worked out by hand.

It reads what the other tools wrote during this run and prints, ready to copy:
- check time, market status and the snapshot file name
- the stock's and its CDR's price, day change, range and volume, and the CDR/stock price ratio
- position versus the 5, 10 and 20-day averages for the stock and the CDR
- the close needed to finish above each average, in US$ and as a CDR price
- RSI, MACD histogram, Bollinger %B, 20-day high and low, typical daily move
- SPY and QQQ day change
- crossovers and other changes since the previous check
- the base rate for the closing line
- the push-notification line, without a headline

Usually run by tools/run_watch.py. By hand, from the project root, after
tools/technicals.py (the stock with --log, then the CDR), tools/entry_levels.py
and tools/conditions.py:
  python3 -I tools/snapshot_facts.py --config research/bloom-energy/watch_config.json \
      --tech-dir research/bloom-energy/technicals --data-dir data/yahoo

It also saves the crossovers it saw to <tech-dir>/facts_state.json, so the next
run can tell which ones are new.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from entry_levels import market_open, parse_chart  # noqa: E402

NOTIFY_MAX = 200
AVERAGES = (5, 10, 20)
# how many sessions back tools/technicals.py lists each crossover pair (default 20)
CROSS_LOOKBACK = {"close x SMA50": 60, "SMA50 x SMA200": 120}
SAME_RUN_SECONDS = 30 * 60


# --------------------------------------------------------------- helpers

def safe(ticker: str) -> str:
    """File-name form used by technicals.py for its JSON outputs."""
    return ticker.replace("^", "_").replace("/", "_").replace(".", "_")


def cache_path(data_dir: str, ticker: str) -> str:
    """File-name form used by technicals.py for the raw Yahoo cache (dots kept)."""
    return os.path.join(data_dir, ticker.replace("^", "_").replace("/", "_") + "_1d_max.json")


def read_json(path) -> dict | None:
    p = Path(path)
    return json.loads(p.read_text(encoding="utf-8")) if p.exists() else None


def to_et(d: dt.datetime) -> dt.datetime:
    try:
        from zoneinfo import ZoneInfo
        return d.astimezone(ZoneInfo("America/Toronto"))
    except Exception:  # no time-zone database: keep the offset the tools wrote
        return d


def stamp(iso: str) -> str:
    return to_et(dt.datetime.fromisoformat(iso)).strftime("%Y-%m-%d %H:%M ET")


def pct(a, b):
    return (a / b - 1.0) * 100.0 if a is not None and b else None


def money(v, cur: str = "USD") -> str:
    return "n/a" if v is None else f"{'C$' if cur == 'CAD' else 'US$'}{v:,.2f}"


def signed_money(d, cur: str = "USD") -> str:
    return "n/a" if d is None else ("+" if d >= 0 else "-") + money(abs(d), cur)


def num(x) -> float | None:
    try:
        return float(x)
    except (TypeError, ValueError):
        return None


def volume(v) -> str:
    if v is None:
        return "n/a"
    return f"{v / 1e6:.1f}M" if v >= 1e6 else f"{v / 1e3:.0f}K" if v >= 1e3 else f"{v:,.0f}"


def describe_cross(pair: str, direction: str) -> str:
    a, b = pair.split(" x ")
    a_txt = "price" if a == "close" else f"{a[3:]}-day average"
    return f"{a_txt} crossed {'above' if direction == 'up' else 'below'} the {b[3:]}-day average"


def position_text(position: str) -> str:
    """'above5/below10/below20' -> 'above 5d, below 10/20d avgs'."""
    if not position or position.startswith("n/a"):
        return "position n/a"
    sides: dict[str, list[str]] = {}
    for part in position.split("/"):
        side = "above" if part.startswith("above") else "below"
        sides.setdefault(side, []).append(part[len(side):])
    if len(sides) == 1:
        side, ks = next(iter(sides.items()))
        return f"{side} {'/'.join(ks)}d avgs"
    return f"above {'/'.join(sides['above'])}d, below {'/'.join(sides['below'])}d avgs"


# ---------------------------------------------------------------- blocks

def session_kind(t: dict, et: dt.datetime) -> str:
    """open | closed_today | pre_open | weekend | no_session (a weekday holiday)."""
    if t.get("last_bar_is_partial"):
        return "open"
    if t["last_bar_date"] == et.date().isoformat():
        return "closed_today"
    if et.weekday() >= 5:
        return "weekend"
    if et.time() < dt.time(9, 30):
        return "pre_open"
    return "no_session"


def market_status(t: dict, et: dt.datetime) -> str:
    last = t["last_bar_date"]
    return {
        "open": "US market open: today's bar is partial, so the averages use the live price as today's close",
        "closed_today": "US market closed: today's session is complete",
        "weekend": f"US market closed (weekend): figures are from the last session, {last}",
        "pre_open": f"before the US open: figures are from the last session, {last}",
        "no_session": f"US market closed all day (holiday): figures are from the last session, {last}",
    }[session_kind(t, et)]


def base_rate_line(t: dict) -> str:
    """How often the stock closed higher after past days in today's position vs its 5/10/20-day averages."""
    block = (t.get("base_rates_since_ipo") or {}).get("position vs 5/10/20-day SMAs") or {}
    hz = block.get("horizons") or {}
    rows = [((hz.get(h) or {}).get("when_like_today"), (hz.get(h) or {}).get("all_days")) for h in ("1", "5")]
    if not block or not all(w and a for w, a in rows):
        return "Base rate: not available (needs a longer history or more similar days)."
    (w1, a1), (w5, a5) = rows
    return (f"Since {t.get('first_bar_date', '')[:4]}, after days in this position against the 5/10/20-day averages "
            f"({block.get('current')}), {t['ticker']} closed higher 1 session later {w1['p_up']:.0f}% of the time and "
            f"5 sessions later {w5['p_up']:.0f}% of the time (all days: {a1['p_up']:.0f}% and {a5['p_up']:.0f}%; "
            f"{w1['n']} similar days).")


def price_line(name: str, t: dict, today: str) -> str:
    L, cur, rows = t["last"], t.get("currency") or "USD", t["chart"]
    prev_close = rows[-2]["c"] if len(rows) >= 2 else None
    is_today = t["last_bar_date"] == today
    so_far = " so far" if t.get("last_bar_is_partial") else ""
    when = ("today" if is_today else f"on {t['last_bar_date']}") + so_far
    rng = ("today's range" if is_today else f"range on {t['last_bar_date']}") + so_far
    chg = L.get("chg_pct")
    parts = [f"{name} {money(L['close'], cur)} ({'n/a' if chg is None else f'{chg:+.2f}%'} {when}; previous close {money(prev_close, cur)})",
             f"{rng} {money(L['low'], cur)}-{money(L['high'], cur)}"]
    vx = L.get("vol_x_avg20")
    parts.append(f"volume {volume(L.get('volume'))}" + (f", {vx:.2f}x the 20-day average" if vx else ""))
    return " | ".join(parts)


def ma_line(t: dict, ref: dict | None = None) -> str:
    cur = t.get("currency") or "USD"
    out = []
    for k in AVERAGES:
        m = t["moving_averages"].get(f"SMA{k}")
        if not m:
            txt = f"{k}-day n/a (only {t['bars']} sessions of history)"
            r = (ref or {}).get("moving_averages", {}).get(f"SMA{k}") if ref else None
            if r:
                tk = ref.get("ticker", "the stock")
                txt += f"; {tk}'s {k}-day position applies: {tk} price {r['price_vs_ma_pct']:+.1f}% vs its {k}-day average"
            out.append(txt)
            continue
        slope = m.get("slope_5d_pct")
        trend = "trend n/a" if slope is None else (
            ("rising" if slope > 0 else "falling" if slope < 0 else "flat") + f" {slope:+.1f}% over 5 sessions")
        out.append(f"{k}-day {money(m['value'], cur)} (price {m['price_vs_ma_pct']:+.1f}%, {trend})")
    return " | ".join(out)


def bench_line(sym: str, data_dir: str, today: str, max_age_s: float) -> str:
    p = cache_path(data_dir, sym)
    if not os.path.exists(p):
        return f"{sym} n/a (no data cached)"
    if time.time() - os.path.getmtime(p) > max_age_s:
        return f"{sym} n/a (cached data is out of date)"
    try:
        meta, bars = parse_chart(json.loads(Path(p).read_text(encoding="utf-8")))
    except Exception as exc:
        return f"{sym} n/a ({exc})"
    if len(bars) < 2:
        return f"{sym} n/a (not enough data)"
    last, prev = bars[-1], bars[-2]
    partial = market_open(meta) and last["date"] == today
    when = ("today" if last["date"] == today else f"on {last['date']}") + (" so far" if partial else "")
    return f"{sym} {last['close']:,.2f} ({pct(last['close'], prev['close']):+.2f}% {when})"


def read_log(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with open(path, newline="", encoding="utf-8") as fh:
        return list(csv.DictReader(fh))


def previous_and_current(rows: list[dict]) -> tuple[dict | None, dict | None]:
    """Newest log row, and the newest row from an earlier check (duplicate rows from a repeated run are skipped)."""
    if not rows:
        return None, None
    cur = rows[-1]
    for r in reversed(rows[:-1]):
        if r.get("generated_at") != cur.get("generated_at"):
            return r, cur
    return None, cur


def cross_set(t: dict) -> set[tuple[str, str, str]]:
    return {(pair, e["date"], e["dir"]) for pair, evs in (t.get("crossovers") or {}).items() for e in evs}


def crossovers_block(be: dict, prev_state: dict | None, prev_row: dict | None, today: str) -> list[str]:
    now = cross_set(be)
    dates = [r["d"] for r in be["chart"]]
    if prev_state and prev_state.get("ticker") == be["ticker"] and "crossovers" in prev_state:
        before = {tuple(x) for x in prev_state["crossovers"]}
        new = now - before

        def still_listed(pair, date):
            lb = CROSS_LOOKBACK.get(pair, 20)
            return bool(dates) and date >= dates[-min(lb, len(dates))]
        gone = {x for x in before - now if still_listed(x[0], x[1])}
        basis = f"compared with the previous check at {stamp(prev_state['generated_at'])}"
    elif prev_row:
        new = {x for x in now if x[1] > prev_row["last_bar_date"]}
        gone = set()
        basis = f"sessions after {prev_row['last_bar_date']}; first comparison by this tool"
    else:
        new, gone, basis = set(), set(), "first check, nothing to compare"
    partial = bool(be.get("last_bar_is_partial"))

    def fmt(x):
        tail = " (today, provisional until the close)" if partial and x[1] == today else ""
        return f"{describe_cross(x[0], x[2])} on {x[1]}{tail}"
    order = lambda x: (x[1], x[0])  # noqa: E731
    lines = [f"Crossovers since the last check ({basis}): "
             + ("; ".join(fmt(x) for x in sorted(new, key=order)) if new else "none")]
    if gone:
        lines.append("No longer showing (the move reversed before the close): "
                     + "; ".join(fmt(x) for x in sorted(gone, key=order)))
    short = [x for x in now if all(p in ("close", "SMA5", "SMA10", "SMA20") for p in x[0].split(" x "))]
    if short:
        lines.append(f"Most recent 5/10/20-day crossover: {fmt(max(short, key=order))}")
    return lines


def since_block(prev: dict | None, cur: dict | None, be: dict) -> list[str]:
    if cur is None:
        return ["Since the last check: no snapshot log found"]
    lines = []
    if cur.get("generated_at") != be.get("generated_at"):
        lines.append(f"  Note: the log's newest row ({cur.get('generated_at')}) is not from this run "
                     f"({be.get('generated_at')}); run technicals.py with --log")
    if prev is None:
        return ["Since the last check: first check, nothing to compare"] + lines
    bar = "partial bar" if prev.get("partial") == "True" else "completed bar"
    lines.insert(0, f"Since the last check ({stamp(prev['generated_at'])}, {bar} of {prev['last_bar_date']}):")
    p0, p1 = num(prev.get("price")), num(cur.get("price"))
    if p0 and p1:
        lines.append(f"  {be.get('ticker', 'Price')} price {money(p0)} -> {money(p1)} ({signed_money(p1 - p0)}, {pct(p1, p0):+.2f}%)")
    parts = []
    for k in AVERAGES:
        a, b = num(prev.get(f"vs{k}_pct")), num(cur.get(f"vs{k}_pct"))
        parts.append(f"vs {k}-day {'n/a' if a is None or b is None else f'{a:+.1f}% -> {b:+.1f}% ({b - a:+.1f} pts)'}")
    lines.append("  " + " | ".join(parts))
    for field in ("position", "alignment"):
        a, b = prev.get(field), cur.get(field)
        lines.append(f"  {field}: {b} (unchanged)" if a == b else f"  {field}: {a} -> {b} (CHANGED)")
    r0, r1 = num(prev.get("rsi14")), num(cur.get("rsi14"))
    if r0 is not None and r1 is not None:
        lines.append(f"  RSI(14) {r0:.1f} -> {r1:.1f} ({r1 - r0:+.1f})")
    return lines


def notification(be: dict, cdr: dict | None, cond_state: dict | None) -> tuple[str, int]:
    L = be["last"]
    chg = "n/a" if L.get("chg_pct") is None else f"{L['chg_pct']:+.1f}%"
    line = f"{be['ticker']} ${L['close']:.2f} ({chg})"
    if cdr:
        line += f", CDR C${cdr['last']['close']:.2f}"
    if cond_state:
        met = cond_state.get("met_count", sum(bool(v) for v in cond_state.get("met", {}).values()))
        total = cond_state.get("total", len(cond_state.get("met", {})))
        changed = cond_state.get("changed")
        if changed is None:
            ch = "changes n/a"
        elif not changed:
            ch = "no changes"
        else:
            ch = "changed: " + "; ".join(f"{c.get('short') or c['label']} now {'met' if c['met'] else 'not met'}" for c in changed)
        line += f" | conditions {met}/{total} met, {ch}"
    line += f" | {position_text(be.get('position', ''))}"
    return line, NOTIFY_MAX - len(line) - len(" | ")


# ------------------------------------------------------------------ main

def make_facts(cfg: dict, tech_dir, data_dir: str, snapshot_dir: str,
               bench_max_age_s: float = 6 * 3600) -> tuple[str, dict]:
    tech_dir = Path(tech_dir)
    tk = cfg.get("underlying", "BE")
    cdr_tk = cfg.get("cdr_yahoo_symbol")
    be = read_json(tech_dir / f"{safe(tk)}_technicals_latest.json")
    if be is None:
        raise SystemExit(f"no snapshot for {tk}; run tools/technicals.py --ticker {tk} first")
    gen = dt.datetime.fromisoformat(be["generated_at"])
    et = to_et(gen)
    today = et.date().isoformat()

    cdr, cdr_note = None, None
    if cdr_tk:
        cdr = read_json(tech_dir / f"{safe(cdr_tk)}_technicals_latest.json")
        if cdr is None:
            cdr_note = f"no {cdr_tk} snapshot, so CDR figures are left out"
        elif abs((dt.datetime.fromisoformat(cdr["generated_at"]) - gen).total_seconds()) > SAME_RUN_SECONDS:
            cdr_note = f"the {cdr_tk} snapshot is from {stamp(cdr['generated_at'])}, not this run, so CDR figures are left out"
            cdr = None
    ratio = cdr["last"]["close"] / be["last"]["close"] if cdr else None

    name = f"{et:%Y-%m-%d_%H%M}"
    snap = Path(snapshot_dir) / f"{name}.md"
    n = 2
    while snap.exists():
        snap = Path(snapshot_dir) / f"{name}_{n}.md"
        n += 1

    out = [f"SNAPSHOT FACTS (tools/snapshot_facts.py): copy these numbers as printed; do not recompute or convert them",
           f"Check time: {et:%Y-%m-%d %H:%M} ET ({et:%a}) | {market_status(be, et)}",
           f"Snapshot file: {snap.as_posix()}",
           "", "Prices",
           "  " + price_line(tk, be, today)]
    if cdr:
        out.append("  " + price_line(f"CDR ({cdr_tk})", cdr, today))
        same = cdr["last_bar_date"] == be["last_bar_date"]
        out.append(f"  CDR/{tk} price ratio {ratio:.5f} (C${cdr['last']['close']:,.2f} / US${be['last']['close']:,.2f}"
                   + (", same session)" if same else f"; CDR bar {cdr['last_bar_date']} vs {tk} bar {be['last_bar_date']}, so CDR equivalents are approximate)"))
    elif cdr_note:
        out.append(f"  CDR: {cdr_note}")

    out += ["", "Position vs moving averages",
            f"  {tk}: " + ma_line(be),
            f"  {tk} alignment: {be.get('alignment')} | position: {be.get('position')}"]
    if cdr:
        out.append(f"  CDR: " + ma_line(cdr, be))

    cn = be.get("close_needed_to_finish_above") or {}
    out += ["", f"Close needed {cn.get('session', 'next session')} to finish above each average"]
    for k in AVERAGES:
        lv = (cn.get("levels") or {}).get(f"SMA{k}")
        if lv is None:
            out.append(f"  {k}-day: n/a")
            continue
        cdr_txt = f" = CDR about {money(lv * ratio, 'CAD')}" if ratio else ""
        out.append(f"  {k}-day: above {money(lv)} ({pct(lv, be['last']['close']):+.1f}% vs last price){cdr_txt}")

    m, rg, rk = be.get("momentum") or {}, be.get("range") or {}, be.get("risk") or {}
    hist = m.get("macd_hist")
    out += ["", "Momentum and range (" + tk + ")",
            f"  RSI(14) {m['rsi14']:.1f}" if m.get("rsi14") is not None else "  RSI(14) n/a"]
    out[-1] += (f" | MACD histogram {hist:+.2f} ({'positive' if hist > 0 else 'negative' if hist < 0 else 'zero'})"
                if hist is not None else " | MACD histogram n/a")
    out[-1] += (f" | Bollinger %B {m['bollinger_pct_b']:.0f}%" if m.get("bollinger_pct_b") is not None else " | Bollinger %B n/a")
    out[-1] += f" | 20-day high {money(rg.get('high_20d'))}, low {money(rg.get('low_20d'))}"
    p1 = lambda v: "n/a" if v is None else f"{v:.1f}%"  # noqa: E731
    noise = (f"  Typical daily move (1-sigma): {tk} {p1(rk.get('one_sigma_move_1d_pct'))} a day, "
             f"{p1(rk.get('one_sigma_move_5d_pct'))} over 5 days")
    if cdr and (cdr.get("risk") or {}).get("one_sigma_move_1d_pct") is not None:
        noise += f" | CDR {cdr['risk']['one_sigma_move_1d_pct']:.1f}% a day (only {cdr['bars']} sessions of history)"
    out.append(noise)

    benches = [b.strip() for b in (cfg.get("benchmarks") or "SPY,QQQ").split(",") if b.strip()]
    out += ["", "Market context", "  " + " | ".join(bench_line(b, data_dir, today, bench_max_age_s) for b in benches)]

    rows = read_log(tech_dir / f"{safe(tk)}_snapshot_log.csv")
    prev_row, cur_row = previous_and_current(rows)
    prev_state = read_json(tech_dir / "facts_state.json")
    out += [""] + since_block(prev_row, cur_row, be)
    cross = crossovers_block(be, prev_state, prev_row, today)
    out += ["  " + cross[0]] + ["    " + x for x in cross[1:]]

    out += ["", "Base rate (for the closing line)", "  " + base_rate_line(be)]

    cond_state = read_json(tech_dir / "conditions_state.json")
    line, room = notification(be, cdr, cond_state)
    out += ["", f"Notification line ({len(line)} characters; if there is a material headline, append ' | <source>: <headline>' "
                f"using at most {max(room, 0)} more characters):", "  " + line]
    if cond_state and cond_state.get("checked"):
        out.append(f"  (conditions as checked at {cond_state['checked']})")

    state = {"ticker": be["ticker"], "generated_at": be["generated_at"], "last_bar_date": be["last_bar_date"],
             "partial": bool(be.get("last_bar_is_partial")), "crossovers": sorted(list(x) for x in cross_set(be))}
    return "\n".join(out), state


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--config", required=True)
    ap.add_argument("--tech-dir", required=True)
    ap.add_argument("--data-dir", default="data/yahoo")
    ap.add_argument("--snapshot-dir", default=None, help="default: the snapshots/ folder next to the config")
    a = ap.parse_args()
    a.snapshot_dir = a.snapshot_dir or str(Path(a.config).parent / "snapshots")
    cfg = json.loads(Path(a.config).read_text(encoding="utf-8"))
    text, state = make_facts(cfg, a.tech_dir, a.data_dir, a.snapshot_dir)
    print(text)
    Path(a.tech_dir, "facts_state.json").write_text(json.dumps(state, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
