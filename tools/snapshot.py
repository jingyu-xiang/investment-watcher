#!/usr/bin/env python3
"""Write the snapshots and the phone notification from one routine run.

A snapshot has two parts: what the data says, with a fixed verdict on whether the
price is low, normal or high (tools/price_level.py), and what lies beyond the data:
news, the latest quarterly report, the owner's investment thesis and coming dates.
Every number comes from the tools. The AI model that runs the routine only supplies
the news and says which thesis points it touches, in a notes file. It can't change
the verdict. Each snapshot is in English first, then the same in Chinese.

After tools/run_watch.py, from the project root:
  --write <slug>    full run (15:30): check the notes, write the snapshot
  --alerts <slug>   check run: is there anything the owner should hear about now?
  --notify          the one phone message for this run, all stocks together, or
                    NOTHING TO SEND

The notes file is <out>/<slug>/notes.json:
  {"news": [{"effect": "supports", "en": "...", "zh": "...", "source": "Reuters",
             "url": "https://...", "material": true, "push_zh": "..."}],
   "thesis": [{"id": 2, "effect": "against", "en": "...", "zh": "..."}]}
effect is supports, against or neutral, always about the company's business. material
marks news worth a phone message; it needs push_zh, a headline of at most 40
characters. At most 4 news items. Add "news_unavailable": true when the search failed,
so that the snapshot doesn't claim there was no news.

A check run sends a message when a watch condition goes from not met to met, when the
verdict differs from the last snapshot's, or when there is material news. Nothing is
sent twice on the same day, and no story twice within a week (alerts_state.json).
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import re
import sys
import time
import urllib.parse
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from entry_levels import cache_path, parse_chart  # noqa: E402
from price_level import YEARS, day_share  # noqa: E402
from quarterly_report import LOOK, NOT_CHECKED  # noqa: E402
from run_watch import enabled_stocks, snapshot_path  # noqa: E402
from snapshot_facts import read_json, safe, to_et  # noqa: E402

NOTIFY_MAX = 200       # characters in the phone message
PUSH_ZH_MAX = 40
TEXT_MAX = 300
MAX_NEWS = 4
NEWS_DAYS = 7          # a story is not sent again within this many days
DIP_WINDOW = "20"      # trading days, one of the windows in tools/entry_levels.py
DEFAULT_DIP = 1.5      # the dip shown when the owner has no dip condition
EFFECTS = ("supports", "against", "neutral")

TEXT = {
    "en": {
        "title": "# {name} ({ticker}): {verdict}{marks}", "mark_join": ", ", "marks": " ({})",
        "verdict": {"low": "on the low side, worth a serious look", "normal": "normal, keep watching",
                    "high": "on the high side, keep watching", None: "not enough data to judge"},
        "band": {"low": "low", "normal": "normal", "high": "high", None: "no verdict"},
        "low_confidence": "low confidence", "near_edge": "close to a limit",
        "open": "{date} {time} ET, market open", "closed": "{date} close",
        "price": "{when} · {price} ({chg}) · CDR {cdr}", "price_no_cdr": "{when} · {price} ({chg})", "cdr_day": "{cdr} (on {date})",
        "cheap": "> It may be cheap for a reason: {}.", "cheap_join": "; ",
        "cheap_revenue": "the latest quarter's revenue is {} from a year earlier", "cheap_checks": "the quarterly report says to look closer at {}",
        "part1": "## 1. What the data says", "head": ["Question", "Data", "What it means"], "na": "n/a", "missing": "Not available in this run",
        "cad": " ({})", "q_ps": "Is it expensive?", "ps": "{ps}x sales",
        "ps_means": "Dearer than on {y2}% of days in the past 2 years (1 year: {y1}, 3 years: {y3}{split})",
        "split": ", so they don't agree", "short_history": "too little history", "ps_none": "Too little history to compare with",
        "sec_date": ". Company figures downloaded on {}",
        "q_limits": "Where does the verdict change?", "limits": "about {low} and {high}", "limits_means": "Low at or below the first, high above the second",
        "q_track": "Has this method worked on {}?", "track": {"worked": "Yes, so far", "backwards": "No, it has pointed the wrong way", "unknown": "Too little history to tell"},
        "track_means": "Half a year later, on average: {low} after a low reading, {high} after a high one",
        "q_growth": "What growth does the price assume?", "growth": "about {g}% a year for {n} years", "growth_means": "Latest quarter: {}",
        "q_range": "Where in its 1-year range?", "range_means": "Lowest {low}, highest {high}",
        "q_dip": "Waiting for a dip of {}x a typical day's move", "dip_means": "Reached within {n} trading days in {p}% of past cases",
        "q_conditions": "Your conditions", "conditions": "{met} of {total} met", "names": ": {}", "join": ", ",
        "cond_same": "No change since the last snapshot", "cond_new": "Newly met: {}", "cond_gone": "No longer met: {}", "cond_join": ". ",
        "q_market": "Market",
        "part2": "## 2. Beyond the data", "news": "**News**", "no_news": "No important news in the past 24 hours.",
        "news_unavailable": "The news search didn't work in this run, so there may be news missing here.",
        "effect": {"supports": "Supports", "against": "Against", "neutral": "Neutral"}, "item": "- [{effect}] {text} ([{source}]({url}))",
        "report": "**Latest quarterly report (to {end}):** {n} of {total} checks need a closer look{names}{link}", "report_link": " ([report]({}))",
        "report_unchecked": "; not checked yet: {}",
        "thesis": "**Investment thesis{draft}**", "draft": " (draft)", "point": "{id}. {text}: {state}", "unchanged": "no change",
        "point_supports": "**supported**, {}", "point_against": "**weakened**, {why} (wrong if {broken})",
        "thesis_broken": "**Investment thesis:** thesis.json can't be read",
        "dates": "**Coming up:** {}", "dates_join": "; ", "date": "{date}, {text}{open} ([source]({url}))", "date_open": ", not confirmed yet",
        "since": "**Since the last snapshot ({date}):** {verdict}, price {chg}", "same": "same verdict", "moved": "verdict changed from {} to {}",
        "first": "**Since the last snapshot:** this is the first one in this format, so there is nothing to compare with",
        "end": "*Information, not a recommendation.*",
        "checks": {},
    },
    "zh": {
        "title": "# {name}（{ticker}）：{verdict}{marks}", "mark_join": "，", "marks": "（{}）",
        "verdict": {"low": "偏低，值得认真研究", "normal": "正常，继续观察", "high": "偏高，继续观察", None: "数据不足，无法判断"},
        "band": {"low": "偏低", "normal": "正常", "high": "偏高", None: "无结论"},
        "low_confidence": "把握低", "near_edge": "接近分界",
        "open": "{date} {time}（美东时间），盘中", "closed": "{date} 收盘",
        "price": "{when} · {price}（{chg}） · CDR {cdr}", "price_no_cdr": "{when} · {price}（{chg}）", "cdr_day": "{cdr}（{date}）",
        "cheap": "> 便宜可能有原因：{}。", "cheap_join": "；",
        "cheap_revenue": "最近一季营收同比 {}", "cheap_checks": "季度报告提醒要细看{}",
        "part1": "## 1. 数据怎么说", "head": ["问题", "数据", "说明"], "na": "无", "missing": "这次没有取到",
        "cad": "（{}）", "q_ps": "现在贵不贵？", "ps": "市销率 {ps} 倍",
        "ps_means": "比过去 2 年里 {y2}% 的日子贵（1 年：{y1}，3 年：{y3}{split}）",
        "split": "，三者不一致", "short_history": "历史太短", "ps_none": "历史太短，没法比较",
        "sec_date": "。公司数据是 {} 下载的",
        "q_limits": "到什么价格结论会变？", "limits": "约 {low} 和 {high}", "limits_means": "不高于前者算偏低，高于后者算偏高",
        "q_track": "这个方法在 {} 身上灵吗？", "track": {"worked": "到目前为止有效", "backwards": "不灵，过去方向是反的", "unknown": "历史太短，看不出来"},
        "track_means": "半年后的平均涨跌：偏低之后 {low}，偏高之后 {high}",
        "q_growth": "这个价格假设增长多快？", "growth": "每年约 {g}%，连续 {n} 年", "growth_means": "最近一季：{}",
        "q_range": "在近 1 年区间的什么位置？", "range_means": "最低 {low}，最高 {high}",
        "q_dip": "等一次相当于 {} 倍日常波动的下跌", "dip_means": "过去有 {p}% 的情况在 {n} 个交易日内到过",
        "q_conditions": "你的条件", "conditions": "{total} 个里满足 {met} 个", "names": "：{}", "join": "、",
        "cond_same": "和上一份快照相比没有变化", "cond_new": "新满足：{}", "cond_gone": "不再满足：{}", "cond_join": "。",
        "q_market": "大盘",
        "part2": "## 2. 数据以外", "news": "**新闻**", "no_news": "过去 24 小时没有重要新闻。",
        "news_unavailable": "这次新闻搜索没有成功，这里可能漏了新闻。",
        "effect": {"supports": "支持", "against": "不利", "neutral": "中性"}, "item": "- [{effect}] {text}（[{source}]({url})）",
        "report": "**最近的季度报告（截至 {end}）：** {total} 项检查里有 {n} 项要细看{names}{link}", "report_link": "（[报告]({})）",
        "report_unchecked": "；还没检查：{}",
        "thesis": "**投资论点{draft}**", "draft": "（草稿）", "point": "{id}. {text}：{state}", "unchanged": "没有变化",
        "point_supports": "**得到支持**，{}", "point_against": "**受到冲击**，{why}（推翻条件：{broken}）",
        "thesis_broken": "**投资论点：** 读不了 thesis.json",
        "dates": "**接下来：** {}", "dates_join": "；", "date": "{date}，{text}{open}（[来源]({url})）", "date_open": "，未确认",
        "since": "**和上一份快照（{date}）相比：** {verdict}，价格 {chg}", "same": "结论不变", "moved": "结论从{}变为{}",
        "first": "**和上一份快照相比：** 这是新格式的第一份，没有可比的",
        "end": "*这是信息，不是投资建议。*",
        "checks": {"cash behind the profit": "利润有没有变成现金", "cash left over": "投资和股权激励之后还剩多少现金",
                   "unpaid sales": "客户还没付的钱", "customer concentration": "客户集中度"},
    },
}


# ------------------------------------------------------------- numbers

def usd(v: float | None, digits: int = 2) -> str:
    return "n/a" if v is None else f"US${v:,.{digits}f}"


def cad(v: float | None) -> str:
    return "n/a" if v is None else f"C${v:,.2f}"


def signed(share: float | None, digits: int = 0) -> str:
    """0.138 -> +14%."""
    return "n/a" if share is None else f"{100 * share:+.{digits}f}%"


# --------------------------------------------------------------- inputs

def load_json(path: Path) -> dict:
    data = read_json(path)
    if data is None:
        raise SystemExit(f"{path.as_posix()} is missing; run tools/run_watch.py first")
    return data


def bench_change(symbol: str, data_dir: str) -> float | None:
    """Today's change of SPY or QQQ from the prices tools/technicals.py cached in this run."""
    path = Path(cache_path(data_dir, symbol))
    try:
        if time.time() - path.stat().st_mtime > 6 * 3600:
            return None
        bars = parse_chart(json.loads(path.read_text(encoding="utf-8")))[1]
        return bars[-1]["close"] / bars[-2]["close"] - 1
    except (OSError, ValueError, KeyError, IndexError):
        return None


def load_thesis(folder: Path) -> dict | None:
    """The owner's thesis; {"broken": True} if the file can't be used, since only the owner may fix it."""
    path = folder / "thesis.json"
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        for p in data["points"]:
            if not all(isinstance(p[k], str) and p[k] for k in ("en", "zh", "broken_if_en", "broken_if_zh")):
                raise ValueError("empty text")
            int(p["id"])
        return data
    except (ValueError, KeyError, TypeError) as exc:
        print(f"Warning: {path.as_posix()} can't be used ({exc!r})")
        return {"broken": True, "points": []}


def load_dates(folder: Path, today: str) -> list[dict]:
    """The next two dates. A date can be a month ("2027-02"); it counts as coming until that month is over."""
    path = folder / "dates.json"
    if not path.exists():
        return []
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))["dates"]
    except (ValueError, KeyError, TypeError) as exc:
        raise ValueError(f"{path.as_posix()}: not in the expected shape ({exc!r})") from exc
    try:
        for i, d in enumerate(rows, 1):
            where = f"{path.as_posix()}, date {i}"
            if not re.fullmatch(r"\d{4}-\d{2}(-\d{2})?", str(d.get("date"))):
                raise ValueError(f"{where}: date must be YYYY-MM-DD or YYYY-MM")
            try:
                dt.date.fromisoformat(d["date"] if len(d["date"]) == 10 else d["date"] + "-01")
            except ValueError:
                raise ValueError(f"{where}: there is no such day as {d['date']}") from None
            if len(d["date"]) == 7 and d.get("confirmed"):
                raise ValueError(f"{where}: a confirmed date needs the day")
            check_text(d, where)
            check_url(d.get("source"), where, "source")
    except (TypeError, AttributeError) as exc:
        raise ValueError(f"{path.as_posix()}: not in the expected shape ({exc!r})") from exc
    return sorted((d for d in rows if d["date"] >= today[:len(d["date"])]), key=lambda d: (d["date"] + "-99")[:10])[:2]


def gather(slug: str, research: Path, out_root: Path, data_dir: str) -> dict:
    """Everything one stock's snapshot needs. Whatever a failed step should have supplied is None."""
    folder, out = research / slug, out_root / slug
    run = load_json(out / "run.json")
    if not run["status"].startswith("ok"):
        raise SystemExit(f"{slug}: {run['status']}, so there is nothing to write for this stock")
    cfg, tech, tk = load_json(folder / "watch_config.json"), folder / "technicals", run["ticker"]
    worked = lambda step, path: read_json(path) if run["steps"].get(step) == 0 else None  # noqa: E731
    t = load_json(tech / f"{safe(tk)}_technicals_latest.json")
    cdr = worked("cdr", tech / f"{safe(run['cdr'])}_technicals_latest.json") if run.get("cdr") else None
    price, when = t["last"]["close"], to_et(dt.datetime.fromisoformat(t["generated_at"]))
    levels = worked("levels", tech / f"{safe(tk)}_entry_levels_latest.json")
    dip = None
    if levels:
        rows = levels["levels"]
        row = next((r for r in rows if r["is_user_condition"]), None) or next((r for r in rows if r["k_sigma"] == DEFAULT_DIP), None)
        if row:
            dip = {"k": row["k_sigma"], "usd": row["be_level"], "cad": row["cdr_level"], "reached": row["history"][DIP_WINDOW]["fill_pct"]}
    level = worked("price_level", tech / f"{safe(tk)}_price_level_latest.json")
    report = folder / "quarterly" / f"{level['quarter_end']}.md" if level and level.get("quarter_end") else None
    state = worked("conditions", tech / "conditions_state.json")
    return {
        "slug": slug, "folder": folder, "run": run, "run_id": t["generated_at"], "when": when, "name": cfg["name"], "ticker": tk,
        "date": t["last_bar_date"], "partial": bool(t.get("last_bar_is_partial")), "price": price,
        "chg": None if t["last"].get("chg_pct") is None else t["last"]["chg_pct"] / 100,
        "cdr": {"price": cdr["last"]["close"], "date": cdr["last_bar_date"]} if cdr else None,
        "level": level, "dip": dip, "conditions": state,
        "bench": [(b.strip(), bench_change(b.strip(), data_dir)) for b in cfg.get("benchmarks", "SPY,QQQ").split(",") if b.strip()],
        "report": f"../quarterly/{report.name}" if report and report.exists() else None,
        "thesis": load_thesis(folder),
    }


# ---------------------------------------------------------------- notes

def check_text(item: dict, where: str, keys=("en", "zh"), limit: int = TEXT_MAX) -> None:
    for k in keys:
        v = item.get(k)
        if not isinstance(v, str) or not v.strip():
            raise ValueError(f"{where}: {k} is missing")
        if "\n" in v or len(v) > limit:
            raise ValueError(f"{where}: {k} must be one line of at most {limit} characters")
        if k.endswith("zh") and not re.search(r"[\u4e00-\u9fff]", v):
            raise ValueError(f"{where}: {k} must be in Chinese")


def check_url(url, where: str, name: str = "url") -> None:
    if not isinstance(url, str) or not re.fullmatch(r"https://[^\s<>\"]+", url):
        raise ValueError(f"{where}: {name} must be an https address")


def check_notes(notes, thesis: dict | None) -> dict:
    """The model's notes, or a ValueError that says which entry is wrong."""
    if not isinstance(notes, dict):
        raise ValueError("the notes must be a JSON object with \"news\" and \"thesis\"")
    unknown = set(notes) - {"news", "thesis", "news_unavailable"}
    if unknown or not isinstance(notes.get("news"), list) or not isinstance(notes.get("thesis", []), list):
        raise ValueError("the notes need \"news\" (a list) and may have \"thesis\" (a list) and \"news_unavailable\""
                         + (f"; unknown: {', '.join(sorted(unknown))}" if unknown else ""))
    if len(notes["news"]) > MAX_NEWS:
        raise ValueError(f"at most {MAX_NEWS} news items, got {len(notes['news'])}; keep the most important")
    points = {int(p["id"]): p for p in (thesis or {}).get("points", [])}
    seen = set()
    for kind in ("news", "thesis"):
        for i, item in enumerate(notes.get(kind, []), 1):
            where = f"{kind} {i}"
            if not isinstance(item, dict):
                raise ValueError(f"{where}: must be an object")
            if item.get("effect") not in EFFECTS:
                raise ValueError(f"{where}: effect must be one of {', '.join(EFFECTS)}")
            check_text(item, where)
            if kind == "thesis":
                if item.get("id") not in points or item["id"] in seen:
                    raise ValueError(f"{where}: id must be one of the points in thesis.json ({', '.join(map(str, points)) or 'none'}), each once")
                seen.add(item["id"])
                continue
            check_url(item.get("url"), where)
            if not isinstance(item.get("source"), str) or not re.fullmatch(r"[^\[\]\n]{1,60}", item["source"]):
                raise ValueError(f"{where}: source must be the publisher's name")
            if item.get("material"):
                check_text(item, where, ("push_zh",), PUSH_ZH_MAX)
    return notes


def read_notes(path: Path, thesis: dict | None) -> dict:
    if not path.exists():
        raise SystemExit(f"{path.as_posix()} is missing; write the notes first (see the top of tools/snapshot.py)")
    try:
        return check_notes(json.loads(path.read_text(encoding="utf-8")), thesis)
    except ValueError as exc:  # includes JSON errors
        raise SystemExit(f"{path.as_posix()} was not accepted, nothing was written: {exc}") from exc


# --------------------------------------------------------------- layout

def check_names(level: dict, status: str, T: dict) -> list[str]:
    return [T["checks"].get(c["short"], c["short"]) for c in level.get("checks") or [] if c["status"] == status]


def condition_names(d: dict, ids: list[str], lang: str) -> list[str]:
    names = d["conditions"]["names"]
    return [names[i]["short_zh" if lang == "zh" else "short"] for i in ids]


def verdict(d: dict) -> tuple[str | None, list[str]]:
    """The band and its marks (keys of TEXT)."""
    level = d["level"]
    if not level or level["band"] is None:
        return None, []
    return level["band"], [m for m in ("low_confidence", "near_edge") if level[m]]


def cheap_reasons(d: dict, T: dict) -> list[str]:
    """Why a low price may be deserved: shrinking revenue, or checks that need a closer look."""
    level = d["level"]
    if not level or level["band"] != "low":
        return []
    out = []
    if level.get("latest_growth") is not None and level["latest_growth"] < 0:
        out.append(T["cheap_revenue"].format(signed(level["latest_growth"])))
    closer = check_names(level, LOOK, T)
    if closer:
        out.append(T["cheap_checks"].format(T["join"].join(closer)))
    return out


def data_rows(d: dict, before: dict | None, lang: str) -> list[tuple[str, str, str]]:
    T, level, rows = TEXT[lang], d["level"], []
    ratio = d["cdr"]["price"] / d["price"] if d["cdr"] else None
    in_cad = lambda v: T["cad"].format(cad(v)) if v is not None else ""  # noqa: E731
    missing = (T["na"], T["missing"])

    if not level:
        rows += [(q, *missing) for q in (T["q_ps"], T["q_limits"], T["q_track"].format(d["ticker"]), T["q_growth"], T["q_range"])]
    else:
        pct = level["pct"]
        ps = T["na"] if level["ps"] is None else T["ps"].format(ps=f"{level['ps']:.1f}")
        if pct["2y"] is None:
            means = T["ps_none"]
        else:
            other = {w: T["short_history"] if pct[w] is None else f"{day_share(pct[w])}%" for w in ("1y", "3y")}
            split = T["split"] if len({b for b in level["bands"].values() if b}) > 1 else ""
            means = T["ps_means"].format(y2=day_share(pct["2y"]), y1=other["1y"], y3=other["3y"], split=split)
        if level.get("sec_date") and level["sec_date"] != level["date"]:
            means += T["sec_date"].format(level["sec_date"])
        rows.append((T["q_ps"], ps, means))
        if level["low_below"] is None:
            rows.append((T["q_limits"], T["na"], T["ps_none"]))
        else:
            low, high = (usd(v, 0) + in_cad(v * ratio if ratio else None) for v in (level["low_below"], level["high_above"]))
            rows.append((T["q_limits"], T["limits"].format(low=low, high=high), T["limits_means"]))
        track = level["track"]
        means = "" if track["result"] == "unknown" else T["track_means"].format(low=signed(track["low_mean"]), high=signed(track["high_mean"]))
        rows.append((T["q_track"].format(d["ticker"]), T["track"][track["result"]], means))
        g = level["implied_growth"]
        rows.append((T["q_growth"], T["na"] if g is None else T["growth"].format(g=f"{100 * g:.0f}", n=YEARS),
                     T["growth_means"].format(signed(level["latest_growth"])) if level.get("latest_growth") is not None else ""))
        r = level["range_52w"]
        rows.append((T["q_range"], T["na"] if r["pos"] is None else f"{100 * r['pos']:.0f}%",
                     T["range_means"].format(low=usd(r["low"]), high=usd(r["high"]))))

    dip = d["dip"]
    rows.append((T["q_dip"].format(f"{dip['k'] if dip else DEFAULT_DIP:g}"),
                 *((usd(dip["usd"]) + in_cad(dip["cad"]), T["dip_means"].format(n=DIP_WINDOW, p=f"{dip['reached']:.0f}")) if dip else missing)))

    state = d["conditions"]
    if not state:
        rows.append((T["q_conditions"], *missing))
    else:
        met = [i for i, on in state["met"].items() if on]
        data = T["conditions"].format(met=len(met), total=len(state["met"]))
        if met:
            data += T["names"].format(T["join"].join(condition_names(d, met, lang)))
        means = ""
        if before and before.get("conditions") is not None:
            old = before["conditions"]
            new = [i for i in met if not old.get(i)]
            gone = [i for i, on in state["met"].items() if not on and old.get(i)]
            parts = [T[key].format(T["join"].join(condition_names(d, ids, lang))) for key, ids in (("cond_new", new), ("cond_gone", gone)) if ids]
            means = T["cond_join"].join(parts) if parts else T["cond_same"]
        rows.append((T["q_conditions"], data, means))
    rows.append((T["q_market"], T["join"].join(f"{sym} {signed(chg, 1)}" for sym, chg in d["bench"]), ""))
    return rows


def thesis_lines(d: dict, notes: dict, lang: str) -> list[str]:
    T, thesis = TEXT[lang], d["thesis"]
    if not thesis:
        return []
    if thesis.get("broken"):
        return ["", T["thesis_broken"]]
    said = {n["id"]: n for n in notes.get("thesis", [])}
    out = ["", T["thesis"].format(draft="" if thesis.get("status") == "final" else T["draft"]), ""]
    for p in thesis["points"]:
        n = said.get(int(p["id"]))
        if not n or n["effect"] == "neutral":
            state = T["unchanged"]
        elif n["effect"] == "supports":
            state = T["point_supports"].format(n[lang])
        else:
            state = T["point_against"].format(why=n[lang], broken=p[f"broken_if_{lang}"])
        out.append(T["point"].format(id=p["id"], text=p[lang], state=state))
    return out


def render(d: dict, notes: dict, dates: list[dict], before: dict | None, lang: str) -> list[str]:
    """One language of the snapshot. Both languages go through here, so they can't drift apart."""
    T = TEXT[lang]
    band, marks = verdict(d)
    marks_text = T["marks"].format(T["mark_join"].join(T[m] for m in marks)) if marks else ""
    when = T["open"].format(date=d["date"], time=f"{d['when']:%H:%M}") if d["partial"] else T["closed"].format(date=d["date"])
    line = {"when": when, "price": usd(d["price"]), "chg": signed(d["chg"], 1)}
    if d["cdr"]:
        text = cad(d["cdr"]["price"])
        line["cdr"] = text if d["cdr"]["date"] == d["date"] else T["cdr_day"].format(cdr=text, date=d["cdr"]["date"])
    out = [T["title"].format(name=d["name"], ticker=d["ticker"], verdict=T["verdict"][band], marks=marks_text), "",
           T["price" if d["cdr"] else "price_no_cdr"].format(**line)]
    reasons = cheap_reasons(d, T)
    if reasons:
        out += ["", T["cheap"].format(T["cheap_join"].join(reasons))]

    out += ["", T["part1"], "", "| " + " | ".join(T["head"]) + " |", "|---|---|---|"]
    out += [f"| {q} | {data} | {means} |" for q, data, means in data_rows(d, before, lang)]

    out += ["", T["part2"], "", T["news"], ""]
    out += [T["item"].format(effect=T["effect"][n["effect"]], text=n[lang].strip(), source=n["source"].strip(), url=n["url"].replace(")", "%29"))
            for n in notes["news"]]
    if not notes["news"]:
        out.append(T["news_unavailable"] if notes.get("news_unavailable") else T["no_news"])
    elif notes.get("news_unavailable"):
        out += ["", T["news_unavailable"]]

    level = d["level"]
    if level and level.get("checks"):
        closer, unchecked = (check_names(level, s, T) for s in (LOOK, NOT_CHECKED))
        names = (T["names"].format(T["join"].join(closer)) if closer else "") + \
            (T["report_unchecked"].format(T["join"].join(unchecked)) if unchecked else "")
        out += ["", T["report"].format(end=level["quarter_end"], n=len(closer), total=len(level["checks"]), names=names,
                                       link=T["report_link"].format(d["report"]) if d["report"] else "")]
    out += thesis_lines(d, notes, lang)
    if dates:
        out += ["", T["dates"].format(T["dates_join"].join(
            T["date"].format(date=x["date"], text=x[lang], open="" if x.get("confirmed") else T["date_open"], url=x["source"].replace(")", "%29"))
            for x in dates))]
    if before:
        change = T["same"] if before["band"] == band else T["moved"].format(T["band"][before["band"]], T["band"][band])
        out += ["", T["since"].format(date=before["date"], verdict=change, chg=signed(d["price"] / before["price"] - 1, 1))]
    else:
        out += ["", T["first"]]
    return out + ["", T["end"]]


# ----------------------------------------------------- state and messages

def save(path: Path, data: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")


def story(url: str) -> str:
    """An address without tracking codes, to recognise the same article."""
    u = urllib.parse.urlsplit(url)
    query = urllib.parse.urlencode([(k, v) for k, v in urllib.parse.parse_qsl(u.query) if not k.lower().startswith("utm_")])
    return urllib.parse.urlunsplit((u.scheme, u.netloc.lower(), u.path.rstrip("/"), query, ""))


def alerts_state(d: dict) -> dict:
    """What was already sent: today's alerts, and the stories of the past week. Each entry remembers its run, so that
    doing the same run's step twice gives the same message."""
    state = read_json(d["folder"] / "technicals" / "alerts_state.json") or {}
    today = d["when"].date()
    first = (today - dt.timedelta(days=NEWS_DAYS)).isoformat()
    return {"date": today.isoformat(), "sent": state.get("sent", {}) if state.get("date") == today.isoformat() else {},
            "news": [n for n in state.get("news", []) if n["date"] >= first]}


def new_stories(d: dict, notes: dict, state: dict) -> list[dict]:
    told = {n["url"] for n in state["news"] if n["run"] != d["run_id"]}
    return [n for n in notes["news"] if n.get("material") and story(n["url"]) not in told]


def remember_news(d: dict, items: list[dict], state: dict) -> None:
    known = {n["url"] for n in state["news"]}
    for n in items:
        if story(n["url"]) not in known:
            state["news"].append({"url": story(n["url"]), "date": d["when"].date().isoformat(), "run": d["run_id"], "zh": n["zh"]})


def headline(d: dict, n: dict) -> str:
    text = n["push_zh"].strip()
    return text if d["ticker"] in text else f"{d['ticker']} {text}"


def rank_zh(p: float | None) -> str:
    if p is None:
        return ""
    return "两年里最贵" if p == 1 else "两年里最便宜" if p == 0 else f"比两年里 {day_share(p)}% 的日子贵"


def write_snapshot(d: dict, notes: dict, dates: list[dict], out: Path) -> tuple[Path, str]:
    """Write the snapshot, remember it for the next comparison, and leave the stock's part of the phone message."""
    tech = d["folder"] / "technicals"
    saved = read_json(tech / "snapshot_state.json") or {}
    again = (saved.get("latest") or {}).get("run") == d["run_id"]       # the same run, written a second time
    before = saved.get("before") if again else saved.get("latest")
    snaps = d["folder"] / "snapshots"
    path = snaps / saved["latest"]["file"] if again else snapshot_path(snaps, d["when"])
    lines = render(d, notes, dates, before, "en") + ["", "---", ""] + render(d, notes, dates, before, "zh")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")

    band, marks = verdict(d)
    met = d["conditions"]["met"] if d["conditions"] else None
    save(tech / "snapshot_state.json", {"latest": {"run": d["run_id"], "file": path.name, "date": d["date"], "price": d["price"],
                                                   "band": band, "conditions": met}, "before": before})
    state, T = alerts_state(d), TEXT["zh"]
    save(out / "message.json", {
        "kind": "full", "ticker": d["ticker"],
        "verdict": T["verdict"][band] + (T["marks"].format(T["mark_join"].join(T[m] for m in marks)) if marks else ""),
        "price": f"${d['price']:,.2f}", "chg": "" if d["chg"] is None else signed(d["chg"], 1),
        "rank": rank_zh(d["level"]["pct"]["2y"] if band else None),
        "conditions": condition_names(d, [i for i, on in met.items() if on], "zh") if met else [],
        "news": [headline(d, n) for n in new_stories(d, notes, state)]})
    remember_news(d, notes["news"], state)
    save(tech / "alerts_state.json", state)
    return path, lines[0][2:]


def find_alerts(d: dict, notes: dict, out: Path) -> list[str]:
    """What happened since the last check that the owner should hear about, in Chinese."""
    tech, T = d["folder"] / "technicals", TEXT["zh"]
    state, items = alerts_state(d), []

    def fresh(key: str) -> bool:
        if state["sent"].setdefault(key, d["run_id"]) != d["run_id"]:
            return False                                                # sent by an earlier run today
        return True
    if d["conditions"]:
        for c in d["conditions"]["changed"]:
            if c["met"] and fresh(f"condition {c['id']}"):
                n = d["conditions"]["names"][c["id"]]
                items.append(n["short_zh"] + (f"（{n['value'].replace('US$', '$')}）" if n["value"] else ""))
    last, (band, _) = (read_json(tech / "snapshot_state.json") or {}).get("latest"), verdict(d)
    if last and last["band"] and band and band != last["band"] and fresh(f"verdict {band}"):
        items.append(T["moved"].format(T["band"][last["band"]], T["band"][band]))
    stories = new_stories(d, notes, state)
    items += [n["push_zh"].strip() for n in stories]
    remember_news(d, stories, state)
    save(tech / "alerts_state.json", state)
    if items:
        save(out / "message.json", {"kind": "alert", "ticker": d["ticker"], "items": items})
    else:
        (out / "message.json").unlink(missing_ok=True)
    return items


SEP = " ｜ "


def compose(messages: list[dict], limit: int = NOTIFY_MAX) -> str | None:
    """One line for all stocks. When it is too long, it drops the news first, then the rank, the day's change and the
    price; the verdicts stay."""
    if not messages:
        return None
    news = [n for m in messages for n in m.get("news", [])]

    def line(stories: int, rank=True, chg=True, price=True, conditions=True) -> str:
        parts = []
        for m in messages:
            if m["kind"] != "full":
                parts.append(f"{m['ticker']} {m['text']}" if m["kind"] == "problem" else f"{m['ticker']} 提醒：{'，'.join(m['items'])}")
                continue
            head = " ".join(x for x in (m["ticker"], m["verdict"], m["price"] if price else "", m["chg"] if chg else "") if x)
            head = head.replace("） ", "）")
            tail = [m["rank"]] if rank and m["rank"] else []
            if conditions and m["conditions"]:
                tail.append("满足条件：" + "、".join(m["conditions"]))
            parts.append("，".join([head] + tail))
        return SEP.join(parts + news[:stories])
    tries = [line(n) for n in range(len(news), -1, -1)]
    tries += [line(0, rank=False), line(0, False, chg=False), line(0, False, False, price=False), line(0, False, False, False, False)]
    return next((t for t in tries if len(t) <= limit), tries[-1][:limit - 1] + "…")


def collect(slugs: list[str], out_root: Path) -> list[dict]:
    """This run's messages, in watchlist order. A full run also says when a stock has no snapshot."""
    out = []
    for slug in slugs:
        run, message = read_json(out_root / slug / "run.json"), read_json(out_root / slug / "message.json")
        if not run or run["status"] == "market closed today":
            continue
        if message:
            out.append(message)
        elif run["full"]:
            failed = run["status"] == "data failed"
            out.append({"kind": "problem", "ticker": run["ticker"], "text": "今天没取到股价，没有快照" if failed else "今天的快照没写成"})
    return out


# ------------------------------------------------------------------ main

def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    what = ap.add_mutually_exclusive_group(required=True)
    what.add_argument("--write", metavar="SLUG", help="write one stock's snapshot (full run)")
    what.add_argument("--alerts", metavar="SLUG", help="look for something to report on one stock (check run)")
    what.add_argument("--notify", action="store_true", help="print the phone message for this run")
    ap.add_argument("--out", default="/tmp/watch", help="the folder given to tools/run_watch.py")
    ap.add_argument("--notes", default=None, help="default: <out>/<slug>/notes.json")
    ap.add_argument("--research-dir", default="research")
    ap.add_argument("--data-dir", default="data/yahoo")
    ap.add_argument("--watchlist", default="watchlist.json")
    a = ap.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    out_root = Path(a.out)
    if a.notify:
        slugs = enabled_stocks(json.loads(Path(a.watchlist).read_text(encoding="utf-8")))
        print(compose(collect(slugs, out_root)) or "NOTHING TO SEND")
        return

    slug = a.write or a.alerts
    d = gather(slug, Path(a.research_dir), out_root, a.data_dir)
    if d["run"]["full"] != bool(a.write):
        raise SystemExit(f"{slug}: this is a {'full run, use --write' if d['run']['full'] else 'check run, use --alerts; only the full run writes snapshots'}")
    notes = read_notes(Path(a.notes) if a.notes else out_root / slug / "notes.json", d["thesis"])
    if a.write:
        try:
            dates = load_dates(d["folder"], d["when"].date().isoformat())
        except ValueError as exc:
            raise SystemExit(f"nothing was written: {exc}") from exc
        path, title = write_snapshot(d, notes, dates, out_root / slug)
        print(f"Wrote {path.as_posix()}\n{title}")
    else:
        items = find_alerts(d, notes, out_root / slug)
        print(f"{slug}: " + ("to report: " + "; ".join(items) if items else "nothing to report"))


if __name__ == "__main__":
    main()
