# PANW valuation context (what the price assumes)

As of the 2026-11-06 close, US$313.84. Built 2026-11-09 with `tools/valuation.py` from Yahoo Finance fundamentals (quarters to 2026-07-31, the end of fiscal 2026) and Palo Alto Networks' fiscal 2026 results.
This is context for the watch routine. It gives no price target and no rating. Refresh it after each quarterly report (the next one is 2026-11-18), not daily.

## Size

| Item | Value |
|---|---|
| Shares | 815.0M (817.0M diluted, latest quarter average); the count rose after the CyberArk deal, which was paid partly in PANW shares |
| Market value | US$255.8B |
| Debt / cash and short-term investments | US$2.50B / US$3.07B |
| Enterprise value (EV) | US$255.2B |
| Revenue, last 4 quarters | US$11.48B (fiscal Q4 2026: US$3.41B, +34.4% y/y, including CyberArk from 2026-02-11) |
| Operating margin, last 4 quarters (GAAP) | 6.1%; the company's non-GAAP figure, which leaves out stock pay and acquisition amortization, is much higher (29.5% guided for fiscal 2027) |
| Free cash flow, last 4 quarters | US$4.11B (35.8% of revenue) |
| Fiscal 2027 guidance (year to July 2027) | revenue US$14.10-14.20B, next-generation security ARR US$11.08-11.18B, adjusted free cash flow margin 38% |

## Compared with cybersecurity peers

| Company | EV | EV / last-4-quarter revenue | Latest quarter revenue growth | Operating margin (GAAP) |
|---|---|---|---|---|
| Palo Alto Networks (PANW) | US$255.2B | **22.2x** | +34.4% | +6.1% |
| CrowdStrike (CRWD) | US$217.9B | 40.4x | +25.8% | -2.2% |
| Cloudflare (NET) | US$95.0B | 37.8x | +35.9% | -8.1% |
| Fortinet (FTNT) | US$83.0B | 10.5x | +20.5% | +33.0% |
| Zscaler (ZS) | US$30.6B | 9.1x | +24.9% | -3.6% |
| Okta (OKTA) | US$27.2B | 8.9x | +10.6% | +7.7% |
| SentinelOne (S) | US$6.9B | 6.3x | +20.6% | -26.9% |
| Check Point (CHKP) | US$14.8B | 5.4x | -1.1% | +28.3% |

The peers' latest quarters end between June and September 2026. All figures come from Yahoo Finance and are not audited here.

PANW's multiple is the third highest of the eight: above Fortinet, Zscaler, Okta, SentinelOne and Check Point, and below CrowdStrike and Cloudflare. Part of the recent growth comes from acquisitions (CyberArk, closed 2026-02-11; Chronosphere, closed 2026-01-29), so it will slow once those are a full year in the numbers. The fiscal 2027 guidance implies about 23% revenue growth.

## Reverse DCF: what growth the price implies

The question: what yearly revenue growth over the 10 years from fiscal 2027 makes the present value of future free cash flow equal today's US$255.2B?
Assumptions: start at the fiscal 2027 guidance midpoint (US$14.15B). The free-cash-flow margin moves from today's 35.8% to the steady level over 5 years. After year 10, growth is 3% a year.

| Discount rate | Steady FCF margin 30% | 35% | 40% |
|---|---|---|---|
| 8% | 16.5% a year (year-10 revenue US$65B) | 14.6% (US$55B) | 13.0% (US$48B) |
| 10% | 21.9% (US$103B) | **19.9% (US$87B)** | 18.2% (US$75B) |
| 12% | 26.5% (US$149B) | 24.4% (US$126B) | 22.6% (US$109B) |

In the middle case, the price assumes revenue grows about 20% a year for ten years, to roughly 6 times fiscal 2027's level.
For comparison, the fiscal 2027 guidance is about 23% growth, partly from acquisitions.
Whether that is likely is a judgment call this note does not make. It shows why the stock reacts so much to guidance on results day.

## Sources

- Fiscal Q4 and full-year 2026 results and fiscal 2027 guidance: https://www.paloaltonetworks.com/company/press/2026/palo-alto-networks-reports-fiscal-fourth-quarter-and-fiscal-year-2026-financial-results
- CyberArk acquisition completed: https://www.sec.gov/Archives/edgar/data/1327567/000119312526045600/d40626dex991.htm
- Chronosphere acquisition completed: https://www.paloaltonetworks.com/company/press/2026/palo-alto-networks-completes-chronosphere-acquisition--unifying-observability-and-security-for-the-ai-era
- Yahoo Finance fundamentals-timeseries and chart endpoints, via `tools/valuation.py --ticker PANW --peers CRWD,FTNT,ZS,NET,CHKP,S,OKTA --base-revenue 14.15e9 --fcf-margins 0.30,0.35,0.40 --discount-rates 0.08,0.10,0.12`
