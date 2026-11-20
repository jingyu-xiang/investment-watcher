#!/usr/bin/env python3
"""Keep only the newest snapshots in each stock's snapshots folder, deleting the oldest first.

A snapshot is a file research/<stock>/snapshots/YYYY-MM-DD_HHMM.md (a second one in the same
minute gets _2, _3, ...). Its age comes from that name, so the order is the same in every
checkout; file dates are not used. Other files in the folder are never counted or deleted.
Every research/<stock>/snapshots folder is covered, whether or not the stock is enabled.

How many to keep is "snapshots_to_keep" in watchlist.json (30 if it is missing). The GitHub
Action .github/workflows/prune-snapshots.yml runs this after each push that adds snapshots and
commits the deletions, so deleted snapshots stay in the git history.

From the project root:
  python3 -I tools/prune_snapshots.py --dry-run   # list what it would delete, delete nothing
  python3 -I tools/prune_snapshots.py             # delete them
  python3 -I tools/prune_snapshots.py --keep 40   # use another limit this time
The first line printed is a commit title, then a blank line, then one line per stock.
"""
from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

DEFAULT_KEEP = 30
SNAPSHOT_NAME = re.compile(r"(\d{4}-\d{2}-\d{2})_(\d{4})(?:_(\d+))?\.md")


def snapshot_key(name: str) -> tuple[str, str, int] | None:
    """Sort key (date, time, number within the minute) of a snapshot file name; None for other files."""
    m = SNAPSHOT_NAME.fullmatch(name)
    return (m[1], m[2], int(m[3] or 1)) if m else None


def oldest_beyond(names, keep: int) -> list[str]:
    """The snapshot names to delete so that only the newest `keep` remain, oldest first."""
    snaps = sorted((n for n in names if snapshot_key(n)), key=snapshot_key)
    return snaps[:max(len(snaps) - keep, 0)]


def keep_setting(watchlist: Path) -> int:
    """snapshots_to_keep from watchlist.json, or DEFAULT_KEEP if the file or the key is missing."""
    try:
        data = json.loads(watchlist.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return DEFAULT_KEEP
    return int(data.get("snapshots_to_keep", DEFAULT_KEEP))


def prune(research: Path, keep: int, dry_run: bool = False) -> list[dict]:
    """Delete the oldest snapshots beyond `keep` in every research/<stock>/snapshots folder."""
    if keep < 1:
        raise ValueError(f"snapshots_to_keep must be 1 or more, got {keep}")
    report = []
    for folder in sorted(p for p in research.glob("*/snapshots") if p.is_dir()):
        names = [p.name for p in folder.iterdir() if p.is_file()]
        doomed = oldest_beyond(names, keep)
        if not dry_run:
            for name in doomed:
                (folder / name).unlink()
        report.append({"stock": folder.parent.name, "count": sum(1 for n in names if snapshot_key(n)),
                       "deleted": doomed})
    return report


def summary(report: list[dict], keep: int, dry_run: bool = False) -> str:
    lines = [f"Prune old snapshots: keep the newest {keep} per stock", ""]
    for r in report:
        if r["deleted"]:
            verb = "would delete" if dry_run else "deleted"
            lines.append(f"- {r['stock']}: {r['count']} snapshots, {verb} the oldest {len(r['deleted'])}: "
                         + ", ".join(r["deleted"]))
        else:
            lines.append(f"- {r['stock']}: {r['count']} snapshots, nothing to delete")
    if not report:
        lines.append("- no research/<stock>/snapshots folders found")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--research-dir", default="research")
    ap.add_argument("--watchlist", default="watchlist.json")
    ap.add_argument("--keep", type=int, default=None, help="how many to keep (default: snapshots_to_keep in watchlist.json)")
    ap.add_argument("--dry-run", action="store_true", help="only list what would be deleted")
    a = ap.parse_args(argv)
    keep = a.keep if a.keep is not None else keep_setting(Path(a.watchlist))
    try:
        report = prune(Path(a.research_dir), keep, a.dry_run)
    except ValueError as e:
        raise SystemExit(str(e))
    print(summary(report, keep, a.dry_run))


if __name__ == "__main__":
    main()
