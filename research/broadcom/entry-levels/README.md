# Entry levels for AVGO: what the data supports

Worked out on 2026-12-29 from AVGO's daily prices, 2009-08-06 to 2026-12-29, with the same tools and method as the other stocks.
The method is explained in [`../../bloom-energy/entry-levels/README.md`](../../bloom-energy/entry-levels/README.md).
Full numbers: [`backtest_results.txt`](backtest_results.txt). The levels of that day: [`example_output_2026-12-29.txt`](example_output_2026-12-29.txt).

This is information about how prices have behaved, not advice. Nothing here says whether to buy AVGO.

## Short answer

- **No rule for waiting lowered the average cost.** Over 20 sessions, waiting for a lower price, and buying at the market if it never came, cost 0.6% to 2.8% more on average than buying at once, for all 25 rules.
- AVGO's 20-session return averaged +3.0% (median +2.7%), and it was up in 63% of cases. A stock that mostly rises punishes waiting.
- How often a level got reached differed by at most 3 points between the years before 2020 and those from 2020 on (second table).

## Main results (20-session window, start days 2010-08-06 to 2026-11-30)

| Rule | Avg cost vs buying now | Median | Cheaper in | Filled |
|---|---|---|---|---|
| Buy equal amounts every day (DCA) | +1.4% | +1.2% | 39% | 100% |
| Limit 0.5 typical moves below | +0.6% | -1.1% | 85% | 84% |
| Limit 1 typical move below | +0.9% | -2.1% | 74% | 73% |
| Limit 1.5 typical moves below | +1.2% | -2.8% | 64% | 62% |
| Limit 2 typical moves below | +1.5% | -3.1% | 57% | 53% |
| Limit 10% below (fixed) | +2.3% | +2.2% | 40% | 20% |
| Limit at the 20-day low | +1.9% | -0.1% | 51% | 35% |
| Re-set daily: 1 move below the previous close | +0.6% | -1.1% | 60% | 96% |
| Re-set daily: 1.5 moves below the previous close | +1.4% | -0.6% | 53% | 76% |
| Signal: RSI(14) closes below 30 | +2.7% | +2.4% | 39% | 8% |
| Signal: a one-day drop of 5% or more | +2.2% | +1.6% | 42% | 26% |
| Hindsight: the lowest close in the window | -4.9% | -3.5% | 83% | - |

## How often a level gets reached

A limit placed `k` typical daily moves below the close, share of cases it traded within 20 sessions:

| k | Depth on that day | Reached (actual) | Random-walk model | Start days before 2020 | From 2020 |
|---|---|---|---|---|---|
| 0.5 | 1.6% | 84% | 91% | 85% | 83% |
| 1 | 3.1% | 73% | 82% | 74% | 71% |
| 1.5 | 4.7% | 62% | 73% | 63% | 61% |
| 2 | 6.3% | 53% | 65% | 54% | 51% |
| 3 | 9.4% | 37% | 49% | 38% | 35% |

## The conditions, on AVGO's history

How often each condition was met, sessions 2010-08-06 to 2026-12-29 (16.4 years):

- AVGO RSI(14) below 30: on 1% of sessions, in 22 separate spells (about 1.3 a year)
- AVGO one-day drop of 5% or more: 80 sessions (1.9%, about 4.9 a year); most recent: 2026-11-05, 2026-11-20, 2026-12-04
- AVGO closes back above its 5-day average: met on 14% of sessions (about 2.8 times a month)
- AVGO trades 1.5 typical daily moves (1-sigma) below the previous close: met on 10.2% of sessions (about 2.1 a month); at least once within 10 / 20 / 60 sessions in 56% / 76% / 95% of cases

## Limits of this analysis

- A different future mix of rises and falls would change the averages.
- Yahoo's prices are adjusted for splits, not for dividends.
- Costs, taxes, currency and interest on waiting cash are ignored, and a limit is assumed to fill whenever the day's low touches it.

## Reproduce

```bash
python3 -I .claude/skills/add-stock/scripts/new_stock.py research broadcom
```
