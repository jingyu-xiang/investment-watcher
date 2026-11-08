# BE valuation context (what the price assumes)

As of the 2026-11-06 close, US$173.24. Built 2026-11-08 from Yahoo Finance fundamentals (quarters to 2026-09-30) and Bloom's Q3 2026 results.
This is context for the watch routine. It gives no price target and no rating. It slows down: refresh it after each quarterly report, not daily.

Why not a full valuation: the equity-research `initiating-coverage` workflow needs a full 5-year financial model first, and it ends in a buy/sell rating and price target. Both are out of scope for this repo's rules. This note covers just two parts of it: a peer comparison and a reverse DCF.

## Size

| Item | Value |
|---|---|
| Shares (basic, 2026-09-30) | 295.5M (324.3M diluted: the 2030 convertible notes convert at about US$194.97) |
| Market value | US$51.2B |
| Debt / cash and short-term investments | US$2.78B / US$2.49B |
| Enterprise value (EV) | about US$51.5B |
| Revenue, last 4 quarters | US$3.83B (Q3 2026: US$1.24B, +138% y/y) |
| 2026 revenue guidance | US$4.4-4.6B (raised for the third time in October) |
| Operating margin, last 4 quarters | 14.8% (Q3 alone: 18.2%) |
| Free cash flow, last 4 quarters | US$437M (11.4% of revenue; Q3 was -US$181M) |

## Compared with power and data-center equipment peers

| Company | EV | EV / last-4-quarter revenue | Latest quarter revenue growth | Operating margin |
|---|---|---|---|---|
| Bloom Energy (BE) | US$51.5B | **13.4x** | +138% | +14.8% |
| Vertiv (VRT) | US$70.1B | 5.3x | +61% | +20.4% |
| Eaton (ETN) | US$152.9B | 4.8x | +28% | +17.3% |
| GE Vernova (GEV) | US$190.9B | 4.3x | +27% | +6.4% |
| Plug Power (PLUG) | US$2.9B | 3.9x | +2% | -67.5% |
| FuelCell Energy (FCEL) | US$0.3B | 2.1x | -29% | -87.9% |

Plug's and FuelCell's latest data is from June and July 2026. All figures come from Yahoo Finance and are not audited here.

BE is valued at about 2.5-3 times the multiple of the profitable peers. Its growth is also 2-5 times theirs, so the gap reflects expected growth rather than an obvious error. It also means BE's price depends heavily on that growth continuing.

## Reverse DCF: what growth the price implies

The question: what yearly revenue growth from 2027 to 2036 makes the present value of future free cash flow equal today's US$51.5B?
Assumptions: start at the 2026 guidance midpoint (US$4.5B), free-cash-flow margin moving from today's 11.4% to the steady-state margin over 5 years, and 3% growth after 2036.

| Discount rate | Steady FCF margin 15% | 20% | 25% |
|---|---|---|---|
| 9% | 22.8% a year (2036 revenue US$35B) | 19.1% (US$26B) | 16.2% (US$20B) |
| 11% | 27.9% (US$53B) | **24.0% (US$39B)** | 21.0% (US$30B) |
| 13% | 32.5% (US$75B) | 28.3% (US$55B) | 25.2% (US$43B) |

In the middle case, the price assumes revenue grows about 24% a year for ten years, to roughly 9 times 2026's level.
For comparison, 2026 growth is about 122%, and the faster-growing peers are at 27-61% now.
Whether that is likely is a judgment call this note does not make. It is useful for reading news: anything that changes the expected growth path (orders, permits, financing, AI data-center demand) moves the value a lot. That is consistent with BE's 7% typical daily move.

## Sources

- Bloom Q3 2026 results: https://investor.bloomenergy.com/press-releases/press-release-details/2026/Bloom-Energy-Reports-Record-Third-Quarter-2026-Financial-Results-and-Raises-Full-Year-2026-Guidance/default.aspx
- Convertible notes due 2030: https://www.bloomenergy.com/news/bloom-energy-corporation-prices-upsized-2-2-billion-convertible-senior-notes-offering/
- Yahoo Finance fundamentals-timeseries and chart endpoints (quarterly revenue, operating income, free cash flow, shares, debt, cash; prices as of 2026-11-06)
