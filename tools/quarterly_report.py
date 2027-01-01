#!/usr/bin/env python3
"""Quarterly company report: where profit and growth come from, cash flow, customers, shares, promises and what the price assumes.

The snapshots follow the price. This report looks at the company behind it, once per
quarterly filing. It gives no rating, price target or advice to buy or sell.

  --due            says which stocks have a new 10-Q or 10-K without a report yet
  --write <slug>   writes research/<slug>/quarterly/<quarter end>.md

Eight checks, each with a fixed rule (the constants below) and a plain explanation:
  1. Does the profit come from the main business?
  2. Did the growth come from the company itself?
  3. Does profit turn into cash?
  4. Is there cash left after investment and stock pay?
  5. Is the company waiting longer to be paid?
  6. Does revenue depend on a few customers?
  7. Are there many more shares than a year ago?
  8. How much has the company promised to pay?
"LOOK CLOSER" means the rule was triggered and the reason is worth finding out. It
doesn't mean something is wrong. The limits are rules of thumb and haven't been
tested against later share prices.

Checks 1, 3, 4, 5 and 7 use the SEC's tagged numbers (tools/sec_facts.py). Customer shares,
revenue that came with acquisitions, promised payments and the reasons behind all this aren't
in that service, or not under one name, so they are copied by hand, with a link, from the
filing into research/<slug>/filing_notes.json, together with the company's revenue guidance.
ROUTINE_PROMPT.md says how. Without them checks 2, 6 and 8 say "NOT CHECKED"; without the
one-off items check 1 says that nobody has looked for them.

Standard library only. Run from the project root:
  python3 -I tools/quarterly_report.py --due
  python3 -I tools/quarterly_report.py --write bloom-energy --print   (shows it, saves nothing)
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sec_facts  # noqa: E402
import valuation  # noqa: E402
from run_watch import enabled_stocks  # noqa: E402

OTHER_SHARE = 0.25           # check 1: other items at this share of operating income or more ...
TAX_RATE_MAX = 0.40          # ... or a tax rate above this, or below zero ...
OUTSIDE = 0.10               # profit from outside the main business is named next to the cash from this share of profit before tax on
ONE_OFF_REVENUE = 0.02       # ... if the amount is at least this share of revenue; also for one-offs in operating income
MARGIN_MOVE = 5              # check 1: points the operating margin may move in a year before the report asks for the reason
USUAL_TAX = 0.21             # the US federal rate, to take one-off items out of profit
BOUGHT_GROWTH = 0.25         # check 2: this share of the added revenue came with acquisitions
CASH_TO_PROFIT_MIN = 0.8     # check 3: cash from operations below 80% of profit
WAIT_RISE_PCT = 20           # check 5: waiting this much longer than a year ago ...
WAIT_RISE_DAYS = 10          # ... and at least this many days
TOP_CUSTOMER_PCT = 25        # check 6: one customer at this share of revenue or more
TOP_CUSTOMERS_PCT = 50       # check 6: the listed customers together
RELATED_PARTY_PCT = 10       # check 6: sales to related parties
MORE_SHARES = 0.05           # check 7: shares up this much in a year; 4 of 45 US companies were in December 2026
SPLIT = 1.8                  # check 7: in the last quarter of a fiscal year, a jump this large is a split more often than new shares
PROMISED_YEARS = 1.0         # check 8: promised payments worth this many years of all the company's costs
PROMISED_LOSING = 0.25       # check 8: enough to ask when the company also burns cash

LOOK, OK, NOT_CHECKED = "LOOK CLOSER", "OK", "NOT CHECKED"
DAYS_IN_QUARTER = 91


def usd(v: float | None) -> str:
    if v is None:
        return "n/a"
    sign, v = ("-" if v < 0 else ""), abs(v)
    return f"{sign}US${v / 1e9:,.2f}B" if v >= 1e9 else f"{sign}US${v / 1e6:,.0f}M"


SHORT = {"Does the profit come from the main business?": "where the profit comes from",
         "Did the growth come from the company itself?": "where the growth comes from",
         "Does profit turn into cash?": "cash behind the profit",
         "Is there cash left after investment and stock pay?": "cash left over",
         "Is the company waiting longer to be paid?": "unpaid sales",
         "Does revenue depend on a few customers?": "customer concentration",
         "Are there many more shares than a year ago?": "new shares",
         "How much has the company promised to pay?": "promised payments"}


def link(i: dict) -> str:
    return f"([source]({i['source']})" + (f", [second source]({i['also']})" if i.get("also") else "") + ")"


def check(name: str, status: str, finding: str, why: str, follow_up: str, details: list[str] | None = None) -> dict:
    return {"name": name, "status": status, "finding": finding, "why": why, "follow_up": follow_up, "details": details or []}


def total(q: dict, key: str, ends: list[str]) -> float | None:
    values = [q[key].get(e) for e in ends]
    return None if len(ends) < 4 or any(v is None for v in values) else sum(values)


# -------------------------------------------------------------- checks

def profit_steps(q: dict, end: str | None) -> dict | None:
    """From operating income to profit in one quarter, each step as what it adds: other items (interest, investments) and tax."""
    revenue, op, tax, net = (q[k].get(end) for k in ("revenue", "operating_income", "income_tax", "net_income"))
    if None in (revenue, op, tax, net):
        return None
    return {"revenue": revenue, "operating": op, "other": net + tax - op, "tax": -tax, "net": net}


def off_the_main_business(s: dict, now: dict) -> bool:
    """True if other items or an unusual tax bill moved the profit of quarter s a lot. A quarter a year ago is measured
    against the current one when that is larger: what was a lot for a small company may not matter to today's growth."""
    revenue, operating = max(s["revenue"], now["revenue"]), max(abs(s["operating"]), abs(now["operating"]) if s is not now else 0)
    before_tax, tax = s["operating"] + s["other"], -s["tax"]
    usual_rate = 0 <= tax <= TAX_RATE_MAX * before_tax if before_tax > 0 else tax == 0
    return (abs(s["other"]) >= max(OTHER_SHARE * operating, ONE_OFF_REVENUE * revenue)) or \
        (not usual_rate and abs(tax - USUAL_TAX * before_tax) >= ONE_OFF_REVENUE * revenue)


def without_one_offs(s: dict, items: list[dict]) -> tuple[float, float]:
    """Operating income and profit without the one-off items the filing names. Items before tax are taxed at the usual rate,
    except those that don't change the tax, such as most fines."""
    part = lambda line: sum(i["usd"] for i in items if i["line"] == line)  # noqa: E731
    after_tax = sum(i["usd"] * (1 - USUAL_TAX if i.get("deductible", True) else 1) for i in items if i["line"] != "tax")
    return s["operating"] - part("operating"), s["net"] - after_tax - part("tax")


def change(now: float, ago: float) -> str:
    """The growth in percent, or words where a percentage would mislead."""
    if now > 0 and ago > 0:
        return f"{100 * (now / ago - 1):+.0f}%" if now < 5 * ago else f"{now / ago:.0f} times as much"
    return "from a loss to a profit" if now > 0 >= ago else "from a profit to a loss" if ago > 0 >= now else "a loss in both"


def check_profit_source(q: dict, ends: list[str], notes: dict | None) -> dict:
    name = "Does the profit come from the main business?"
    why = ("Operating income is what the main business earns. Profit also includes interest, gains and losses on investments, "
           "and tax, which can jump for reasons that have nothing to do with customers. An unusual item in the same quarter a "
           "year ago distorts the growth just as much.")
    follow = "Judge the growth by operating income, then ask why that moved and whether the other items will come back."
    last = ends[-1]
    ago = sec_facts.year_before(last, ends)
    now, then = profit_steps(q, last), profit_steps(q, ago)
    if now is None:
        return check(name, NOT_CHECKED, "The SEC data has no operating income, tax or profit for this quarter.", why, follow)
    finding = f"Operating income {usd(now['operating'])}, profit {usd(now['net'])}."
    if then:
        finding = (f"Operating income {usd(now['operating'])}, against {usd(then['operating'])} a year ago ({change(now['operating'], then['operating'])}). "
                   f"Profit {usd(now['net'])}, against {usd(then['net'])} ({change(now['net'], then['net'])}). "
                   f"Operating margin {100 * now['operating'] / now['revenue']:.1f}%, against {100 * then['operating'] / then['revenue']:.1f}%.")
    columns = [(last, now)] + ([(ago, then)] if then else [])
    details = ["| | " + " | ".join(f"Quarter to {e}" for e, _ in columns) + " |", "|---|" + "---|" * len(columns)]
    for label, key in (("Operating income, from the main business", "operating"), ("Other items, such as interest and investments", "other"),
                       ("Income tax (a plus is a tax credit)", "tax"), ("Profit", "net")):
        details.append(f"| {label} | " + " | ".join(usd(s[key] if abs(s[key]) >= 5e5 else 0) for _, s in columns) + " |")

    items = (notes or {}).get("one_offs")
    if items is None:
        details += ["", "One-off or unusual items: nobody has looked for them in the filing yet."]
    elif not items:
        details += ["", "One-off or unusual items: the filing names none of note in either quarter."]
    else:
        details += ["", "One-off or unusual items the filing names:", ""]
        lines = {"operating": "in operating income", "other": "in other items", "tax": "in income tax"}
        details += [f"- Quarter to {i['quarter']}, {lines[i['line']]}: {'+' if i['usd'] > 0 else ''}{usd(i['usd'])}. {i['what']} ([source]({i['source']}))"
                    for i in items]
        op, net = without_one_offs(now, [i for i in items if i["quarter"] == last])
        text = f"Without them: operating income {usd(op)}, profit about {usd(net)}."
        if then:
            op0, net0 = without_one_offs(then, [i for i in items if i["quarter"] == ago])
            text = (f"Without them: operating income {usd(op)}, against {usd(op0)} a year ago ({change(op, op0)}); "
                    f"profit about {usd(net)}, against {usd(net0)} ({change(net, net0)}); "
                    f"operating margin {100 * op / (now['revenue'] - one_offs_in_revenue(notes, last)):.1f}%, against {100 * op0 / (then['revenue'] - one_offs_in_revenue(notes, ago)):.1f}%.")
            if min(op, op0, net, net0) > 0:
                finding += f" **Without the one-off items below: operating income {change(op, op0)}, profit about {change(net, net0)}.**"
            else:
                finding += f" **Without the one-off items below: operating income {usd(op)}, against {usd(op0)}; profit about {usd(net)}, against {usd(net0)}.**"
        untaxed = " Fines and other items that don't lower the tax are counted in full." if any(not i.get("deductible", True) for i in items) else ""
        details += ["", text + f" Items before tax are counted after {100 * USUAL_TAX:.0f}% tax.{untaxed}"]
    reason = (notes or {}).get("margin")
    moved = 100 * (now["operating"] / now["revenue"] - then["operating"] / then["revenue"]) if then else 0
    if reason:
        details += ["", f"Why the operating margin moved: {reason['what']} {link(reason)}"]
    elif abs(moved) >= MARGIN_MOVE:
        details += ["", f"The operating margin moved {moved:+.0f} points in a year. The reason hasn't been noted yet."]
    unusual = [e for e, s in columns if off_the_main_business(s, now) or any(
        i["line"] == "operating" and i["quarter"] == e and abs(i["usd"]) >= ONE_OFF_REVENUE * max(s["revenue"], now["revenue"]) for i in items or [])]
    # Only the quarter a year ago was unusual: that distorts the growth, but says nothing against today's profit.
    return check(name, LOOK if unusual else OK, finding, why, follow, details) | {"year_ago_only": unusual == [ago]}


def counts_from(quarter_end: str) -> str:
    """An acquisition adds to the growth if it was completed from this day on: the middle of the quarter a year ago. One
    completed earlier is in most of both quarters, and its growth since then is the company's own."""
    return (dt.date.fromisoformat(quarter_end) - dt.timedelta(days=365 + DAYS_IN_QUARTER // 2)).isoformat()


def own_growth(q: dict, ends: list[str], notes: dict | None) -> dict | None:
    """The latest quarter's growth, and what is left of it without the revenue that came with acquisitions. "open" means that
    more came with them than the company says, so its own growth is lower still. "together" is the last fiscal year's growth, as
    reported and as if the bought companies had been there in both years. It is left out once one of them is in the quarter a
    year ago or was bought after that fiscal year, and when the quarter's own figure is exact or lower: that one then says more."""
    last, year_ago = ends[-1], sec_facts.year_before(ends[-1], ends)
    now, ago, g = q["revenue"].get(last), q["revenue"].get(year_ago), (notes or {}).get("growth")
    if not g or not now or not ago:
        return None
    bought, t = sum((a["usd"] or 0) - a.get("ago_usd", 0) for a in g["acquired"]), g.get("together")
    if t and not all(year_ago < a["closed"] <= t["year_end"] for a in g["acquired"]):
        t = None
    if t:
        years = [e for e in ends if e <= t["year_end"]]
        year, before = total(q, "revenue", years[-4:]), total(q, "revenue", years[-8:-4])
        t = {"year_end": t["year_end"], "names": t["names"], "rate": t["now"] / t["ago"] - 1, "reported": year / before - 1 if year and before else None}
    own, open_ = (now - bought) / ago - 1, any(a["usd"] is None or a.get("at_least") for a in g["acquired"])
    if t and (not open_ or own < t["rate"]):
        t = None
    return {"now": now, "ago": ago, "growth": now / ago - 1, "bought": bought, "own": own, "any": bool(g["acquired"]), "open": open_, "together": t,
            "minor": bool(g["acquired"]) and all(map(not_a_reason, g["acquired"])),
            "small": bool(g["acquired"]) and all(a.get("small") is True for a in g["acquired"])}


def not_a_reason(a: dict) -> bool:
    """True for a purchase that the company doesn't name as a reason for the growth, and whose revenue it doesn't give."""
    return a.get("reason") is False


def own_growth_named(r: dict | None) -> str:
    """The company's own growth in words, for the comparison with the growth that the price needs."""
    if not r:
        return "How much of the latest growth came with acquisitions hasn't been looked into yet"
    if r["together"]:
        return (f"With {' and '.join(r['together']['names'])} counted in both years, revenue grew {100 * r['together']['rate']:+.1f}% in the fiscal year to "
                f"{r['together']['year_end']}")
    if not r["any"]:
        return f"That is {100 * r['growth']:+.1f}% in the latest quarter, and the company names no purchase behind it"
    if r["minor"]:
        return f"That is {100 * r['growth']:+.1f}% in the latest quarter; the company also bought others, but doesn't name them as a reason"
    if not r["bought"]:
        return f"The latest quarter's {100 * r['growth']:+.1f}% includes acquisitions, and the company doesn't say how much"
    return f"In the latest quarter that is {'at most' if r['open'] else 'about'} {100 * r['own']:+.1f}%"


def check_growth_source(q: dict, ends: list[str], notes: dict | None) -> dict:
    name = "Did the growth come from the company itself?"
    why = ("Revenue can grow because customers buy more, or because the company bought another one and now counts its sales too. "
           "Bought growth has a price, in cash, debt or new shares, and it drops out of the comparison after a year.")
    follow = "Compare the company's own growth, not the growth in the headline, with the growth that the share price needs, and see what the acquisitions cost."
    r, g = own_growth(q, ends, notes), (notes or {}).get("growth")
    if not r:
        return check(name, NOT_CHECKED, "The parts of revenue and the acquisitions haven't been copied from the filing yet.", why, follow)
    added = r["now"] - r["ago"]
    finding = f"Revenue {usd(r['now'])}, against {usd(r['ago'])} a year ago ({100 * r['growth']:+.1f}%)."
    if added <= 0:
        finding += " There was no growth."
    without, moved = growth_without_one_offs(r["now"], r["ago"], notes, ends[-1]), one_offs_in_revenue(notes, ends[-1])
    if without is not None:
        finding += f" One-off items {'added' if moved > 0 else 'took'} {usd(abs(moved))} {'to' if moved > 0 else 'off'} it; without them: {100 * without:+.1f}%." if moved else f" Without the one-off items of a year ago: {100 * without:+.1f}%."
    known, unknown = ([a["name"] for a in g["acquired"] if (a["usd"] is None) == missing and not not_a_reason(a)] for missing in (False, True))
    minor = [f"{a['name']} (on {a['closed']})" for a in g["acquired"] if not_a_reason(a)]
    if known:
        share = f", {100 * r['bought'] / added:.0f}% of what was added" if added > 0 else ""
        least = any(a.get("at_least") for a in g["acquired"])
        finding += (f" {'At least ' if least else ''}{usd(r['bought'])} of it came with {' and '.join(known)}{share}. "
                    f"Without that: {'at most ' if r['open'] else ''}{100 * r['own']:+.1f}%.")
    if unknown:
        finding += f" The company also names {' and '.join(unknown)} as a reason, without saying how much revenue came with it."
    if minor:
        them = "them" if len(minor) > 1 else "it"
        finding += f" The company bought {' and '.join(minor)}. It doesn't name {them} as a reason for the growth, and " + \
            (f"calls the revenue that came with {them} not significant." if r["small"] else f"doesn't say how much revenue came with {them}.")
    if not g["acquired"]:
        finding += " The company names no acquisition behind it."
    t = r["together"]
    if t:
        reported = f", against {100 * t['reported']:+.1f}% as reported" if t["reported"] is not None else ""
        finding += f" With {' and '.join(t['names'])} counted in both years, revenue in the fiscal year to {t['year_end']} grew {100 * t['rate']:+.1f}%{reported} ([source]({g['together']['source']}))."
    details = ["| Part of revenue | This quarter | A year ago | Added |", "|---|---|---|---|"]
    details += [f"| {p['name']} | {usd(p['now'])} | {usd(p['ago'])} | {usd(p['now'] - p['ago'])} |" for p in g["parts"]]
    details += ["", f"What the company says about it: {g['what']} {link(g)}"]
    bought = r["bought"] >= BOUGHT_GROWTH * added if r["bought"] > 0 else False
    return check(name, LOOK if bought or unknown else OK, finding, why, follow, details)


def check_cash_conversion(q: dict, ends: list[str]) -> dict:
    name = "Does profit turn into cash?"
    why = ("Profit counts a sale when the work is done. Cash counts it when the customer pays. "
           "Over a few quarters the two should move together; profit without cash needs an explanation.")
    follow = "Look in the cash flow statement for what absorbed the cash: unpaid sales, inventory or something one-off."
    last4, last = ends[-4:], ends[-1]
    profit, cash = total(q, "net_income", last4), total(q, "operating_cash_flow", last4)
    q_profit, q_cash = q["net_income"].get(last), q["operating_cash_flow"].get(last)
    if None in (profit, cash, q_profit, q_cash):
        return check(name, NOT_CHECKED, "The SEC data has no profit or cash flow for one of the last four quarters.", why, follow)
    year_low = cash < CASH_TO_PROFIT_MIN * profit if profit > 0 else cash < 0
    quarter_low = q_profit > 0 > q_cash
    finding = (f"Last four quarters: profit {usd(profit)}, cash from operations {usd(cash)}. "
               f"Latest quarter: profit {usd(q_profit)}, cash from operations {usd(q_cash)}.")
    steps = [profit_steps(q, e) for e in last4]
    if profit > 0 and all(steps):
        main, outside, credit = (sum(s[k] for s in steps) for k in ("operating", "other", "tax"))
        parts = [f"{usd(outside)} from outside the main business, before tax, such as interest and gains on shares it owns"] if outside > 0 and outside >= OUTSIDE * (main + outside) else []
        parts += [f"{usd(credit)} of tax credits"] if credit > 0 else []
        if parts:
            finding += f" The profit includes {' and '.join(parts)}. Such amounts often aren't cash."
        if parts and profit > main:
            finding += (f" The main business {'earned ' + usd(main) if main > 0 else 'lost ' + usd(-main)} before tax, so a price-to-earnings ratio based on this profit "
                        "makes the stock look cheaper than its business is.")
    return check(name, LOOK if year_low or quarter_low else OK, finding, why, follow)


def check_cash_left(q: dict, ends: list[str]) -> dict:
    name = "Is there cash left after investment and stock pay?"
    why = ("Free cash flow is cash from operations minus spending on equipment and buildings. Paying staff in shares keeps "
           "cash in the company but gives part of it to employees, so it is subtracted here as if it were paid in cash.")
    follow = "Check how the company covers the gap: cash in the bank, new debt or new shares."
    last4 = ends[-4:]
    cash, capex, stock = (total(q, k, last4) for k in ("operating_cash_flow", "capex", "stock_pay"))
    if None in (cash, capex, stock):
        return check(name, NOT_CHECKED, "The SEC data lacks cash flow, investment or stock pay for one of the last four quarters.", why, follow)
    left = cash - capex - stock
    finding = (f"Last four quarters: {usd(cash)} from operations, minus {usd(capex)} invested, minus {usd(stock)} of stock pay, "
               f"leaves {usd(left)}.")
    free = [q["operating_cash_flow"][e] - q["capex"][e] for e in last4]
    burning = next((n for n, v in enumerate(reversed(free)) if v >= 0), len(free))
    if burning:
        which = "the latest quarter" if burning == 1 else f"each of the last {burning} quarters"
        finding += f" Free cash flow, before stock pay, was negative in {which} ({', '.join(usd(v) for v in free[-burning:])})."
    return check(name, LOOK if left < 0 else OK, finding, why, follow)


def waiting_days(q: dict, end: str | None) -> float | None:
    """Days of sales not yet paid: customer bills outstanding plus work done but not billed."""
    revenue, bills = q["revenue"].get(end), q["receivables"].get(end)
    if not revenue or bills is None:
        return None
    return (bills + q["contract_assets"].get(end, 0)) / revenue * DAYS_IN_QUARTER


def check_waiting(q: dict, ends: list[str]) -> dict:
    name = "Is the company waiting longer to be paid?"
    why = ("This turns unpaid sales into days of revenue: customer bills outstanding, plus work already counted as revenue but "
           "not billed yet. If it keeps rising, sales may be running ahead of what customers actually pay. "
           "It is compared with the same quarter a year ago because many companies collect more at year end.")
    follow = "Check the filing's explanation, and whether the money arrives in the next two quarters."
    last = ends[-1]
    now, ago = waiting_days(q, last), waiting_days(q, sec_facts.year_before(last, ends))
    before = waiting_days(q, ends[-2]) if len(ends) > 1 else None
    if now is None or ago is None:
        return check(name, NOT_CHECKED, "The SEC data has no customer bills for this quarter or the one a year ago.", why, follow)
    longer = now - ago >= WAIT_RISE_DAYS and now >= ago * (1 + WAIT_RISE_PCT / 100)
    finding = f"{now:.0f} days of sales are unpaid, against {ago:.0f} in the same quarter a year ago"
    finding += f" and {before:.0f} last quarter." if before is not None else "."
    if last not in q["contract_assets"]:
        finding += " The company doesn't report work done but not billed, so this covers customer bills only."
    return check(name, LOOK if longer else OK, finding, why, follow)


def check_customers(notes: dict | None) -> dict:
    name = "Does revenue depend on a few customers?"
    why = ("Companies must name the share of any customer above 10% of revenue. If one large customer delays or stops ordering, "
           "revenue can fall quickly. A related party is a customer the company has ties to, such as a joint venture it part "
           "owns, so those sales say less about demand from outsiders.")
    follow = "Find out who the large customers are and whether their orders for next year are signed."
    c = (notes or {}).get("customers")
    if not c:
        return check(name, NOT_CHECKED, "The customer shares haven't been copied from the filing yet.", why, follow)
    shares, related, kind = c["shares_pct"], c.get("related_party_pct", 0), c.get("kind", "customer")
    if shares:
        listed = " and ".join([", ".join(f"{s:g}%" for s in shares[:-1]), f"{shares[-1]:g}%"] if len(shares) > 1 else [f"{shares[0]:g}%"])
        finding = f"{c['period']}: {len(shares)} {kind}{'s' if len(shares) > 1 else ''} above 10% of revenue, at {listed}"
        finding += f" ({sum(shares):g}% together)." if len(shares) > 1 else "."
    else:
        finding = f"{c['period']}: no {kind} above 10% of revenue."
    if related:
        finding += f" Related parties: {related:g}%."
    if c.get("year_ago"):
        finding += f" A year earlier: {c['year_ago']}."
    if c.get("comment"):
        finding += f" {c['comment']}"
    finding += f" ([source]({c['source']}))"
    concentrated = bool(shares) and (max(shares) >= TOP_CUSTOMER_PCT or (len(shares) > 1 and sum(shares) >= TOP_CUSTOMERS_PCT))
    return check(name, LOOK if concentrated or related >= RELATED_PARTY_PCT else OK, finding, why, follow)


def share_counts(q: dict, ends: list[str]) -> tuple[float, float, str] | None:
    """Shares now and a year ago, counted the same way both times: the quarter's average, or else the first page of the report."""
    last, ago = ends[-1], sec_facts.year_before(ends[-1], ends)
    for key, how in (("average_shares", "on average in the quarter"), ("cover_shares", "on the first page of the report, some weeks after the quarter")):
        now, then = q.get(key, {}).get(last), q.get(key, {}).get(ago)
        if now and then:
            return now, then, how
    return None


def check_shares(q: dict, ends: list[str], notes: dict | None) -> dict:
    name = "Are there many more shares than a year ago?"
    why = ("Each share is a slice of the company. New shares, handed out for an acquisition, to staff or to lenders, make every existing slice "
           "smaller, so growth counts for a shareholder only as far as it is faster than the number of shares. Some new shares bring something in return: "
           "a bought company, or less debt, when a convertible note (a loan that can be paid back in shares) is turned into them.")
    follow = "Look for more new shares to come, from convertible notes or from acquisitions paid in shares."
    if ((notes or {}).get("growth") or {}).get("acquired"):
        follow = "If the new shares paid for an acquisition, they belong together with its revenue: take both out of the growth, or neither. " + follow
    counts, last = share_counts(q, ends), ends[-1]
    if not counts:
        return check(name, NOT_CHECKED, "The SEC data has no share count for this quarter or the one a year ago.", why, follow)
    now, ago, how = counts
    averages = how == "on average in the quarter"
    # A 10-Q gives both quarters, already adjusted for a split. The last quarter of a fiscal year is worked out from older reports.
    if last not in q["shares"] and not 1 / SPLIT < now / ago < SPLIT:
        return check(name, NOT_CHECKED, f"{now / 1e6:,.1f}M shares, against {ago / 1e6:,.1f}M a year ago: the shares were probably split, so the two can't be compared.", why, follow)
    more = now / ago - 1
    finding = f"{now / 1e6:,.1f}M shares {how}, against {ago / 1e6:,.1f}M a year ago ({100 * more:+.1f}%)."
    revenue, before = q["revenue"].get(last), q["revenue"].get(sec_facts.year_before(last, ends))
    if averages and revenue and before:
        finding += f" Revenue {100 * (revenue / before - 1):+.1f}%, revenue per share {100 * (revenue / before / (now / ago) - 1):+.1f}%."
    could = q.get("diluted_shares", {}).get(last)
    if could and could >= 1.01 * now:
        finding += f" With the notes, options and staff awards that can still turn into shares: {could / 1e6:,.1f}M."
    elif could and q["net_income"].get(last, 0) < 0:
        finding += " Shares that notes, options and staff awards could still add aren't given, because the quarter ended with a loss."
    elif could is None and len(ends) > 1:                       # not reported for the last quarter of a fiscal year
        could, then = q.get("diluted_shares", {}).get(ends[-2]), q["shares"].get(ends[-2])
        if could and then and could >= 1.01 * then:
            finding += f" With the notes, options and staff awards that could still turn into shares, it was {could / 1e6:,.1f}M a quarter earlier."
    reason = (notes or {}).get("shares")
    details = []
    if reason:
        details = [f"Where the change comes from: {reason['what']} {link(reason)}"]
    elif more >= MORE_SHARES:
        details = ["The reason hasn't been noted yet."]
    return check(name, LOOK if more >= MORE_SHARES else OK, finding, why, follow, details)


def check_promises(q: dict, ends: list[str], notes: dict | None) -> dict:
    name = "How much has the company promised to pay?"
    why = ("These are signed contracts for goods and services that haven't arrived yet. Until then the money isn't a debt on the balance sheet, but most of "
           "it has to be paid, also if sales come later than planned. A company pays them year by year out of its running business, mostly out of the "
           "sales they go into. So compare them with a year's costs, and not with the cash in the bank or with free cash flow, from which a year's "
           "purchases have been taken off already.")
    follow = "Ask whether the revenue that these purchases are for is as certain as the payments, and whether orders are signed for it."
    p, last4 = (notes or {}).get("promises"), ends[-4:]
    if not p:
        return check(name, NOT_CHECKED, "The promised payments haven't been copied from the filing yet.", why, follow)
    if p["total"] is None:
        return {**check(name, NOT_CHECKED, "The filing gives no total.", why, follow, [f"{p['what']} {link(p)}"]), "silent": True}
    revenue, operating, cash_in, capex = (total(q, k, last4) for k in ("revenue", "operating_income", "operating_cash_flow", "capex"))
    costs = revenue - operating if None not in (revenue, operating) else None
    free = cash_in - capex if None not in (cash_in, capex) else None
    if not p["total"]:
        return check(name, OK, "The filing names no such contracts of note.", why, follow, [f"{p['what']} {link(p)}"])
    old = p.get("as_of")                                    # a 10-Q may not repeat them: then they are the 10-K's
    finding = f"{usd(p['total'])} in signed contracts" + (f" on {old}, the newest figure noted" if old else "") + (f", against {usd(costs)} of costs in the last four quarters." if costs else ".")
    dated = [d for d in p["due"] if d["by"]]
    if dated:
        most = max(dated, key=lambda d: d["usd"])
        only = len(dated) == 1 and len(p["due"]) > 1        # the years after it are given as one sum, and may hold more
        finding += f" {usd(most['usd'])} of it {'was due' if old else 'falls'} in the year to {most['by']}." if only else f" The most in one year: {usd(most['usd'])}, in the year to {most['by']}."
    if free is not None and free < 0:
        finding += f" The company also burned cash in these four quarters: {usd(free)} of free cash flow."
    rest = lambda d: d["by"] and (dt.date.fromisoformat(d["by"]) - dt.date.fromisoformat(old or ends[-1])).days < 300  # noqa: E731
    details = [f"| Year to | To be paid in it{', as of ' + old if old else ''} |", "|---|---|"] + [f"| {d['by'] or 'later'}{' (what is left of it)' if rest(d) else ''} | {usd(d['usd'])} |" for d in p["due"]] + [""] if p["due"] else []
    details += [f"What for: {p['what']} {link(p)}"]
    large = bool(costs) and p["total"] >= PROMISED_YEARS * costs
    burning = bool(costs) and free is not None and free < 0 and p["total"] >= PROMISED_LOSING * costs
    return check(name, LOOK if large or burning else OK, finding, why, follow, details)


def run_checks(q: dict, ends: list[str], notes: dict | None) -> list[dict]:
    return [check_profit_source(q, ends, notes), check_growth_source(q, ends, notes), check_cash_conversion(q, ends), check_cash_left(q, ends),
            check_waiting(q, ends), check_customers(notes), check_shares(q, ends, notes), check_promises(q, ends, notes)]


def one_offs_in_revenue(notes: dict | None, quarter: str) -> float:
    return sum(i["usd"] for i in (notes or {}).get("one_offs") or [] if i["quarter"] == quarter and i.get("in_revenue"))


def growth_without_one_offs(now: float, ago: float | None, notes: dict | None, last: str) -> float | None:
    """The growth of revenue without the one-off items in it, or None if there are none."""
    here = one_offs_in_revenue(notes, last)
    there = sum(i["usd"] for i in (notes or {}).get("one_offs") or [] if i["quarter"] != last and i.get("in_revenue"))
    return (now - here) / (ago - there) - 1 if ago and (here or there) else None


def one_offs_in(notes: dict | None, quarter_end: str) -> float:
    """What the one-off items of this quarter did to the profit before tax. Zero if nobody has looked, or there were none."""
    return sum(i["usd"] for i in (notes or {}).get("one_offs") or [] if i["quarter"] == quarter_end and i["line"] != "tax")


# --------------------------------------------------------------- notes

def notes_for(path: Path, quarter_end: str) -> dict | None:
    """The hand-copied facts for one quarter, checked for typing mistakes."""
    if not path.exists():
        return None
    entries = json.loads(path.read_text(encoding="utf-8"))["quarters"]
    notes = entries.get(quarter_end)
    if notes is None:
        return None
    where = f"{path.as_posix()}, {quarter_end}"
    c = notes.get("customers")
    if c:
        shares, related = c["shares_pct"], c.get("related_party_pct", 0)
        if any(not 10 <= s <= 100 for s in shares) or sum(shares) > 100 or not 0 <= related <= 100:
            raise ValueError(f"{where}: customer shares must be percentages from 10 to 100 that add up to 100 or less")
        if not c["source"].startswith("https://www.sec.gov/"):
            raise ValueError(f"{where}: the customer source must be a page on www.sec.gov")
    g = notes.get("guidance")
    if g and not 0 < g["low"] <= g["high"]:
        raise ValueError(f"{where}: guidance needs low and high in US$, low first")
    if g and (len(re.findall(r"\b20\d\d\b", g.get("label", ""))) != 1 or "quarter" in g["label"].lower()):
        raise ValueError(f"{where}: guidance is for a full fiscal year, and its label names that year and no other, such as \"fiscal 2027 revenue guidance\"")
    for n, i in enumerate(notes.get("one_offs") or [], 1):
        check_one_off(i, f"{where}, one-off {n}", quarter_end)
    for key in ("margin", "shares", "growth", "promises"):
        if notes.get(key):
            check_reason(notes[key], f"{where}, {key}")
    if notes.get("growth"):
        check_parts(notes["growth"], f"{where}, growth", quarter_end)
        t = notes["growth"].get("together")
        if t and bought_the_year_before(entries, t["year_end"]):
            notes = {**notes, "growth": {**notes["growth"], "together": None}}
    if notes.get("promises"):
        check_due(notes["promises"], f"{where}, promises", quarter_end)
    return notes


def bought_the_year_before(entries: dict, year_end: str) -> bool:
    """True if a company was bought in the fiscal year before the last one. Pro forma figures put what was bought in the last
    year into both years, but not this one: it is in the earlier year only from its purchase on, so they would show bought growth."""
    starts, ends = ((dt.date.fromisoformat(year_end) - dt.timedelta(days=d)).isoformat() for d in (730, 365))
    return any(starts < a["closed"] <= ends for e in entries.values() for a in (e.get("growth") or {}).get("acquired", []))


def full_amount(v, where: str, least: float = 1e6) -> None:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or v != 0 and abs(v) < least:
        raise ValueError(f"{where} must be the full amount in US$, not in millions")


def check_parts(g: dict, where: str, quarter_end: str) -> None:
    if not g["parts"]:
        raise ValueError(f"{where}: parts must list what revenue consists of")
    for p in g["parts"]:
        for k in ("now", "ago"):
            full_amount(p[k], f"{where}, {p['name']}: {k}")
    for a in g["acquired"]:
        if not_a_reason(a) and a["usd"] is not None:
            raise ValueError(f"{where}, {a['name']}: reason is false only for a purchase that the company neither names as a reason nor gives an amount for")
        if a.get("small") and not not_a_reason(a):
            raise ValueError(f"{where}, {a['name']}: small is only for a purchase with \"reason\": false whose revenue the company calls not significant")
        if a["usd"] is None and "ago_usd" in a:
            raise ValueError(f"{where}, {a['name']}: ago_usd says nothing without usd. Leave it out")
        if a["usd"] is not None:
            full_amount(a["usd"], f"{where}, {a['name']}: usd")
            full_amount(a.get("ago_usd", 0), f"{where}, {a['name']}: ago_usd")
            if not a["usd"] > a.get("ago_usd", 0) >= 0:
                raise ValueError(f"{where}, {a['name']}: usd is this quarter's revenue from it, or null if the company doesn't say; ago_usd, if any, is smaller")
        if not dt.date.fromisoformat(a["closed"]) <= dt.date.fromisoformat(quarter_end):
            raise ValueError(f"{where}, {a['name']}: closed is the day the purchase was completed, and can't be after the quarter")
    if sum(a["usd"] or 0 for a in g["acquired"]) > sum(p["now"] for p in g["parts"]):
        raise ValueError(f"{where}: more revenue came with acquisitions than there was in the quarter; is it the amount for a longer period?")
    t = g.get("together")
    if t:
        for k in ("now", "ago"):
            full_amount(t[k], f"{where}, together: {k}")
        if not t["names"] or not all(isinstance(n, str) and n for n in t["names"]):
            raise ValueError(f"{where}, together: names must list the bought companies that the figures include")
        if not 0 <= (dt.date.fromisoformat(quarter_end) - dt.date.fromisoformat(t["year_end"])).days < 350:
            raise ValueError(f"{where}, together: year_end must be the end of the last full fiscal year")
        if not t["source"].startswith("https://www.sec.gov/"):
            raise ValueError(f"{where}, together: the source must be a page on www.sec.gov")


def check_due(p: dict, where: str, quarter_end: str) -> None:
    if p["total"] is None:
        if p["due"]:
            raise ValueError(f"{where}: total is null only if the filing gives no total, and then due is empty")
        return
    full_amount(p["total"], f"{where}: total")
    if p.get("as_of") and not 0 < (dt.date.fromisoformat(quarter_end) - dt.date.fromisoformat(p["as_of"])).days < 350:
        raise ValueError(f"{where}: as_of is the day of older figures, less than a year before {quarter_end}. Leave it out if they are this quarter's")
    days = [d["by"] for d in p["due"] if d["by"] is not None]
    for d in p["due"]:
        full_amount(d["usd"], f"{where}: usd")
    if days != sorted(set(days)) or any(dt.date.fromisoformat(d) <= dt.date.fromisoformat(p.get("as_of") or quarter_end) for d in days) or None in [d["by"] for d in p["due"][:-1]]:
        raise ValueError(f"{where}: due needs days after {p.get('as_of') or quarter_end} in order, and only the last one may have by: null")
    if p["due"] and abs(sum(d["usd"] for d in p["due"]) - p["total"]) > 0.02 * p["total"]:
        raise ValueError(f"{where}: the amounts in due must add up to total")


def check_against_sec(notes: dict | None, q: dict, ends: list[str], path: Path) -> None:
    """The parts of revenue must add up to the revenue the company reported, this quarter and a year ago. And an acquisition
    counts until it is in both quarters: one that the entry before had can't be forgotten while it still matters."""
    g, ago = (notes or {}).get("growth"), sec_facts.year_before(ends[-1], ends)
    if not g or not ago:
        return
    for key, end in (("now", ends[-1]), ("ago", ago)):
        reported, added = q["revenue"].get(end), sum(p[key] for p in g["parts"])
        if reported and abs(added - reported) > 0.005 * reported:
            raise ValueError(f"{path.as_posix()}, growth: the parts add up to {usd(added)} in the quarter to {end}, but revenue was {usd(reported)}")
    since, start = counts_from(ends[-1]), (dt.date.fromisoformat(ago) - dt.timedelta(days=DAYS_IN_QUARTER)).isoformat()
    for a in g["acquired"]:
        if a["closed"] <= start or a["closed"] < since and "ago_usd" not in a:
            raise ValueError(f"{path.as_posix()}, growth: {a['name']} was bought on {a['closed']}, before {since}, so it is in both quarters. Take it out of acquired")
        if a["closed"] <= ago and a["usd"] is not None and "ago_usd" not in a:
            raise ValueError(f"{path.as_posix()}, growth: {a['name']}, bought on {a['closed']}, was there for a part of the quarter to {ago}. Add ago_usd, its revenue in that part, "
                             "or make usd null if the company doesn't give it")
    t = g.get("together")
    years = [e for e in ends if t and e <= t["year_end"]]
    for key, four in (("now", years[-4:]), ("ago", years[-8:-4])):
        reported = total(q, "revenue", four)
        if t and reported and t[key] < 0.995 * reported:
            raise ValueError(f"{path.as_posix()}, growth, together: {key} is {usd(t[key])}, less than the {usd(reported)} the company reported without the bought companies. "
                             "now is the last fiscal year and ago the one before")
    entries = json.loads(path.read_text(encoding="utf-8"))["quarters"]
    earlier = max((e for e in entries if e < ends[-1] and entries[e].get("growth")), default=None)
    listed = [x["name"].casefold() for x in g["acquired"]]
    for a in entries[earlier]["growth"]["acquired"] if earlier else []:
        if a["closed"] >= since and not any(x in a["name"].casefold() or a["name"].casefold() in x for x in listed):
            raise ValueError(f"{path.as_posix()}, growth: {a['name']}, bought on {a['closed']}, is missing in acquired. The entry of {earlier} has it, and purchases since {since} still add to the growth")


def check_reason(i: dict, where: str) -> None:
    if not isinstance(i["what"], str) or not i["what"].strip() or "\n" in i["what"] or len(i["what"]) > 300:
        raise ValueError(f"{where}: what must say in one line of at most 300 characters what it was")
    if not all(s.startswith("https://www.sec.gov/") for s in (i["source"], i.get("also", i["source"]))):
        raise ValueError(f"{where}: the source must be a page on www.sec.gov")


def check_one_off(i: dict, where: str, quarter_end: str) -> None:
    if i["quarter"] != quarter_end and sec_facts.year_before(quarter_end, [i["quarter"]]) is None:
        raise ValueError(f"{where}: quarter must be {quarter_end} or the same quarter a year earlier")
    if i["line"] not in ("operating", "other", "tax"):
        raise ValueError(f"{where}: line must be operating, other or tax")
    if not isinstance(i["usd"], (int, float)) or abs(i["usd"]) < 1e6:
        raise ValueError(f"{where}: usd must be the full amount in US$, not in millions; plus raises profit, minus lowers it")
    if i.get("in_revenue") and i["line"] != "operating":
        raise ValueError(f"{where}: in_revenue is for an item in operating income that was added to revenue or taken off it")
    if i.get("deductible", True) is not True and i["line"] == "tax":
        raise ValueError(f"{where}: deductible: false is for an item before tax")
    check_reason(i, where)


# -------------------------------------------------------------- report

def quarter_table(q: dict, ends: list[str]) -> list[str]:
    out = ["| Quarter to | Revenue | vs a year ago | Operating margin | Profit | Cash from operations | Investment | Free cash flow | Stock pay |",
           "|---|---|---|---|---|---|---|---|---|"]
    for e in ends[-5:]:
        rev, ago = q["revenue"][e], q["revenue"].get(sec_facts.year_before(e, ends))
        oi, cash, capex = q["operating_income"].get(e), q["operating_cash_flow"].get(e), q["capex"].get(e)
        free = cash - capex if None not in (cash, capex) else None
        out.append(f"| {e} | {usd(rev)} | {valuation.pct(rev / ago - 1 if ago else None, True)} | "
                   f"{valuation.pct(oi / rev if oi is not None else None)} | {usd(q['net_income'].get(e))} | {usd(cash)} | {usd(capex)} | "
                   f"{usd(free)} | {usd(q['stock_pay'].get(e))} |")
    return out


def build_report(cfg: dict, filing: dict, q: dict, notes: dict | None, valuation_text: str) -> str:
    ends = [e for e in sec_facts.quarter_ends(q) if e <= filing["quarter_end"]]
    checks = run_checks(q, ends, notes)
    closer = [SHORT[c["name"]] for c in checks if c["status"] == LOOK]
    missing = [SHORT[c["name"]] for c in checks if c["status"] == NOT_CHECKED]
    headline = f"**{len(closer)} of {len(checks)} checks need a closer look" + (f": {', '.join(closer)}.**" if closer else ".**")
    if missing:
        headline += f" Not checked: {', '.join(missing)}."
    out = [f"# {cfg['name']} ({cfg['underlying']}): quarter to {filing['quarter_end']}", "",
           f"From the [{filing['form']} filed {filing['filed']}]({filing['url']}). "
           "Information about the company, not a recommendation.", "",
           headline, "",
           "LOOK CLOSER means that a fixed rule was triggered and the reason is worth finding out. It doesn't mean that something is wrong, "
           "and one event, such as a large acquisition, can trigger several.", "",
           "## Checks", "", "| Check | Result |", "|---|---|"]
    out += [f"| {c['name']} | {'**' + c['status'] + '**' if c['status'] == LOOK else c['status']} |" for c in checks]
    for c in checks:
        out += ["", f"### {c['name']}", "", f"{c['status']}. {c['finding']}", ""] + (c["details"] + [""] if c["details"] else [])
        out += [f"Why it matters: {c['why']}"]
        if c["status"] == LOOK:
            out += ["", f"Next step: {c['follow_up']}"]
    out += ["", "## Last five quarters", ""] + quarter_table(q, ends)
    out += ["", valuation_text.rstrip(), "",
            "How to read the reverse DCF: it doesn't say what the stock is worth. It shows how fast revenue would have to grow, every "
            "year, for today's price to make sense. Compare that with the company's own growth, not with growth that came with acquisitions. "
            f"{own_growth_named(own_growth(q, ends, notes))}. Then ask how likely that is to last.", "",
            "## Sources and limits", "",
            "- Revenue, operating income, tax, profit, cash flow, unpaid sales and the shares in the checks: the SEC's tagged numbers from the company's 10-Q and 10-K reports.",
            "- Prices, and debt and cash in the valuation: Yahoo Finance. The share count in it: the SEC's reports, or Yahoo Finance where they have none."]
    g = (notes or {}).get("guidance")
    if g:
        out.append(f"- {g['label'][:1].upper() + g['label'][1:]}: {usd(g['low'])} to {usd(g['high'])} ([source]({g['source']})).")
    out.append("- The limits behind \"LOOK CLOSER\" are rules of thumb. They haven't been tested against later share prices.")
    return "\n".join(out) + "\n"


def valuation_section(cfg: dict, facts: dict, notes: dict | None) -> str:
    settings, tk = cfg.get("fundamentals", {}), cfg["underlying"]

    diluted = settings.get("share_count") == "diluted"      # price_level.diluted_count says why

    def figures(ticker: str, known: dict | None = None) -> dict:
        price, day = valuation.fetch_price(ticker)
        return valuation.company_figures(ticker, valuation.fetch_fundamentals(ticker, known, diluted and ticker == tk), price, day)
    peers, skipped = [], []
    try:
        own = figures(tk, facts)
        for peer in settings.get("peers", []):
            try:
                peers.append(figures(peer))
            except Exception as exc:  # a missing peer should not stop the report
                skipped.append(f"{peer} ({exc})")
    except Exception as exc:
        return f"## Valuation\n\nUnavailable: {exc}"
    g = (notes or {}).get("guidance")
    base, label = ((g["low"] + g["high"]) / 2, f"{g['label']}, midpoint") if g else (own["ttm_revenue"], "revenue over the last 4 quarters")
    text = valuation.report(own, peers, base, label, settings.get("fcf_margins", [0.15, 0.20, 0.25]),
                            settings.get("discount_rates", [0.09, 0.11, 0.13]), 0.03, 10, 5)
    if diluted:
        text += f"\n\nThe market value is counted with the diluted average, {own['shares'] / 1e6:,.1f}M shares: the count on the report's first page has shares that nobody has earned yet."
    return text + (f"\n\nPeers left out: {'; '.join(skipped)}." if skipped else "")


# ----------------------------------------------------------------- run

def due_line(slug: str, research: Path, fetch=sec_facts.fetch_latest_report) -> str:
    ticker = json.loads((research / slug / "watch_config.json").read_text(encoding="utf-8"))["underlying"]
    try:
        filing = fetch(ticker)
    except Exception as exc:
        return f"UNAVAILABLE {slug} ({ticker}): {exc}"
    if filing is None:
        return f"NONE {slug} ({ticker}): no 10-Q or 10-K at the SEC"
    if (research / slug / "quarterly" / f"{filing['quarter_end']}.md").exists():
        return f"UP TO DATE {slug} ({ticker}): report for the quarter to {filing['quarter_end']} exists"
    return (f"DUE {slug} ({ticker}): {filing['form']} for the quarter to {filing['quarter_end']}, filed {filing['filed']} | "
            f"filing pages: {filing['folder']}/ | acquisitions that add to the growth: completed on {counts_from(filing['quarter_end'])} or later")


def write_report(slug: str, research: Path, print_only: bool = False, force: bool = False) -> str:
    folder = research / slug
    cfg = json.loads((folder / "watch_config.json").read_text(encoding="utf-8"))
    filing = sec_facts.fetch_latest_report(cfg["underlying"])
    if filing is None:
        raise SystemExit(f"{slug}: no 10-Q or 10-K at the SEC")
    path = folder / "quarterly" / f"{filing['quarter_end']}.md"
    if path.exists() and not (force or print_only):
        raise SystemExit(f"{path.as_posix()} already exists; use --force to replace it")
    facts = sec_facts.fetch_company_facts(cfg["underlying"])
    q = sec_facts.quarterly(facts)
    if filing["quarter_end"] not in q["revenue"]:
        raise SystemExit(f"{slug}: the SEC's data service doesn't have the quarter to {filing['quarter_end']} yet; try again later")
    notes = notes_for(folder / "filing_notes.json", filing["quarter_end"])
    check_against_sec(notes, q, [e for e in sec_facts.quarter_ends(q) if e <= filing["quarter_end"]], folder / "filing_notes.json")
    text = build_report(cfg, filing, q, notes, valuation_section(cfg, facts, notes))
    if print_only:
        return text
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return f"Wrote {path.as_posix()}\n{next(line for line in text.splitlines() if line.startswith('**'))}"


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    what = ap.add_mutually_exclusive_group(required=True)
    what.add_argument("--due", action="store_true", help="list stocks with a new filing and no report yet")
    what.add_argument("--write", metavar="SLUG", help="write the report for one stock")
    ap.add_argument("--print", dest="print_only", action="store_true", help="with --write: show the report, save nothing")
    ap.add_argument("--force", action="store_true", help="with --write: replace an existing report")
    ap.add_argument("--watchlist", default="watchlist.json")
    ap.add_argument("--research-dir", default="research")
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    research = Path(a.research_dir)
    if a.due:
        for slug in enabled_stocks(json.loads(Path(a.watchlist).read_text(encoding="utf-8"))):
            print(due_line(slug, research))
    else:
        print(write_report(a.write, research, a.print_only, a.force))


if __name__ == "__main__":
    main()
