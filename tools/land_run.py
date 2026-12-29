#!/usr/bin/env python3
"""Adds a routine run to main when it was pushed to a side branch instead.

The routine should push to main (ROUTINE_PROMPT.md, "Save"). But a cloud session
starts on a branch of its own, claude/affectionate-goodall-<random letters>, and is
told to push there, so the AI model has sometimes done that. Then main never got the
run, and the next run couldn't compare with it. The GitHub Action
.github/workflows/land-routine-runs.yml calls this script for every push to such a
branch, so the result no longer depends on what the model decides:

- The run is already on main: nothing to do.
- It only changes files under research/: its commits are put on top of main and pushed.
- It changes anything else, or conflicts with main: nothing is pushed and the script
  fails, so the Action shows up as failed and a person can look.

The branch is left alone. Standard library only. It changes the checkout it runs in,
so it is meant for the Action, not for a working copy:
  python3 -I tools/land_run.py --commit <sha>
"""
from __future__ import annotations

import argparse
import subprocess
import time
from pathlib import Path

ALLOWED = "research/"


class Refused(Exception):
    """The run can't be added to main without a person looking at it."""


def git(*args: str, cwd: Path, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=cwd, check=check, capture_output=True, text=True, encoding="utf-8")


def land(commit: str, cwd: Path, branch: str = "main", attempts: int = 4, wait: float = 15) -> str:
    for attempt in range(1, attempts + 1):
        # Start from the newest main every time, in case another push came in meanwhile.
        git("fetch", "--quiet", "origin", branch, cwd=cwd)
        main = git("rev-parse", "FETCH_HEAD", cwd=cwd).stdout.strip()
        if git("merge-base", "--is-ancestor", commit, main, cwd=cwd, check=False).returncode == 0:
            return f"Already on {branch}, nothing to do."
        changed = git("diff", "--name-only", f"{main}...{commit}", cwd=cwd).stdout.splitlines()
        outside = [f for f in changed if not f.startswith(ALLOWED)]
        if outside:
            raise Refused(f"the run changes files outside {ALLOWED}: {', '.join(outside)}")
        git("checkout", "--quiet", "--detach", commit, cwd=cwd)
        if git("rebase", "--quiet", main, cwd=cwd, check=False).returncode != 0:
            git("rebase", "--abort", cwd=cwd, check=False)
            raise Refused(f"the run conflicts with {branch}")
        if git("rev-parse", "HEAD", cwd=cwd).stdout.strip() == main:
            return f"The same changes are already on {branch}, nothing to do."
        if git("push", "--quiet", "origin", f"HEAD:refs/heads/{branch}", cwd=cwd, check=False).returncode == 0:
            return f"Added to {branch}: " + git("log", "-1", "--format=%h %s", cwd=cwd).stdout.strip()
        if attempt < attempts:
            time.sleep(attempt * wait)
    raise Refused(f"{branch} refused the push {attempts} times")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--commit", required=True, help="the last commit of the run")
    a = ap.parse_args()
    try:
        print(land(a.commit, Path.cwd()))
    except Refused as exc:
        raise SystemExit(f"::error::Not added to main: {exc}")


if __name__ == "__main__":
    main()
