---
name: next-session-odds
description: Answer "will this stock go further up tomorrow, down, or both, and if both, when does it turn?" with base rates from the stock's own history, using tools/next_session.py. Use when the owner asks about the next session's direction, the chance of a reversal or its timing, the chance a watch condition is met tomorrow, or a likely range for tomorrow's close.
---

# Next-session odds

Short-term direction is close to a coin flip. This skill gives the owner honest
frequencies from the stock's own history: never a forecast, never buy/sell advice.

## Run the tool

From the repository root, for a stock in `watchlist.json`:

```bash
export TZ=America/Toronto
python3 -I tools/next_session.py --ticker <TICKER> --data-dir data/yahoo --intraday \
    --config research/<slug>/watch_config.json
```

While the US market is open, today's live price stands in for today's close, so
say the numbers are provisional and offer to re-run after 4:00 p.m. ET.

## Read the output in this order

1. **Walk-forward test first.** If "skill vs base rate" is near 0% or negative
   for every setup, today's setup does not predict the next close. Say so
   plainly: the direction is about 50/50, and any "days like today" share that
   differs from the base rate is within noise (check its 95% interval).
2. **Four outcomes** relative to today's close: up all day, down all day, both
   ways and closed up, both ways and closed down. Give the all-days shares with
   the sample size, then the "days like today" shares with their n and interval.
3. **Timing** (intraday section): on days that traded both ways, which extreme
   came first and in which time bucket the turn happened. Report the share in
   the first hour and the last half hour; groups under 10 sessions are not shown.
4. **Range**: the 5th to 95th percentile of the next close, scaled to today's
   typical move.
5. **Conditions**: the chance each of the owner's conditions is met next session.

## Answering

- Lead with the scenario probabilities and the walk-forward verdict, then timing.
- Always give n and the 95% interval for any conditional share.
- Mention scheduled events that can override base rates (earnings, Fed days); see
  `research/<slug>/catalysts.md`.
- No buy, sell or hold wording, no price targets. The conditions are the owner's
  own rules.
