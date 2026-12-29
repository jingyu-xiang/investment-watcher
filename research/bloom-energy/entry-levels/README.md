# Entry levels for BE: what the data supports

Research done 2026-11-08 on BE daily prices from the IPO (2018-07-25) to 2026-11-06.
Code: `tools/entry_levels.py` (daily calculator) and `tools/entry_backtest.py` (full comparison).
Full numbers: [`backtest_results.txt`](backtest_results.txt).

This is information about how prices have behaved, not advice. Nothing here says whether to buy BE.

## The question

Picking a buy level such as C$12.20 by hand takes effort and has to be redone as the price moves.
Is there a scientific way to compute a "sweet spot"?

## Short answer

1. **No level rule lowered the average cost.** Suppose you had decided to buy within the next 20 trading days.
   Waiting for a lower price, then buying at the market if it never came, cost *more* on average than buying right away.
   That held for 25 rules across 10, 20 and 60-day windows, with one exception that is within chance (see below).
   Limit orders were cheaper in most individual cases (54-86%), but the rallies they missed were bigger than the dips they caught.
   This is the single-stock version of Vanguard's finding that investing at once beats spreading it out about two-thirds of the time.
2. **What history does pin down is how often a level gets reached.** Take a level set "k typical daily moves"
   below the last close. How often it trades within the next 10, 20 or 60 sessions has been steady in
   calm and stormy periods and in both halves of the history. It also matches a simple random-walk formula to within about 5 points.
3. So the scientific version of a "sweet spot" is a **choice on a trade-off curve**, not a price that the data reveals:
   a deeper level gives a bigger discount if it fills, a lower chance of filling, and a bigger miss if BE runs away.
   The new tool computes that curve every run, so the level never has to be worked out by hand.

## How the test works

- For every trading day *t* since 2019-07-26 (the first year is needed to measure volatility), a buy order is placed after the close at a level set by a rule.
- If the order fills within *W* sessions, the price paid is the level, or the open if the stock gapped below it.
- If it doesn't fill, the investor buys at the close on the last day of the window.
  Every rule ends fully invested, so comparing cost per share is fair.
- Result for each rule: cost versus buying at the close on day *t*. Negative means cheaper.
  Reported as mean, median, share of cases cheaper, and fill rate.
  The 95% intervals are a block bootstrap (blocks of *W* days), because overlapping windows are not independent.
- Nothing was tuned. 2019-2022 and 2023-2026 are reported separately as a check.
- Over this period, BE's 20-session return averaged **+8.2%**, but the median was only +1.5%: big up-moves pull the average up. That skew is the reason waiting costs on average.

## Main results (20-session window)

| Rule | Avg cost vs buying now | Median | Cheaper in | Filled |
|---|---|---|---|---|
| Buy at today's close | 0 | 0 | - | 100% |
| Buy equal amounts every day (DCA) | +2.7% | +0.2% | 49% | 100% |
| Limit 0.5 typical moves below | +2.9% | -2.8% | 86% | 86% |
| Limit 1 typical move below | +3.8% | -5.1% | 77% | 76% |
| Limit 1.5 typical moves below | +4.9% | -7.3% | 69% | 67% |
| Limit 2 typical moves below | +6.0% | -8.4% | 62% | 57% |
| Limit 10% below (fixed) | +5.0% | -10.0% | 66% | 63% |
| Limit at the 20-day low | +6.3% | -2.4% | 58% | 46% |
| Limit at the Bollinger lower band | +6.0% | -2.2% | 58% | 47% |
| Ladder: thirds at 0.5 / 1 / 1.5 moves | +3.3% | -5.0% | 72% | 77% |
| Re-set daily: 1 move below the previous close | +1.1% | -3.7% | 64% | 98% |
| Re-set daily: 1.5 moves below the previous close | +1.7% | -5.1% | 61% | 74% |
| Signal: RSI(14) closes below 30 | +7.6% | +0.6% | 49% | 20% |
| Signal: one-day drop of 10% or more | +5.9% | -1.3% | 52% | 34% |
| Signal: close crosses above the 5-day average | +2.3% | +1.8% | 39% | 100% |
| Hindsight: the lowest close in the window | -13.0% | -11.6% | 85% | - |

"Typical move" = the 1-sigma daily move the snapshot already shows (about 7.0% for BE now).

What stands out:
- **The re-set-daily limits came closest to free.** Each day a limit sits a fixed number of typical moves below the previous close, so it follows the price. It almost always filled, at a typical 3.7% below the starting price. Its average cost (+1.1%) is not statistically different from buying at once.
- **Deep fixed levels and support levels did worst.** They filled less than half the time and missed the big rallies.
- **As buy triggers, your RSI < 30 condition was the most costly rule tested, and the 10%-drop condition cost more than most limits.** They fire in only 20-34% of windows, and BE often rose a lot in between.
- **With 75 rule/window combinations tested, a few will look good by chance.** The only negative average (re-set daily 1.5 moves, 60 days: -1.0%, interval -4.2% to +2.9%; -2.7% in 2019-2022 but +0.7% in 2023-2026) is not significant.

## How often a level gets reached (the part a routine can use)

A limit placed `k` typical daily moves below the close: share of cases it traded within 20 sessions (BE, start days 2019-07 to 2026-10):

| k | Depth today | Reached (actual) | Random-walk model | 2019-2022 | 2023-2026 |
|---|---|---|---|---|---|
| 0.5 | 3.5% | 86% | 91% | 86% | 87% |
| 1 | 7.0% | 76% | 82% | 76% | 77% |
| 1.5 | 10.5% | 67% | 73% | 67% | 67% |
| 2 | 14.0% | 57% | 63% | 56% | 59% |
| 3 | 21.1% | 41% | 46% | 39% | 43% |

- The model is the reflection-principle formula P = 2·Φ(ln(1−depth) / (σ·√N)), which assumes a driftless random walk. It runs about 5 points high. Simulated random walks show the same gap, because a daily low only samples the intraday path.
- Levels based on 20-day volatility filled only 71% (k=1) right after volatile spells, against 86% in calm spells, so the tool uses 1-year volatility.

**Your earlier level, C$12.20** (replaced on 2026-11-08, see below), was about US$156.10 for BE, 9.9% below Friday's close, or 1.41 typical moves.
At that depth BE traded within 10 / 20 / 60 sessions in **58% / 68% / 81%** of past cases.
It also sits right at the 20-day low (US$156.00 on Nov 5).

## What the new tool prints

`tools/entry_levels.py` runs after `tools/technicals.py`. It reuses the cached Yahoo data and prints, for k = 0.5, 1, 1.5, 2 and 3:
- the level in US$ (BE) and C$ (CDR), anchored on the last completed close so it doesn't move during the day
- the historical chance it trades within 10 / 20 / 60 sessions, plus the random-walk cross-check
- the chance it trades in the very next session
- where BE was 20 sessions later in the cases it was missed

It also gives the same figures for any `price_at_or_below` condition in `watch_config.json`, and a base-rate line.
Example from 2026-11-06: [`example_output_2026-11-06.txt`](example_output_2026-11-06.txt).

## Routine changes (decided 2026-11-08)

Since 2026-12-29 the snapshots show only the row for your own dip size, with what waiting for it cost on average.

1. **Each snapshot gets a "Dip levels" section.** Step 4b of `ROUTINE_PROMPT.md` runs `tools/entry_levels.py`, and the snapshot shows its table, with your row marked.
2. **The C$12.20 condition is replaced by a dip rule that redraws itself every session:**
   "BE trades k typical daily moves below the previous close", with **k = 1.5**.
   - Each session the level is the previous close × (1 − 1.5 × the 1-sigma daily move).
     From Friday 2026-11-06 (close US$173.24, 1-sigma 7.0%), Monday's level is US$155.00, about C$12.11.
   - The condition is MET if BE trades at or below that level at any time during the session.
   - History (2019-2026): met on 9% of sessions, about twice a month. It was met at least once within 10 / 20 / 60 sessions in 51% / 74% / 95% of cases.
     As a buy rule over 20 sessions it cost +1.7% on average versus buying at once (interval -1.1% to +5.1%, so not clearly different from zero), with a median of -5.1%.
3. The catalyst list is not added to snapshots. `catalysts.md` is kept for reference.

How often the dip rule is met, by k:

| k | Share of sessions | About |
|---|---|---|
| 1 | 24% | 5 times a month |
| **1.5 (current)** | 9% | twice a month |
| 2 | 4% | once a month |

### Changing k

k lives in one place: the `"k"` field of the `be_dip_k_sigma` condition in `research/bloom-energy/watch_config.json`.
Change that number (for example to 2) and everything follows on the next run:
- the condition's label and its level (`tools/conditions.py`)
- the marked row and the "Your dip rule" figures in the dip-levels table (`tools/entry_levels.py`)

Any k works, not only the rows shown above. A k the table doesn't list is added to it automatically.
The routine itself never changes k.

## Limits of this analysis

- One stock, about 7 years, with two huge rallies (2020, 2025-26) and long falls (2018-19, 2021-23). The past mix of rallies and dips will not repeat exactly.
- If BE's future drift were zero, every rule would cost about zero on average. If it were negative, waiting would help. These rules are really bets on direction, which the history cannot forecast: the routine's base rates show about 50/50 for next-day and next-week direction.
- Costs, taxes, currency and interest on cash waiting to be invested are ignored. A 20-session wait earns roughly 0.3% in a savings account.
- Fills assume a limit fills whenever the day's low touches it. In practice an order at exactly the low may not fill.

## Sources for the method

- Vanguard on lump sum vs spreading out (via [Morningstar](https://www.morningstar.com.au/insights/personal-finance/251126/dollar-cost-averaging-vs-lump-sum-investing))
- Limit orders fill mostly when the price keeps going against you ([CFA Institute](https://blogs.cfainstitute.org/marketintegrity/2015/09/29/are-investors-getting-rolled-study-shows-whether-hft-worsens-adverse-selection/))
- Technical trading rules after costs ([Park & Irwin 2007](https://econpapers.repec.org/RePEc:bla:jecsur:v:21:y:2007:i:4:p:786-826))
- RSI < 30 works better on indexes than on single stocks ([StockCharts tests](https://stockcharts.com/articles/arthurhill/2016/07/systemtrader---testing-a-basic-mean-reversion-system---catch-the-knife-or-wait-for-the-bounce-.html))

## Reproduce

```bash
export TZ=America/Toronto
python3 -I tools/technicals.py --ticker BE --data-dir data/yahoo     # caches the bars
python3 -I tools/entry_backtest.py --ticker BE --data-dir data/yahoo --windows 10,20,60 > research/bloom-energy/entry-levels/backtest_results.txt
python3 -I tools/entry_levels.py --ticker BE --cdr BE.TO --data-dir data/yahoo --config research/bloom-energy/watch_config.json
python3 -m unittest discover -s tests -v
```
