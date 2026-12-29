#!/usr/bin/env python3
"""Run the watch as it stands in the working tree, in throwaway copies, and collect what it would have produced.

Nothing in the repository changes. It copies the tracked and new files, does one run on
live data, and fills in stand-in news that uses every part of the layout. Then it writes the
snapshots again as the next run of the day would, after a changed verdict, with no new
news or older news, and with the first open matter of each stock settled. It also writes the
snapshots that today's data doesn't happen to produce: a low verdict with its warning, and
one without enough data.

From the repository root (about 20 seconds):
  python3 -I .claude/skills/watcher-review/scripts/rehearse.py --out <an empty folder>

It leaves in <out>:
  copy/     the copy after both runs; its snapshots are in copy/research/<slug>/snapshots/
  <slug>.md, message.txt            what the owner would see after the first run
  <slug>-next.md, message-next.txt  and after the next one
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
    def __init__(self, repo: Path, out: Path):
        self.root, self.run_dir, self.log, self.second = out / "copy", out / "run", [], False
        copy_repo(repo, self.root)
        self.slugs = [s["slug"] for s in json.loads((self.root / "watchlist.json").read_text(encoding="utf-8"))["stocks"] if s.get("enabled", True)]
        self.before = self.snapshots()

    def snapshots(self) -> set[Path]:
        return set(self.root.glob("research/*/snapshots/*.md"))

    def tool(self, *args: str) -> str:
        r = subprocess.run([sys.executable, "-I", *args], cwd=self.root, capture_output=True, encoding="utf-8",
                           env=dict(os.environ, PYTHONUTF8="1"))
        self.log.append(f"$ {' '.join(args)}   [exit {r.returncode}]\n{r.stdout}{r.stderr}")
        if r.returncode:
            raise SystemExit("\n".join(self.log))
        return r.stdout.strip()

    def notes(self, slug: str) -> None:
        thesis = self.root / "research" / slug / "thesis.json"
        points = json.loads(thesis.read_text(encoding="utf-8"))["points"] if thesis.exists() else []
        older = self.second and slug != self.slugs[0]                         # the first stock has the same news again
        news = [dict(n, date=(dt.date.today() - dt.timedelta(days=10)).isoformat(), url=n["url"] + "-older") for n in NEWS] if older else NEWS
        said = [{"id": p["id"], "date": n["date"], "effect": n["effect"], "en": "stand-in reason", "zh": "替身理由"} for p, n in zip(points, news[:2])]
        (self.run_dir / slug / "notes.json").write_text(json.dumps({"news": news, "thesis": said}, ensure_ascii=False), encoding="utf-8")

    def go(self) -> str:
        """The whole run; returns the phone message."""
        self.tool("tools/run_watch.py", "--out", str(self.run_dir), "--allow-closed", "--retry-wait", "5")
        return self.write()

    def write(self) -> str:
        for slug in self.slugs:
            self.notes(slug)
            self.tool("tools/snapshot.py", "--write", slug, "--out", str(self.run_dir))
        return self.tool("tools/snapshot.py", "--notify", "--out", str(self.run_dir))

    def next_run(self) -> str:
        """The same data once more, as if the snapshots just written were an earlier run's with another verdict. The
        first stock has no new news; the others have news that is new to the owner but 10 days old. The first open matter
        of each stock has got an outcome."""
        self.before, self.second = self.snapshots(), True
        for path in self.root.glob("research/*/open_matters.json"):
            data = json.loads(path.read_text(encoding="utf-8"))
            for m in data["matters"][:1]:
                m["ended"] = dict(date=m["since"], en="Stand-in outcome: it was called off.", zh="替身结果：这件事取消了。", source="Stand-in", url="https://example.com/end")
            path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        for path in self.root.glob("research/*/technicals/snapshot_state.json"):
            state = json.loads(path.read_text(encoding="utf-8"))
            state["latest"].update(run="earlier", time="09:33", band="low" if state["latest"]["band"] != "low" else "normal")
            path.write_text(json.dumps(state), encoding="utf-8")
        for path in self.root.glob("research/*/technicals/alerts_state.json"):
            state = json.loads(path.read_text(encoding="utf-8"))
            path.write_text(json.dumps({"news": [dict(n, run="earlier") for n in state["news"]]}, ensure_ascii=False), encoding="utf-8")
        return self.write()

    def new_snapshot(self, slug: str) -> Path:
        return next(p for p in self.snapshots() - self.before if p.parent.parent.name == slug)


def invented(run: Copy, out: Path) -> None:
    """Layouts today's data may not show, made by changing the price level of the first stock in a copy of the copy."""
    slug = run.slugs[0]
    spare = out / "spare"
    shutil.copytree(run.root, spare)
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
        r = subprocess.run([sys.executable, "-I", "tools/snapshot.py", "--write", slug, "--out", str(run.run_dir)], cwd=spare,
                           capture_output=True, encoding="utf-8", env=dict(os.environ, PYTHONUTF8="1"))
        run.log.append(f"$ snapshot for {name}   [exit {r.returncode}]\n{r.stdout}{r.stderr}")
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
    run, shown = Copy(repo, out), []
    for name, step in (("", run.go), ("-next", run.next_run)):
        message = step()
        (out / f"message{name}.txt").write_text(message + "\n", encoding="utf-8")
        for slug in run.slugs:
            shutil.copy2(run.new_snapshot(slug), out / f"{slug}{name}.md")
            shown += [] if name else [run.new_snapshot(slug)]
        print(f"Message{' of the next run' if name else ''}: {message}")
    invented(run, out)
    (out / "log.txt").write_text("\n".join(run.log), encoding="utf-8")
    print("Snapshots of the first run (give these to check_report.py):")
    print("\n".join(f"  {p.as_posix()}" for p in shown))
    print(f"Everything is in {out.as_posix()}")


if __name__ == "__main__":
    main()
