# What "low", "normal" and "high" mean, and what they don't

The snapshots call a price low, normal or high by ranking today's price-to-sales ratio (P/S) against the stock's own past two years.

**This describes the price. It does not predict it.** In the test below, stocks did no better after a low reading than chance would give.

## The test

[`tools/price_level_backtest.py`](../../tools/price_level_backtest.py), run on 2026-12-29:

- 44 large US stocks, one sample a week since December 2016. The median stock has ten years of readings, and 29 of the 44 have nine or more.
- Each P/S is ranked against the stock's own past 1, 2 or 3 years. The lowest third is "low", the highest third "high".
- The gain over the next 60, 90 or 120 trading days is compared with that stock's average gain over the same weeks.
- A quarterly report counts from the day after it was filed, with the figures it had then.

That comparison favours low readings by itself. A low reading tends to sit in a dip of the very price path it is compared with, so it comes out ahead even when nothing predicts anything.
The test is therefore repeated 200 times on shuffled prices: each stock keeps its own daily moves, in a random order.

## Results, 120 trading days later

| Reading | Window | Did better than their own average | On shuffled prices | Median difference | On shuffled prices |
|---|---|---|---|---|---|
| low | 1 year | 26 of 42 (62%) | 66% (50 to 79%) | +1.4 points | +2.9 (0.0 to +5.9) |
| low | **2 years (used)** | 28 of 42 (67%) | 69% (50 to 81%) | +4.4 points | +4.1 (+0.1 to +7.4) |
| low | 3 years | 31 of 42 (74%) | 71% (55 to 85%) | +4.8 points | +4.8 (+0.9 to +8.9) |
| high | 1 year | 17 of 43 (40%) | 34% (19 to 49%) | -2.4 points | -2.8 (-5.7 to -0.2) |
| high | **2 years (used)** | 14 of 42 (33%) | 31% (20 to 48%) | -1.9 points | -3.4 (-6.5 to -0.6) |
| high | 3 years | 11 of 41 (27%) | 29% (17 to 44%) | -1.9 points | -4.0 (-6.9 to -0.9) |

The brackets hold 90% of the shuffled runs. Every result lies inside them, also after 60 and 90 days.

## A correction

An earlier version of this test had no shuffled prices, and its result (30 of 43 stocks, +4.7 points) was taken as evidence that buying at a low P/S works. It isn't.
That version also used revenue as restated years later, and missed revenue before 2018 and share counts from years with a loss, because companies used other tags for them.

## Why use it at all

It answers a narrower question honestly: compared with its own recent past, how much are people paying for this company's sales? That is a reason to look closer or to be careful, not a reason to expect a gain.

- **P/S** because revenue is there every quarter, also for companies without a profit.
- **Two years** is a choice, not a result. One year is only the latest mood. With three years, Bloom Energy would count as low only at about a sixth of today's price, so the verdict would hardly ever change.
- **A third on each side**, "close to a limit" within 5 points, and at least 200 values in a window are round numbers, not tested limits.

## Limits

- P/S ignores profit. A stock can look cheap because its margins or its growth got worse, which is why a low verdict comes with a warning when revenue is shrinking or a check in the quarterly report needs a closer look.
- The share count comes from the first page of each report. Companies with two share classes don't give one, so the average from the income statement is used, which lags when many shares are issued.
- The test can't rule out a small effect. With 44 stocks that rise and fall together, only a large one would stand out from chance.
