import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
import quarterly_report  # noqa: E402
import report_zh as zh  # noqa: E402
import snapshot  # noqa: E402

URL = "https://www.sec.gov/Archives/edgar/data/1/R2.htm"


class NumbersTest(unittest.TestCase):
    def test_amounts_keep_every_digit(self):
        for en, want in (("US$19.44B", "194.4 亿美元"), ("US$1,896.77B", "18,967.7 亿美元"), ("US$781M", "7.81 亿美元"), ("-US$781M", "-7.81 亿美元"),
                         ("US$44M", "4,400 万美元"), ("US$100M", "1 亿美元"), ("US$0M", "0"), ("US$397.98", "US$397.98")):
            self.assertEqual(zh.money(en), want)
        self.assertEqual((zh.shares("819.0M"), zh.shares("12,256.0M"), zh.shares("42.4M")), ("8.19 亿", "122.56 亿", "4,240 万"))

    def test_the_same_figures_in_both_languages(self):
        for en, text in (("It paid US$29.5 billion, 245% more", "它花了 295 亿美元，多 245%"), ("up to US$43 and US$29 billion", "上限是 430 亿和 290 亿美元"),
                         ("112 million shares in February 2026", "2026 年 2 月 1.12 亿股"), ("486,532 cars", "486,532 辆车")):
            for key in ("links", "percentages", "numbers"):
                self.assertEqual(zh.figures(en)[key], zh.figures(text)[key])
        self.assertNotEqual(zh.figures("US$29.5 billion"), zh.figures("29.5 亿美元"))
        self.assertNotEqual(zh.figures("fell 14%"), zh.figures("下降 1.4%"))


class WordsTest(unittest.TestCase):
    def test_a_name_never_swallows_a_sentence(self):
        line = "LOOK CLOSER. Revenue US$3.44B, against US$2.47B a year ago (+39.2%). At least US$353M of it came with CyberArk, 36% of what was added. Without that: at most +25.0%. " \
               "The company also names Chronosphere, Inc. and Koi as a reason, without saying how much revenue came with it."
        self.assertEqual(zh.draft_line(line), "要细看。营收 34.4 亿美元，一年前 24.7 亿美元（+39.2%）。其中至少 3.53 亿美元是 CyberArk 带来的，占增加部分的 36%。不算的话最多 +25.0%。"
                                              "公司还说 Chronosphere, Inc.、Koi 是增长的原因之一，但没说带来多少营收。")

    def test_what_it_does_not_know_is_left_for_the_translator(self):
        self.assertEqual(zh.draft_line(f"What for: Chips and parts. ([source]({URL}))"), f"买什么：【译：Chips and parts.】（[来源]({URL})）")
        self.assertEqual(zh.draft_line("| Cars sold | US$20.09B | -US$265M |"), "| 【译：Cars sold】 | 200.9 亿美元 | -2.65 亿美元 |")
        self.assertEqual(zh.draft_line("A sentence nobody wrote before."), "【译：A sentence nobody wrote before.】")

    def test_the_reports_own_words_are_all_known(self):
        """A check's name, why it matters and the next step: if the report's wording changes, this translation has to follow."""
        empty = {k: {} for k in ("revenue", "operating_income", "income_tax", "net_income", "operating_cash_flow", "capex", "stock_pay", "receivables",
                                 "contract_assets", "shares", "average_shares", "cover_shares", "diluted_shares")}
        for c in quarterly_report.run_checks(empty, ["2026-09-30"], None):
            self.assertIn(c["name"], zh.CHECKS)
            self.assertIn(c["why"], zh.WHY)
            self.assertIn(c["follow_up"], zh.NEXT)
            self.assertNotIn(zh.OPEN, zh.draft_line(f"{c['status']}. {c['finding']}"))
        self.assertEqual(set(zh.SHORT), set(quarterly_report.SHORT.values()))
        self.assertEqual(zh.SHORT, snapshot.TEXT["zh"]["checks"])


class CheckTest(unittest.TestCase):
    EN = f"# Acme (ACME): quarter to 2026-09-30\n\nWhat for: Chips for US$7.4 billion, mostly to 2031. ([source]({URL}))\n"

    def said(self, last: str) -> str:
        return " ".join(zh.problems(self.EN, f"# Acme（ACME）：截至 2026-09-30 的一季\n\n{last}\n"))

    def test_a_good_translation(self):
        self.assertEqual(self.said(f"买什么：芯片，74 亿美元，大多到 2031 年。（[来源]({URL})）"), "")

    def test_what_it_finds(self):
        self.assertIn("numbers differ", self.said(f"买什么：芯片，7.4 亿美元，大多到 2031 年。（[来源]({URL})）"))
        self.assertIn("not translated yet", self.said(f"买什么：【译：Chips】（[来源]({URL})）"))
        self.assertIn("still English", self.said(f"买什么：Chips for the cars 74 亿美元，到 2031 年。（[来源]({URL})）"))
        self.assertIn("script's part was changed", self.said("买什么：芯片，74 亿美元，大多到 2031 年。（[来源](https://example.com)）"))
        self.assertIn("lines, but the English", self.said("买什么：\n\n芯片"))

    def test_small_numbers_and_the_order(self):
        en = f"What for: 2 plants, US$36 million now and US$11 million later. ([source]({URL}))"
        good, swapped, three = (f"买什么：{x}（[来源]({URL})）" for x in ("2 座工厂，现在 3,600 万美元，以后 1,100 万美元。", "2 座工厂，现在 1,100 万美元，以后 3,600 万美元。", "3 座工厂，现在 3,600 万美元，以后 1,100 万美元。"))
        self.assertEqual((zh.problems(en, good), zh.reread(en, good)), ([], []))
        self.assertEqual(len(zh.reread(en, swapped)), 1)
        self.assertIn("missing in Chinese: 2", zh.problems(en, three)[0])

    def test_a_draft_does_not_replace_a_translation(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "acme" / "quarterly"
            folder.mkdir(parents=True)
            (folder / "2026-09-30.md").write_text(self.EN, encoding="utf-8")
            (folder / "2026-09-30.zh.md").write_text("翻好了\n", encoding="utf-8")
            with mock.patch.object(sys, "argv", ["report_zh.py", "--draft", "acme", "--research-dir", tmp]), self.assertRaises(SystemExit):
                zh.main()
            self.assertEqual((folder / "2026-09-30.zh.md").read_text(encoding="utf-8"), "翻好了\n")
            self.assertEqual(zh.newest(Path(tmp) / "acme").name, "2026-09-30.md")


class SavedReportsTest(unittest.TestCase):
    def test_every_translation_that_is_there_matches_its_report(self):
        for path in sorted((ROOT / "research").glob("*/quarterly/*.zh.md")):
            with self.subTest(path.as_posix()):
                english = path.with_name(path.name.replace(".zh.md", ".md"))
                self.assertEqual(zh.problems(english.read_text(encoding="utf-8"), path.read_text(encoding="utf-8")), [])


if __name__ == "__main__":
    unittest.main()
