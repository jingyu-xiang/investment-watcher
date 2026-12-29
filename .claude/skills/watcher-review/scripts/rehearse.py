#!/usr/bin/env python3
"""Run the watch as it stands in the working tree, in throwaway copies, and collect what it would have produced.

Nothing in the repository changes. It copies the tracked and new files, does one check run
and one full run on live data, side by side, and fills in stand-in news that uses every
part of the layout. It also writes the snapshots that today's data doesn't happen to
produce: a low verdict with its warning, and one without enough data.

From the repository root (about 20 seconds):
  python3 -I .claude/skills/watcher-review/scripts/rehearse.py --out <an empty folder>

It leaves in <out>:
  full/     the copy after the full run; real snapshots are in full/research/<slug>/snapshots/
  check/    the copy after the check run
  <slug>.md, message-full.txt, message-check.txt    what the owner would see
  low.md, no-data.md    layouts with invented numbers: judge the wording, not the figures
  log.txt   everything the tools printed
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ITEM = {"date": dt.date.today().isoformat(), "source": "Stand-in", "url": "https://example.com/stand-in"}
NEWS = [
    dict(ITEM, effect="supports", en="Stand-in news: the company signed a supply agreement with a large customer.",
         zh="替身新闻：公司和一家大客户签了供货协议。", url="https://example.com/1", material=True, push_zh="替身新闻：签下大客户"),
    dict(ITEM, effect="against", en="Stand-in news: a competitor cut its prices.", zh="替身新闻：一家对手降价。", url="https://example.com/2"),
    dict(ITEM, effect="neutral", en="Stand-in news: the finance chief spoke at a conference.", zh="替身新闻：财务总监在会议上发言。", url="https://example.com/3")]


def copy_repo(repo: Path, target: Path) -> None:
    names = subprocess.run(["git", "ls-files", "-co", "--exclude-standard", "-z"], cwd=repo, capture_output=True, check=True).stdout
    for name in names.decode("utf-8").split("\0"):
        if name and (repo / name).is_file():
            (target / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(repo / name, target / name)


class Copy:
    def __init__(self, repo: Path, out: Path, kind: str):
        self.kind, self.root, self.run_dir, self.log = kind, out / kind, out / f"run-{kind}", []
        copy_repo(repo, self.root)
        self.slugs = [s["slug"] for s in json.loads((self.root / "watchlist.json").read_text(encoding="utf-8"))["stocks"] if s.get("enabled", True)]
        self.before = self.snapshots()

    def snapshots(self) -> set[Path]:
        return set(self.root.glob("research/*/snapshots/*.md"))

    def tool(self, *args: str) -> str:
        r = subprocess.run([sys.executable, "-I", *args], cwd=self.root, capture_output=True, encoding="utf-8",
                           env=dict(os.environ, PYTHONUTF8="1"))
        self.log.append(f"$ {' '.join(args)}   [{self.kind}, exit {r.returncode}]\n{r.stdout}{r.stderr}")
        if r.returncode:
            raise SystemExit("\n".join(self.log))
        return r.stdout.strip()

    def notes(self, slug: str) -> None:
        thesis = self.root / "research" / slug / "thesis.json"
        points = json.loads(thesis.read_text(encoding="utf-8"))["points"] if thesis.exists() else []
        said = [{"id": p["id"], "effect": e, "en": "stand-in reason", "zh": "替身理由"} for p, e in zip(points, ("supports", "against"))]
        (self.run_dir / slug / "notes.json").write_text(json.dumps({"news": NEWS, "thesis": said}, ensure_ascii=False), encoding="utf-8")

    def go(self) -> str:
        """The whole run; returns the phone message."""
        self.tool("tools/run_watch.py", "--out", str(self.run_dir), "--kind", self.kind, "--allow-closed", "--retry-wait", "5")
        for slug in self.slugs:
            self.notes(slug)
            self.tool("tools/snapshot.py", "--write" if self.kind == "full" else "--alerts", slug, "--out", str(self.run_dir))
        return self.tool("tools/snapshot.py", "--notify", "--out", str(self.run_dir))

    def new_snapshot(self, slug: str) -> Path:
        return next(p for p in self.snapshots() - self.before if p.parent.parent.name == slug)


def invented(full: Copy, out: Path) -> None:
    """Layouts today's data may not show, made by changing the price level of the first stock in a copy of the copy."""
    slug = full.slugs[0]
    spare = out / "spare"
    shutil.copytree(full.root, spare)
    path = next(spare.glob(f"research/{slug}/technicals/*_price_level_latest.json"))
    real = json.loads(path.read_text(encoding="utf-8"))
    none = {"1y": None, "2y": None, "3y": None}
    cases = {
        "low": dict(real, band="low", bands={k: "low" for k in none}, pct={"1y": 0.12, "2y": 0.3, "3y": 0.21}, near_edge=True,
                    low_confidence=False, latest_growth=-0.05, low_below=1.04 * real["price"], high_above=1.6 * real["price"],
                    problem=None),
        "no-data": dict(real, band=None, bands=none, pct=none, near_edge=False, ps=None, low_below=None, high_above=None, implied_growth=None,
                        problem="short history")}
    for name, level in cases.items():
        path.write_text(json.dumps(level), encoding="utf-8")
        r = subprocess.run([sys.executable, "-I", "tools/snapshot.py", "--write", slug, "--out", str(full.run_dir)], cwd=spare,
                           capture_output=True, encoding="utf-8", env=dict(os.environ, PYTHONUTF8="1"))
        full.log.append(f"$ snapshot for {name}   [exit {r.returncode}]\n{r.stdout}{r.stderr}")
        if r.returncode == 0:
            shutil.copy2(spare / r.stdout.splitlines()[0][len("Wrote "):], out / f"{name}.md")
    shutil.rmtree(spare)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", required=True, help="an empty or new folder outside the repository")
    ap.add_argument("--repo", default=".")
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    repo, out = Path(a.repo).resolve(), Path(a.out).resolve()
    if out == repo or repo in out.parents:
        raise SystemExit("--out must be outside the repository")
    if out.exists() and any(out.iterdir()):
        raise SystemExit(f"{out} isn't empty")
    out.mkdir(parents=True, exist_ok=True)
    full, check = Copy(repo, out, "full"), Copy(repo, out, "check")
    with ThreadPoolExecutor(2) as pool:
        messages = dict(zip(("full", "check"), pool.map(Copy.go, (full, check))))
    shown = []
    for slug in full.slugs:
        shutil.copy2(full.new_snapshot(slug), out / f"{slug}.md")
        shown.append(full.new_snapshot(slug))
    for kind, message in messages.items():
        (out / f"message-{kind}.txt").write_text(message + "\n", encoding="utf-8")
    invented(full, out)
    (out / "log.txt").write_text("\n".join(full.log + check.log), encoding="utf-8")
    print("Snapshots of the full run (give these to check_report.py):")
    print("\n".join(f"  {p.as_posix()}" for p in shown))
    for kind, message in messages.items():
        print(f"Message of the {kind} run: {message}")
    extra = check.snapshots() - check.before
    print("The check run wrote no snapshot" if not extra else f"PROBLEM: the check run wrote {[p.as_posix() for p in extra]}")
    print(f"Everything is in {out.as_posix()}")


if __name__ == "__main__":
    main()
