#!/usr/bin/env python3
"""Run the watch for every stock in watchlist.json: each tool once, in order.

For each enabled stock (config in research/<slug>/watch_config.json):
  1. technicals.py for the stock (retried once if it fails)
  2. if the US market had no session today (weekend or holiday), write a
     one-line note as the stock's snapshot and skip the rest for that stock;
     otherwise add this check's row to the stock's snapshot log
  3. technicals.py for its CDR, if the config names one
  4. entry_levels.py   5. conditions.py   6. snapshot_facts.py
  7. in the run at --odds-at (default 15:30 New York time; any run from 5 minutes
     before it): next_session.py, the next-session odds against the CDR's price
     at that time
Each tool's output is saved to <out>/<slug>/<step>.txt. A summary with each
stock's status, the snapshot file to write and the commit message for the run
is printed at the end and saved to <out>/summary.txt.

Run it once per routine run (it appends to each stock's snapshot log), from the
project root:
  python3 -I tools/run_watch.py --out /tmp/watch
Options: --only <slug> runs one stock; --allow-closed runs every step even when
the market is closed (for trying it out on a weekend); --odds-at HH:MM changes
the time for the next-session odds (an empty value turns them off).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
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


def write_note(snap_dir: Path, text: str, when: dt.datetime) -> str:
    snap_dir.mkdir(parents=True, exist_ok=True)
    name = f"{when:%Y-%m-%d_%H%M}"
    path, n = snap_dir / f"{name}.md", 2
    while path.exists():
        path, n = snap_dir / f"{name}_{n}.md", n + 1
    path.write_text(text.rstrip() + "\n", encoding="utf-8")
    return path.as_posix()


ODDS_EARLY_MINUTES = 5  # a run scheduled at the odds time may start a little early


def odds_due(now: dt.datetime, odds_at: str | None) -> bool:
    """True for the run at the next-session odds time (e.g. 15:30) or any later run that day."""
    if not odds_at:
        return False
    h, m = (int(v) for v in odds_at.split(":"))
    return now.hour * 60 + now.minute >= h * 60 + m - ODDS_EARLY_MINUTES


def watch_stock(slug: str, research: Path, data_dir: str, out_root: Path, env: dict, retry_wait: float = 30,
                allow_closed: bool = False, runner=run_tool, now: dt.datetime | None = None, logger=append_log,
                odds_at: str | None = "15:30") -> dict:
    cfg_path = research / slug / "watch_config.json"
    cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    tk, cdr = cfg["underlying"], cfg.get("cdr_yahoo_symbol")
    tech, snaps, out = research / slug / "technicals", research / slug / "snapshots", out_root / slug
    for d in (tech, snaps, out):
        d.mkdir(parents=True, exist_ok=True)
    now = now or to_et(dt.datetime.now().astimezone())
    res = {"slug": slug, "ticker": tk, "cdr": cdr, "out": out.as_posix(), "steps": {}, "snapshot": None}

    def tool(name: str, *args: str, out_name: str) -> int:
        rc = runner([str(TOOLS / name), *args], out / f"{out_name}.txt", env)
        res["steps"][out_name] = rc
        return rc

    underlying = ("--ticker", tk, "--bench", cfg.get("benchmarks", "SPY,QQQ"), "--data-dir", data_dir,
                  "--out-dir", tech.as_posix())
    if tool("technicals.py", *underlying, out_name="underlying") != 0:
        time.sleep(retry_wait)
        if tool("technicals.py", *underlying, out_name="underlying") != 0:
            res["status"] = "data failed"
            res["snapshot"] = write_note(snaps, f"Data source failed for {tk}: {last_line(out / 'underlying.txt')}", now)
            return res

    t = json.loads((tech / f"{safe(tk)}_technicals_latest.json").read_text(encoding="utf-8"))
    kind = session_kind(t, to_et(dt.datetime.fromisoformat(t["generated_at"])))
    res["session"] = kind
    if kind in ("weekend", "no_session") and not allow_closed:
        res["status"] = "market closed today"
        res["snapshot"] = write_note(snaps, "Market closed today, no snapshot.", now)
        return res
    # Only a check with a session goes into the log, so "since the last check" compares real checks.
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
    if tool("snapshot_facts.py", "--config", cfg_path.as_posix(), "--tech-dir", tech.as_posix(), "--data-dir", data_dir,
            "--snapshot-dir", snaps.as_posix(), out_name="facts") == 0:
        for line in (out / "facts.txt").read_text(encoding="utf-8").splitlines():
            if line.startswith("Snapshot file: "):
                res["snapshot"] = line[len("Snapshot file: "):].strip()
    if odds_due(now, odds_at):
        odds = ["--ticker", tk, "--at", odds_at, "--data-dir", data_dir, "--config", cfg_path.as_posix(), "--intraday",
                "--out", (tech / f"{safe(tk)}_next_session_latest.json").as_posix()]
        if cdr:
            odds += ["--cdr", cdr]
        tool("next_session.py", *odds, out_name="next_session")
        res["odds"] = True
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
            odds = " | next-session odds included (next_session.txt)" if r.get("odds") else ""
            lines.append(f"- {name}: {r['status']} | write the snapshot to {r['snapshot'] or 'n/a (facts step failed)'} "
                         f"| tool outputs in {r['out']}/{odds}")
        else:
            lines.append(f"- {name}: {r['status']} | note already written to {r['snapshot']}")
    tickers = ", ".join(r["ticker"] for r in results)
    lines.append(f"Commit message: Watch check {started:%Y-%m-%d %H:%M} ET: {tickers}")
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
    ap.add_argument("--odds-at", default="15:30", help="add next-session odds in runs from this New York time (empty: never)")
    a = ap.parse_args()

    env = dict(os.environ, TZ="America/Toronto")
    os.environ["TZ"] = "America/Toronto"
    if hasattr(time, "tzset"):  # not available on Windows; times are converted with zoneinfo anyway
        time.tzset()
    started = to_et(dt.datetime.now().astimezone())
    watchlist = json.loads(Path(a.watchlist).read_text(encoding="utf-8"))
    out_root = Path(a.out)
    out_root.mkdir(parents=True, exist_ok=True)
    results = [watch_stock(slug, Path(a.research_dir), a.data_dir, out_root, env, a.retry_wait, a.allow_closed, now=started,
                           odds_at=a.odds_at or None)
               for slug in enabled_stocks(watchlist, a.only)]
    text = summary(results, started)
    print(text)
    (out_root / "summary.txt").write_text(text + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
