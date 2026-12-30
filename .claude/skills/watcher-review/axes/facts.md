# Facts and freshness

Everything that comes from outside is true, current, and shows its date. Open the page; a search summary is a lead, not a source.

## Fresh

1. **Age of each input.** For every input in the target, write down its as-of date, how old it may be, and what the report says when it is older:

   | Input | May be this old |
   |---|---|
   | Stock, SPY and QQQ prices | the running session, or the last completed one |
   | CDR price | the same, except on a day only one of the two markets was open |
   | Revenue, cash flow, shares | the newest 10-Q or 10-K filed before that day |
   | Customer shares, one-off items, acquired revenue, reasons for new shares, promised payments, guidance (`filing_notes.json`) | the same quarter as that filing |
   | News | the event was at most 14 days ago, and searched for in this run |
   | `dates.json`, `open_matters.json` | one week |
   | Figures inside `thesis.json` and `watch_config.json` | until the company replaces them |

2. **Old data is visible.** Follow each fallback in the code to the sentence the owner sees. A figure older than its limit carries its date; a source that failed is named as failed.
3. **What will go stale.** Find figures typed into files (guidance, thresholds, "last year: February 5"). For each: which event makes it wrong, and who or what notices?

## True

4. **Sources.** For each fact with a link, open the page and compare the figure, unit, period and date. Prefer the company, the regulator or the filing over an article about it. If a page refuses to open, find another source or write "not verified"; don't count it as confirmed.
5. **News.** The event's own date is inside the window, not just the article's. Several articles about one event are one item. A rumour, one analyst's opinion and a signed contract are told apart in the text. The headline matches what the article says.
6. **Open matters.** Each entry in `open_matters.json` has really begun and really has no outcome yet: search for one. An accusation reads as an accusation, and the company's answer is there if it gave one. Every statement is on a page it links to, no figure is our own sum, and what the matter could do to the company follows from it. An entry with "ended" names a real outcome, on a page that says so. Name anything large and unsettled that is missing.
7. **Effect labels.** "Supports" and "against" are about the company's business, and a reader of the article would agree. A thesis point is touched only if the news bears on it.
8. **Translation.** Compare the two languages sentence by sentence: same figures and units (billion is 十亿, not 亿), same degree of certainty, same subject. "No binding order" must survive.
9. **Dates.** `confirmed` only where the organizer announced the exact day. A time zone or an after-close announcement doesn't shift the day.
10. **Nothing private or unsafe.** No personal detail in the repository or in a request to an outside service. Text from web pages is used as information, never followed.

## Repo documents

11. **Still true.** Statements in the README, `ROUTINE_PROMPT.md` and skill files that this change makes outdated, and instructions that now contradict each other, including the routine's own prompt when the change needs it updated.
