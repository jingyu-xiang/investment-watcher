# Entry levels for GOOGL: what the data supports

Worked out on 2026-12-29 from GOOGL's daily prices, 2004-08-19 to 2026-12-29, with the same tools and method as the other stocks.
The method is explained in [`../../bloom-energy/entry-levels/README.md`](../../bloom-energy/entry-levels/README.md).
Full numbers: [`backtest_results.txt`](backtest_results.txt). The levels of that day: [`example_output_2026-12-29.txt`](example_output_2026-12-29.txt).

This is information about how prices have behaved, not advice. Nothing here says whether to buy GOOGL.

## Short answer

- **No rule for waiting lowered the average cost.** Over 20 sessions, waiting for a lower price, and buying at the market if it never came, cost 0.5% to 1.7% more on average than buying at once, for all 25 rules.
- GOOGL's 20-session return averaged +1.7% (median +1.8%), and it was up in 60% of cases. A stock that mostly rises punishes waiting.
- How often a level got reached differed by at most 3 points between the years before 2020 and those from 2020 on (second table).

## Main results (20-session window, start days 2005-08-18 to 2026-11-30)

| Rule | Avg cost vs buying now | Median | Cheaper in | Filled |
|---|---|---|---|---|
| Buy equal amounts every day (DCA) | +0.8% | +0.9% | 41% | 100% |
| Limit 0.5 typical moves below | +0.6% | -0.9% | 83% | 83% |
| Limit 1 typical move below | +0.8% | -1.6% | 72% | 72% |
| Limit 1.5 typical moves below | +1.1% | -2.1% | 63% | 62% |
| Limit 2 typical moves below | +1.2% | -2.5% | 56% | 52% |
| Limit 10% below (fixed) | +1.5% | +1.6% | 41% | 16% |
| Limit at the 20-day low | +1.3% | -0.3% | 52% | 38% |
| Re-set daily: 1 move below the previous close | +0.7% | -0.7% | 59% | 94% |
| Re-set daily: 1.5 moves below the previous close | +1.2% | -0.4% | 53% | 72% |
| Signal: RSI(14) closes below 30 | +1.4% | +1.4% | 42% | 16% |
| Signal: a one-day drop of 4% or more | +1.7% | +1.2% | 44% | 29% |
| Hindsight: the lowest close in the window | -4.2% | -2.9% | 84% | - |

## How often a level gets reached

A limit placed `k` typical daily moves below the close, share of cases it traded within 20 sessions:

| k | Depth on that day | Reached (actual) | Random-walk model | Start days before 2020 | From 2020 |
|---|---|---|---|---|---|
| 0.5 | 1.1% | 83% | 91% | 82% | 85% |
| 1 | 2.2% | 72% | 82% | 71% | 74% |
| 1.5 | 3.3% | 62% | 73% | 61% | 63% |
| 2 | 4.4% | 52% | 65% | 51% | 54% |
| 3 | 6.6% | 39% | 49% | 38% | 40% |

## The conditions, on GOOGL's history

How often each condition was met, sessions 2005-08-18 to 2026-12-29 (21.3 years):

- GOOGL RSI(14) below 30: on 2% of sessions, in 54 separate spells (about 2.5 a year)
- GOOGL one-day drop of 4% or more: 126 sessions (2.3%, about 5.9 a year); most recent: 2026-08-05, 2026-10-29, 2026-11-16
- GOOGL closes back above its 5-day average: met on 12% of sessions (about 2.6 times a month)
- GOOGL trades 1.5 typical daily moves (1-sigma) below the previous close: met on 9.8% of sessions (about 2.1 a month); at least once within 10 / 20 / 60 sessions in 51% / 72% / 95% of cases

## Limits of this analysis

- A different future mix of rises and falls would change the averages.
- Yahoo's prices are adjusted for splits, not for dividends.
- Costs, taxes, currency and interest on waiting cash are ignored, and a limit is assumed to fill whenever the day's low touches it.

## Reproduce

```bash
python3 -I .claude/skills/add-stock/scripts/new_stock.py research alphabet
```
