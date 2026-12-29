# Numbers and reasoning

Every figure right, and every conclusion no stronger than its evidence. Work from the source, not from the code's own output: agreeing with itself proves nothing.

Two errors that once passed every test here show what to look for. PANW's history was worked out with its 2013 share count until 2021, because the company had moved to another tag; the independent check used the same tag and agreed. And a backtest that seemed to show an edge gave the same result on shuffled prices.

## Calculation

1. **Recomputed.** Start from `check.txt`. For each figure in the target it doesn't cover (other tools, quarterly reports, README claims), work it out another way from raw data. Where the check and the tool rely on the same field, find a second source for that field: agreement may only mean they share the mistake. For a quarterly report, use the filing's own income statement, balance sheet and cash flow pages.
2. **Known at the time.** A value used for day *d* was public before *d*: revenue and share counts by filing date, and *as first published*, since restated figures leak the future. A rank excludes the day itself. A forward gain starts after the reading.
3. **The whole history.** The series starts where the documentation says it does. Company tags change over the years (revenue changed tag in 2018), Yahoo turns long ranges into weekly bars, and gaps get skipped silently. For each input, print the first date, the count, and the age of the newest value *throughout* the history, for more than one stock.
4. **Like with like.** Splits applied to prices and shares alike. A quarter, a year so far and a full year kept apart. Fraction, percent and percentage points; US$ and C$; millions and units. A CDR conversion uses prices of the same moment. Fiscal quarters differ by company.
5. **Which bar.** During the session the last bar is live and unfinished. For each figure, say whether it means now, the last completed close or that day's low, and whether the text says the same.
6. **Edges.** Exactly on a limit; rounding that turns 99.8% into 100% or a small loss into -0.0%; zero or negative revenue; a stock with a short history; ties.
7. **Missing is not zero.** A failed download, a missing tag or a failed step ends as "not available". It never becomes 0, "none", "no news", or last run's file passed off as today's.

## State

8. **Across runs.** The first run ever, the same run twice, a run that failed half-way, a changed condition id, a weekend, a holiday in one country only, a half day, the first run after a new filing or a split. What does "since the last one" compare with in each?

## Reasoning

9. **The claim follows.** For every sentence that concludes something: name the figure behind it, then try to state a situation where the figure holds and the sentence is false. A past frequency isn't a forecast; "reached in 67% of cases" isn't "will reach"; an average hides its spread.
10. **Strength of evidence.** For any claim that something works, first run the same test on data where nothing can work, such as the same daily moves in random order; only a result well outside that range counts. Then: how many *independent* cases, given that weekly samples of half-year gains overlap and stocks move together? How many alternatives were tried before this one won? Which companies are missing from the sample? Does the text give the reader that much doubt?
11. **Docs match the code.** Run what the README and `research/*/README.md` report, and compare each number. Every threshold in the code has its reason written down.
12. **Tests bite.** For each rule in the change, break it in a copy and run the tests. A rule that can be broken while the tests stay green isn't tested.
