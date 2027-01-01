"""The website in docs/ reads the routine's files in the browser. These tests catch a rename here that would break it there."""
import json
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import snapshot  # noqa: E402

APP = (ROOT / "docs" / "app.js").read_text(encoding="utf-8")


class WebsiteTest(unittest.TestCase):
    def words(self, lang: str) -> str:
        """The page's own words in one language."""
        return re.search(rf"\n  {lang}: \{{\n(.*?)\n  \}},", APP, re.S)[1]

    def test_the_checks_have_the_snapshots_names(self):
        block = re.search(r"checks: \{(.*?)\},", self.words("zh"), re.S)[1]
        self.assertEqual(dict(re.findall(r"'([^']+)': '([^']+)'", block)), snapshot.TEXT["zh"]["checks"])

    def test_the_verdicts_have_the_snapshots_names(self):
        for lang in ("zh", "en"):
            block = re.search(r"band: \{(.*?)\},", self.words(lang))[1]
            self.assertEqual(dict(re.findall(r"(\w+): '([^']+)'", block)), {k: v for k, v in snapshot.TEXT[lang]["band"].items() if k})

    def test_both_languages_have_the_same_words(self):
        keys = [set(re.findall(r"(?:^ {4}|, )(\w+): (?=['{\[(\"]|\w+ =>)", self.words(lang), re.M)) for lang in ("zh", "en")]
        self.assertEqual(*keys)
        self.assertEqual(sorted(set(re.findall(r"\bT\.(\w+)", APP)) - keys[0]), [])

    def test_the_fields_it_reads_are_there(self):
        for s in json.loads((ROOT / "watchlist.json").read_text(encoding="utf-8"))["stocks"]:
            folder = ROOT / "research" / s["slug"]
            load = lambda p: json.loads((folder / p).read_text(encoding="utf-8"))  # noqa: E731
            config = load("watch_config.json")
            self.assertTrue(config["name"])
            tech = folder / "technicals"
            ticker = config["underlying"]
            quarter = max(load("filing_notes.json")["quarters"])
            self.assertTrue((folder / "quarterly" / f"{quarter}.md").exists(), s["slug"])
            if not (tech / "snapshot_state.json").exists():  # a stock that was just added
                continue
            with self.subTest(s["slug"]):
                t = load(f"technicals/{ticker}_technicals_latest.json")
                self.assertTrue({"live_price", "last_bar_date", "last_bar_is_partial", "generated_at"} <= set(t))
                self.assertTrue({"d", "c"} <= set(t["chart"][0]))
                self.assertIn("chg_pct", t["last"])
                level = load(f"technicals/{ticker}_price_level_latest.json")
                self.assertTrue({"band", "pct", "low_confidence", "near_edge", "checks", "quarter_end"} <= set(level))
                self.assertIn("2y", level["pct"])
                latest = load("technicals/snapshot_state.json")["latest"]
                text = (folder / "snapshots" / latest["file"]).read_text(encoding="utf-8")
                self.assertEqual(text.count("\n---\n"), 1)  # English, the line, Chinese
                self.assertTrue({"met_count", "total"} <= set(load("technicals/conditions_state.json")))


if __name__ == "__main__":
    unittest.main()
