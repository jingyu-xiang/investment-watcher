"""Tests for the parts of the watcher-review checker that need no download. Run from the project root:
  python3 -m unittest discover -s tests

The checker imports nothing from tools/, so these tests feed it snapshots that tools/snapshot.py wrote and then
change a word in them: each change has to be noticed.
"""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(ROOT / "tests"), str(ROOT / "tools")]
import test_snapshot as ts  # noqa: E402

spec = importlib.util.spec_from_file_location("check_report", ROOT / ".claude/skills/watcher-review/scripts/check_report.py")
cr = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cr)

PERMIT = dict(ts.SUIT, id="permit", title_en="A permit", title_zh="一张许可", en="It costs US$4.5 billion.", zh="要花 45 亿美元。", thesis=[1], url="https://example.com/p",
              also={"source": "AP", "url": "https://example.com/more"})


class Checker(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        ts.Stock.put(root / "watchlist.json", {"stocks": [{"slug": "alpha"}]})
        self.s = ts.Stock(root)

    def tearDown(self):
        self.tmp.cleanup()

    def snapshot(self) -> Path:
        self.s.write()
        return self.s.folder / "snapshots" / self.s.snapshots()[-1]

    def wrong(self, path: Path, change=None, half=None) -> list[str]:
        """What the checker calls WRONG or STALE after (old, new) was replaced in a copy of the text."""
        en, zh = path.read_text(encoding="utf-8").split("\n---\n")
        if change:
            self.assertIn(change[0], en + zh)
            en, zh = (en if half == "zh" else en.replace(*change)), (zh if half == "en" else zh.replace(*change))
        cr.results.clear()
        cr.check_news(en, path)
        cr.check_matters(en, zh, path, self.s.folder)
        return [f"{what}: {detail}" for status, what, detail in cr.results if status in ("WRONG", "STALE")]

    def test_every_changed_word_is_noticed(self):
        self.s.matters(ts.SUIT, PERMIT)
        path = self.snapshot()
        self.assertEqual(self.wrong(path), [])
        for old, new, half in (("4.5 billion", "45 billion", None), ("45 亿", "450 亿", None), ("2026-11-25", "2026-11-20", None), ("2026-11-26", "2026-11-25", None),
                               ("A lawsuit", "A case", "en"), ("may have to pay", "will pay", None), ("可能要赔钱", "要赔钱", None), ("court rules", "judge says so", None),
                               ("法院判决", "双方和解", None), ("[Reuters]", "[Bloomberg]", "zh"), ("example.com/p", "example.com/q", None),
                               ("last checked on 2026-12-29", "last checked on 2026-12-30", None), ("; still open and related: A permit", "", None),
                               ("；有关的事还没了结：一张许可", "", None), ("example.com/more", "example.com/less", None), ("另见 [AP]", "另见 [AFP]", None),
                               ("above; still open and related: A lawsuit", "above; still open and related: A lawsuit, A permit", None)):
            self.assertTrue(self.wrong(path, (old, new), half), old)

    def test_a_matter_that_went_missing_is_noticed(self):
        self.s.matters(ts.SUIT, PERMIT)
        path = self.snapshot()
        for line in path.read_text(encoding="utf-8").splitlines():
            if line.startswith("- **"):
                self.assertTrue(self.wrong(path, (line + "\n", "")), line)
        # gone from the file as well: only the snapshot before still knows it
        self.s.matters(ts.SUIT)
        state = self.s.tech / "snapshot_state.json"
        ts.Stock.put(state, {"latest": dict(json.loads(state.read_text(encoding="utf-8"))["latest"], open_matters=["big-lawsuit"])})
        self.s.run(when="2026-12-30T09:33-05:00")
        self.assertEqual(self.wrong(self.snapshot()), ["open matters of the last snapshot: gone without an outcome: A permit"])

    def test_an_outcome_has_to_be_the_one_in_the_file(self):
        self.s.matters(ts.SUIT)
        self.snapshot()
        self.s.matters(dict(ts.SUIT, ended=ts.ENDED))
        self.s.run(when="2026-12-30T09:33-05:00")
        path = self.snapshot()
        self.assertEqual(self.wrong(path), [])
        for change in (("; settled and related: A lawsuit", ""), ("was dismissed", "was won"), ("驳回了起诉", "判公司赔钱"), ("Settled on 2026-12-28", "Settled on 2026-12-27")):
            self.assertTrue(self.wrong(path, change), change)

    def test_an_outcome_has_to_stay_for_two_weeks(self):
        self.s.matters(ts.SUIT)
        self.snapshot()
        self.s.matters(dict(ts.SUIT, ended=ts.ENDED))
        for day, dropped in (("2026-12-30", True), ("2027-01-13", True), ("2027-01-14", False)):
            self.s.run(when=f"{day}T09:33-05:00")
            path = self.snapshot()
            self.assertFalse([w for w in self.wrong(path) if "STALE" not in w and "checked" not in w], day)
            line = next((x for x in path.read_text(encoding="utf-8").splitlines() if x.startswith("- **Settled on")), None)
            self.assertEqual(bool(line), dropped, day)
            if line:
                self.assertIn("open matters of the last snapshot: gone without an outcome: A lawsuit" + (" (outcome)" if day > "2026-12-30" else ""), self.wrong(path, (line + "\n", "")))

    def test_nothing_new_is_said_when_it_is_so_and_only_then(self):
        self.s.run(notes={"news": [ts.NEWS], "thesis": [{"id": 1, "date": ts.NEWS["date"], "effect": "supports", "en": "a", "zh": "好"}]})
        path = self.snapshot()
        self.assertEqual(self.wrong(path), [])
        said = "Nothing new was found in this run: the items below were in earlier snapshots.\n\n"
        self.assertTrue(self.wrong(path, ("- [Supports]", said + "- [Supports]"), "en"))
        self.assertTrue(self.wrong(path, ("by the news of 2026-12-29", "by the news of 2026-12-28"), "en"))
        self.s.run(when="2026-12-30T09:33-05:00", notes={"news": [ts.NEWS]})
        path = self.snapshot()
        self.assertEqual(self.wrong(path), [])
        self.assertTrue(self.wrong(path, (said, ""), "en"))

    def test_an_unchecked_file_is_stale(self):
        self.s.matters(ts.SUIT, checked="2026-12-21")
        self.assertEqual(self.wrong(self.snapshot()), ["open_matters.json: checked 8 days before the snapshot"])

    def test_old_news_in_the_message_needs_its_day(self):
        today = dict(ts.NEWS, url="https://example.com/b", push_zh="AAA 换了总裁", material=False)
        self.s.run(notes={"news": [dict(ts.NEWS, date="2026-12-17"), dict(today, date="2026-12-18"), today]})
        en, zh = self.s.write().split("\n---\n")
        message = self.s.call("--notify")
        for text, ok in ((message, True), (message.replace("12-17", "12-16"), False), (message.replace("12-17 的消息：", "") + " ｜ AAA 换了总裁", False)):
            cr.results.clear()
            cr.check_message(text, "AAA", en.strip(), zh.strip())
            self.assertEqual([r[1] for r in cr.results if r[0] == "WRONG"], [] if ok else ["message news"], text)      # one item is from today, and only one
        cr.results.clear()
        cr.check_message(message.replace("12-17 的消息：", ""), "AAA", en.replace("] 2026-12-29", "] 2026-12-28").strip(), zh.strip())
        self.assertIn("message news", [r[1] for r in cr.results if r[0] == "WRONG"])                               # none is from today


if __name__ == "__main__":
    unittest.main()
