#!/usr/bin/env python3
"""Check the user's own watch conditions against the latest technical snapshots.

Reads the "conditions" list in watch_config.json and the *_technicals_latest.json
files written by tools/technicals.py (run that first for every ticker used).
Prints each condition as MET / NOT MET with the numbers behind it, notes what
changed since the previous run, and saves the new state.

Conditions are the user's own rules. This script reports whether they are true;
it does not judge whether acting on them is a good idea.

Run from the project root:
  python -I tools/conditions.py --config research/bloom-energy/watch_config.json --tech-dir research/bloom-energy/technicals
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
from entry_levels import shared_ratio  # noqa: E402


def tech_file(tech_dir: Path, ticker: str) -> Path:
    safe = ticker.replace("^", "_").replace("/", "_").replace(".", "_")
    return tech_dir / f"{safe}_technicals_latest.json"


def money(v: float, cur: str) -> str:
    return f"{'C$' if cur == 'CAD' else 'US$'}{v:,.2f}"


def sigma_1y(closes: list) -> float | None:
    """Sample st.dev. of the last 252 simple daily returns (as tools/technicals.py
    and tools/entry_levels.py compute the 1-sigma daily move)."""
    if len(closes) < 253:
        return None
    window = closes[-253:]
    rets = [window[i] / window[i - 1] - 1 for i in range(1, len(window))]
    return statistics.stdev(rets)


def fill_k(text: str, cond: dict) -> str:
    """Labels may contain {k}; it is filled from the condition's k so the text follows the config."""
    return text.replace("{k}", f"{float(cond['k']):g}") if "k" in cond else text


def label(cond: dict) -> str:
    return fill_k(cond["label"], cond)


def short_label(cond: dict) -> str:
    """Short name for the push notification ("short" in the config, else the label)."""
    return fill_k(cond.get("short") or cond["label"], cond)


def short_label_zh(cond: dict) -> str:
    """The same in Chinese ("short_zh" in the config)."""
    return fill_k(cond.get("short_zh") or cond.get("short") or cond["label"], cond)


def evaluate(cond: dict, t: dict, others: dict | None = None) -> dict:
    rows = t["chart"]
    partial = bool(t.get("last_bar_is_partial"))
    live = rows[-1]
    done = rows[-2] if partial else rows[-1]          # last completed session
    before = rows[-3] if partial else rows[-2]        # the session before it
    cur = t.get("currency") or "USD"
    kind = cond["type"]
    out = {"id": cond["id"], "label": label(cond), "short": short_label(cond), "short_zh": short_label_zh(cond),
           # The number that decided it and the session it is from, for the report and the phone message. During the
           # session most rules still look at the day before, so an alert without its date would read as today's news.
           "value": None, "session": done["d"], "live": False}

    if kind == "rsi_below":
        v = done.get("r")
        out["met"] = v is not None and v < cond["value"]
        out["value"] = f"{v:.1f}" if v is not None else None
        out["detail"] = f"last close RSI {v:.1f}" if v is not None else "RSI not available yet"
        if partial and live.get("r") is not None:
            out["detail"] += f" | live {live['r']:.1f} ({'below' if live['r'] < cond['value'] else 'not below'} {cond['value']} if it closed now)"

    elif kind == "day_change_at_or_below":
        chg = (done["c"] / before["c"] - 1) * 100
        out["met"] = chg <= cond["value"]
        out["value"] = f"{chg:+.1f}%"
        out["detail"] = f"last completed session ({done['d']}) {chg:+.1f}%"
        if partial:
            out["detail"] += f" | today so far {(live['c'] / done['c'] - 1) * 100:+.1f}%"

    elif kind == "close_above_sma":
        k = f"s{cond['sma']}"
        if done.get(k) is None:
            out["met"] = False
            out["detail"] = f"{cond['sma']}-day average not available yet"
        else:
            out["met"] = done["c"] > done[k]
            out["value"] = money(done["c"], cur)
            out["detail"] = (f"last close {money(done['c'], cur)} vs {cond['sma']}-day avg {money(done[k], cur)} "
                             f"({(done['c'] / done[k] - 1) * 100:+.1f}%)")
            need = (t.get("close_needed_to_finish_above") or {}).get("levels", {}).get(f"SMA{cond['sma']}")
            if need:
                when = "today" if partial else "next session"
                out["detail"] += f" | needs a close above {money(need, cur)} {when}"
                if partial:
                    out["detail"] += f"; live {money(live['c'], cur)}"

    elif kind == "close_crosses_above_sma":
        # Met only for the session that closed above its average after the one before closed at or below its own
        # (the same rule as crossed_above() in tools/entry_backtest.py).
        k, n = f"s{cond['sma']}", cond["sma"]
        if done.get(k) is None or before.get(k) is None:
            out["met"] = False
            out["detail"] = f"{n}-day average not available yet"
        else:
            above, was_above = done["c"] > done[k], before["c"] > before[k]
            out["met"] = above and not was_above
            out["value"] = money(done["c"], cur)
            out["detail"] = (f"{done['d']} closed {'above' if above else 'at or below'} its {n}-day avg "
                             f"({money(done['c'], cur)} vs {money(done[k], cur)}), {before['d']} closed "
                             f"{'above' if was_above else 'at or below'} ({money(before['c'], cur)} vs {money(before[k], cur)})")
            need = (t.get("close_needed_to_finish_above") or {}).get("levels", {}).get(f"SMA{n}")
            if above:
                out["detail"] += " | can be met again after a close at or below the average"
            elif need:
                out["detail"] += f" | met by a close above {money(need, cur)} {'today' if partial else 'next session'}"
                if partial:
                    out["detail"] += f"; live {money(live['c'], cur)}"

    elif kind == "price_at_or_below":
        latest = live if partial else done
        out["session"], out["live"] = latest["d"], partial
        out["met"] = latest["l"] <= cond["value"]
        out["value"] = money(latest["l"], cur)
        span = "today's low so far" if partial else f"low on {latest['d']}"
        out["detail"] = (f"{span} {money(latest['l'], cur)}, last price {money(latest['c'], cur)} "
                         f"(level {money(cond['value'], cur)}, {(latest['c'] / cond['value'] - 1) * 100:+.1f}% away)")

    elif kind == "dip_below_prev_close":
        # Met when the session trades at or below: previous close x (1 - k x 1-sigma daily move).
        # The session judged is today's (partial) bar while the market is open, else the last completed one.
        k = float(cond["k"])
        closes = [r["c"] for r in rows]
        sess = rows[-1]
        out["session"], out["live"] = sess["d"], partial
        sig = sigma_1y(closes[:-1])                  # volatility known at the previous close
        if sig is None:
            out["met"] = False
            out["detail"] = "needs 253 sessions in the snapshot chart (run technicals.py with --chart-bars 260 or more)"
            return out
        prev = rows[-2]["c"]
        level = prev * (1 - k * sig)
        out["met"] = sess["l"] <= level
        out["value"] = money(sess["l"], cur)
        span = "today's low so far" if partial else f"low on {sess['d']}"
        cdr_t = (others or {}).get(cond.get("cdr_ticker")) if cond.get("cdr_ticker") else None
        ratio = shared_ratio({x["d"]: x["c"] for x in rows}, {x["d"]: x["c"] for x in cdr_t["chart"]}) if cdr_t and cdr_t.get("chart") else None
        cdr_txt = lambda v: f" (CDR about C${v * ratio:,.2f})" if ratio else ""
        out["detail"] = (f"{span} {money(sess['l'], cur)} vs dip level {money(level, cur)}{cdr_txt(level)} = previous close "
                         f"{money(prev, cur)} - {k:g} x {sig * 100:.1f}% ({(sess['l'] / level - 1) * 100:+.1f}% away)")
        if not partial:
            nxt_sig = sigma_1y(closes)
            if nxt_sig is not None:
                nxt = sess["c"] * (1 - k * nxt_sig)
                out["detail"] += f" | next session's level {money(nxt, cur)}{cdr_txt(nxt)}"
    else:
        out["met"] = False
        out["detail"] = f"unknown condition type '{kind}'"
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", required=True)
    ap.add_argument("--tech-dir", required=True)
    args = ap.parse_args()
    cfg = json.loads(Path(args.config).read_text(encoding="utf-8"))
    tech_dir = Path(args.tech_dir)
    state_path = tech_dir / "conditions_state.json"
    prev = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}

    cache, results = {}, []

    def load(tk):
        if tk not in cache:
            f = tech_file(tech_dir, tk)
            cache[tk] = json.loads(f.read_text(encoding="utf-8")) if f.exists() else None
        return cache[tk]

    for cond in cfg.get("conditions", []):
        tk = cond["ticker"]
        if cond.get("cdr_ticker"):
            load(cond["cdr_ticker"])
        if load(tk) is None:
            results.append({"id": cond["id"], "label": label(cond), "short": short_label(cond),
                            "short_zh": short_label_zh(cond), "value": None, "session": None, "live": False, "met": False,
                            "detail": f"no snapshot for {tk}; run tools/technicals.py --ticker {tk} first"})
        else:
            results.append(evaluate(cond, cache[tk], cache))

    # Most rules look at the last completed close. While the market is open, also say what today's price would mean if it
    # were the close, so that a fall today isn't hidden behind yesterday's figures.
    for c, res in zip(cfg.get("conditions", []), results):
        t = cache.get(c["ticker"])
        res["if_closed_now"] = evaluate(c, dict(t, last_bar_is_partial=False), cache)["met"] if t and t.get("last_bar_is_partial") else res["met"]

    any_t = next((t for t in cache.values() if t), None)
    status = "market open, today's bar is partial" if any_t and any_t.get("last_bar_is_partial") else "market closed, using the last completed session"
    now = dt.datetime.now().astimezone().strftime("%Y-%m-%d %H:%M %Z")
    met = [r for r in results if r["met"]]
    print(f"Your conditions - checked {now} ({status}): {len(met)} of {len(results)} met")
    for r in results:
        flag = "MET    " if r["met"] else "NOT MET"
        changed = ""
        if r["id"] in prev.get("met", {}) and prev["met"][r["id"]] != r["met"]:
            changed = "  <- CHANGED since last check"
        print(f"  [{flag}] {r['label']}: {r['detail']}{changed}")
    flipped = [r for r in results if r["id"] in prev.get("met", {}) and prev["met"][r["id"]] != r["met"]]
    flips = [r["label"] for r in flipped]
    print("Changed since last check: " + (", ".join(flips) if flips else ("none" if prev else "first run, nothing to compare")))
    print(f"Short line: conditions {len(met)}/{len(results)} met" + (f" ({'; '.join(r['label'] for r in met)})" if met else ""))
    state = {"checked": now, "met": {r["id"]: r["met"] for r in results},
             "met_count": len(met), "total": len(results),
             "names": {r["id"]: {k: r[k] for k in ("short", "short_zh", "value", "session", "live", "if_closed_now")} for r in results},
             "changed": [{"id": r["id"], "label": r["label"], "short": r["short"], "met": r["met"]} for r in flipped]}
    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
