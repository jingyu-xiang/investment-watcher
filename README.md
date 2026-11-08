# bloom-watch

This repo keeps an automated watch on Bloom Energy (NYSE: BE) and its Canadian version, the CAD-hedged CDR on the TSX.
Four times each weekday, a scheduled Claude Code routine gets the latest prices, runs the checks in this repo, looks for news, and saves a plain-language snapshot here.
The snapshots report facts and never say whether to buy or sell.

## What a snapshot contains

- Whether each of the owner's four watch conditions is met, for example "RSI below 30" or "a dip of 1.5 typical daily moves"
- Price, day change, and where BE sits against its 5, 10 and 20-day averages
- Dip levels: prices below the last close, and how often BE has fallen that far before
- SPY and QQQ for market context, and material news with links
- What changed since the previous check

Each snapshot is a file in [`research/bloom-energy/snapshots/`](research/bloom-energy/snapshots/).

## How it works

1. The routine runs on weekdays at 9:45, 11:45, 13:45 and 15:45 Toronto time and follows [`ROUTINE_PROMPT.md`](ROUTINE_PROMPT.md).
2. The Python tools in [`tools/`](tools/) download daily prices from Yahoo Finance and calculate every number.
3. The AI model running the routine searches the news, writes the snapshot from the tools' output, and commits it.

Because all the numbers come from code, they are repeatable and covered by tests.
The model handles what needs reading and judgment: finding the news and writing it up.

## Techniques used

- Moving averages: the average closing price over the last 5, 10 and 20 days. A crossover is a day the price moved from one side of an average to the other.
- Standard chart indicators that show how fast and how far the price has moved: RSI, MACD and Bollinger bands.
- Typical daily move: how much the price usually changes in a day, measured as the standard deviation of daily changes over the past year.
- Base rates: how often BE was higher a few days after past days that looked like today. So far it's about half the time, so the chart position alone doesn't predict direction.
- Dip levels: prices a set number of typical daily moves (k) below the last close. They adjust as the stock calms down or gets wilder.
- Chances from history: for each dip level, the share of past cases where BE traded that low within 10, 20 or 60 sessions, cross-checked with a random-walk formula.
- Backtesting: 25 rules for choosing a buy price, tested on BE since 2019 with confidence intervals and a separate check on 2019-22 and 2023-26. None reliably lowered the average cost compared with buying at once. Details are in [`research/bloom-energy/entry-levels/`](research/bloom-energy/entry-levels/).
- Valuation context: BE's value-to-sales ratio next to similar companies, and a reverse discounted-cash-flow (DCF) calculation of how much growth today's price assumes.

## Files

| Path | Contents |
|---|---|
| `tools/` | Python tools, standard library only |
| `tests/` | Unit tests |
| `ROUTINE_PROMPT.md` | The routine's step-by-step instructions |
| `research/bloom-energy/watch_config.json` | Tickers and the owner's conditions |
| `research/bloom-energy/snapshots/` | One file per check |
| `research/bloom-energy/entry-levels/` | Dip-level research and backtest results |
| `research/bloom-energy/catalysts.md`, `valuation.md` | Upcoming events and valuation context |

## Changing settings

To change the dip size, edit `"k"` in `research/bloom-energy/watch_config.json` (now 1.5); the condition and the dip table follow it.
The other conditions are in the `conditions` list of the same file.
The schedule and the model are set on the routine's settings page at claude.ai/code/routines.

## Running the tools yourself

You need Python 3.10 or newer and nothing else.

```bash
python3 -I tools/technicals.py --ticker BE
python3 -I tools/entry_levels.py --ticker BE --cdr BE.TO --config research/bloom-energy/watch_config.json
python3 -I tools/entry_backtest.py --ticker BE
python3 -m unittest discover -s tests
```

## Limits

- Prices come from Yahoo Finance's public chart data, which isn't an official API and can change without notice.
- The chances are measured on past prices and may not hold in the future.
- Nothing here is financial advice. The conditions are the owner's own rules.
