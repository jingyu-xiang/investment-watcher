---
name: add-stock
description: Add a stock to investment-watcher - check that it can be covered, choose its settings, copy the facts of its newest filing, draft thesis, open matters and dates, and open a reviewed PR. Use when the owner asks to add, watch or follow another stock or ticker in this repo.
---

# Add a stock

Alphabet (`research/alphabet/`) was added this way and is the pattern for every file. One stock per PR: each needs its own reading of a filing, and mistakes there reach the owner as facts.

The repository is public. Nothing about what the owner holds, paid or plans may go into a file, a commit or the PR.

## 1. Can it be covered?

```bash
python3 -I .claude/skills/add-stock/scripts/new_stock.py check NVDA --cdr NVDA.TO
```

On Windows use `py -I`. If the SEC number is missing, search for "<company> CIK" and add it with `new_stock.py cik <TICKER> <number>`, which asks the SEC whether it is right. The peers of step 2 need theirs too.

The CDR's Yahoo symbol usually is `<TICKER>.TO`. Alphabet's is `GOOG.TO`: look at which class of share a CDR holds.

**Tell the owner and wait** if it prints a PROBLEM, if there is no CDR (the owner prefers CAD-hedged shares), or if the watchlist would pass 6 stocks: every run searches the news for each one, and the run has 10 minutes. Otherwise go on.

## 2. Settings

`research/<slug>/watch_config.json`, from Alphabet's. Slug: the company's name in lower case with hyphens.

- **conditions**: the owner's four, with the ids and labels renamed. The one-day drop is the size that `check` suggests; the rest stays. They are a draft until the owner confirms them; say so in `conditions_note`.
- **fundamentals**: three or four peers that sell the same kind of thing. `fcf_margins`: a low, middle and high case around what `check` prints for the past five years, not only for now. Alphabet makes 4% now and made 16-26% before, so it has 15, 20 and 25%. `discount_rates`: 8, 10 and 12% for a large, steady company, 9, 11 and 13% for a young or very volatile one.
- **news**: what would change this company's sales, costs or share count, by name.
- **note**: what a reader of the numbers has to know: fiscal year, share class, no revenue guidance.

Then `new_stock.py research <slug>` writes `entry-levels/`. Read the README it wrote: if it says that some rules beat buying at once, check the intervals before you leave that in.

## 3. Facts from the newest filing

`ROUTINE_PROMPT.md` step 7 a to e says what to copy into `filing_notes.json` and where it is. `www.sec.gov` refuses scripts, but the built-in browser opens it. Go to any page of the filing there and run:

```js
window.page = async u => (new DOMParser().parseFromString(await (await fetch(u)).text(), 'text/html'));
window.B = 'https://www.sec.gov/Archives/edgar/data/<cik>/<accession>/';
// the filing's small pages, by title
const x = new DOMParser().parseFromString(await (await fetch(B + 'FilingSummary.xml')).text(), 'text/xml');
[...x.querySelectorAll('Report')].map(r => r.querySelector('HtmlFileName')?.textContent + ' ' + r.querySelector('ShortName')?.textContent).join('\n')
```

```js
// one of them as text
(async n => [...(await page(B + `R${n}.htm`)).querySelectorAll('table.report tr')].map(r => [...r.cells].map(c => c.innerText.trim()).join(' | ')).join('\n'))(4)
```

```js
// search the main document, which holds the discussion of results
window.doc = (await page(B + '<main document>.htm')).body.textContent.replace(/\s+/g, ' ');
[...doc.matchAll(/purchase commitments/gi)].slice(0, 4).map(m => doc.slice(Math.max(0, m.index - 300), m.index + 900))
```

What went wrong or nearly wrong with Alphabet, so look for it:

- **Profit above operating income** means gains on shares it owns or a tax credit. Its price-to-earnings ratio then says little. The items of the quarter a year ago count as much: a fine then made this year's growth look like +30% instead of +20%.
- **A purchase the company doesn't name as a reason** for the growth goes into `acquired` with `"usd": null, "reason": false`. An empty list would say that nothing was bought.
- **Promised payments** can be in two places with different totals: the note on commitments (contracts of more than a year) and the discussion of results (all of them). Take the larger, and say in `what` how the two fit together. If the filing gives only the next 12 months, the rest goes under `null`, and `what` says that it is a remainder.
- **No revenue guidance**: leave `guidance` out. The needed growth is then counted from the last four quarters.
- **Customers**: a 10-Q often says nothing; the 10-K has the sentence.
- **Several share classes**: the SEC's data may lack the count of all shares together for older years. `check` says so if the price-to-sales history has gaps, and `check_report.py` recomputes it: a WRONG rank means one of the two misses a report.
- **Shares**: below 5% more, leave `shares` out, but a running program to sell new shares is an open matter.

Then `python3 -I tools/quarterly_report.py --write <slug>`. Done when no check says NOT CHECKED, or you can say why the filing doesn't have it, and every figure in the report matches the page it links to.

## 4. What the owner thinks, what is open, what is coming

- `thesis.json`: three or four points with `"status": "draft"`, each with a limit that a later filing can show to be broken. Only the owner makes it final. Compare each limit with today's figure: one that is already broken, or can't break, says nothing.
- `open_matters.json`: `ROUTINE_PROMPT.md` step 9. Read the filing's legal and commitments notes and its 8-Ks since. At most 5; open every page you link. The tool refuses long texts (`MATTER_TEXT` in `tools/snapshot.py`): 220 characters for "en".
- `dates.json`: step 8.

Then add the stock to `watchlist.json`.

## 5. Check, review, PR

1. The unit tests, then the rehearsal and `check_report.py`, as [watcher-review](../watcher-review/SKILL.md) step 2 describes. Every WRONG is explained or fixed. A new company often reports something in a way that no earlier one did: if a tool words it wrongly, fix the tool, `check_report.py` and the tests in the same PR.
2. The three reviewers of watcher-review. Ask the facts reviewer to go through `filing_notes.json` and `open_matters.json` sentence by sentence.
3. Open the PR and don't merge it. In its text, name what the owner has to decide: the thesis draft, the conditions, and the margins and rates in `fundamentals`. If this stock taught something new, add it to step 3 here.

Tell the owner what the first snapshot says and what in it is worth understanding. Never say whether to buy.
