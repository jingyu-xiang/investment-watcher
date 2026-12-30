#!/usr/bin/env python3
"""Run the watch for every stock in watchlist.json: each tool once, in order.

Every run ends with a snapshot for each stock and one phone message, both made by
tools/snapshot.py after this script.

For each enabled stock (config in research/<slug>/watch_config.json):
  1. technicals.py for the stock. If it fails, it is retried once; if there are no
     prices for today yet, or Yahoo left out a recent close, for a few minutes
  2. if that failed, or the US market had no session today (weekend or holiday),
     skip the rest for that stock and leave a one-line note as its snapshot (one
     a day if the market is closed). Otherwise add this run's row to the stock's
     snapshot log
  3. technicals.py for its CDR, if the config names one
  4. entry_levels.py   5. conditions.py   6. price_level.py   7. snapshot_facts.py
  8. from --odds-at on (default 15:30 New York time, or 5 minutes before it):
     next_session.py, the next-session odds against the CDR's price at that time
Each tool's output is saved to <out>/<slug>/<step>.txt, and what happened to
<out>/<slug>/run.json, which tools/snapshot.py reads. A summary with each stock's
status and the commit message for the run is printed at the end and saved to
<out>/summary.txt.

Run it once per routine run (it appends to each stock's snapshot log), from the
project root:
  python3 -I tools/run_watch.py --out /tmp/watch
Options: --only <slug> runs one stock; --allow-closed runs every step even when
the market is closed (for trying it out); --odds-at HH:MM changes when the
next-session odds are worked out.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from entry_levels import NO_CLOSE  # noqa: E402
from snapshot_facts import safe, session_kind, to_et  # noqa: E402
from technicals import append_log  # noqa: E402

TOOLS = Path(__file__).resolve().parent


def run_tool(args: list[str], out_file: Path, env: dict) -> int:
    with open(out_file, "w", encoding="utf-8") as fh:
        return subprocess.run([sys.executable, "-I", *args], stdout=fh, stderr=subprocess.STDOUT, env=env).returncode


def last_line(path: Path) -> str:
    try:
        lines = [x for x in path.read_text(encoding="utf-8").splitlines() if x.strip()]
    except OSError:
        return "no output"
    return lines[-1].strip()[:200] if lines else "no output"


def snapshot_path(snap_dir: Path, when: dt.datetime) -> Path:
    """Where a snapshot made at `when` goes: YYYY-MM-DD_HHMM.md, with _2, _3, ... if that name is taken."""
    name = f"{when:%Y-%m-%d_%H%M}"
    path, n = snap_dir / f"{name}.md", 2
    while path.exists():
        path, n = snap_dir / f"{name}_{n}.md", n + 1
    return path


def write_note(snap_dir: Path, text: str, when: dt.datetime) -> str:
    snap_dir.mkdir(parents=True, exist_ok=True)
    path = snapshot_path(snap_dir, when)
    path.write_text(text.rstrip() + "\n", encoding="utf-8")
    return path.as_posix()


WAIT_FOR_TODAY = 6  # tries, retry_wait seconds apart (3 minutes), for today's first prices after the open or a close that Yahoo left out
WAIT_IN_ALL = 8  # tries for all stocks together (4 minutes), besides one for each stock: the routine gives the whole run 10 minutes
NOT_YET = "the market is open, but Yahoo has no prices for today yet"
EARLY_MINUTES = 5  # a run scheduled at the time of the odds may start a little early


def odds_due(now: dt.datetime, odds_at: str) -> bool:
    """True near the close (15:30) and later: only then does today's price say something about the next session."""
    h, m = (int(v) for v in odds_at.split(":"))
    return now.hour * 60 + now.minute >= h * 60 + m - EARLY_MINUTES


def check_due(path: Path, today: dt.date) -> bool:
    """True if dates.json or open_matters.json hasn't been checked yet this week (from Monday)."""
    try:
        checked = dt.date.fromisoformat(json.loads(path.read_text(encoding="utf-8"))["checked"])
    except (OSError, ValueError, KeyError, TypeError):
        return True
    return checked < today - dt.timedelta(days=today.weekday())


def watch_stock(slug: str, research: Path, data_dir: str, out_root: Path, env: dict, retry_wait: float = 30,
                allow_closed: bool = False, runner=run_tool, now: dt.datetime | None = None, logger=append_log,
                odds_at: str = "15:30", waits: list[int] | None = None) -> dict:
    """Run every step for one stock and leave the outcome in <out>/<slug>/run.json."""
    now = now or to_et(dt.datetime.now().astimezone())
    res = run_steps(slug, research, data_dir, out_root, env, retry_wait, allow_closed, runner, now, logger, odds_at, waits)
    out = out_root / slug
    for leftover in ("notes.json", "message.json"):  # from an earlier run into the same folder
        (out / leftover).unlink(missing_ok=True)
    (out / "run.json").write_text(json.dumps(res, indent=1), encoding="utf-8")
    return res


def run_steps(slug: str, research: Path, data_dir: str, out_root: Path, env: dict, retry_wait: float, allow_closed: bool,
              runner, now: dt.datetime, logger, odds_at: str, waits: list[int] | None = None) -> dict:
    cfg_path = research / slug / "watch_config.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    tk, cdr = cfg["underlying"], cfg.get("cdr_yahoo_symbol")
    tech, snaps, out = research / slug / "technicals", research / slug / "snapshots", out_root / slug
    for d in (tech, snaps, out):
        d.mkdir(parents=True, exist_ok=True)
    res = {"slug": slug, "ticker": tk, "cdr": cdr, "out": out.as_posix(), "steps": {}, "note": None}

    def tool(name: str, *args: str, out_name: str) -> int:
        rc = runner([str(TOOLS / name), *args], out / f"{out_name}.txt", env)
        res["steps"][out_name] = rc
        return rc

    underlying = ("--ticker", tk, "--bench", cfg.get("benchmarks", "SPY,QQQ"), "--data-dir", data_dir,
                  "--out-dir", tech.as_posix())
    def no_data(error: str) -> dict:
        res["status"], res["error"] = "data failed", error
        missing = re.search(NO_CLOSE + r" (\d{4}-\d\d-\d\d)", error)
        res["missing_close"] = missing[1] if missing else None
        en, zh = f"the price download failed ({re.sub(r'^[A-Za-z_.]+: ', '', error)})", "股价下载失败"
        if missing:
            en, zh = missing[0], f"雅虎缺 {missing[1]} 的收盘价"
        elif error == NOT_YET:
            en, zh = error, "已经开盘，但雅虎还没有今天的股价"
        res["note"] = write_note(snaps, f"No snapshot: {en}. 没有快照：{zh}。", now)
        return res

    for attempt in range(1 + WAIT_FOR_TODAY):
        if attempt:
            if waits is not None and attempt > 1:       # every stock gets one more try, whatever the others used up
                if not waits[0]:
                    return no_data(error)
                waits[0] -= 1
            time.sleep(retry_wait)
        if tool("technicals.py", *underlying, out_name="underlying") != 0:
            error = last_line(out / "underlying.txt")
            if attempt and NO_CLOSE not in error:
                return no_data(error)
            continue
        t = json.loads((tech / f"{safe(tk)}_technicals_latest.json").read_text(encoding="utf-8"))
        session = session_kind(t, to_et(dt.datetime.fromisoformat(t["generated_at"])))
        if session not in ("waiting", "missing"):
            break
        error = NOT_YET if session == "waiting" else f"{NO_CLOSE} {t['last_trade_date']}"
    else:
        return no_data(error)
    res["session"], res["generated_at"] = session, t["generated_at"]
    if session in ("weekend", "no_session") and not allow_closed:
        res["status"] = "market closed today"
        if not any(snaps.glob(f"{now:%Y-%m-%d}_*.md")):  # one note a day is enough
            res["note"] = write_note(snaps, "Market closed today, no snapshot. 今天休市，没有快照。", now)
        return res
    # Only a run with a session goes into the log, so "since the last check" compares real checks.
    logger((tech / f"{safe(tk)}_snapshot_log.csv").as_posix(), t)

    if cdr:
        tool("technicals.py", "--ticker", cdr, "--bench", "SPY", "--data-dir", data_dir, "--out-dir", tech.as_posix(),
             out_name="cdr")
    levels = ["--ticker", tk, "--data-dir", data_dir, "--config", cfg_path.as_posix(),
              "--out", (tech / f"{safe(tk)}_entry_levels_latest.json").as_posix()]
    if cdr:
        levels += ["--cdr", cdr]
    tool("entry_levels.py", *levels, out_name="levels")
    tool("conditions.py", "--config", cfg_path.as_posix(), "--tech-dir", tech.as_posix(), out_name="conditions")
    tool("price_level.py", "--config", cfg_path.as_posix(), "--data-dir", data_dir,
         "--out", (tech / f"{safe(tk)}_price_level_latest.json").as_posix(), out_name="price_level")
    tool("snapshot_facts.py", "--config", cfg_path.as_posix(), "--tech-dir", tech.as_posix(), "--data-dir", data_dir,
         out_name="facts")
    res["dates_due"] = check_due(research / slug / "dates.json", now.date())
    res["matters_due"] = check_due(research / slug / "open_matters.json", now.date())
    if odds_due(now, odds_at):
        odds = ["--ticker", tk, "--at", odds_at, "--data-dir", data_dir, "--config", cfg_path.as_posix(), "--intraday",
                "--out", (tech / f"{safe(tk)}_next_session_latest.json").as_posix()]
        if cdr:
            odds += ["--cdr", cdr]
        tool("next_session.py", *odds, out_name="next_session")
    failed = [k for k, rc in res["steps"].items() if rc != 0]
    res["status"] = "ok" if not failed else "ok, but these steps failed: " + ", ".join(failed)
    return res


def enabled_stocks(watchlist: dict, only: str | None = None) -> list[str]:
    slugs = [s["slug"] for s in watchlist.get("stocks", []) if s.get("enabled", True)]
    if only:
        if only not in [s["slug"] for s in watchlist.get("stocks", [])]:
            raise SystemExit(f"{only} is not in the watchlist")
        slugs = [only]
    return slugs


def summary(results: list[dict], started: dt.datetime) -> str:
    lines = [f"WATCH RUN {started:%Y-%m-%d %H:%M} ET ({len(results)} stock{'s' if len(results) != 1 else ''})"]
    for r in results:
        name = f"{r['slug']} ({r['ticker']}" + (f", CDR {r['cdr']})" if r.get("cdr") else ")")
        if r["status"].startswith("ok"):
            lines.append(f"- {name}: {r['status']} | tool outputs in {r['out']}/")
        else:
            lines.append(f"- {name}: {r['status']}" + (f" ({r['error']})" if r.get("error") else "")
                         + (f" | note written to {r['note']}" if r["note"] else ""))
    for key, what in (("dates_due", "Dates to update"), ("matters_due", "Open matters to check")):
        due = [r["slug"] for r in results if r.get(key)]
        if due:
            lines.append(f"{what} this week: {', '.join(due)}")
    tickers = ", ".join(r["ticker"] for r in results)
    lines.append(f"Commit message: Watch snapshot {started:%Y-%m-%d %H:%M} ET: {tickers}")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--watchlist", default="watchlist.json")
    ap.add_argument("--research-dir", default="research")
    ap.add_argument("--data-dir", default="data/yahoo")
    ap.add_argument("--out", default="/tmp/watch")
    ap.add_argument("--only", default=None, help="run a single stock (its slug)")
    ap.add_argument("--allow-closed", action="store_true", help="run every step even when the market is closed")
    ap.add_argument("--retry-wait", type=float, default=30)
    ap.add_argument("--odds-at", default="15:30", help="work out the next-session odds in runs from this New York time on")
    a = ap.parse_args()

    env = dict(os.environ, TZ="America/Toronto")
    os.environ["TZ"] = "America/Toronto"
    if hasattr(time, "tzset"):  # not available on Windows; times are converted with zoneinfo anyway
        time.tzset()
    started = to_et(dt.datetime.now().astimezone())
    watchlist = json.loads(Path(a.watchlist).read_text(encoding="utf-8"))
    out_root = Path(a.out)
    out_root.mkdir(parents=True, exist_ok=True)
    waits = [WAIT_IN_ALL]
    results = [watch_stock(slug, Path(a.research_dir), a.data_dir, out_root, env, a.retry_wait, a.allow_closed, now=started,
                           odds_at=a.odds_at, waits=waits)
               for slug in enabled_stocks(watchlist, a.only)]
    text = summary(results, started)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    print(text)
    (out_root / "summary.txt").write_text(text + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
