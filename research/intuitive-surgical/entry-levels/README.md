# Entry levels for ISRG: what the data supports

Worked out on 2026-12-31 from ISRG's daily prices, 2000-06-16 to 2026-12-31, with the same tools and method as the other stocks.
The method is explained in [`../../bloom-energy/entry-levels/README.md`](../../bloom-energy/entry-levels/README.md).
Full numbers: [`backtest_results.txt`](backtest_results.txt). The levels of that day: [`example_output_2026-12-31.txt`](example_output_2026-12-31.txt).

This is information about how prices have behaved, not advice. Nothing here says whether to buy ISRG.

## Short answer

- **No rule for waiting lowered the average cost.** Over 20 sessions, waiting for a lower price, and buying at the market if it never came, cost 0.4% to 2.0% more on average than buying at once, for all 25 rules.
- ISRG's 20-session return averaged +2.3% (median +2.0%), and it was up in 59% of cases. A stock that mostly rises punishes waiting.
- How often a level got reached differed by at most 7 points between the years before 2020 and those from 2020 on (second table).

## Main results (20-session window, start days 2001-06-18 to 2026-12-02)

| Rule | Avg cost vs buying now | Median | Cheaper in | Filled |
|---|---|---|---|---|
| Buy equal amounts every day (DCA) | +1.0% | +0.9% | 42% | 100% |
| Limit 0.5 typical moves below | +0.5% | -1.1% | 85% | 85% |
| Limit 1 typical move below | +0.9% | -2.0% | 73% | 72% |
| Limit 1.5 typical moves below | +1.2% | -2.6% | 63% | 61% |
| Limit 2 typical moves below | +1.4% | -2.6% | 56% | 50% |
| Limit 10% below (fixed) | +1.8% | +1.3% | 45% | 25% |
| Limit at the 20-day low | +1.4% | -0.7% | 54% | 39% |
| Re-set daily: 1 move below the previous close | +0.8% | -1.0% | 59% | 92% |
| Re-set daily: 1.5 moves below the previous close | +1.3% | -0.6% | 54% | 66% |
| Signal: RSI(14) closes below 30 | +1.8% | +1.4% | 44% | 16% |
| Signal: a one-day drop of 4% or more | +1.8% | +0.8% | 47% | 42% |
| Hindsight: the lowest close in the window | -5.7% | -3.6% | 84% | - |

## How often a level gets reached

A limit placed `k` typical daily moves below the close, share of cases it traded within 20 sessions:

| k | Depth on that day | Reached (actual) | Random-walk model | Start days before 2020 | From 2020 |
|---|---|---|---|---|---|
| 0.5 | 1.1% | 85% | 91% | 85% | 86% |
| 1 | 2.3% | 72% | 82% | 71% | 75% |
| 1.5 | 3.4% | 61% | 73% | 59% | 64% |
| 2 | 4.6% | 50% | 65% | 48% | 55% |
| 3 | 6.9% | 35% | 48% | 33% | 40% |

## The conditions, on ISRG's history

How often each condition was met, sessions 2001-06-18 to 2026-12-31 (25.5 years):

- ISRG RSI(14) below 30: on 3% of sessions, in 61 separate spells (about 2.4 a year)
- ISRG one-day drop of 4% or more: 264 sessions (4.1%, about 10.4 a year); most recent: 2026-08-20, 2026-09-08, 2026-12-10
- ISRG closes back above its 5-day average: met on 13% of sessions (about 2.8 times a month)
- ISRG trades 1.5 typical daily moves (1-sigma) below the previous close: met on 8.6% of sessions (about 1.8 a month); at least once within 10 / 20 / 60 sessions in 48% / 66% / 91% of cases

## Limits of this analysis

- A different future mix of rises and falls would change the averages.
- Yahoo's prices are adjusted for splits, not for dividends.
- Costs, taxes, currency and interest on waiting cash are ignored, and a limit is assumed to fill whenever the day's low touches it.

## Reproduce

```bash
python3 -I .claude/skills/add-stock/scripts/new_stock.py research intuitive-surgical
```
