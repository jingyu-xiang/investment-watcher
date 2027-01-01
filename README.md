# investment-watcher

> **Not financial advice.** This is a personal project. Nothing here says whether to buy or sell, and the watch conditions and investment theses are the owner's own.
> An AI model finds and summarizes the news, and prices come from a free, unofficial source, so anything here can be wrong or out of date. Check the original source before relying on it.

This repo keeps an automated watch on a short list of US stocks and their Canadian versions, the CAD-hedged CDRs on the TSX.
Four times each weekday, a scheduled Claude Code routine writes a snapshot for each stock and sends one phone message: is the price low, normal or high compared with its own past two years, and what is in the news.

The stocks are listed in [`watchlist.json`](watchlist.json): now Bloom Energy (BE), Palo Alto Networks (PANW), Alphabet (GOOGL), Broadcom (AVGO), Intuitive Surgical (ISRG) and Tesla (TSLA). Each one has its own folder under [`research/`](research/).

## What a snapshot contains

Each snapshot is in English first, then the same in Chinese, and has two parts.

**1. What the data says.** A script gives one of three verdicts: low ("worth a serious look"), normal or high ("keep watching"). Under it:

- How the price-to-sales ratio ranks in the past 1, 2 and 3 years, and at which prices the verdict would change
- How fast revenue would have to grow to justify the price, and on what condition, and how fast it does grow, with and without the companies it bought
- The place in the 1-year price range
- What waiting for a further dip has brought in the past, including the times it never came
- The owner's watch conditions, with the day each one was met, and SPY and QQQ

**2. Beyond the data.** Material news of the past 14 days, each item marked as supporting or going against the company's business; matters still open, such as a lawsuit or an unfinished purchase, with what they could do to the company, which stay until there is an outcome; the latest quarterly report; the owner's investment thesis and whether the news touches it; the next two dates; and what changed since the last snapshot.

**The verdict describes the price; it doesn't predict it.** In a test on 44 stocks, low readings were followed by no better gains than chance gives: [`research/price-level/README.md`](research/price-level/README.md).

News never changes the verdict. The AI model supplies the news, and a script supplies every number about the price and the company's results. Figures in the news and the open matters are quoted from the pages they link to.

### How the verdict is reached

1. Price-to-sales (P/S) is the value of the whole company divided by its revenue over the last four quarters.
2. Today's P/S is ranked against each of the past 504 trading days. If it was cheaper on at most a third of them, the price is low; on at least two thirds, high; in between, normal.
3. "Low confidence" is added when the 1, 2 and 3-year windows disagree. "Close to a limit" is added within 5 percentage points of a change.
4. A low verdict gets a warning when revenue is shrinking or the quarterly report has a check marked LOOK CLOSER, because the price may be low for a reason.

## The website

**https://jingyu-xiang.github.io/investment-watcher/** shows the newest state of all stocks on one page: price, verdict, where each one stands against its own past two years, and the dates of the next 60 days. Each stock has a page with its latest snapshot and quarterly report. A switch changes everything between Chinese and English.

It is a static page in [`docs/`](docs/) without a build step or a server, published for free by GitHub Pages. It has no data of its own: the browser reads the files under `research/` on `main`, when the page opens and every 5 minutes after that. So it is as new as the last run, about 10 minutes later at most, and not a live price. A price or verdict that is older than the others, because a download failed, is shown with its own time or left out. To try a change, run `python3 -m http.server` in the repo's folder and open `http://localhost:8000/docs/`: there it reads the files of your copy.

To set it up once: repository Settings, Pages, "Deploy from a branch", `main`, `/docs`.

## Phone messages

One per run on trading days, in Chinese, for all stocks together, with each stock's verdict, and as far as there is room its price and change on the day. Its first words say that the verdict compares the price for the company's sales with the stock's own past two years. A low verdict comes first. What is new since the last snapshot is named: a changed verdict, a watch condition that has just been met, and material news. News that isn't from the same day comes with its date. The same story isn't sent twice within 14 days. The message has at most 200 characters. What does not fit is only in the snapshots: news goes first, then conditions that were met before. It says so when conditions are left out.

The same text goes out as an e-mail, if that is switched on for the routine. Below the phone message it has each stock's rank, such as "cheaper than on 85% of days". The phone cuts the text before it gets there.

## What a quarterly report contains

Snapshots follow the price and the news. The quarterly report looks at the company behind it, once per 10-Q or 10-K, and is saved in `research/<stock>/quarterly/`:

- Eight checks, each marked OK or LOOK CLOSER, with the numbers and why they matter: does the profit come from the main business (with the one-off items the filing names, this year and a year ago), did the growth come from the company itself or from acquisitions, does profit turn into cash, is there cash left after investment and stock pay, is the company waiting longer to be paid, does revenue depend on a few customers, are there many more shares than a year ago, and how much has the company promised to pay for things that haven't arrived yet
- The last five quarters side by side
- Valuation next to similar companies, and how fast revenue would have to grow for today's price to make sense

Each report has a Chinese version next to it, `<quarter end>.zh.md`. [`tools/report_zh.py`](tools/report_zh.py) translates the fixed wording and the numbers, the AI model the rest, and the same script checks that the same figures and links are in both. It can't check the meaning of the words.

LOOK CLOSER means a fixed rule was triggered, not that something is wrong. The rules are constants at the top of [`tools/quarterly_report.py`](tools/quarterly_report.py).

## How it works

1. The routine runs on weekdays at 9:30, 12:30, 14:30 and 15:30 Toronto time and follows [`ROUTINE_PROMPT.md`](ROUTINE_PROMPT.md). Every run writes the snapshots and sends the message. The one at 9:30 comes right after the open, because most watch conditions look at the last completed close and so are known by then. The one at 15:30 leaves time to react before the 16:00 close.
2. It runs [`tools/run_watch.py`](tools/run_watch.py) once. That script runs the Python tools for every stock in the watchlist, in order. They download prices from Yahoo Finance and company figures from the SEC, and calculate every number.
3. The AI model running the routine searches the news and writes what it found, in both languages, to a small notes file. [`tools/snapshot.py`](tools/snapshot.py) checks the notes, writes the snapshots and the phone message, and keeps the state that the next run compares with. The model commits the result.
4. It then checks whether a company has filed a new 10-Q or 10-K. If so, it copies the customer shares, one-off items, acquired revenue, promised payments and revenue guidance from the filing into `filing_notes.json`, with links, and [`tools/quarterly_report.py`](tools/quarterly_report.py) writes the report. Once a week it also updates the coming dates and checks the open matters.
5. A GitHub Action, [`land-routine-runs.yml`](.github/workflows/land-routine-runs.yml), makes sure every run reaches `main`. A cloud session starts on its own `claude/...` branch, and the model has sometimes pushed there instead. When that happens, the Action adds the run to `main`. It only accepts changes under `research/`, and shows as failed in the Actions tab if it can't add a run.

Because the numbers in part 1 and in the quarterly reports come from code, they are repeatable and covered by tests.
The model handles what needs reading and judgment: finding the news, saying what it means for the business and the thesis, and translating it.

## Techniques used

- Price-to-sales rank and reverse discounted-cash-flow (DCF) growth: see "How the verdict is reached" above.

The next ones are still calculated on every run, and the watch conditions use some of them, but the snapshots no longer show them:

- Moving averages: the average closing price over the last 5, 10 and 20 days. A crossover is a day the price moved from one side of an average to the other.
- Standard chart indicators that show how fast and how far the price has moved: RSI, MACD and Bollinger bands.
- Typical daily move: how much the price usually changes in a day, measured as the standard deviation of daily changes over the past year.
- Base rates: how often the stock was higher a few days after past days that looked like today. For BE and PANW it has been about the same as on any other day, so the chart position alone doesn't predict direction.

Used for the dip in the snapshots, and in research:

- Dip levels: prices a set number of typical daily moves (k) below the last close. They adjust as the stock calms down or gets wilder.
- Chances from history: for each dip level, the share of past cases where the stock traded that low within 10, 20 or 60 sessions, cross-checked with a random-walk formula.
- Backtesting: 25 rules for choosing a buy price, tested on each stock's history with confidence intervals and a separate check on an earlier and a later period. For BE and PANW, none reliably lowered the average cost compared with buying at once.
- Valuation context, in the quarterly report: the stock's value-to-sales ratio next to similar companies, and the reverse DCF for several margins and discount rates.
- Next-session odds: for a price you choose in CAD (in the 15:30 run, the CDR's price at that time; saved, not shown in the snapshot), how often the next session stayed above it, stayed below it or crossed it, with 95% intervals; a walk-forward test of whether today's setup predicts anything; and, from hourly and 5-minute bars, when it usually crosses. The `next-session-odds` skill in `.claude/skills/` tells Claude how to answer "what about tomorrow?" with it.

## Files

| Path | Contents |
|---|---|
| `watchlist.json` | The stocks the routine covers |
| `ROUTINE_PROMPT.md` | The routine's step-by-step instructions |
| `tools/` | Python tools, standard library only |
| `tests/` | Unit tests |
| `docs/` | The website |
| `plans/` | Why the snapshots were redesigned in December 2026: the plan and its decisions, in Chinese, with what changed since |
| `.github/workflows/` | The GitHub Action that adds stray runs to `main` |
| `research/<stock>/watch_config.json` | Tickers, notes, the owner's conditions and news topics for one stock |
| `research/<stock>/thesis.json` | Why the owner is interested, and what would prove each reason wrong. Only the owner changes it |
| `research/<stock>/dates.json` | Coming dates with sources, updated once a week |
| `research/<stock>/open_matters.json` | What has begun and has no outcome yet: what it could do to the company, what would settle it, and which points of the thesis it bears on. Checked once a week; settled ones stay in the file with their outcome |
| `research/<stock>/snapshots/` | One file per run, all of them kept. Until the end of December 2026 the oldest were deleted; those are in the git history |
| `research/<stock>/technicals/` | Latest data, the state that the next run compares with, and what was already sent |
| `research/price-level/` | What the low, normal and high verdicts mean, and the test that shows they don't predict |
| `research/<stock>/entry-levels/` | Dip-level research and backtest results |
| `research/<stock>/quarterly/` | One report per quarterly filing, and its Chinese version |
| `research/<stock>/filing_notes.json` | Customer shares, one-off items, parts of revenue and what came with acquisitions, the reason for new shares, promised payments and revenue guidance, copied from each filing, with links |
| `research/<stock>/catalysts.md`, `valuation.md` | Events and the first valuation, from November 2026, no longer updated |

## Adding a stock

In Claude Code, ask to add the stock: the skill [`.claude/skills/add-stock`](.claude/skills/add-stock/SKILL.md) goes through every step and opens a pull request. By hand, the same steps are:

1. `python3 -I .claude/skills/add-stock/scripts/new_stock.py check <TICKER> --cdr <TICKER>.TO` says whether the watcher can cover it and which settings fit. A newly listed stock needs a year and a half or more before it gets a verdict: four quarters in its reports, and then 200 days of prices.
2. Create `research/<stock>/watch_config.json`, with an existing one as the pattern, and run `new_stock.py research <stock>` for the backtest and the condition history.
3. Copy the facts of the newest filing into `filing_notes.json` and run `python3 -I tools/quarterly_report.py --write <stock>`.
4. Write `thesis.json`: three to five reasons for your interest, each with what would prove it wrong, in both languages. The snapshots work without it.
5. Add the stock to `watchlist.json`. The next routine run covers it, and fills in `dates.json` and `open_matters.json` if they aren't there yet.

## Changing settings

Each stock's dip size is the `"k"` value in its `watch_config.json`; the condition and the dip table follow it.
The other conditions are in the `conditions` list of the same file; `short` and `short_zh` are their names in the snapshots.
Edit `thesis.json` freely, and set its `"status"` to `"final"` when you're happy with it; until then the snapshots call it a draft.
To pause a stock, set `"enabled": false` for it in `watchlist.json`.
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
python3 -I tools/report_zh.py --check-all
python3 -I tools/sec_facts.py --ticker BE
python3 -I tools/price_level.py --config research/bloom-energy/watch_config.json
python3 -I tools/price_level_backtest.py
python3 -m unittest discover -s tests
```

The `watcher-review` skill in `.claude/skills/` tells Claude how to review a change or a finished report: are the numbers and conclusions right, are the facts true and current, and does the report read the way it is meant? Its scripts can be run by hand too. `check_report.py` works a snapshot's numbers out again without using any code from `tools/`, and `rehearse.py` runs the watch in throwaway copies.

`tools/run_watch.py` is what the routine runs. It updates the files under `research/`, so run it only in a copy of the repo.

## Limits

- Prices, debt, cash and some share counts come from Yahoo Finance's public data, which isn't an official API and can change without notice. In December 2026 it stopped returning revenue, so revenue, profit and cash flow now come from the SEC.
- The verdict compares a stock only with itself. It says nothing about whether the company is any good, and "low" doesn't mean the price will rise.
- It says nothing about when to buy or sell. The test found no sign that it predicts gains.
- The cloud session can only open sites that its environment's network settings allow, and some news sites refuse programs altogether. The model then works from search results and hasn't opened the article. Follow the link before relying on an item.
- The AI model copies the customer shares, one-off items, acquired revenue and promised payments from the filings, and it may miss some; the growth without acquisitions and the check on promised payments rest on them. Check them against the linked page before relying on them.
- The limits behind LOOK CLOSER are rules of thumb. They haven't been tested against later share prices.
- The chances are measured on past prices and may not hold in the future.
