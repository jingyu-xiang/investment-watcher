---
name: next-session-odds
description: Answer "will this stock go further up tomorrow, down, or both, and if both, when does it turn?" against a price the owner gives in CAD (a CDR price), with base rates from the stock's own history, using tools/next_session.py. Use when the owner asks about the next session's direction relative to a price, the chance of a reversal or its timing, the chance a watch condition is met tomorrow, or a likely range for tomorrow's close.
---

# Next-session odds

Short-term direction is close to a coin flip. This skill gives the owner honest
frequencies from the stock's own history: never a forecast, never buy/sell advice.

## Run the tool

From the repository root, for a stock in `watchlist.json`, with the owner's
price in CAD (the CDR's price; omit `--price-cad` to use the CDR's latest trade):

```bash
export TZ=America/Toronto
python3 -I tools/next_session.py --ticker <TICKER> --price-cad <PRICE> --data-dir data/yahoo --intraday \
    --config research/<slug>/watch_config.json
```

- The CAD price is converted with the CDR/stock ratio at the same minute (the
  CDR's last trade and the stock's price in that minute). `--price` takes a US
  price instead. `--at 15:30` takes today's prices as of 3:30 PM, as the
  routine does in its last run of the day.
- While the US market is open, today's live price stands in for today's close,
  so say the numbers are provisional and offer to re-run after 4:00 p.m. ET.

## Read the output in this order

1. **Summary**: the converted price, its distance from the current price in
   typical moves, and the headline shares. Quote these lines.
2. **Walk-forward test.** If "skill vs base rate" is near 0% or negative for
   every setup, today's setup does not predict the next close: any "days like
   today" share that differs from the base rate is within noise (check its 95%
   interval).
3. **Four outcomes vs the price**: above it all day, below it all day, crossed
   and ended above, crossed and ended below. Give n and the interval for any
   conditional share.
4. **Timing** (intraday section): on days that crossed the price, when the first
   cross happened, and when the day's high and low happened. Groups under 10
   sessions are not shown.
5. **Range** of the next close in US$ and C$, and **conditions** for the next session.

## Answering

- Lead with the outcome shares and the walk-forward verdict, then timing.
- Mention scheduled events that can override base rates (earnings, Fed days); see
  `research/<slug>/catalysts.md`.
- No buy, sell or hold wording, no price targets. The conditions are the owner's
  own rules.
