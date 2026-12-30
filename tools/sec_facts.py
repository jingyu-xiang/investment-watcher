#!/usr/bin/env python3
"""Quarterly company figures from the SEC's free XBRL data service (data.sec.gov).

Companies tag every number in their 10-Q and 10-K reports. This module downloads
those tagged numbers and turns them into one value per quarter:
- A 10-Q's cash flow statement only gives the year so far, and a 10-K only gives
  the full year, so single quarters are worked out by subtraction.
- When a number was restated, the value from the latest filing wins.
- Companies use different tags for the same thing, so each figure has a list of
  tags to try, in order (CONCEPTS).

The SEC looks companies up by number (CIK), not by ticker. tools/sec_ciks.json
maps one to the other. Only data.sec.gov is used: www.sec.gov, where the filings
themselves are, refuses scripts that don't name a contact person.

Standard library only. To see what the SEC has for a stock:
  python3 -I tools/sec_facts.py --ticker BE
"""
from __future__ import annotations

import argparse
import datetime as dt
import gzip
import json
import urllib.request
from pathlib import Path

UA = "investment-watcher/1.0 (personal research script)"
CIK_FILE = Path(__file__).resolve().parent / "sec_ciks.json"

# figure: (kind, tags to try in order). "flow" covers a period, "point" is a balance on one day.
CONCEPTS: dict[str, tuple[str, tuple[str, ...]]] = {
    "revenue": ("flow", ("Revenues", "RevenueFromContractWithCustomerExcludingAssessedTax",
                         "RevenueFromContractWithCustomerIncludingAssessedTax", "SalesRevenueNet")),  # the last one: until 2018
    "operating_income": ("flow", ("OperatingIncomeLoss",)),
    "income_tax": ("flow", ("IncomeTaxExpenseBenefit",)),
    "net_income": ("flow", ("NetIncomeLoss", "NetIncomeLossAvailableToCommonStockholdersBasic", "ProfitLoss")),
    "operating_cash_flow": ("flow", ("NetCashProvidedByUsedInOperatingActivities",)),
    "capex": ("flow", ("PaymentsToAcquirePropertyPlantAndEquipment", "PaymentsToAcquireProductiveAssets")),
    "stock_pay": ("flow", ("ShareBasedCompensation", "AllocatedShareBasedCompensationExpense",
                           "AdjustmentsToAdditionalPaidInCapitalSharebasedCompensationRequisiteServicePeriodRecognitionValue",
                           "AdjustmentsToAdditionalPaidInCapitalShareBasedCompensationStockOptionsRequisiteServicePeriodRecognition")),
    "receivables": ("point", ("AccountsReceivableNetCurrent", "ReceivablesNetCurrent")),
    "contract_assets": ("point", ("ContractWithCustomerAssetNet", "ContractWithCustomerAssetNetCurrent")),
    "cash": ("point", ("CashAndCashEquivalentsAtCarryingValue",)),
    "short_term_investments": ("point", ("ShortTermInvestments", "AvailableForSaleSecuritiesDebtSecuritiesCurrent")),
    "long_term_debt": ("point", ("LongTermDebtNoncurrent", "ConvertibleDebtNoncurrent", "ConvertibleLongTermNotesPayable",
                                 "LongTermDebtAndCapitalLeaseObligations")),
    "current_debt": ("point", ("LongTermDebtCurrent", "ConvertibleDebtCurrent", "ConvertibleNotesPayableCurrent",
                               "LongTermDebtAndCapitalLeaseObligationsCurrent")),
}
# In quarters with a loss, many companies report one count under the combined tag instead of these two.
ONE_COUNT = "WeightedAverageNumberOfShareOutstandingBasicAndDiluted"
SHARE_TAGS = {"shares": ("WeightedAverageNumberOfSharesOutstandingBasic", ONE_COUNT),
              "diluted_shares": ("WeightedAverageNumberOfDilutedSharesOutstanding", ONE_COUNT)}
REPORT_FORMS = ("10-Q", "10-K")


# ----------------------------------------------------------------- data

def _get(url: str) -> dict:
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept-Encoding": "gzip"})
    with urllib.request.urlopen(req, timeout=60) as resp:
        body = resp.read()
        if resp.headers.get("Content-Encoding") == "gzip":
            body = gzip.decompress(body)
    return json.loads(body)


def cik_for(ticker: str, path: Path = CIK_FILE) -> int:
    ciks = json.loads(path.read_text(encoding="utf-8"))
    if ticker not in ciks:
        raise ValueError(f"{ticker}: no SEC company number in tools/sec_ciks.json; look it up at "
                         "https://www.sec.gov/search-filings and add it")
    return int(ciks[ticker])


def fetch_company_facts(ticker: str) -> dict:
    return _get(f"https://data.sec.gov/api/xbrl/companyfacts/CIK{cik_for(ticker):010d}.json")


def latest_report(submissions: dict) -> dict | None:
    """The newest 10-Q or 10-K: form, filing date, quarter end and links. Amendments (10-Q/A) are skipped."""
    r = submissions["filings"]["recent"]
    rows = [i for i, form in enumerate(r["form"]) if form in REPORT_FORMS]
    if not rows:
        return None
    i = max(rows, key=lambda n: (r["reportDate"][n], r["filingDate"][n]))
    folder = f"https://www.sec.gov/Archives/edgar/data/{int(submissions['cik'])}/{r['accessionNumber'][i].replace('-', '')}"
    return {"form": r["form"][i], "filed": r["filingDate"][i], "quarter_end": r["reportDate"][i],
            "url": f"{folder}/{r['primaryDocument'][i]}", "folder": folder}


def fetch_latest_report(ticker: str) -> dict | None:
    return latest_report(_get(f"https://data.sec.gov/submissions/CIK{cik_for(ticker):010d}.json"))


# ------------------------------------------------------------- quarters

def _day(s: str) -> dt.date:
    return dt.date.fromisoformat(s)


def _is_quarter(start: str, end: str) -> bool:
    return 75 <= (_day(end) - _day(start)).days <= 105  # 13 weeks, or 14 in some fiscal years


def _rows(facts: dict, tag: str) -> list[dict]:
    units = facts.get("facts", {}).get("us-gaap", {}).get(tag, {}).get("units", {})
    # Oldest filing first, so that a later filing overwrites an earlier one below.
    return sorted((x for unit in ("USD", "shares") for x in units.get(unit, [])), key=lambda x: x.get("filed", ""))


def point_values(rows: list[dict]) -> dict[str, float]:
    return {x["end"]: float(x["val"]) for x in rows if "start" not in x}


def flow_values(rows: list[dict]) -> dict[str, float]:
    """{quarter end: value for that quarter alone}, from quarter, year-so-far and full-year numbers."""
    spans = {(x["start"], x["end"]): float(x["val"]) for x in rows if "start" in x}
    out = {end: v for (start, end), v in spans.items() if _is_quarter(start, end)}
    by_start: dict[str, list[str]] = {}
    for start, end in spans:
        by_start.setdefault(start, []).append(end)
    for start, ends in by_start.items():
        ends.sort()
        for prev, end in zip(ends, ends[1:]):
            # Only subtract neighbours one quarter apart: a gap would give two quarters in one number.
            if end not in out and _is_quarter(prev, end):
                out[end] = spans[(start, end)] - spans[(start, prev)]
    return out


def quarterly(facts: dict) -> dict[str, dict[str, float]]:
    """{figure: {quarter end: value}}. For each quarter the first tag that has a value is used."""
    out: dict[str, dict[str, float]] = {}
    for name, (kind, tags) in CONCEPTS.items():
        merged: dict[str, float] = {}
        for tag in reversed(tags):
            rows = _rows(facts, tag)
            merged.update(flow_values(rows) if kind == "flow" else point_values(rows))
        out[name] = merged
    for name, tags in SHARE_TAGS.items():  # averages can't be worked out by subtraction
        out[name] = {x["end"]: float(x["val"]) for tag in reversed(tags) for x in _rows(facts, tag)
                     if "start" in x and _is_quarter(x["start"], x["end"])}
    out["cover_shares"] = cover_counts(facts, sorted(out["revenue"]))
    out["average_shares"] = {**fourth_quarters(facts, out), **out["shares"]}
    return out


def fourth_quarters(facts: dict, q: dict[str, dict[str, float]]) -> dict[str, float]:
    """The average share count of the last quarter of each fiscal year, which companies don't report: four times the year's
    average minus the other three quarters. On 304 years of 46 companies the result was typically within 0.2% of the
    quarters around it. A split in between makes it nonsense, so it has to be near the count on the report's first page."""
    ends, out = quarter_ends(q), {}
    for tag in reversed(SHARE_TAGS["shares"]):
        for x in _rows(facts, tag):
            i = ends.index(x["end"]) if x["end"] in ends else 0
            if i < 3 or "start" not in x or not 350 <= (_day(x["end"]) - _day(x["start"])).days <= 380:
                continue
            others = [q["shares"].get(e) for e in ends[i - 3:i]]
            near = q["cover_shares"].get(x["end"])
            if None not in others and near and 0.8 < (4 * x["val"] - sum(others)) / near < 1.25:
                out[x["end"]] = 4 * x["val"] - sum(others)
    return out


def cover_counts(facts: dict, ends: list[str]) -> dict[str, float]:
    """{quarter end: shares outstanding, from the first page of the report on that quarter}. The averages above are missing
    for the last quarter of a fiscal year. Companies with two share classes don't have this."""
    rows = facts["facts"].get("dei", {}).get("EntityCommonStockSharesOutstanding", {}).get("units", {}).get("shares", [])
    out: dict[str, float] = {}
    for x in sorted((x for x in rows if x["form"] in REPORT_FORMS and x["val"]), key=lambda x: x["filed"]):
        quarter = max((e for e in ends if e < x["filed"]), default=None)
        if quarter and (_day(x["filed"]) - _day(quarter)).days <= 100:
            out.setdefault(quarter, float(x["val"]))          # the report itself, not a later correction
    return out


def quarter_ends(q: dict[str, dict[str, float]]) -> list[str]:
    """Quarters that have revenue, oldest first."""
    return sorted(q["revenue"])


def consecutive(ends: list[str]) -> bool:
    """True if each quarter follows the one before it, with none missing."""
    return all(_is_quarter(a, b) for a, b in zip(ends, ends[1:]))


def year_before(end: str, ends: list[str]) -> str | None:
    """The same quarter one year earlier (fiscal quarters can end a few days apart)."""
    near = [e for e in ends if 350 <= (_day(end) - _day(e)).days <= 380]
    return near[0] if near else None


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--ticker", required=True)
    ap.add_argument("--quarters", type=int, default=5)
    a = ap.parse_args()
    report = fetch_latest_report(a.ticker)
    if report:
        print(f"Latest report: {report['form']} for the quarter to {report['quarter_end']}, filed {report['filed']}\n{report['url']}\n")
    q = quarterly(fetch_company_facts(a.ticker))
    ends = quarter_ends(q)[-a.quarters:]
    print(f"{'US$M (shares in M)':24}" + "".join(f"{e:>13}" for e in ends))
    for name, values in q.items():
        print(f"{name:24}" + "".join(f"{values[e] / 1e6:13,.1f}" if e in values else f"{'n/a':>13}" for e in ends))


if __name__ == "__main__":
    main()
