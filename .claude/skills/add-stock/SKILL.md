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

On Windows use `py -I`. Without a browser, WebFetch opens the filing's small pages (step 3), and WebSearch quotes the long ones. If the SEC number is missing, search for "<company> CIK" and add it with `new_stock.py cik <TICKER> <number>`, which asks the SEC whether it is right. The peers of step 2 need theirs too.

The CDR's Yahoo symbol usually is `<TICKER>.TO`. Alphabet's is `GOOG.TO`: look at which class of share a CDR holds.

**Tell the owner and wait** if it prints a PROBLEM or NEWER RESULTS (the figures would be a quarter old; the report usually follows within weeks), if there is no CDR (the owner prefers CAD-hedged shares), or if the watchlist would pass 6 stocks: every run, four a day, searches the news for each one, and with each stock the phone message has less room for news and conditions. Otherwise go on.

## 2. Settings

`research/<slug>/watch_config.json`, from Alphabet's. Slug: the company's name in lower case with hyphens.

- **name, underlying, cdr_ticker, cdr_yahoo_symbol**: first of all. `research` compares the CDR's company with the stock's.
- **conditions**: the owner's four. Change `id`, `label`, `ticker` and `cdr_ticker` in each to the new stock; `research` refuses what is left of the old one. The one-day drop is the size that `check` suggests, in `value`, `id`, `label`, `short` and `short_zh`. The other limits stay. They are a draft until the owner confirms them; say so in `conditions_note`.
- **cdr_name, cdr_exchange, cdr_listed**: from the issuer (cdr.cibc.com) or the exchange's bulletin; check there that it is CAD-hedged. Yahoo's first day can be a move from one exchange to another.
- **fundamentals**: three or four peers that sell the same kind of thing to the same customers; the company's 10-K names its competitors. `fcf_margins`: a low, middle and high case around what `check` prints for the past five years, not only for now. Alphabet makes 4% now and made 16-26% before, so it has 15, 20 and 25%. `discount_rates`: 8, 10 and 12% for a large, steady company, 9, 11 and 13% for a young one or one that moves more than about 5% on a typical day.
- **purchase_gap** in `fundamentals`: if the company paid for a large purchase with new shares in the past three years, the share count had them months before four quarters of revenue had the sales. Give the first and last day of that (Broadcom has VMware). The verdict is then marked low confidence as long as those days are in a comparison.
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
const d = await page(B + '<main document>.htm');
d.querySelectorAll('ix\\:header').forEach(e => e.remove());          // hidden codes that would match first
window.doc = d.body.textContent.replace(/\s+/g, ' ');
[...doc.matchAll(/purchase commitments/gi)].slice(0, 4).map(m => doc.slice(Math.max(0, m.index - 300), m.index + 900))
```

What went wrong or nearly wrong with Alphabet, so look for it:

- **Profit above operating income** means gains on shares it owns or a tax credit. Its price-to-earnings ratio then says little. The items of the quarter a year ago count as much: a fine then made this year's growth look like +30% instead of +20%. Fines usually don't lower the tax: `"deductible": false`.
- **A purchase the company doesn't name as a reason** for the growth goes into `acquired` with `"usd": null, "reason": false`. An empty list would say that nothing was bought.
- **Promised payments** can be in two places with different totals: the note on commitments (contracts of more than a year) and the discussion of results (all of them). Take the larger, and say in `what` how the two fit together. If the filing gives only the next 12 months, the rest goes under `null`, and `what` says that it is a remainder. If a 10-Q only says that nothing much changed, use the 10-K and say so. Leases that are signed but haven't begun are named in `what`.
- **No revenue guidance**: leave `guidance` out. The needed growth is then counted from the last four quarters.
- **Customers**: a 10-Q often says nothing; the 10-K has the sentence. If the 10-K has none either, read its segment note to the end: US rules make a company disclose a customer of 10% or more there. Then `"shares_pct": []`, and the comment says that the 10-K is silent (Intuitive Surgical).
- **What money is for**: a filing can name different purposes for different share sales. Quote the purpose of the one you write about.
- **Several share classes**: the SEC's data may lack the count of all shares together for older years. `check` says so if the price-to-sales history has gaps, and `check_report.py` recomputes it: a WRONG rank means one of the two misses a report.
- **Shares nobody has earned yet** (Tesla): the count on the report's first page has the 424 million of the chief executive's award, which only reaches him with the targets. `check` prints SHARES when the first page is more than 5% above the diluted average; with `"share_count": "diluted"` in `fundamentals` the tools, and `check_report.py`, use that average. In a quarter with a loss they keep the average of the last one with a profit.
- **One-off items in the revenue** (Tesla took back emission credits): `"in_revenue": true` in `one_offs`, and the growth is shown with and without them.
- **No total of the promised payments** (Tesla): `"total": null, "due": []`, and `what` says what the filing says instead. A missing entry would claim that nobody has looked.
- **Older figures in a new report** (Intuitive Surgical): commitments that only the 10-K gives get `"as_of"`, its year end, in `promises`. A purchase whose revenue the company calls not significant gets `"small": true` next to `"reason": false`.
- **After the filing**: a court can decide, and a hearing can be set, on the day after the 10-Q. Search for the outcome of each open matter, not only for the matter.
- **Guarantees and loans to customers** (Broadcom) aren't in the table of commitments but in the text after it. For each, note the cap, what is in force now, when the peak comes, and what else the customer may draw: all of the paragraph, not only its first figure. They are an open matter, and a limit in the thesis has to allow for the peak that the filing expects already.
- **Without a browser** (Intuitive Surgical): WebFetch stops before the discussion of results, in the 10-K and in the 10-Q. WebSearch limited to sec.gov, with the words of the sentence you need, quotes from it. What it doesn't quote stays NOT CHECKED. Dates in the files are Toronto's: a cloud session's clock is hours ahead in the evening.
- **Shares that the SEC's data doesn't count**: Symbotic has most of its shares in classes that aren't traded, `check` counted only class A, and its price-to-sales ratio came out at a quarter of the real one. Compare the share count with the cover of the filing when there are several classes.
- **Shares**: below 5% more, leave `shares` out, but a running program to sell new shares is an open matter.

Then `python3 -I tools/quarterly_report.py --write <slug>`, and its Chinese version for the website as in `ROUTINE_PROMPT.md` step 7 h. Done when no check says NOT CHECKED, or you can say why the filing doesn't have it, and every figure in the report matches the page it links to.

## 4. What the owner thinks, what is open, what is coming

- `thesis.json`: three or four reasons with `"status": "draft"`, each with a limit that a later filing can show to be broken. Only the owner makes it final. Compare each limit with today's figure, and with the quarter that drops out of "the last four" next: one that is already broken, breaks with the next report whatever happens, or can't break within about two reports, says nothing. Three ways to find a limit that means something, all used for Alphabet:
  - Work back from the price. The snapshot says how fast revenue must grow; what the other businesses add at their present pace leaves the rest for the one in the point. Google Cloud needed about 36%, so its limit is 40%.
  - Try the limit on the past five years. Search grew less than 5% in four quarters in a row in 2022 and 2023, when advertising was weak, and recovered: a broken limit asks for the reason, it doesn't prove the point wrong.
  - Measure what the point says. "The spending brings in cash" is about cash from operations; free cash flow falls whenever a company invests more.

  The owner decides each point. Go through them one at a time, with the figures, the limit you suggest and what speaks against it.
- `open_matters.json`: `ROUTINE_PROMPT.md` step 9. Read the filing's legal and commitments notes and its 8-Ks since, and search for what regulators in the US and in Europe have open: the first list for Alphabet missed a settlement of two weeks before and an EU case. What a US court decided doesn't settle the EU's case. At most 5; open every page you link. The tool refuses long texts (`MATTER_TEXT` in `tools/snapshot.py`): 220 characters for "en".
- `dates.json`: step 8.

Then add the stock to `watchlist.json`.

## 5. Check, review, PR

1. The unit tests, then the rehearsal and `check_report.py`, as [watcher-review](../watcher-review/SKILL.md) step 2 describes. Every WRONG is explained or fixed. A new company often reports something in a way that no earlier one did: if a tool words it wrongly, fix the tool, `check_report.py` and the tests in the same PR.
2. The three reviewers of watcher-review. Ask the facts reviewer to go through `filing_notes.json` and `open_matters.json` sentence by sentence.
3. Open the PR and don't merge it. In its text, name what the owner has to decide: the thesis draft, the conditions, and the margins and rates in `fundamentals`. If this stock taught something new, add it to step 3 here.

Tell the owner what the first snapshot says and what in it is worth understanding. Never say whether to buy.
