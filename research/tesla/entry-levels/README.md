# Entry levels for TSLA: what the data supports

Worked out on 2027-01-01 from TSLA's daily prices, 2010-06-29 to 2026-12-31, with the same tools and method as the other stocks.
The method is explained in [`../../bloom-energy/entry-levels/README.md`](../../bloom-energy/entry-levels/README.md).
Full numbers: [`backtest_results.txt`](backtest_results.txt). The levels of that day: [`example_output_2026-12-31.txt`](example_output_2026-12-31.txt).

This is information about how prices have behaved, not advice. Nothing here says whether to buy TSLA.

## Short answer

- **No rule for waiting lowered the average cost.** Over 20 sessions, waiting for a lower price, and buying at the market if it never came, cost 1.4% to 3.7% more on average than buying at once, for all 25 rules.
- TSLA's 20-session return averaged +4.2% (median +2.1%), and it was up in 56% of cases. A stock that mostly rises punishes waiting.
- How often a level got reached differed by at most 2 points between the years before 2020 and those from 2020 on (second table).

## Main results (20-session window, start days 2011-06-28 to 2026-12-02)

| Rule | Avg cost vs buying now | Median | Cheaper in | Filled |
|---|---|---|---|---|
| Buy equal amounts every day (DCA) | +1.7% | +1.0% | 45% | 100% |
| Limit 0.5 typical moves below | +1.5% | -1.8% | 85% | 85% |
| Limit 1 typical move below | +2.4% | -3.3% | 74% | 74% |
| Limit 1.5 typical moves below | +2.9% | -4.2% | 66% | 64% |
| Limit 2 typical moves below | +3.4% | -4.8% | 59% | 54% |
| Limit 10% below (fixed) | +3.3% | -1.1% | 52% | 41% |
| Limit at the 20-day low | +3.5% | -1.2% | 55% | 41% |
| Re-set daily: 1 move below the previous close | +1.4% | -1.9% | 60% | 97% |
| Re-set daily: 1.5 moves below the previous close | +2.6% | -1.4% | 55% | 76% |
| Signal: RSI(14) closes below 30 | +3.5% | +0.8% | 48% | 18% |
| Signal: a one-day drop of 8% or more | +3.4% | +0.5% | 49% | 26% |
| Hindsight: the lowest close in the window | -8.0% | -6.2% | 84% | - |

## How often a level gets reached

A limit placed `k` typical daily moves below the close, share of cases it traded within 20 sessions:

| k | Depth on that day | Reached (actual) | Random-walk model | Start days before 2020 | From 2020 |
|---|---|---|---|---|---|
| 0.5 | 1.5% | 85% | 91% | 86% | 84% |
| 1 | 3.0% | 74% | 82% | 73% | 74% |
| 1.5 | 4.6% | 64% | 73% | 64% | 64% |
| 2 | 6.1% | 54% | 64% | 55% | 54% |
| 3 | 9.1% | 40% | 48% | 40% | 40% |

## The conditions, on TSLA's history

How often each condition was met, sessions 2011-06-28 to 2026-12-31 (15.5 years):

- TSLA RSI(14) below 30: on 3% of sessions, in 39 separate spells (about 2.5 a year)
- TSLA one-day drop of 8% or more: 64 sessions (1.6%, about 4.1 a year); most recent: 2026-07-23, 2026-11-05, 2026-12-07
- TSLA closes back above its 5-day average: met on 13% of sessions (about 2.6 times a month)
- TSLA trades 1.5 typical daily moves (1-sigma) below the previous close: met on 9.6% of sessions (about 2.0 a month); at least once within 10 / 20 / 60 sessions in 55% / 76% / 95% of cases

## Limits of this analysis

- A different future mix of rises and falls would change the averages.
- Yahoo's prices are adjusted for splits, not for dividends.
- Costs, taxes, currency and interest on waiting cash are ignored, and a limit is assumed to fill whenever the day's low touches it.

## Reproduce

```bash
python3 -I .claude/skills/add-stock/scripts/new_stock.py research tesla
```
