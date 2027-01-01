"""The website in docs/ reads the routine's files in the browser. These tests catch a rename here that would break it there."""
import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import price_level  # noqa: E402
import snapshot  # noqa: E402

APP, WORDS = ((ROOT / "docs" / f"{name}.js").read_text(encoding="utf-8") for name in ("app", "words"))


class WebsiteTest(unittest.TestCase):
    def words(self, lang: str) -> str:
        """The page's own words in one language."""
        return re.search(rf"\n  {lang}: \{{\n(.*?)\n  \}},", WORDS, re.S)[1]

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
        self.assertEqual(sorted(set(re.findall(r"\bT\.(\w+)", APP + (ROOT / "docs" / "rules.js").read_text(encoding="utf-8"))) - keys[0]), [])

    def test_the_words_it_looks_for_in_a_snapshot(self):
        start = re.search(r"low\?\.includes\('\\n(.+?)'\)", APP)[1]
        self.assertTrue(snapshot.TEXT["zh"]["cheap"].startswith(start))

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


@unittest.skipUnless(shutil.which("node"), "needs Node.js")
class RulesTest(unittest.TestCase):
    """docs/rules.js, run by Node."""

    def run_js(self, *expressions: str) -> list:
        code = f"import * as r from {json.dumps((ROOT / 'docs' / 'rules.js').as_uri())};\n" \
               f"import {{ WORDS }} from {json.dumps((ROOT / 'docs' / 'words.js').as_uri())};\n" \
               f"const T = WORDS.zh, t = (day, time, partial) => ({{ last_bar_date: day, generated_at: `${{day}}T${{time}}-05:00`, last_bar_is_partial: partial }}),\n" \
               f"  level = (day, time) => ({{ band: 'low', pct: {{ '2y': 0.1 }}, date: day, generated_at: `${{day}}T${{time}}-05:00` }});\n" \
               f"console.log(JSON.stringify([{', '.join(expressions)}]));"
        done = subprocess.run(["node", "--input-type=module", "-e", code], capture_output=True, text=True, encoding="utf-8", timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        return json.loads(done.stdout)

    def test_the_rank_is_rounded_like_the_snapshots(self):
        ranks = [k / 504 for k in range(505)]
        shown = self.run_js(*(f"r.dayShare({p!r})" for p in ranks))
        for p, n in zip(ranks[1:-1], shown[1:-1]):
            self.assertEqual(n, price_level.day_share(p), p)

    def test_the_rank_in_words(self):
        self.assertEqual(self.run_js("r.rank(0.12, T)", "r.rank(0.99, T)", "r.rank(0, T)", "r.rank(1, T)"),
                         ["市销率比 88% 的日子低", "市销率比 99% 的日子高", "市销率是两年里最低", "市销率是两年里最高"])

    def test_the_change_of_the_day(self):
        self.assertEqual([x["text"] for x in self.run_js("r.change(1.26)", "r.change(-0.34)", "r.change(-0.04)")], ["▲ +1.3%", "▼ -0.3%", "0.0%"])

    def test_a_price_older_than_the_newest_is_noticed(self):
        self.assertEqual(self.run_js("r.behind(t('2027-01-04', '09:33', true), t('2027-01-04', '09:35', true))",       # the same run
                                     "r.behind(t('2027-01-04', '09:33', true), t('2027-01-04', '12:33', true))",       # the run before
                                     "r.behind(t('2026-12-31', '15:34', false), t('2027-01-04', '09:33', true))",      # the last session
                                     "r.behind(t('2026-12-31', '16:10', false), t('2026-12-31', '19:00', false))",     # both after the close
                                     "r.newest([t('2026-12-31', '23:00', false), t('2027-01-04', '09:33', true)]).last_bar_date"),
                         [False, True, True, False, "2027-01-04"])

    def test_a_verdict_that_does_not_go_with_the_price(self):
        self.assertEqual(self.run_js("r.verdictAge(level('2027-01-04', '09:33'), t('2027-01-04', '09:33', true))", "r.verdictAge(level('2027-01-04', '09:33'), t('2027-01-04', '12:33', true))",
                                     "r.verdictAge(level('2026-12-31', '15:34'), t('2027-01-04', '09:33', true))", "r.verdictAge(null, t('2027-01-04', '09:33', true))"),
                         ["same", "earlier", "old", None])
        self.assertEqual(self.run_js("r.fromAnEarlierRun(level('2027-01-04', '12:33'), '2027-01-04T12:35-05:00')", "r.fromAnEarlierRun(level('2027-01-04', '09:33'), '2027-01-04T12:35-05:00')"), [False, True])
        self.assertEqual(self.run_js("r.conditionsNow({ checked: '2027-01-04 09:33 EST' }, t('2027-01-04', '09:33', true)) !== null", "r.conditionsNow({ checked: '2026-12-31 15:34 EST' }, t('2027-01-04', '09:33', true))"),
                         [True, None])

    def test_the_chart_is_one_year(self):
        bars = json.dumps([{"d": d} for d in ("2025-12-18", "2025-12-31", "2026-06-01", "2026-12-31")])
        self.assertEqual([b["d"] for b in self.run_js(f"r.pastYear({bars})")[0]], ["2025-12-31", "2026-06-01", "2026-12-31"])

    def test_the_coming_dates(self):
        one = lambda day, zh: {"date": day, "zh": zh}  # noqa: E731
        stocks = json.dumps([{"ticker": "A", "dates": [one("2026-12-31", "过去"), one("2027-01", "一月"), one("2027-01-27", "美联储"), one("2027-05-01", "太远")]},
                             {"ticker": "B", "dates": [one("2027-01-27", "美联储"), one("2027-01-01", "今天")]}, {"ticker": "C", "dates": []}])
        got = self.run_js(f"r.coming({stocks}, '2027-01-01')")[0]
        self.assertEqual([(d["zh"], d["tickers"], d["market"]) for d in got], [("今天", ["B"], False), ("美联储", ["A", "B"], True), ("一月", ["A"], False)])


if __name__ == "__main__":
    unittest.main()
