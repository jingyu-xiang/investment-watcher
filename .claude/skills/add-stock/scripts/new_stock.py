#!/usr/bin/env python3
"""The repeatable part of adding a stock: can the watcher cover it, which settings fit it, and its entry-level research.

From the repository root:
  python3 -I .claude/skills/add-stock/scripts/new_stock.py check NVDA --cdr NVDA.TO
      Prints what decides whether and how to add the stock. Changes nothing.
  python3 -I .claude/skills/add-stock/scripts/new_stock.py cik CRDO 1807794
      Adds a company or a peer to tools/sec_ciks.json, after asking the SEC whether the number is right.
  python3 -I .claude/skills/add-stock/scripts/new_stock.py research <slug>
      Needs research/<slug>/watch_config.json. Runs the backtest and writes research/<slug>/entry-levels/
      (backtest_results.txt, example_output_<day>.txt, README.md). About 10 seconds.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import statistics
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[4]
sys.path.insert(0, str(ROOT / "tools"))
import price_level  # noqa: E402
import sec_facts  # noqa: E402
from entry_levels import load_chart, parse_chart, shared_ratio  # noqa: E402
from quarterly_report import total  # noqa: E402

DROPS_A_YEAR = 6          # how often BE's 10% and PANW's 5% day happen: rare enough to mean something, common enough to see


def drop_size(bars: list[dict]) -> tuple[int, dict[int, float]]:
    """The whole percentage whose one-day falls came closest to DROPS_A_YEAR a year since 2020, and how often each size came."""
    rows = [(b["date"], b["close"] / a["close"] - 1) for a, b in zip(bars, bars[1:]) if b["date"] >= "2020"]
    years = len(rows) / 252
    often = {k: sum(r <= -k / 100 for _, r in rows) / years for k in range(2, 16)}
    return min(often, key=lambda k: (abs(often[k] - DROPS_A_YEAR), -k)), often


def cash_margins(q: dict, ends: list[str]) -> list[tuple[str, float]]:
    """Free cash flow in % of revenue over the four quarters to each of the last ends, a year apart, newest first."""
    out = []
    for i in range(len(ends), 3, -4):
        if not sec_facts.consecutive(ends[max(0, i - 5):i]):      # a report is missing: what comes before it isn't a year apart
            break
        cash, spent, sales = (total(q, k, ends[i - 4:i]) for k in ("operating_cash_flow", "capex", "revenue"))
        if None not in (cash, spent, sales):
            out.append((ends[i - 1], 100 * (cash - spent) / sales))
    return out[:5]


def add_cik(ticker: str, cik: int) -> str:
    """Put a company number into tools/sec_ciks.json, once the SEC says that it belongs to the ticker."""
    data = sec_facts._get(f"https://data.sec.gov/submissions/CIK{cik:010d}.json")
    if ticker not in data["tickers"]:
        raise SystemExit(f"{cik} is {data['name']} ({', '.join(data['tickers']) or 'no ticker'}), not {ticker}")
    known = json.loads(sec_facts.CIK_FILE.read_text(encoding="utf-8"))
    known[ticker] = cik
    sec_facts.CIK_FILE.write_text(json.dumps(dict(sorted(known.items())), indent=2) + "\n", encoding="utf-8", newline="\n")
    return f"{ticker} is {data['name']}, SEC number {cik}: added to tools/sec_ciks.json"


def newer_results(ticker: str, filed: str) -> str | None:
    """The day of a results press release (8-K, item 2.02) that is newer than the last 10-Q or 10-K."""
    recent = sec_facts._get(f"https://data.sec.gov/submissions/CIK{sec_facts.cik_for(ticker):010d}.json")["filings"]["recent"]
    days = [d for form, d, items in zip(recent["form"], recent["filingDate"], recent["items"]) if form == "8-K" and "2.02" in items and d > filed]
    return max(days, default=None)


def check(ticker: str, cdr: str | None) -> list[str]:
    out, stop = [], []
    payload = load_chart(ticker, None)
    meta, bars = parse_chart(payload)
    closes = [b["close"] for b in bars]
    out.append(f"{ticker}: {meta.get('longName')}, US${closes[-1]:,.2f} on {bars[-1]['date']}, prices since {bars[0]['date']}")
    if meta.get("currency") != "USD":
        stop.append("it isn't quoted in US$; the watcher compares US$ prices with US$ sales")
    year = closes[-253:]
    moves = [b / a - 1 for a, b in zip(year, year[1:])]
    k, often = drop_size(bars)
    out.append(f"Typical daily move {100 * statistics.stdev(moves):.1f}%. One-day drop to watch: {k}% ({often[k]:.1f} a year since 2020; "
               + ", ".join(f"{n}%: {often[n]:.1f}" for n in (k - 1, k + 1) if n in often) + ")")
    try:
        facts = sec_facts.fetch_company_facts(ticker)
        q = sec_facts.quarterly(facts)
        ends = sec_facts.quarter_ends(q)
        filing = sec_facts.fetch_latest_report(ticker)
        out.append(f"SEC: {len(ends)} quarters to {ends[-1]}; newest report {filing['form']} filed {filing['filed']}: {filing['url']}")
        newer = newer_results(ticker, filing["filed"])
        if newer:
            out.append(f"  NEWER RESULTS: the company published results on {newer}, but not the report on them yet. The snapshots and the quarterly report "
                       f"would show the quarter to {ends[-1]}. Tell the owner, and offer to wait for the report.")
        r = price_level.build(ticker, bars, price_level.splits_from(payload), {"filings": price_level.filings_from(facts)})
        out.append(f"Verdict: {r['band'] or 'none, ' + r['problem']}; price-to-sales {'n/a' if r['ps'] is None else format(r['ps'], '.1f')}, dearer than on "
                   + " / ".join("n/a" if v is None else f"{100 * v:.0f}%" for v in r["pct"].values()) + " of days in 1 / 2 / 3 years")
        now = {k: next((q[k][e] for e in ends[:-3:-1] if q[k].get(e)), None) for k in ("cover_shares", "diluted_shares")}       # a 10-K has no fourth-quarter average
        if now["cover_shares"] and now["diluted_shares"] and now["cover_shares"] > 1.05 * now["diluted_shares"]:
            out.append(f"  SHARES: the report's first page counts {now['cover_shares'] / 1e6:,.0f}M, the diluted average is {now['diluted_shares'] / 1e6:,.0f}M. Find out which shares are on the first "
                       "page only. If nobody has earned them yet, set \"share_count\": \"diluted\" in fundamentals; if the company has just sold or issued them, don't.")
        filled = sum(v is not None for v in price_level.ps_series(bars[-756:], price_level.filings_from(facts), price_level.splits_from(payload)))
        if filled < min(756, len(bars)):
            out.append(f"  Note: only {filled} of the last {min(756, len(bars))} days have a price-to-sales value. The comparison with 3 years, or even 2, rests on fewer days than it says.")
        if r["band"] is None:
            stop.append("there is no verdict yet: it needs four quarters of reports and then 200 days of prices")
        out.append("Free cash flow in % of revenue, four quarters to: " + (", ".join(f"{e} {v:.0f}%" for e, v in cash_margins(q, ends)) or "n/a"))
    except Exception as exc:
        stop.append(f"the SEC's figures can't be used: {exc}")
    if cdr:
        try:
            cmeta, cbars = parse_chart(load_chart(cdr, None))
            ratio = shared_ratio({b["date"]: b["close"] for b in bars}, {b["date"]: b["close"] for b in cbars})
            traded = statistics.median(b["volume"] for b in cbars[-20:])
            out.append(f"{cdr}: {cmeta.get('longName')} on {cmeta.get('fullExchangeName')}, C${cbars[-1]['close']:,.2f} on {cbars[-1]['date']}, "
                       f"on Yahoo since {cbars[0]['date']}, {ratio:.5f} of the stock's price, {traded:,.0f} traded on a typical day")
            if traded < 1000:
                out.append(f"  Note: {cdr} hardly trades, so its last price can be old.")
        except Exception as exc:
            stop.append(f"the CDR {cdr} can't be downloaded: {exc}")
    else:
        out.append("No CDR given: the snapshots will show US$ prices only.")
    stocks = [s for s in json.loads((ROOT / "watchlist.json").read_text(encoding="utf-8"))["stocks"] if s.get("enabled", True)]
    out.append(f"The watchlist has {len(stocks)} stock{'s' if len(stocks) != 1 else ''} now. The phone message has 200 characters for all of them; it drops the news first. The ranks are in the e-mail.")
    return out + ([""] + [f"PROBLEM: {s}" for s in stop] if stop else ["", "Wait for the owner: see NEWER RESULTS." if any("NEWER RESULTS" in x for x in out) else "Nothing speaks against adding it."])


# ------------------------------------------------------------ research

RULES = [("Buy equal amounts every day (DCA)", "DCA:"), ("Limit 0.5 typical moves below", "limit: close - 0.5 sigma"),
         ("Limit 1 typical move below", "limit: close - 1 sigma"), ("Limit 1.5 typical moves below", "limit: close - 1.5 sigma"),
         ("Limit 2 typical moves below", "limit: close - 2 sigma"), ("Limit 10% below (fixed)", "limit: close - 10%"),
         ("Limit at the 20-day low", "limit: 20-day low"), ("Re-set daily: 1 move below the previous close", "re-set daily: prev close - 1 sigma"),
         ("Re-set daily: 1.5 moves below the previous close", "re-set daily: prev close - 1.5 sigma"), ("Signal: RSI(14) closes below 30", "signal: RSI"),
         ("Signal: a one-day drop of {drop:g}% or more", "signal: one-day drop"), ("Hindsight: the lowest close in the window", "hindsight:")]
ROW = re.compile(r"^(.+?)\s*\|\s*([+-][\d.]+)\s*\[.*?\]\s*([+-][\d.]+)\s+(\d+)%\s+(\d+)%")


def table(text: str, window: int = 20) -> dict[str, tuple[float, float, int, int]]:
    """{rule: (mean, median, cheaper, filled)} of one window in the backtest's output."""
    part = text.split(f"Window: {window} sessions.")[1].split("\nWindow:")[0]
    return {m[1].strip(): (float(m[2]), float(m[3]), int(m[4]), int(m[5])) for m in map(ROW.match, part.splitlines()) if m}


def readme(cfg: dict, text: str, day: str, levels: str) -> str:
    tk, rows = cfg["underlying"], table(text)
    drop = -next(c["value"] for c in cfg["conditions"] if c["type"] == "day_change_at_or_below")
    rules = {r: v for r, v in rows.items() if not r.startswith(("buy at today", "hindsight"))}
    lower = [r for r, v in rules.items() if v[0] < 0]
    first, last = re.search(r"sessions (\S+) to (\S+)\.", text).groups()
    ret = re.search(r"20-session return: mean ([+-][\d.]+%), median ([+-][\d.]+%), up in (\d+%)", text)
    starts = re.search(r"Window: 20 sessions\..*?\nStart days (\S+) to (\S+);", text, re.S)
    mostly_up = float(ret[1][:-1]) > 0 and int(ret[3][:-1]) > 50
    fills = re.findall(r"^k=([\d.]+) \(now ([\d.]+%) below\): reached within \d+% / (\d+%) / \d+% \| model (\d+%) \| before (\d+%), from (\d+%)", text, re.M)
    met = re.search(r"How often each condition was met.*", text, re.S)[0].splitlines()
    out = [f"# Entry levels for {tk}: what the data supports", "",
           f"Worked out on {day} from {tk}'s daily prices, {first} to {last}, with the same tools and method as the other stocks.",
           "The method is explained in [`../../bloom-energy/entry-levels/README.md`](../../bloom-energy/entry-levels/README.md).",
           f"Full numbers: [`backtest_results.txt`](backtest_results.txt). The levels of that day: [`{levels}`]({levels}).", "",
           f"This is information about how prices have behaved, not advice. Nothing here says whether to buy {tk}.", "", "## Short answer", "",
           (f"- **No rule for waiting lowered the average cost.** Over 20 sessions, waiting for a lower price, and buying at the market if it never came, "
            f"cost {min(v[0] for v in rules.values()):.1f}% to {max(v[0] for v in rules.values()):.1f}% more on average than buying at once, for all {len(rules)} rules."
            if not lower else
            f"- **{len(lower)} of {len(rules)} rules for waiting had a lower average cost than buying at once** ({', '.join(lower)}). Before you rely on it, look at the "
            "interval in the full numbers, and at whether it held both before and from 2020: with this many rules, one can look good by chance."),
           f"- {tk}'s 20-session return averaged {ret[1]} (median {ret[2]}), and it was up in {ret[3]} of cases." + (" A stock that mostly rises punishes waiting." if mostly_up else ""),
           f"- How often a level got reached differed by at most {max(abs(int(b[:-1]) - int(a[:-1])) for *_, b, a in fills)} points between the years before 2020 and those from 2020 on (second table).", "",
           f"## Main results (20-session window, start days {starts[1]} to {starts[2]})", "",
           "| Rule | Avg cost vs buying now | Median | Cheaper in | Filled |", "|---|---|---|---|---|"]
    for name, start in RULES:
        v = next((v for r, v in rows.items() if r.startswith(start)), None)
        if v:
            out.append(f"| {name.format(drop=drop)} | {v[0]:+.1f}% | {v[1]:+.1f}% | {v[2]}% | {'-' if start == 'hindsight:' else f'{v[3]}%'} |")
    out += ["", "## How often a level gets reached", "",
            "A limit placed `k` typical daily moves below the close, share of cases it traded within 20 sessions:", "",
            "| k | Depth on that day | Reached (actual) | Random-walk model | Start days before 2020 | From 2020 |", "|---|---|---|---|---|---|"]
    out += [f"| {' | '.join(f)} |" for f in fills]
    out += ["", f"## The conditions, on {tk}'s history", "", met[0].rstrip(":") + ":", ""] + [x for x in met[1:] if x.startswith("- ")]
    out += ["", "## Limits of this analysis", "",
            "- A different future mix of rises and falls would change the averages.",
            "- Yahoo's prices are adjusted for splits, not for dividends.",
            "- Costs, taxes, currency and interest on waiting cash are ignored, and a limit is assumed to fill whenever the day's low touches it.", "",
            "## Reproduce", "", "```bash", f"python3 -I .claude/skills/add-stock/scripts/new_stock.py research {cfg['slug']}", "```"]
    return "\n".join(out) + "\n"


def foreign_tickers(cfg: dict) -> list[str]:
    """What a config copied from another stock still has of it."""
    tk, cdr = cfg["underlying"], cfg.get("cdr_yahoo_symbol")
    out = [f"{c['id']}: {key} {c[key]}" for c in cfg["conditions"] for key, right in (("ticker", tk), ("cdr_ticker", cdr)) if key in c and c[key] != right]
    out += [f"{c['id']}: {key} \"{c[key]}\" without {abs(c['value']):g}" for c in cfg["conditions"] for key in ("short", "short_zh")
            if "value" in c and key in c and f"{abs(c['value']):g}" not in re.findall(r"[\d.]+", c[key])]
    return out + [f"{c['id']}: label \"{c['label']}\"" for c in cfg["conditions"] if not c["label"].startswith(f"{tk} ")]


def research(slug: str) -> list[str]:
    folder = ROOT / "research" / slug
    path = folder / "watch_config.json"
    cfg = json.loads(path.read_text(encoding="utf-8"))
    target, tk, cdr = folder / "entry-levels", cfg["underlying"], cfg.get("cdr_yahoo_symbol")
    wrong = foreign_tickers(cfg)
    if wrong:
        raise SystemExit(f"{path}: these don't fit underlying {tk}, cdr_yahoo_symbol {cdr} or the condition's value. One of the two sides is left from another stock: {', '.join(wrong)}")
    if cdr:
        names = [parse_chart(load_chart(t, None))[0].get("longName") or "" for t in (tk, cdr)]
        if names[0].split()[:1] != names[1].split()[:1]:
            raise SystemExit(f"{path}: cdr_yahoo_symbol {cdr} is {names[1]}, but {tk} is {names[0]}")
    target.mkdir(exist_ok=True)

    def run(*args: str) -> str:
        r = subprocess.run([sys.executable, "-I", *args], cwd=ROOT, capture_output=True, encoding="utf-8")
        if r.returncode:
            raise SystemExit(f"{args[0]} failed: {r.stderr[-600:]}")
        return r.stdout
    config = path.relative_to(ROOT).as_posix()
    text = run("tools/entry_backtest.py", "--ticker", tk, "--data-dir", "data/yahoo", "--windows", "10,20,60", "--split", "2020-01-01", "--calibration", "--config", config)
    day = re.search(r"sessions \S+ to (\S+)\.", text)[1]
    levels = run("tools/entry_levels.py", "--ticker", tk, "--data-dir", "data/yahoo", "--config", config, *(["--cdr", cdr] if cdr else []))
    files = {"backtest_results.txt": text, f"example_output_{day}.txt": levels,
             "README.md": readme({**cfg, "slug": slug}, text, dt.date.today().isoformat(), f"example_output_{day}.txt")}
    for name, content in files.items():
        (target / name).write_text(content.rstrip() + "\n", encoding="utf-8", newline="\n")
    return [f"wrote {(target / n).relative_to(ROOT).as_posix()}" for n in files]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="what", required=True)
    c = sub.add_parser("check")
    c.add_argument("ticker")
    c.add_argument("--cdr", default=None, help="Yahoo symbol of the CDR, such as NVDA.TO")
    n = sub.add_parser("cik")
    n.add_argument("ticker")
    n.add_argument("number", type=int)
    r = sub.add_parser("research")
    r.add_argument("slug")
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print("\n".join(check(a.ticker.upper(), a.cdr) if a.what == "check" else [add_cik(a.ticker.upper(), a.number)] if a.what == "cik" else research(a.slug)))


if __name__ == "__main__":
    main()
