# investment-watcher

This repo keeps an automated watch on a short list of US stocks and their Canadian versions, the CAD-hedged CDRs on the TSX.
Four times each weekday, a scheduled Claude Code routine gets the latest prices, runs the checks in this repo, looks for news, and saves a plain-language snapshot for each stock.
The snapshots report facts and never say whether to buy or sell.

The stocks are listed in [`watchlist.json`](watchlist.json): now Bloom Energy (BE) and Palo Alto Networks (PANW). Each one has its own folder under [`research/`](research/).

## What a snapshot contains

- Whether each of the owner's watch conditions for that stock is met, for example "RSI below 30" or "a dip of 1.5 typical daily moves"
- Price, day change, and where the stock sits against its 5, 10 and 20-day averages, with the CDR alongside
- Dip levels: prices below the last close, and how often the stock has fallen that far before
- SPY and QQQ for market context, and material news with links
- What changed since the previous check

## What a quarterly report contains

Snapshots follow the price. The quarterly report looks at the company behind it, once per 10-Q or 10-K, and is saved in `research/<stock>/quarterly/`:

- Four checks, each marked OK or LOOK CLOSER, with the numbers and why they matter: does profit turn into cash, is there cash left after investment and stock pay, is the company waiting longer to be paid, and does revenue depend on a few customers
- The last five quarters side by side
- Valuation next to similar companies, and how fast revenue would have to grow for today's price to make sense

LOOK CLOSER means a fixed rule was triggered, not that something is wrong. The rules are constants at the top of [`tools/quarterly_report.py`](tools/quarterly_report.py).

## How it works

1. The routine runs on weekdays at 10:30, 12:30, 14:30 and 15:30 Toronto time and follows [`ROUTINE_PROMPT.md`](ROUTINE_PROMPT.md). The 15:30 run adds the next-session odds, leaving time to react before the 16:00 close.
2. It runs [`tools/run_watch.py`](tools/run_watch.py) once. That script runs the Python tools for every stock in the watchlist, in order, and they download daily prices from Yahoo Finance and calculate every number.
3. The AI model running the routine searches the news, writes each snapshot from the tools' output, and commits them.
4. After saving the snapshots, it checks whether a company has filed a new 10-Q or 10-K. If so, it copies the customer shares and revenue guidance from the filing into `filing_notes.json`, with links, and [`tools/quarterly_report.py`](tools/quarterly_report.py) writes the report.
5. A GitHub Action, [`prune-snapshots.yml`](.github/workflows/prune-snapshots.yml), runs after each of those commits and deletes the oldest snapshots, so each stock's folder keeps only its newest 30. Deleted snapshots can still be found in the git history.
6. Another Action, [`land-routine-runs.yml`](.github/workflows/land-routine-runs.yml), makes sure every run reaches `main`. A cloud session starts on its own `claude/...` branch, and the model has sometimes pushed there instead. When that happens, the Action adds the run to `main`. It only accepts changes under `research/`, and shows as failed in the Actions tab if it can't add a run.

Because all the numbers come from code, they are repeatable and covered by tests.
The model handles what needs reading and judgment: finding the news and writing it up.

## Techniques used

- Moving averages: the average closing price over the last 5, 10 and 20 days. A crossover is a day the price moved from one side of an average to the other.
- Standard chart indicators that show how fast and how far the price has moved: RSI, MACD and Bollinger bands.
- Typical daily move: how much the price usually changes in a day, measured as the standard deviation of daily changes over the past year.
- Base rates: how often the stock was higher a few days after past days that looked like today. For BE and PANW it has been about the same as on any other day, so the chart position alone doesn't predict direction.
- Dip levels: prices a set number of typical daily moves (k) below the last close. They adjust as the stock calms down or gets wilder.
- Chances from history: for each dip level, the share of past cases where the stock traded that low within 10, 20 or 60 sessions, cross-checked with a random-walk formula.
- Backtesting: 25 rules for choosing a buy price, tested on each stock's history with confidence intervals and a separate check on an earlier and a later period. For BE and PANW, none reliably lowered the average cost compared with buying at once.
- Valuation context: the stock's value-to-sales ratio next to similar companies, and a reverse discounted-cash-flow (DCF) calculation of how much growth today's price assumes.
- Next-session odds: for a price you choose in CAD (in the routine, the CDR's price at 3:30 PM), how often the next session stayed above it, stayed below it or crossed it, with 95% intervals; a walk-forward test of whether today's setup predicts anything; and, from hourly and 5-minute bars, when it usually crosses. The `next-session-odds` skill in `.claude/skills/` tells Claude how to answer "what about tomorrow?" with it.

## Files

| Path | Contents |
|---|---|
| `watchlist.json` | The stocks the routine covers |
| `ROUTINE_PROMPT.md` | The routine's step-by-step instructions |
| `tools/` | Python tools, standard library only |
| `tests/` | Unit tests |
| `.github/workflows/` | The GitHub Actions that delete old snapshots and add stray runs to `main` |
| `research/<stock>/watch_config.json` | Tickers, notes, the owner's conditions and news topics for one stock |
| `research/<stock>/snapshots/` | One file per check, the newest 30 |
| `research/<stock>/technicals/` | Latest data and the state that the next check compares against |
| `research/<stock>/entry-levels/` | Dip-level research and backtest results |
| `research/<stock>/quarterly/` | One report per quarterly filing |
| `research/<stock>/filing_notes.json` | Customer shares and revenue guidance copied from each filing, with links |
| `research/<stock>/catalysts.md`, `valuation.md` | Upcoming events and the first valuation, from November 2026; the quarterly reports have newer figures |

## Adding a stock

1. Create `research/<stock>/watch_config.json`, using an existing one as the pattern: the US ticker, the CDR's Yahoo symbol, the conditions and the news topics.
2. Run the research tools and save their output in the new folder:
   `tools/entry_backtest.py --ticker <TICKER> --calibration --config <its config>` for the backtest and the condition history, and `tools/valuation.py --ticker <TICKER> --peers <similar companies>` for the valuation tables.
3. For the quarterly report, add the company's SEC number (CIK) and those of its peers to `tools/sec_ciks.json`, and the peers, cash-flow margins and discount rates under `"fundamentals"` in its `watch_config.json`.
4. Add the stock to `watchlist.json`. The next routine run covers it.

## Changing settings

Each stock's dip size is the `"k"` value in its `watch_config.json`; the condition and the dip table follow it.
The other conditions are in the `conditions` list of the same file.
To pause a stock, set `"enabled": false` for it in `watchlist.json`.
How many snapshots each stock keeps is `"snapshots_to_keep"` in `watchlist.json`; the Action applies a new value as soon as the change reaches `main`.
The schedule and the model are set on the routine's settings page at claude.ai/code/routines.

## Running the tools yourself

You need Python 3.10 or newer and nothing else. These commands print to the screen and change nothing in the repo:

```bash
python3 -I tools/technicals.py --ticker BE
python3 -I tools/entry_levels.py --ticker BE --cdr BE.TO --config research/bloom-energy/watch_config.json
python3 -I tools/entry_backtest.py --ticker BE --calibration --config research/bloom-energy/watch_config.json
python3 -I tools/valuation.py --ticker BE --peers VRT,ETN,GEV
python3 -I tools/next_session.py --ticker BE --price-cad 15.20 --intraday --config research/bloom-energy/watch_config.json
python3 -I tools/quarterly_report.py --due
python3 -I tools/quarterly_report.py --write bloom-energy --print
python3 -I tools/sec_facts.py --ticker BE
python3 -I tools/prune_snapshots.py --dry-run
python3 -m unittest discover -s tests
```

`tools/run_watch.py` is what the routine runs. It updates the files under `research/`, so run it only in a copy of the repo.

## Limits

- Prices, debt, cash and share counts come from Yahoo Finance's public data, which isn't an official API and can change without notice. In December 2026 it stopped returning revenue, so revenue, profit and cash flow now come from the SEC.
- The AI model copies the customer shares from the filings. Check them against the linked page before relying on them.
- The limits behind LOOK CLOSER are rules of thumb. They haven't been tested against later share prices.
- The chances are measured on past prices and may not hold in the future.
- Nothing here is financial advice. The conditions are the owner's own rules.
