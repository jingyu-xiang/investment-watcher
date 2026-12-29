#!/usr/bin/env python3
"""Quarterly company report: where the profit comes from, cash flow, customers and what the price assumes.

The snapshots follow the price. This report looks at the company behind it, once per
quarterly filing. It gives no rating, price target or advice to buy or sell.

  --due            says which stocks have a new 10-Q or 10-K without a report yet
  --write <slug>   writes research/<slug>/quarterly/<quarter end>.md

Five checks, each with a fixed rule (the constants below) and a plain explanation:
  1. Does the profit come from the main business?
  2. Does profit turn into cash?
  3. Is there cash left after investment and stock pay?
  4. Is the company waiting longer to be paid?
  5. Does revenue depend on a few customers?
"LOOK CLOSER" means the rule was triggered and the reason is worth finding out. It
doesn't mean something is wrong. The limits are rules of thumb and haven't been
tested against later share prices.

Checks 1 to 4 use the SEC's tagged numbers (tools/sec_facts.py). Customer shares and
the reasons behind one-off items aren't in that service, so they are copied by hand,
with a link, from the filing into research/<slug>/filing_notes.json, together with the
company's revenue guidance. ROUTINE_PROMPT.md says how. Without the customer shares
check 5 says "NOT CHECKED"; without the one-off items check 1 says that nobody has
looked for them.

Standard library only. Run from the project root:
  python3 -I tools/quarterly_report.py --due
  python3 -I tools/quarterly_report.py --write bloom-energy --print   (shows it, saves nothing)
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import sec_facts  # noqa: E402
import valuation  # noqa: E402
from run_watch import enabled_stocks  # noqa: E402

OTHER_SHARE = 0.25           # check 1: other items at this share of operating income or more ...
TAX_RATE_MAX = 0.40          # ... or a tax rate above this, or below zero ...
ONE_OFF_REVENUE = 0.02       # ... if the amount is at least this share of revenue; also for one-offs in operating income
MARGIN_MOVE = 5              # check 1: points the operating margin may move in a year before the report asks for the reason
USUAL_TAX = 0.21             # the US federal rate, to take one-off items out of profit
CASH_TO_PROFIT_MIN = 0.8     # check 2: cash from operations below 80% of profit
WAIT_RISE_PCT = 20           # check 4: waiting this much longer than a year ago ...
WAIT_RISE_DAYS = 10          # ... and at least this many days
TOP_CUSTOMER_PCT = 25        # check 5: one customer at this share of revenue or more
TOP_CUSTOMERS_PCT = 50       # check 5: the listed customers together
RELATED_PARTY_PCT = 10       # check 5: sales to related parties

LOOK, OK, NOT_CHECKED = "LOOK CLOSER", "OK", "NOT CHECKED"
DAYS_IN_QUARTER = 91


def usd(v: float | None) -> str:
    if v is None:
        return "n/a"
    sign, v = ("-" if v < 0 else ""), abs(v)
    return f"{sign}US${v / 1e9:,.2f}B" if v >= 1e9 else f"{sign}US${v / 1e6:,.0f}M"


SHORT = {"Does the profit come from the main business?": "where the profit comes from",
         "Does profit turn into cash?": "cash behind the profit",
         "Is there cash left after investment and stock pay?": "cash left over",
         "Is the company waiting longer to be paid?": "unpaid sales",
         "Does revenue depend on a few customers?": "customer concentration"}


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
    """Operating income and profit without the one-off items the filing names. Items before tax are taxed at the usual rate."""
    part = lambda line: sum(i["usd"] for i in items if i["line"] == line)  # noqa: E731
    before_tax = part("operating") + part("other")
    return s["operating"] - part("operating"), s["net"] - before_tax * (1 - USUAL_TAX) - part("tax")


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
                    f"profit about {usd(net)}, against {usd(net0)} ({change(net, net0)}).")
        details += ["", text + f" Items before tax are counted after {100 * USUAL_TAX:.0f}% tax."]
    reason = (notes or {}).get("margin")
    moved = 100 * (now["operating"] / now["revenue"] - then["operating"] / then["revenue"]) if then else 0
    if reason:
        details += ["", f"Why the operating margin moved: {reason['what']} ([source]({reason['source']}))"]
    elif abs(moved) >= MARGIN_MOVE:
        details += ["", f"The operating margin moved {moved:+.0f} points in a year. The reason hasn't been noted yet."]
    hidden = any(i["line"] == "operating" and abs(i["usd"]) >= ONE_OFF_REVENUE * max(s["revenue"], now["revenue"])
                 for i in items or [] for e, s in columns if e == i["quarter"])
    unusual = hidden or any(off_the_main_business(s, now) for _, s in columns)
    return check(name, LOOK if unusual else OK, finding, why, follow, details)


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


def run_checks(q: dict, ends: list[str], notes: dict | None) -> list[dict]:
    return [check_profit_source(q, ends, notes), check_cash_conversion(q, ends), check_cash_left(q, ends), check_waiting(q, ends), check_customers(notes)]


# --------------------------------------------------------------- notes

def notes_for(path: Path, quarter_end: str) -> dict | None:
    """The hand-copied facts for one quarter, checked for typing mistakes."""
    if not path.exists():
        return None
    notes = json.loads(path.read_text(encoding="utf-8"))["quarters"].get(quarter_end)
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
    for n, i in enumerate(notes.get("one_offs") or [], 1):
        check_one_off(i, f"{where}, one-off {n}", quarter_end)
    if notes.get("margin"):
        check_reason(notes["margin"], f"{where}, margin")
    return notes


def check_reason(i: dict, where: str) -> None:
    if not isinstance(i["what"], str) or not i["what"].strip() or "\n" in i["what"] or len(i["what"]) > 300:
        raise ValueError(f"{where}: what must say in one line of at most 300 characters what it was")
    if not i["source"].startswith("https://www.sec.gov/"):
        raise ValueError(f"{where}: the source must be a page on www.sec.gov")


def check_one_off(i: dict, where: str, quarter_end: str) -> None:
    if i["quarter"] != quarter_end and sec_facts.year_before(quarter_end, [i["quarter"]]) is None:
        raise ValueError(f"{where}: quarter must be {quarter_end} or the same quarter a year earlier")
    if i["line"] not in ("operating", "other", "tax"):
        raise ValueError(f"{where}: line must be operating, other or tax")
    if not isinstance(i["usd"], (int, float)) or abs(i["usd"]) < 1e6:
        raise ValueError(f"{where}: usd must be the full amount in US$, not in millions; plus raises profit, minus lowers it")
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
            "year, for today's price to make sense. Compare that with the growth in the table above and ask how likely it is to last.", "",
            "## Sources and limits", "",
            "- Revenue, operating income, tax, profit, cash flow and unpaid sales: the SEC's tagged numbers from the company's 10-Q and 10-K reports.",
            "- Prices, debt, cash and share count: Yahoo Finance."]
    g = (notes or {}).get("guidance")
    if g:
        out.append(f"- {g['label'][:1].upper() + g['label'][1:]}: {usd(g['low'])} to {usd(g['high'])} ([source]({g['source']})).")
    out.append("- The limits behind \"LOOK CLOSER\" are rules of thumb. They haven't been tested against later share prices.")
    return "\n".join(out) + "\n"


def valuation_section(cfg: dict, facts: dict, notes: dict | None) -> str:
    settings, tk = cfg.get("fundamentals", {}), cfg["underlying"]

    def figures(ticker: str, known: dict | None = None) -> dict:
        price, day = valuation.fetch_price(ticker)
        return valuation.company_figures(ticker, valuation.fetch_fundamentals(ticker, known), price, day)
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
            f"filing pages: {filing['folder']}/")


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
