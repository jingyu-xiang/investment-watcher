# Why the snapshots judge the price by two years of price-to-sales

The snapshots call a price low, normal or high by ranking today's price-to-sales ratio (P/S) against the stock's own past two years.
This page has the test behind that choice. It was run on 2026-12-29 with [`tools/price_level_backtest.py`](../../tools/price_level_backtest.py), which uses the same functions as the routine.

## The test

- 44 large US stocks, ten years of daily prices, one sample a week.
- At each sample, the P/S is ranked against the stock's own past 1, 2 or 3 years. The lowest third is "low", the highest third is "high".
- The gain over the next 60, 90 or 120 trading days is compared with that stock's own average gain. A stock that simply rose a lot therefore proves nothing.
- A quarterly report counts from the day after it was filed, so no reading uses figures that weren't public yet.

## Results

How many stocks did better than their own average after a low reading, and the median difference in percentage points:

| Window | 60 days later | 90 days later | 120 days later |
|---|---|---|---|
| 1 year | 23 of 43, +0.6 | 22 of 43, +0.8 | 26 of 43, +1.2 |
| **2 years (used)** | 23 of 43, +1.4 | 26 of 43, +3.1 | **30 of 43, +4.7** |
| 3 years | 26 of 40, +1.4 | 27 of 40, +2.5 | 28 of 40, +4.1 |

After a high reading, with the 2-year window, 12 of 42 did better than their own average 120 days later; the median difference was -1.9 points.

What follows from it:

- **It needs about half a year.** After 60 days a low reading was hardly better than a coin flip.
- **Two years was the best window.** One year was clearly weaker. Three years was about as good, but it would call Bloom Energy low only at a small fraction of today's price, so it would almost never say anything.
- **Choosing a window for each stock doesn't help.** The window that had worked best on a stock up to a date was still its best one afterwards for 4 of 15, 7 of 24 and 7 of 24 stocks (three different dates). Luck alone would give about 5, 8 and 8.

Earlier trials, on the same stocks but with every report counted from 45 days after the quarter's end, also looked at the position in the 52-week range, the 200-day average, the past year's gain and P/S divided by growth. None did better, alone or combined with P/S.

## The stocks being watched

| Stock | Half a year after a low reading | After a high reading | So far |
|---|---|---|---|
| Bloom Energy | +12% (107 samples) | +83% (156 samples) | It has pointed the wrong way |
| Palo Alto Networks | +66% (46 samples) | +13% (195 samples) | It has worked |

The snapshots work this out again on every run and say "low confidence" for a stock on which it hasn't worked, or when the 1, 2 and 3-year windows disagree.

## Limits

- 30 of 43 is a modest edge, not a rule. For the other 13 stocks a low reading was followed by less than their usual gain.
- The samples overlap and these stocks tend to rise and fall together, so there is much less independent evidence than the counts suggest.
- The list holds companies that are large today. Ones that failed or shrank are missing, which makes buying at a low price look better than it was.
- P/S ignores profit. A stock can look cheap because its margins or its growth got worse, which is why the snapshot adds a warning to a low verdict when revenue is shrinking or a check in the quarterly report needs a closer look.
- Restated revenue replaces the first published figure, so past readings can differ slightly from what was visible on the day.

## Running it again

```bash
python3 -I tools/price_level_backtest.py --cache-dir data/backtest
```
