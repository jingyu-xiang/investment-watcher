#!/usr/bin/env python3
"""The Chinese version of a quarterly report: research/<slug>/quarterly/<quarter end>.zh.md, next to the English one.

Most of a report is fixed wording and numbers, and this script translates those. What is particular to a company, such as what
a one-off item was, it leaves for a person or the AI model to translate. Then it checks the result line by line: the script's
part must be unchanged, and the translated part must have the same figures and links as the English. It can't tell whether the
words say the same: a rise that became a fall, or the years changed round. Only reading it again does.

  python3 -I tools/report_zh.py --draft tesla    writes the draft; each piece to translate is marked 【译：the English text】
  python3 -I tools/report_zh.py --check tesla    says what is still missing or doesn't match
  python3 -I tools/report_zh.py --check-all      the same for the newest report of every stock in the watchlist
A draft never replaces a translation that exists, unless you add --force. Standard library only.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from decimal import Decimal
from pathlib import Path

OPEN, CLOSE = "【译：", "】"


class Free(str):
    """A piece of English that the script can't translate."""


STATUS = {"OK": "正常", "LOOK CLOSER": "要细看", "NOT CHECKED": "还没检查"}
CHECKS = {"Does the profit come from the main business?": "利润是不是主业赚的？", "Did the growth come from the company itself?": "增长是不是公司自己带来的？",
          "Does profit turn into cash?": "利润有没有变成现金？", "Is there cash left after investment and stock pay?": "投资和股权激励之后，还剩现金吗？",
          "Is the company waiting longer to be paid?": "客户付款是不是越来越慢？", "Does revenue depend on a few customers?": "营收是不是靠少数几个客户？",
          "Are there many more shares than a year ago?": "股数比一年前多了很多吗？", "How much has the company promised to pay?": "公司答应了要付多少钱？"}
SHORT = {"where the profit comes from": "利润是不是主业赚的", "where the growth comes from": "增长有多少是收购来的", "cash behind the profit": "利润有没有变成现金",
         "cash left over": "投资和股权激励之后还剩多少现金", "unpaid sales": "客户还没付的钱", "customer concentration": "客户集中度",
         "new shares": "股数增加了多少", "promised payments": "答应要付的钱多不多"}         # the same words as in tools/snapshot.py
NEXT_SHARES = ("Look for more new shares to come, from convertible notes or from acquisitions paid in shares.", "看看以后还会不会增发：可转债转成股票，或者用股票付收购款。")
LINES = {
    "LOOK CLOSER means that a fixed rule was triggered and the reason is worth finding out. It doesn't mean that something is wrong, and one event, such as a large acquisition, can trigger several.":
        "“要细看”表示碰到了一条固定规则，值得弄清原因，不等于有问题。一件事就可能同时碰到好几条，比如一笔大收购。",
    "## Checks": "## 八项检查", "## Last five quarters": "## 最近五个季度", "## Peers": "## 和同行比", "## Sources and limits": "## 来源和局限", "## Valuation": "## 估值",
    "## Reverse DCF: yearly revenue growth that today's EV implies": "## 倒推：现在的价格要求营收每年涨多少",
    "One-off or unusual items the filing names:": "财报里写明的一次性或不寻常的项目：",
    "One-off or unusual items: nobody has looked for them in the filing yet.": "一次性或不寻常的项目：还没有人在财报里查过。",
    "One-off or unusual items: the filing names none of note in either quarter.": "一次性或不寻常的项目：这两个季度，财报都没有写明值得一提的。",
    "The reason hasn't been noted yet.": "原因还没有记下来。",
    "Operating margins are as reported, so a one-off gain or charge in the last four quarters is in them, also for the peers.": "营业利润率用的是公司公布的数字，所以近四季里的一次性收支也算在内，同行也一样。",
    "- Revenue, operating income, tax, profit, cash flow, unpaid sales and the shares in the checks: the SEC's tagged numbers from the company's 10-Q and 10-K reports.":
        "- 营收、营业利润、税、利润、现金流、客户未付的钱，以及检查里的股数：来自美国证监会（SEC）整理的公司 10-Q 和 10-K 报告数据。",
    "- Prices, and debt, cash and share count in the valuation: Yahoo Finance.": "- 股价，以及估值里的债务、现金和股数：雅虎财经。",
    "- Prices, and debt and cash in the valuation: Yahoo Finance. The share count in it: the SEC's reports, or Yahoo Finance where they have none.":
        "- 股价，以及估值里的债务和现金：雅虎财经。估值里的股数：SEC 的报告；报告里没有的，用雅虎财经的。",
    "- The limits behind \"LOOK CLOSER\" are rules of thumb. They haven't been tested against later share prices.": "- “要细看”的界线是经验规则，没有用后来的股价检验过。",
}
WHY = {
    "Operating income is what the main business earns. Profit also includes interest, gains and losses on investments, and tax, which can jump for reasons that have nothing to do with customers. An unusual item in the same quarter a year ago distorts the growth just as much.":
        "营业利润是主业赚的钱。利润里还有利息、投资的赚赔和税，这些会因为和客户无关的原因大起大落。去年同季如果有不寻常的项目，同样会让增长率失真。",
    "Revenue can grow because customers buy more, or because the company bought another one and now counts its sales too. Bought growth has a price, in cash, debt or new shares, and it drops out of the comparison after a year.":
        "营收增长，可能是客户买得更多，也可能是收购了别的公司，把它的销售也算了进来。买来的增长要花现金、借债或发新股，而且一年之后就不再算作增长。",
    "Profit counts a sale when the work is done. Cash counts it when the customer pays. Over a few quarters the two should move together; profit without cash needs an explanation.":
        "活干完就算利润，客户付了钱才算现金。拉长到几个季度看，两者应该差不多；有利润却没有现金，就要问为什么。",
    "Free cash flow is cash from operations minus spending on equipment and buildings. Paying staff in shares keeps cash in the company but gives part of it to employees, so it is subtracted here as if it were paid in cash.":
        "自由现金流是经营带来的现金减去买设备、盖厂房的钱。用股票付工资能把现金留在公司，却把公司的一部分分给了员工，所以这里当成付了现金，一起减掉。",
    "This turns unpaid sales into days of revenue: customer bills outstanding, plus work already counted as revenue but not billed yet. If it keeps rising, sales may be running ahead of what customers actually pay. It is compared with the same quarter a year ago because many companies collect more at year end.":
        "这里把客户还没付的钱换算成“几天的营收”：包括开了账单没收到的，和已经算进营收、还没开账单的。如果一直上升，说明记下的销售可能跑在了实际收款前面。很多公司年底收款多，所以和去年同季比。",
    "Companies must name the share of any customer above 10% of revenue. If one large customer delays or stops ordering, revenue can fall quickly. A related party is a customer the company has ties to, such as a joint venture it part owns, so those sales say less about demand from outsiders.":
        "客户占营收超过 10% 时，公司必须写明比例。一个大客户推迟或停止下单，营收可能很快下降。“关联方”是和公司有关系的客户，比如它参股的合资公司；卖给关联方的部分，不太能说明外面的需求。",
    "Each share is a slice of the company. New shares, handed out for an acquisition, to staff or to lenders, make every existing slice smaller, so growth counts for a shareholder only as far as it is faster than the number of shares. Some new shares bring something in return: a bought company, or less debt, when a convertible note (a loan that can be paid back in shares) is turned into them.":
        "每一股是公司的一小块。因为收购、发给员工或债主而增加的新股，会让原来的每一块变小，所以公司的增长要快过股数的增长，对股东才算数。有些新股能换来东西：买到一家公司，或者少一笔债（可转债，也就是可以用股票还的借款，转成了股票）。",
    "These are signed contracts for goods and services that haven't arrived yet. Until then the money isn't a debt on the balance sheet, but most of it has to be paid, also if sales come later than planned. A company pays them year by year out of its running business, mostly out of the sales they go into. So compare them with a year's costs, and not with the cash in the bank or with free cash flow, from which a year's purchases have been taken off already.":
        "这是已经签好、但货物或服务还没到的合同。到货之前，它不算资产负债表上的债，但大部分迟早要付，就算销售比计划来得晚也一样。公司是一年一年用日常经营的钱来付的，主要靠这些货变成的销售。所以应该拿它和一年的成本比，不要和银行里的现金比，也不要和自由现金流比，因为自由现金流已经减掉了当年的采购。",
}
NEXT = {
    "Judge the growth by operating income, then ask why that moved and whether the other items will come back.": "用营业利润来判断增长，再问它为什么变，其他项目以后还会不会出现。",
    "Compare the company's own growth, not the growth in the headline, with the growth that the share price needs, and see what the acquisitions cost.": "拿公司自己的增长，而不是标题里的增长，去和股价要求的增长比，再看看收购花了多少钱。",
    "Look in the cash flow statement for what absorbed the cash: unpaid sales, inventory or something one-off.": "到现金流量表里找现金去了哪里：客户没付的钱、存货，还是一次性的事。",
    "Check how the company covers the gap: cash in the bank, new debt or new shares.": "看看公司用什么补这个缺口：手里的现金、新借的债，还是新发的股票。",
    "Check the filing's explanation, and whether the money arrives in the next two quarters.": "看看财报怎么解释，再看接下来两季钱有没有收到。",
    "Find out who the large customers are and whether their orders for next year are signed.": "弄清大客户是谁，明年的订单签了没有。",
    NEXT_SHARES[0]: NEXT_SHARES[1],
    "If the new shares paid for an acquisition, they belong together with its revenue: take both out of the growth, or neither. " + NEXT_SHARES[0]:
        "如果新股是用来付收购款的，就要和买来的营收放在一起看：要么都从增长里去掉，要么都留着。" + NEXT_SHARES[1],
    "Ask whether the revenue that these purchases are for is as certain as the payments, and whether orders are signed for it.": "问一问：这些采购对应的营收，是不是和要付的钱一样确定？订单签了没有？",
}
CELLS = {
    "": "", "Check": "检查", "Result": "结果", "Operating income, from the main business": "营业利润（主业赚的）", "Other items, such as interest and investments": "其他项目，比如利息和投资",
    "Income tax (a plus is a tax credit)": "所得税（正数是退税或抵税）", "Profit": "利润", "Part of revenue": "营收的组成", "This quarter": "这一季", "A year ago": "一年前", "Added": "增加",
    "Quarter to": "截至", "Revenue": "营收", "vs a year ago": "同比", "Operating margin": "营业利润率", "Cash from operations": "经营现金流", "Investment": "投资支出", "Free cash flow": "自由现金流",
    "Stock pay": "股权激励", "Item": "项目", "Value": "数值", "Shares": "股数", "Market value": "总市值", "Debt / cash and short-term investments": "债务 / 现金和短期投资",
    "Enterprise value (EV)": "企业价值（EV，市值加债务减现金）", "Revenue, last 4 quarters": "近四季营收", "Operating margin, last 4 quarters": "近四季营业利润率", "Free cash flow, last 4 quarters": "近四季自由现金流",
    "Company": "公司", "EV": "企业价值（EV）", "EV / last-4-quarter revenue": "EV ÷ 近四季营收", "Latest quarter revenue growth": "最近一季营收同比", "Latest quarter": "最近一季截至",
    "Discount rate": "折现率（你要求的每年回报）", "later": "更晚", "out of range": "超出范围", "n/a": "没有数据", "Product": "产品", "Products": "产品", "Service": "服务", "Services": "服务", "Subscription": "订阅",
}
USD = r"-?US\$[\d,.]+[BM]?"
PCT = r"[+-]?[\d,.]+%"
DAY = r"\d{4}-\d\d-\d\d"
CHANGE = rf"{PCT}|\d+ times as much|from a loss to a profit|from a profit to a loss|a loss in both"
URL = r"https?://[^\s)]+"


# ------------------------------------------------------------- pieces

def number(v: Decimal) -> str:
    text = f"{v:,f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def money(text: str) -> str:
    """US$19.44B -> 194.4 亿美元, US$44M -> 4,400 万美元. A share price, which has no B or M, stays."""
    def one(m: re.Match) -> str:
        v = Decimal(m[2].replace(",", "")) * (1000 if m[3] == "B" else 1)               # in millions
        return f"{m[1]}{number(v / 100)} 亿美元" if v >= 100 else f"{m[1]}{number(v * 100)} 万美元" if v else "0"
    return re.sub(r"(-?)US\$([\d,.]*\d)([BM])", one, text)


def shares(text: str) -> str:
    """819.0M -> 8.19 亿"""
    v = Decimal(text.rstrip("M").replace(",", ""))
    return f"{number(v / 100)} 亿" if v >= 100 else f"{number(v * 100)} 万"


def change(text: str) -> str:
    words = {"from a loss to a profit": "由亏转盈", "from a profit to a loss": "由盈转亏", "a loss in both": "两次都亏损"}
    times = re.fullmatch(r"(\d+) times as much", text)
    return f"现在是一年前的 {times[1]} 倍" if times else words.get(text, text)


def names(text: str) -> str:
    return re.sub(rf" \(on ({DAY})\)", r"（\1 完成）", text).replace(" and ", "、")


def sources(text: str) -> str:
    return text.replace("([source]", "（[来源]").replace(", [second source]", "，[另一个来源]")[:-1] + "）"


def quarters(text: str) -> str:
    return "最近一季" if text == "the latest quarter" else f"最近 {re.search(r'[0-9]+', text)[0]} 季每季"


LINK = rf"\(\[source\]\({URL}\)(?:, \[second source\]\({URL}\))?\)"
C = {"u": USD, "p": PCT, "d": DAY, "c": CHANGE, "s": r"[\d,.]+M", "n": r"[\d,.]+", "w": r"(?:(?!\. [A-Z*]).)+?", "l": LINK, "a": rf"{USD}(?:, {USD})*", "q": r"the latest quarter|each of the last \d+ quarters"}
AS = {"u": money, "a": lambda v: money(v).replace(", ", "、"), "c": change, "s": shares, "w": names, "l": sources, "q": quarters}


def rule(pattern: str, zh: str) -> tuple[re.Pattern, list[str], str]:
    """A sentence pattern. {u} is an amount, {p} a percentage, {d} a day, {c} a change, {s} a number of shares, {w} names, {l} links."""
    kinds = re.findall(r"\{(\w)\}", pattern)
    text = re.sub(r"\\\{(\w)\\\}", lambda m: f"({C[m[1]]})", re.escape(pattern))
    return re.compile(text), kinds, zh


def apply(rules: list, text: str) -> str | None:
    for pattern, kinds, zh in rules:
        m = pattern.fullmatch(text)
        if m and not any(k == "w" and re.match(r"(?:the|a|an) ", v) for k, v in zip(kinds, m.groups())):     # "the distributors ..." isn't a name
            return zh.format(*(AS.get(k, str)(v) for k, v in zip(kinds, m.groups())))
    return None


SENTENCES = [rule(*r) for r in [
    ("Operating income {u}, against {u} a year ago ({c}).", "营业利润 {}，一年前 {}（{}）。"),
    ("Operating income {u}, profit {u}.", "营业利润 {}，利润 {}。"),
    ("Profit {u}, against {u} ({c}).", "利润 {}，一年前 {}（{}）。"),
    ("Operating margin {p}, against {p}.", "营业利润率 {}，一年前 {}。"),
    ("**Without the one-off items below: operating income {c}, profit about {c}.**", "**去掉下面的一次性项目：营业利润 {}，利润约 {}。**"),
    ("**Without the one-off items below: operating income {u}, against {u}; profit about {u}, against {u}.**", "**去掉下面的一次性项目：营业利润 {}，一年前 {}；利润约 {}，一年前 {}。**"),
    ("Without them: operating income {u}, profit about {u}.", "去掉它们：营业利润 {}，利润约 {}。"),
    ("Without them: operating income {u}, against {u} a year ago ({c}); profit about {u}, against {u} ({c}); operating margin {p}, against {p}.",
     "去掉它们：营业利润 {}，一年前 {}（{}）；利润约 {}，一年前 {}（{}）；营业利润率 {}，一年前 {}。"),
    ("Without them: operating income {u}, against {u} a year ago ({c}); profit about {u}, against {u} ({c}).", "去掉它们：营业利润 {}，一年前 {}（{}）；利润约 {}，一年前 {}（{}）。"),
    ("Items before tax are counted after {p} tax.", "税前的项目按扣掉 {} 的税来算。"),
    ("Fines and other items that don't lower the tax are counted in full.", "罚款等不能抵税的项目按全额算。"),
    ("The SEC data has no operating income, tax or profit for this quarter.", "SEC 的数据里没有这一季的营业利润、税或利润。"),
    ("Revenue {u}, against {u} a year ago ({p}).", "营收 {}，一年前 {}（{}）。"),
    ("There was no growth.", "没有增长。"),
    ("One-off items added {u} to it; without them: {p}.", "其中一次性项目加了 {}；去掉后是 {}。"),
    ("One-off items took {u} off it; without them: {p}.", "一次性项目让它少了 {}；去掉后是 {}。"),
    ("Without the one-off items of a year ago: {p}.", "去掉一年前的一次性项目：{}。"),
    ("At least {u} of it came with {w}, {p} of what was added.", "其中至少 {}是 {} 带来的，占增加部分的 {}。"),
    ("{u} of it came with {w}, {p} of what was added.", "其中 {}是 {} 带来的，占增加部分的 {}。"),
    ("At least {u} of it came with {w}.", "其中至少 {}是 {} 带来的。"), ("{u} of it came with {w}.", "其中 {}是 {} 带来的。"),
    ("Without that: at most {p}.", "不算的话最多 {}。"), ("Without that: {p}.", "不算的话是 {}。"),
    ("The company also names {w} as a reason, without saying how much revenue came with it.", "公司还说 {} 是增长的原因之一，但没说带来多少营收。"),
    ("The company bought {w}. It doesn't name them as a reason for the growth, and doesn't say how much revenue came with them.", "公司收购了 {}，没有把它们列为增长的原因，也没说带来多少营收。"),
    ("The company bought {w}. It doesn't name it as a reason for the growth, and doesn't say how much revenue came with it.", "公司收购了 {}，没有把它列为增长的原因，也没说带来多少营收。"),
    ("The company bought {w}. It doesn't name them as a reason for the growth, and calls the revenue that came with them not significant.", "公司收购了 {}，没有把它们列为增长的原因，并说它们带来的营收不多。"),
    ("The company bought {w}. It doesn't name it as a reason for the growth, and calls the revenue that came with it not significant.", "公司收购了 {}，没有把它列为增长的原因，并说它带来的营收不多。"),
    ("The company names no acquisition behind it.", "公司没有把收购列为增长的原因。"),
    ("The parts of revenue and the acquisitions haven't been copied from the filing yet.", "营收的组成和收购情况还没有从财报里抄下来。"),
    ("With {w} counted in both years, revenue in the fiscal year to {d} grew {p}, against {p} as reported {l}.", "把 {} 两年都算进去，到 {} 的财年营收增长 {}，公布的是 {}{}。"),
    ("With {w} counted in both years, revenue in the fiscal year to {d} grew {p} {l}.", "把 {} 两年都算进去，到 {} 的财年营收增长 {}{}。"),
    ("Last four quarters: profit {u}, cash from operations {u}.", "近四季：利润 {}，经营现金流 {}。"),
    ("Latest quarter: profit {u}, cash from operations {u}.", "最近一季：利润 {}，经营现金流 {}。"),
    ("The profit includes {u} from outside the main business, before tax, such as interest and gains on shares it owns and {u} of tax credits.", "利润里有 {}来自主业以外（税前），比如利息和持股的增值，还有 {}的退税或抵税。"),
    ("The profit includes {u} from outside the main business, before tax, such as interest and gains on shares it owns.", "利润里有 {}来自主业以外（税前），比如利息和持股的增值。"),
    ("The profit includes {u} of tax credits.", "利润里有 {}是退税或抵税。"),
    ("Such amounts often aren't cash.", "这些钱往往不是现金。"),
    ("The main business earned {u} before tax, so a price-to-earnings ratio based on this profit makes the stock look cheaper than its business is.", "主业税前只赚了 {}，所以如果用上面的总利润来算市盈率（股价 ÷ 每股利润），股票会显得比实际便宜。"),
    ("The main business lost {u} before tax, so a price-to-earnings ratio based on this profit makes the stock look cheaper than its business is.", "主业税前其实亏了 {}，所以如果用上面的总利润来算市盈率（股价 ÷ 每股利润），股票会显得比实际便宜。"),
    ("The SEC data has no profit or cash flow for one of the last four quarters.", "SEC 的数据缺近四季中某一季的利润或现金流。"),
    ("Last four quarters: {u} from operations, minus {u} invested, minus {u} of stock pay, leaves {u}.", "近四季：经营带来 {}，减去投资 {}，再减去股权激励 {}，剩下 {}。"),
    ("Free cash flow, before stock pay, was negative in {q} ({a}).", "{}的自由现金流（还没减股权激励）是负的（{}）。"),
    ("The SEC data lacks cash flow, investment or stock pay for one of the last four quarters.", "SEC 的数据缺近四季中某一季的现金流、投资或股权激励。"),
    ("{n} days of sales are unpaid, against {n} in the same quarter a year ago and {n} last quarter.", "有 {} 天的销售额还没收到钱，去年同季是 {} 天，上一季是 {} 天。"),
    ("{n} days of sales are unpaid, against {n} in the same quarter a year ago.", "有 {} 天的销售额还没收到钱，去年同季是 {} 天。"),
    ("The company doesn't report work done but not billed, so this covers customer bills only.", "公司没有公布已经做完、还没开账单的部分，所以这里只算了账单。"),
    ("The SEC data has no customer bills for this quarter or the one a year ago.", "SEC 的数据里没有这一季或去年同季的客户账单。"),
    ("The customer shares haven't been copied from the filing yet.", "客户占比还没有从财报里抄下来。"),
    ("The SEC data has no share count for this quarter or the one a year ago.", "SEC 的数据里没有这一季或去年同季的股数。"),
    ("{s} shares on average in the quarter, against {s} a year ago ({p}).", "这一季平均有 {}股，一年前 {}股（{}）。"),
    ("{s} shares on the first page of the report, some weeks after the quarter, against {s} a year ago ({p}).", "报告首页写的是 {}股（这一季结束几周后的数字），一年前 {}股（{}）。"),
    ("Revenue {p}, revenue per share {p}.", "营收 {}，每股营收 {}。"),
    ("With the notes, options and staff awards that can still turn into shares: {s}.", "算上以后还可能变成股票的可转债、期权和员工股票，是 {}股。"),
    ("With the notes, options and staff awards that could still turn into shares, it was {s} a quarter earlier.", "上一季算上以后可能变成股票的可转债、期权和员工股票，是 {}股。"),
    ("Shares that notes, options and staff awards could still add aren't given, because the quarter ended with a loss.", "这一季亏损，所以公司没有公布可转债、期权和员工股票还会增加多少股。"),
    ("The promised payments haven't been copied from the filing yet.", "答应要付的钱还没有从财报里抄下来。"),
    ("The filing gives no total.", "财报没有给出总数。"), ("The filing names no such contracts of note.", "财报没有写明值得一提的这类合同。"),
    ("{u} in signed contracts, against {u} of costs in the last four quarters.", "已签的合同共 {}，近四季的成本是 {}。"),
    ("{u} in signed contracts on {d}, the newest figure noted, against {u} of costs in the last four quarters.", "已签的合同共 {}（{} 的数字，是目前记下的最新数字），近四季的成本是 {}。"),
    ("{u} in signed contracts.", "已签的合同共 {}。"),
    ("{u} of it falls in the year to {d}.", "其中 {}要在截至 {} 的一年里付。"), ("{u} of it was due in the year to {d}.", "其中 {}应在截至 {} 的一年里付。"),
    ("The most in one year: {u}, in the year to {d}.", "最多的一年要付 {}，是截至 {} 的那一年。"),
    ("The most in one year: {u}, in the fiscal year to {d}.", "最多的一年要付 {}，是截至 {} 的那个财年。"),
    ("The company also burned cash in these four quarters: {u} of free cash flow.", "这四季公司还在消耗现金：自由现金流 {}。"),
]]
WHOLE = [rule(*r) for r in [
    ("# {w} ({w}): quarter to {d}", "# {}（{}）：截至 {} 的一季"),
    ("### {w}", "### {}"),
    ("## {w} size (price {u} on {d}; quarters to {d})", "## {} 的规模（{}，{} 的股价；季度截至 {}）"),
    ("The operating margin moved {n} points in a year. The reason hasn't been noted yet.", "营业利润率一年变了 {} 个百分点，原因还没有记下来。"),
    ("Start: revenue over the last 4 quarters ({u}); FCF margin moves from {p} today to the steady level over {n} years; {n} years, then {p} growth.",
     "起点：近四季营收（{0}）。自由现金流占营收的比例用 {2} 年从现在的 {1} 变到表里的水平；算 {3} 年，之后每年增长 {4}。"),
    ("Start: fiscal {n} revenue guidance, midpoint ({u}); FCF margin moves from {p} today to the steady level over {n} years; {n} years, then {p} growth.",
     "起点：公司给 {0} 财年营收预期的中间值（{1}）。自由现金流占营收的比例用 {3} 年从现在的 {2} 变到表里的水平；算 {4} 年，之后每年增长 {5}。"),
    ("Start: {n} revenue guidance, midpoint ({u}); FCF margin moves from {p} today to the steady level over {n} years; {n} years, then {p} growth.",
     "起点：公司给 {0} 年营收预期的中间值（{1}）。自由现金流占营收的比例用 {3} 年从现在的 {2} 变到表里的水平；算 {4} 年，之后每年增长 {5}。"),
    ("- {n} revenue guidance: {u} to {u} {l}.", "- 公司对 {} 年的营收预期：{}到 {}{}。"),
    ("The market value is counted with the diluted average, {s} shares: the count on the report's first page has shares that nobody has earned yet.",
     "总市值按平均股数算，并把以后可能增加的股票也算上，是 {}股：报告首页的股数里，有一些还没有人真正拿到。"),
    ("- Fiscal {n} revenue guidance: {u} to {u} {l}.", "- 公司对 {} 财年的营收预期：{}到 {}{}。"),
]]
CELL_RULES = [rule(*r) for r in [
    ("Quarter to {d}", "截至 {} 的一季"), ("FCF margin {p}", "自由现金流占营收 {}"), ("{p} a year (year-{n} revenue {u})", "每年 {}（第 {} 年营收 {}）"), ("{u} ({p} of revenue)", "{}（占营收 {}）"),
    ("{u} / {u}", "{} / {}"), ("{u} (latest quarter {u}, {p} y/y)", "{}（最近一季 {}，同比 {}）"), ("{s} ({s} diluted, latest quarter average)", "{}股（把以后可能增加的股票也算上，最近一季平均 {}股）"), ("{s}", "{}股"),
    ("{d} (what is left of it)", "{}（这一年剩下的部分）"), ("{n}x", "{} 倍"), ("Year to", "截至"), ("Fiscal year to", "财年截至"), ("n/a / {u}", "没有数据 / {}"), ("To be paid in it", "这一年要付"), ("To be paid in it, as of {d}", "这一年要付（{} 的数字）"),
]]
DCF_START = ("How to read the reverse DCF: it doesn't say what the stock is worth. It shows how fast revenue would have to grow, every year, for today's price to make sense. "
             "Compare that with the company's own growth, not with growth that came with acquisitions. ")
DCF_END = ". Then ask how likely that is to last."
OWN = [rule(*r) for r in [
    ("How much of the latest growth came with acquisitions hasn't been looked into yet", "最近的增长有多少是收购来的，还没有查"),
    ("With {w} counted in both years, revenue grew {p} in the fiscal year to {d}", "把 {0} 两年都算进去，到 {2} 的财年营收增长 {1}"),
    ("That is {p} in the latest quarter, and the company names no purchase behind it", "最近一季是 {}，公司没有把收购列为原因"),
    ("That is {p} in the latest quarter; the company also bought others, but doesn't name them as a reason", "最近一季是 {}；公司也收购了别的公司，但没有列为原因"),
    ("That is {p} in the latest quarter, with no recent purchase in it", "最近一季是 {}，里面没有最近收购来的"),
    ("The latest quarter's {p} includes acquisitions, and the company doesn't say how much", "最近一季的 {} 里含收购来的，公司没说有多少"),
    ("In the latest quarter that is at most {p}", "最近一季最多是 {}"), ("In the latest quarter that is about {p}", "最近一季约 {}"),
]]
LEADS = {"Why the operating margin moved: ": "营业利润率为什么变：", "What the company says about it: ": "公司怎么说：", "What for: ": "买什么：", "Where the change comes from: ": "变化从哪里来："}
IN = {"in operating income": "算在营业利润里", "in other items": "算在其他项目里", "in income tax": "算在所得税里"}


def sentences(text: str) -> str | None:
    """A paragraph of known sentences, or None if one of them isn't known."""
    out = []
    while text:
        # The longest known sentence first: names such as "Chronosphere, Inc." have a stop in them.
        for cut in [m.end() for m in re.finditer(r"[.](?:\*\*)?(?= |$)", text)][::-1]:
            zh = apply(SENTENCES, text[:cut])
            if zh is not None:
                break
        else:
            return None
        out.append(zh)
        text = text[cut:].lstrip()
    return "".join(out)


def cell(text: str) -> str:
    bold = re.fullmatch(r"\*\*(.+)\*\*", text)
    if bold:
        return f"**{cell(bold[1])}**"
    for known in (CELLS, STATUS, CHECKS):
        if text in known:
            return known[text]
    if re.fullmatch(rf"{PCT}|{DAY}|[A-Z.]{{1,6}}", text):
        return text
    if re.fullmatch(USD, text):
        return money(text)
    return apply(CELL_RULES, text) or Free(text)


def with_source(text: str) -> list[str]:
    m = re.fullmatch(rf"(.+?) ({LINK})", text)
    return [Free(m[1]), sources(m[2])] if m else [Free(text)]


def pieces(line: str) -> list[str]:
    """A line of the report in Chinese. What is left for a translator is a Free piece."""
    if not line or re.fullmatch(r"\|(-+\|)+", line):
        return [line]
    if line in LINES:
        return [LINES[line]]
    if line.startswith("|"):
        out = ["|"]
        for c in line.strip("|").split("|"):
            out += [" ", cell(c.strip()), " |"]
        return [p for p in out if p]
    for lead, known in (("Why it matters: ", WHY), ("Next step: ", NEXT)):
        if line.startswith(lead):
            return [{"Why it matters: ": "为什么重要：", "Next step: ": "下一步："}[lead], known.get(line[len(lead):]) or Free(line[len(lead):])]
    for lead, zh in LEADS.items():
        if line.startswith(lead):
            return [zh, *with_source(line[len(lead):])]
    if line.startswith("### ") and line[4:] in CHECKS:
        return ["### " + CHECKS[line[4:]]]
    m = re.fullmatch(rf"From the \[(10-[QK]\S*) filed ({DAY})\]\(({URL})\)\. Information about the company, not a recommendation\.", line)
    if m:
        return [f"根据 {m[2]} 提交的 [{m[1]} {"年报" if m[1].startswith("10-K") else "季报"}]({m[3]})。这是公司的信息，不是投资建议。"]
    m = re.fullmatch(r"\*\*(\d+) of (\d+) checks need a closer look(?:: (.+?))?\.\*\*(?: Not checked: (.+)\.)?", line)
    if m:
        listed = ["、".join(SHORT[x] for x in g.split(", ")) if g else "" for g in (m[3], m[4])]
        return [f"**{m[2]} 项检查里有 {m[1]} 项要细看{'：' + listed[0] if listed[0] else ''}。**" + (f"还没检查：{listed[1]}。" if listed[1] else "")]
    m = re.fullmatch(rf"- Quarter to ({DAY}), (in [a-z ]+): (\+?)({USD})\. (.+)", line)
    if m and m[2] in IN:
        return [f"- 截至 {m[1]} 的一季，{IN[m[2]]}：{m[3]}{money(m[4])}。", *with_source(m[5])]
    if line.startswith(DCF_START) and line.endswith(DCF_END):
        own = apply(OWN, line[len(DCF_START):-len(DCF_END)])
        if own:
            return [f"怎么看这张表：它不说股票值多少钱，只说营收每年要涨多快，现在的价格才说得通。拿它和公司自己的增长比，不要算上收购来的。{own}。再问一问，这样的增长能不能持续。"]
    m = re.fullmatch(r"(OK|LOOK CLOSER|NOT CHECKED)\. (.+)", line)
    if m:
        known = sentences(m[2])
        return [f"{STATUS[m[1]]}。", *([known] if known else with_source(m[2]))]
    known = apply(WHOLE, line) or sentences(line)
    return [known] if known else with_source(line)


# -------------------------------------------------------------- check

UNITS = {"trillion": 10**12, "billion": 10**9, "B": 10**9, "million": 10**6, "M": 10**6, "thousand": 1000, "万亿": 10**12, "亿": 10**8, "万": 10**4, "千": 1000, "": 1}


def figures(text: str) -> dict[str, set]:
    """What must be the same in both languages: the links, and every number, as a value. 1 to 12 may be written as words or be a month."""
    links = re.findall(URL, text)
    text = re.sub(URL, "", text)
    # "US$43 and US$29 billion": the unit belongs to both
    text = re.sub(r"([\d.,]*\d)( and | to | or |-)((?:US\$)?[\d.,]*\d) (trillion|billion|million)\b", r"\1 \4\2\3 \4", text)
    found = {"links": links, "percentages": set(), "numbers": set(), "order": [], "small": set()}
    for m in re.finditer(r"(\d[\d,]*(?:\.\d+)?)(%| ?(?:trillion|billion|million|thousand|[BM]\b|万亿|亿|万|千))?", text):
        v, unit = Decimal(m[1].replace(",", "")), (m[2] or "").strip()
        if unit == "%":
            found["percentages"].add(v.normalize())
            found["order"].append(v.normalize())
        elif (v := v * UNITS[unit]) > 12 or v != int(v):
            found["numbers"].add(v.normalize())
            found["order"].append(v.normalize())
        elif not re.match(r"-[KQ]\b", text[m.end():]):
            found["small"].add(v)
    return found


def problems(english: str, chinese: str) -> list[str]:
    en, zh = english.rstrip("\n").split("\n"), chinese.rstrip("\n").split("\n")
    if len(en) != len(zh):
        return [f"{len(zh)} lines, but the English report has {len(en)}: both need the same lines, empty ones included"]
    out = []
    for n, (a, b) in enumerate(zip(en, zh), 1):
        if OPEN in b:
            out.append(f"line {n}: not translated yet")
            continue
        parts = pieces(a)
        m = re.fullmatch("".join("(.+?)" if isinstance(p, Free) else re.escape(p) for p in parts), b)
        if not m:
            out.append(f"line {n}: the script's part was changed. It should be: {draft_line(a)}")
            continue
        if re.search(r"(?:\b[a-z]+ ){3}", re.sub(URL, "", b)):
            out.append(f"line {n}: there is still English in it: {b[:80]}")
        for free, text in zip([p for p in parts if isinstance(p, Free)], m.groups()):
            have, want = figures(text), figures(free)
            out += [f"line {n}: {k} differ. English {_show(want[k])}, Chinese {_show(have[k])}" for k in ("links", "percentages", "numbers") if have[k] != want[k]]
            if want["small"] - have["small"]:
                out.append(f"line {n}: missing in Chinese: {_show(want['small'] - have['small'])}")
    return out


def reread(english: str, chinese: str) -> list[str]:
    """Lines whose figures come in another order than in English. That can be good Chinese, or two figures changed places."""
    return [f"line {n}: {b}" for n, (a, b) in enumerate(zip(english.split("\n"), chinese.split("\n")), 1)
            if any(isinstance(p, Free) for p in pieces(a)) and figures(a)["order"] != figures(b)["order"]]


def _show(values) -> str:
    return ", ".join(str(v) if isinstance(v, str) else f"{v:f}" for v in (values if isinstance(values, list) else sorted(values))) or "none"


def draft_line(line: str) -> str:
    return "".join(f"{OPEN}{p}{CLOSE}" if isinstance(p, Free) else p for p in pieces(line))


def newest(folder: Path) -> Path | None:
    return max((p for p in (folder / "quarterly").glob("*.md") if re.fullmatch(DAY, p.stem)), default=None)


def paths(slug: str, research: Path) -> tuple[Path, Path]:
    en = newest(research / slug)
    if en is None:
        raise SystemExit(f"{slug}: there is no quarterly report")
    return en, en.with_suffix(".zh.md")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    what = ap.add_mutually_exclusive_group(required=True)
    what.add_argument("--draft", metavar="SLUG")
    what.add_argument("--check", metavar="SLUG")
    what.add_argument("--check-all", action="store_true")
    ap.add_argument("--force", action="store_true", help="with --draft: replace a translation that exists")
    ap.add_argument("--watchlist", default="watchlist.json")
    ap.add_argument("--research-dir", default="research")
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    research = Path(a.research_dir)
    if a.draft:
        en, zh = paths(a.draft, research)
        if zh.exists() and not a.force:
            raise SystemExit(f"{zh.as_posix()} already exists; use --force to replace it")
        text = "\n".join(draft_line(x) for x in en.read_text(encoding="utf-8").rstrip("\n").split("\n")) + "\n"
        zh.write_text(text, encoding="utf-8")
        print(f"Wrote {zh.as_posix()}: {text.count(OPEN)} pieces to translate, each marked {OPEN}...{CLOSE}")
        return
    slugs = [a.check] if a.check else [s["slug"] for s in json.loads(Path(a.watchlist).read_text(encoding="utf-8"))["stocks"] if s.get("enabled", True)]
    bad = 0
    for slug in slugs:
        en, zh = paths(slug, research)
        found = problems(en.read_text(encoding="utf-8"), zh.read_text(encoding="utf-8")) if zh.exists() else ["there is no Chinese version"]
        bad += len(found)
        print(f"{'OK' if not found else 'WRONG'} {zh.as_posix()}" + "".join(f"\n  {p}" for p in found))
        if not found:
            print("".join(f"  READ AGAIN, the figures are in another order than in English: {x}\n" for x in reread(en.read_text(encoding="utf-8"), zh.read_text(encoding="utf-8"))), end="")
    if bad:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
