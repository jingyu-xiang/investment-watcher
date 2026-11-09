# Entry levels for PANW: what the data supports

Research done 2026-11-09 on PANW daily prices from the IPO (2012-07-20) to 2026-11-06, with the same tools and method as BE.
The method is explained in [`../../bloom-energy/entry-levels/README.md`](../../bloom-energy/entry-levels/README.md).
Full numbers: [`backtest_results.txt`](backtest_results.txt). Today's levels: [`example_output_2026-11-06.txt`](example_output_2026-11-06.txt).

This is information about how prices have behaved, not advice. Nothing here says whether to buy PANW.

## Short answer

1. **No level rule lowered the average cost.** Over a 20-session window, waiting for a lower price (and buying at the market if it never came) cost 0.4% to 2.9% more on average than buying at once, for all 25 rules. That held before and after 2020. Limit orders were cheaper in 38-84% of cases, but the rallies they missed were bigger than the dips they caught.
2. **PANW rose more steadily than BE.** Its 20-session return averaged +2.9% with a median of +3.0%, and it was up in 62% of windows (BE: +8.2%, +1.5%, 53%). So waiting cost money more often than with BE, and saved less when it worked.
3. **How often a level gets reached is still predictable.** For levels set k typical daily moves below the close, the fill rates were almost the same before and after 2020. The random-walk formula runs 7 to 13 points high on PANW, because a rising stock touches levels below it less often.

## Main results (20-session window, start days 2013-07 to 2026-10)

| Rule | Avg cost vs buying now | Median | Cheaper in | Filled |
|---|---|---|---|---|
| Buy equal amounts every day (DCA) | +1.3% | +1.4% | 41% | 100% |
| Limit 0.5 typical moves below | +0.7% | -1.2% | 84% | 84% |
| Limit 1 typical move below | +1.1% | -2.3% | 74% | 73% |
| Limit 1.5 typical moves below | +1.5% | -3.1% | 64% | 62% |
| Limit 2 typical moves below | +1.8% | -3.5% | 56% | 52% |
| Limit 10% below (fixed) | +2.4% | +2.2% | 42% | 26% |
| Limit at the 20-day low | +2.3% | +0.4% | 49% | 35% |
| Re-set daily: 1 move below the previous close | +0.4% | -1.2% | 60% | 96% |
| Re-set daily: 1.5 moves below the previous close | +1.3% | -1.0% | 56% | 75% |
| Signal: RSI(14) closes below 30 | +2.5% | +2.3% | 41% | 16% |
| Signal: one-day drop of 10% or more | +2.9% | +2.9% | 38% | 5% |
| Hindsight: the lowest close in the window | -5.6% | -3.8% | 83% | - |

PANW's typical daily move is 3.2% now (median over its history: 2.5%), against about 7% for BE. The closest to free was again the limit that re-sets each day one typical move below the previous close: +0.4% on average, with an interval of 0.0% to +0.8%.

## How often a level gets reached

A limit placed `k` typical daily moves below the close, share of cases it traded within 20 sessions:

| k | Depth today | Reached (actual) | Random-walk model | Before 2020 | From 2020 |
|---|---|---|---|---|---|
| 0.5 | 1.6% | 84% | 91% | 84% | 85% |
| 1 | 3.2% | 73% | 82% | 72% | 74% |
| 1.5 | 4.8% | 62% | 73% | 60% | 63% |
| 2 | 6.4% | 52% | 65% | 51% | 54% |
| 3 | 9.6% | 38% | 49% | 36% | 40% |

## The conditions copied from BE, on PANW's history

PANW starts with the same four conditions as BE, because you asked for the same metrics. Here is how often each was met on PANW from 2013-07 to 2026-11 (13.3 years):

| Condition | PANW | BE (2019-2026), for comparison |
|---|---|---|
| RSI(14) below 30 | 4% of sessions, about 2.6 spells a year | 5%, about 2.9 a year |
| One-day drop of 10% or more | 8 sessions in 13 years, about 0.6 a year; the last was 2024-02-21 | about 6.7 a year |
| Closes back above its 5-day average | about 2.6 times a month | about 2.8 times a month |
| Trades 1.5 typical moves below the previous close (k = 1.5) | 10.5% of sessions, about 2.2 a month | 9.2%, about 1.9 a month |

The dip rule carries over well because it scales with each stock's own volatility. The 10% drop does not: it is a common day for BE and a rare one for PANW. Nov 5, 2026 (-9.6%) just missed it.
A one-day drop as common on PANW as 10% is on BE (2.7% of sessions) is about 4.5%. A 5% drop happened on 74 sessions, about 5.6 times a year. Whether to change the threshold is your call; the config keeps 10% for now.

## Today's dip levels (close 2026-11-06, US$313.84)

| k | PANW US$ | CDR C$ | Below | Reached within 20 sessions |
|---|---|---|---|---|
| 0.5 | 308.80 | 36.12 | 1.6% | 84% |
| 1 | 303.75 | 35.53 | 3.2% | 73% |
| **1.5 (your condition)** | 298.71 | 34.94 | 4.8% | 62% |
| 2 | 293.66 | 34.35 | 6.4% | 52% |
| 3 | 283.58 | 33.17 | 9.6% | 38% |

The CDR levels use Friday's ratio of C$36.71 to US$313.84 (0.11697).

## Limits of this analysis

- Most of PANW's biggest drops were earnings reactions (for example -28.4% on 2024-02-21). The next report is on 2026-11-18, after the close. See [`../catalysts.md`](../catalysts.md).
- The 2013-2026 history is mostly a long rise, about 8 times since the end of 2019. A different future mix of rallies and falls would change the averages.
- Yahoo's prices are adjusted for the 3-for-1 split in 2022 and the 2-for-1 split in 2024.
- The CDR's own history on the TSX starts 2025-12-22. Its levels are converted from PANW's with the current price ratio.
- Costs, taxes, currency and interest on waiting cash are ignored, and a limit is assumed to fill whenever the day's low touches it.

## Reproduce

```bash
export TZ=America/Toronto
python3 -I tools/technicals.py --ticker PANW --data-dir data/yahoo
python3 -I tools/technicals.py --ticker PANW.TO --data-dir data/yahoo
python3 -I tools/entry_backtest.py --ticker PANW --data-dir data/yahoo --windows 10,20,60 --split 2020-01-01 --calibration --config research/palo-alto-networks/watch_config.json
python3 -I tools/entry_levels.py --ticker PANW --cdr PANW.TO --data-dir data/yahoo --config research/palo-alto-networks/watch_config.json
```
