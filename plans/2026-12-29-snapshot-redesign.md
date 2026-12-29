# 快照改版实施计划

写于 2026-12-29，当天全部做完并合并（PR 12）。**这是历史记录，说明当时为什么这样设计。现在的做法以 [README](../README.md) 为准。**

## 后来变了的

| 计划里写的 | 现在 |
|---|---|
| 第 3 节：“偏低”之后多数股票涨得更好 | **错的。** 把每天的涨跌随机打乱，也会得到同样的结果，所以“偏低”不预测上涨。见[检验说明](../research/price-level/README.md) |
| “灵不灵”一行，以及用它判断“把握低” | 去掉了。“把握低”只看 1 年、2 年、3 年三个档位是否一致 |
| 只在 15:30 写快照，其他时间只检查 | 每次运行都写快照并发一条通知（PR 14），第一次改在 9:30 |
| 季度报告四项检查 | 五项，多了“利润是不是主业赚的”（PR 15） |
| 股数用季度平均值 | 优先用财报封面上的股数 |
| `notes.json` 和 `dates.json` 的格式 | 新闻多了 `date` 和 `push_zh`，日期文件多了 `checked` |

## 0. 怎么接着做

1. 先读完本文件，再动手。
2. 写计划时 `main` 在 `ae13f22`，工作区干净。云端任务每天会往 `main` 推四次快照，所以动手前先 `git switch main && git pull --ff-only`。
3. 新建分支 `snapshot-redesign`，按第 7 节的顺序做，每步都跑验收。
4. 做完开 PR，**不要合并**，等仓库主人看过。
5. 研究用的脚本（`plans/research/`）是一次性的，没有提交。正式版是 `tools/price_level_backtest.py`。

环境备忘：

- Python 用 `py -I`（`python`、`python3` 在这台电脑上不可用）。云端用 `python3 -I`。代码要兼容 3.10，f-string 的花括号里不能再用外层的引号。
- 只用标准库。测试：`py -I -m unittest discover -s tests`，现有 99 个，约 8 秒。可以按文件并行跑。
- 部分旧文件在本地是 CRLF。用脚本改文件时先把 `\r\n` 换成 `\n`，写回时再换回去。
- 联网命令控制在一分钟左右，能并行就并行。

## 1. 目标

现在的快照约 80 行，几乎全是短期股价数据，看完还是不知道贵不贵。改成两段：

- **第一段：只用数据，给一个明确结论**：偏低、正常或偏高。
- **第二段：数据以外的背景**：新闻、季度报告、投资论点、关键日期。

它回答“现在值不值得买”，按持有半年来看。它不管卖出，也不保证会涨。

## 2. 已经和仓库主人定下的决定

不要重新讨论这些，除非主人自己提。

| # | 决定 |
|---|---|
| 1 | 持有期按半年。三个月检验过，没有可靠的方法 |
| 2 | 结论三档：“偏低，值得认真研究”“正常，继续观察”“偏高，继续观察”。不写“买入”“可以入手” |
| 3 | 按市销率（P/S）在自己**过去两年**里的百分位分档：≤1/3 偏低，≥2/3 偏高，中间正常。所有股票用同一个窗口 |
| 4 | 1 年和 3 年的百分位也列出来。三个窗口的档位不一致，**或者**这个方法在该股票上过去不灵，就注明“把握低”。从不写“把握高” |
| 5 | 离分界线不到 5 个百分点，注明“接近分界” |
| 6 | 结论是“偏低”，且最近一季营收同比下滑，或季度检查有 LOOK CLOSER 时，加一行警告，说明便宜可能有原因 |
| 7 | 新闻标“支持”“不利”或“中性”，但不改变第一段的结论 |
| 8 | 从快照里删掉：均线交叉、收在均线上方所需价格、MACD 和布林带、第二天概率、结尾的历史频率、均线位置。**计算照旧**，只是不写进快照 |
| 9 | 压缩：价格和 CDR 价一行，四个条件一行，大盘一行，和上次相比一行。Dip levels 只留 1.5 sigma 那一档 |
| 10 | 双语：同一个文件，**英文在上，中文在下**。数据部分由脚本直接生成两种语言 |
| 11 | 每天只在 15:30 写一份完整快照。10:30、12:30、14:30 只检查，出了事才通知 |
| 12 | 手机通知**每次运行只发一条**，用中文，合并所有股票，最多 200 个字符。实测同一次运行只有第一条能送到手机 |
| 13 | 条件没满足时，通知里不写“条件 0/4”；有满足的才写出来 |
| 14 | 投资论点由 Claude 起草，每只股票 3 到 5 条，主人定稿。定时任务不能改论点 |
| 15 | 关键日期由定时任务每周一更新，附来源。快照只显示最近两个 |

通知里不要写“估值 56%”，主人看不懂。写成“比两年里 56% 的日子贵”。

## 3. 依据（写进仓库的研究说明）

> **更正：这一节的结论不成立。** 下面的比较方法自带偏差：把股价每天的涨跌随机打乱，“偏低”之后照样有差不多比例的股票涨得更好。保留原文只为说明当时的想法，不要引用这些数字。正确的结论见[检验说明](../research/price-level/README.md)。

44 只美股，约十年日线。每周取样一次，看之后 120 个交易日的涨幅，和这只股票自己的平均相比。

| 判断“偏低”的方法 | 之后涨得比平均好 | 中位数差距 |
|---|---|---|
| P/S 处在自己 1 年的最低三分之一 | 25/43 | +2.3 个百分点 |
| P/S，2 年窗口（采用） | 30/43 | +4.5 |
| P/S，3 年窗口 | 32/42 | +5.3 |
| P/S 除以增长率，3 年窗口 | 16/42 | -2.6（没用） |

- P/S 偏高（2 年窗口）之后，只有 10/43 比平均好，中位数 -2.8。
- P/S 3 年窗口，60 天：25/42，+1.2；90 天：28/42，+3.6。所以三个月不可靠。
- 52 周位置、200 日均线、过去一年涨幅，单独用或和 P/S 组合，都没有更好。
- **给每只股票单独挑窗口没有用。** 前半段挑出的最佳窗口，后半段仍最佳的只有 7/21、13/29、11/28，靠运气也有约 7、10、9。
- 3 年窗口的历史表现略好，但 Bloom 要跌到约 37 美元才算偏低，几乎不会触发，所以选 2 年。
- 局限：这些股票常一起涨跌，样本多是活下来的大公司，相邻样本重叠，真实效果可能更弱。
- **这个方法在 Bloom 身上过去是反的**，在 PANW 身上有效。

脚本：`plans/research/horizon.py`（持有期和方法）、`win.py`（窗口）、`own.py`（单独挑窗口）。它们依赖临时目录里的 SEC 缓存 `sec/facts_<代码>.json`，缺了会自动下载。

## 4. 新排版

文件路径不变：`research/<slug>/snapshots/YYYY-MM-DD_HHMM.md`。英文在上，一条 `---`，中文在下。下面的数字是 2026-12-28 的真实值，可当验收参考；论点和灵不灵那行的百分比是占位。

```markdown
# Bloom Energy (BE): normal, keep watching (low confidence)
2026-12-28 close · US$214.14 (+0.8%) · CDR C$16.54

## 1. What the data says

| Question | Data | What it means |
|---|---|---|
| Is it expensive? | 16.5x sales | Dearer than on 56% of days in the past 2 years (1 year: 17%, 3 years: 71%, so they disagree) |
| Where does the verdict change? | about US$93 / US$245 | Low below the first, high above the second |
| Does this method work on BE? | It has worked backwards | Half a year after a low reading: +X%; after a high one: +Y% |
| What growth does the price assume? | about 27% a year for 10 years | Latest quarter: +138% |
| Where in its 1-year range? | 49% | Low US$84.14, high US$351.28 |
| Waiting for a 1.5-sigma dip | US$191.45 (C$14.79) | Reached within 20 sessions in 67% of past cases |
| Your conditions | 0 of 4 met | No change |
| Market | SPY -0.2%, QQQ -0.3% | |

## 2. Beyond the data

**News**
- [Supports] … ([source](https://…))
- [Against] … ([source](https://…))

**Latest quarterly report:** 2 of 4 checks need a closer look: cash behind the profit, customer concentration ([report](../quarterly/2026-09-30.md))

**Investment thesis (draft):** 1. … no change · 2. … hurt by the news above

**Coming up:** late February 2027, Q4 results (date not announced)

**Since the last snapshot (2026-12-24):** same verdict, price +0.8%

*Information, not a recommendation.*

---

# Bloom Energy (BE)：正常，继续观察（把握低）
（中文部分结构完全相同）
```

规则：

- 标题里的档位和括号由脚本给出。“把握低”和“接近分界”可以同时出现。
- “偏低”且触发第 2 节第 6 条时，在价格行下面加：`> 便宜可能有原因：……` / `> It may be cheap for a reason: …`。
- 没有新闻就写“过去 24 小时没有重要新闻”。没有论点文件或没有日期就省略那一行。
- 历史不够（两年窗口里少于 200 个有效值）时，结论写“数据不足，无法判断”/ “not enough history to judge”，其他行照常。
- 每种语言控制在 30 行左右。

## 5. 要写的代码

### 5.1 `tools/technicals.py` 和 `tools/entry_levels.py`

两处下载 Yahoo 日线的网址都加上 `&events=split`。`parse_chart` 不用改。拆股在 `payload["chart"]["result"][0]["events"]["splits"]`，每项有 `date`（秒）、`numerator`、`denominator`。

### 5.2 新文件 `tools/price_level.py`

用法：`python3 -I tools/price_level.py --config <watch_config.json> --data-dir data/yahoo --tech-dir <…/technicals> --out <…>/<TK>_price_level_latest.json`。屏幕输出是给人看的摘要。

计算步骤：

1. **营收：** `sec_facts.fetch_company_facts`，按 `CONCEPTS["revenue"]` 的标签合并，用 `flow_values` 得到单季值，再算连续四季之和（`consecutive` 为假就跳过）。
2. **公布日：** 每个季度第一次出现在 SEC 数据里的 `filed` 日期。某天的 P/S 只能用当天或之前已公布的数字，避免偷看未来。
3. **股数：** `WeightedAverageNumberOfSharesOutstandingBasic`，时长 75 到 380 天都收，年报也算。每个值乘以 `filed` 之后所有拆股比例的乘积，和 Yahoo 的复权股价一致。
4. **P/S 序列：** 收盘价 × 股数 ÷ 四季营收，营收必须大于 0。盘中运行时，最后一根是实时价。
5. **百分位：** 今天之前 N 个交易日里，P/S 低于今天的比例。N = 252 / 504 / 756，有效值少于 200 个就是 None。
6. **档位：** 按 504 的百分位，≤1/3 low，≥2/3 high，否则 normal。三个窗口各算一次档位。
7. **分界价格：** 两年窗口 P/S 的 1/3 和 2/3 分位数 × 每股营收。
8. **灵不灵：** 每 5 个交易日取样一次，用当时的两年百分位分档，看 120 个交易日后的涨幅。low 和 high 各至少 8 个样本，否则 `unknown`。low 的平均高于 high 是 `worked`，否则 `backwards`。两个平均数都输出。
9. **把握低：** 三个档位不全相同（None 也算不同），或灵不灵不是 `worked`。
10. **接近分界：** 百分位离 1/3 或 2/3 不到 0.05。
11. **隐含增长率：** 复用 `valuation.company_figures` 和 `valuation.implied_growth`。起点用 `filing_notes.json` 最新一季的指引中点，没有就用四季营收。利润率和折现率取 `fundamentals` 设置里各自的中间值，其余参数和 `valuation.report` 的默认一致（3%、10 年、5 年）。
12. **季度检查：** `quarterly_report.run_checks`，得到状态和 `SHORT` 名称，连同最近一季营收同比，供警告和第二段用。

SEC 下载失败时，用上次 JSON 里保存的 `filings`（公布日、四季营收、股数），并在输出里注明数据日期。连上次的都没有，档位就是 None。

输出 JSON 的主要字段：`ticker, date, price, partial, ps, pct:{1y,2y,3y}, band, bands:{…}, near_edge, low_below, high_above, track:{result, low_mean, high_mean, n_low, n_high}, low_confidence, implied_growth, latest_growth, range_52w:{low, high, pos}, checks:[{short, status}], quarter_end, filings:[…], sec_date`。

### 5.3 新文件 `tools/snapshot.py`（负责排版和通知）

模型不再手写数字，只提供新闻和对论点的判断，由脚本生成文件。

- `--write <slug> --notes /tmp/watch/<slug>/notes.json --out /tmp/watch`：检查 notes，写出双语快照，更新状态文件。
- `--alerts <slug> --notes …`：给非 15:30 的运行用，判断有没有需要通知的事。
- `--notify --out /tmp/watch`：把本次所有股票合成一条通知，打印出来，超长时自动缩短。没有要发的就打印 `NOTHING TO SEND`。

`notes.json` 由模型写：

```json
{
  "news": [
    {"effect": "supports", "en": "…", "zh": "…", "source": "Reuters", "url": "https://…", "material": true}
  ],
  "thesis": [
    {"id": 2, "effect": "against", "en": "…", "zh": "…"}
  ]
}
```

检查：`effect` 只能是 `supports`、`against`、`neutral`；`url` 必须是 https；中英文都要有；论点 `id` 必须存在；最多 4 条新闻。不合格就报错并说明哪一条，不写文件。

其他要点：

- 界面文字放在一个 `TEXT = {"en": {...}, "zh": {...}}` 字典里，两种语言用同一个排版函数，保证结构和数字一致。
- 条件的中文短名：在 `watch_config.json` 的每个条件里加 `"short_zh"`。季度检查的中文名放在 `TEXT` 里。
- “和上次相比”对比的是上一份**完整快照**，不是上一次检查。为此新增状态文件 `technicals/snapshot_state.json`（日期、价格、档位、百分位、条件）。
- 通知去重：`technicals/alerts_state.json` 记录当天已发的事项，和最近 7 天发过的新闻网址。

通知格式（中文，不超过 200 个字符）：

```text
BE 正常，继续观察（把握低）$214.14 +0.8%，比两年里 56% 的日子贵 ｜ PANW 偏高，继续观察 $500.11 -0.2%，两年里最贵 ｜ 瑞穗列 BE 为 2027 首选
BE 提醒：RSI 低于 30（28.4）｜ PANW 提醒：从偏高变为正常
```

太长时依次去掉：新闻、百分位说明、涨跌幅，最后只剩代码和档位。百分位 100% 写“两年里最贵”，0% 写“两年里最便宜”。

非 15:30 运行的通知条件，满足任意一个就发：某个条件从没满足变成满足；档位和上一份完整快照不同，且当天没发过；有 `material: true` 且没发过的新闻。

### 5.4 `tools/run_watch.py`

- 在 `conditions` 之后加一步 `price_level.py`，输出名 `price_level`。
- 加一个概念 `full`：时间到 15:30（沿用 `odds_due` 的判断，提前 5 分钟内也算）是完整运行，否则是检查。`summary()` 里每只股票写明 `full snapshot` 或 `check only`。
- `next_session.py` 照旧只在 15:30 跑，结果留在 JSON 里。
- 休市说明只在完整运行时写一份，双语一行。现在一天会写四份。
- `snapshot_facts.py` 照旧运行，供排查和 `next-session-odds` skill 使用，但快照不再用它的文字。文件名逻辑移到 `snapshot.py`，避免两处各算一次。

### 5.5 数据文件

- `research/<slug>/thesis.json`：`{"status": "draft", "points": [{"id", "en", "zh", "broken_if_en", "broken_if_zh"}]}`。主人定稿后把 `status` 改成 `final`，快照里的“草稿”二字就会消失。初稿见第 6 节。
- `research/<slug>/dates.json`：`[{"date": "2027-02", "confirmed": false, "en", "zh", "source"}]`。日期可以只到月份。显示最近两个未来日期。
- `catalysts.md` 保留，只在开头加一行：从 2026-12-29 起不再更新，新日期见 `dates.json`。把里面仍有效的未来事件搬过去，搬之前逐条核实。已知过时的：Project Jupiter 12 月 7 日听证会已推迟，没有新日期。

### 5.6 `ROUTINE_PROMPT.md`

重写步骤，保留现有的硬性限制，并改成：

- 结论照抄脚本输出，不能改档位，不能加买卖建议、目标价或仓位。
- 模型自己不写数字，只写 `notes.json`。引用新闻里的数字要带来源。
- 完整运行：跑脚本 → 每只股票至少搜 3 次新闻 → 写 `notes.json` → `snapshot.py --write` → 提交推送 → `--notify`，只发一条通知 → 季度报告步骤（内容不变）→ 总结。
- 检查运行：跑脚本 → 每只股票搜 1 到 2 次新闻 → `snapshot.py --alerts` → 提交状态文件并推送 → 有事才发一条通知 → 总结。检查运行不写快照。
- 每周一的完整运行：更新 `dates.json`，每条附来源，删掉已过去的日期。找不到的日期写月份并标 `confirmed: false`。
- 不能改 `thesis.json`。

### 5.7 README 和研究说明

- README：更新快照内容、运行方式、文件表、限制。写清楚结论怎么来，以及它不能保证什么。
- 新文件 `research/price-level/README.md`：第 3 节的结果和局限。
- 把 `horizon.py` 和 `win.py` 合并整理成 `tools/price_level_backtest.py`，直接复用 `price_level.py` 的函数，保证检验的和实际运行的是同一套算法。

## 6. 投资论点初稿（待主人修改）

Bloom Energy：

1. AI 数据中心的用电需求会让营收继续高速增长。**推翻条件：** 连续两个季度的同比增长低于股价隐含的增长率（目前约 27%）。
2. 增长最终会变成现金。**推翻条件：** 最近四季的经营现金流低于利润的 80%。
3. 客户会从两个大客户扩展到更多。**推翻条件：** 一个占营收 25% 以上的客户取消或大幅推迟订单。
4. 关键材料供应稳定。**推翻条件：** 公司或官方证实钪的供应中断。

Palo Alto Networks：

1. 企业会把安全产品集中到少数平台，PANW 因此持续增长。**推翻条件：** 公司下调 2027 财年营收指引（目前 145.2 到 145.7 亿美元）。
2. 现金流能支撑高估值。**推翻条件：** 最近四季自由现金流低于营收的 30%（目前 34.3%）。
3. CyberArk 等收购能顺利整合。**推翻条件：** 下一代安全业务的 ARR 低于指引（114.75 到 115.25 亿美元）。

数字来自 2026 年 10 月和 11 月的财报，写入前再核对一次。

## 7. 实施顺序和验收

| 步 | 做什么 | 怎么算完成 |
|---|---|---|
| 1 | 建分支。给两处下载网址加拆股数据 | 现有测试全过；PANW 的数据里能看到 2022 和 2024 年的拆股 |
| 2 | `price_level.py` 和测试 | 见下面的验收数字 |
| 3 | `snapshot.py` 的排版、检查、通知和测试 | 用真实数据生成两只股票的双语快照，人工读一遍 |
| 4 | `run_watch.py` 接入，区分完整运行和检查运行 | 在临时副本里两种模式各跑一次，两只股票并行 |
| 5 | `thesis.json`、`dates.json`、`short_zh`，核实日期 | 每个日期都打开过来源页面 |
| 6 | `ROUTINE_PROMPT.md`、README、研究说明、回测脚本 | 按新流程人工走一遍，没有互相矛盾的步骤 |
| 7 | 全部测试；在临时副本里完整演练一次，包括模型写 `notes.json` | 快照、状态文件和通知都符合第 4、5 节 |
| 8 | 分两三个提交，推送，开 PR | 附上真实样例；PR 里写明没测过的部分 |

**验收数字**（2026-12-28 收盘；换了日期会变，差 1 到 2 个百分点正常）：

| | BE | PANW |
|---|---|---|
| 收盘价 | 214.14 | 500.11 |
| P/S | 16.5 | 32.9 |
| 1 年 / 2 年 / 3 年百分位 | 17% / 56% / 71–73% | 100% / 100% / 100% |
| 档位 | normal | high |
| 两年分界价 | 约 93 / 245 | 约 214 / 239 |
| 灵不灵 | backwards | worked |
| 把握低 | 是 | 否 |
| 隐含增长率 | 约 26.9% | 约 26.1% |
| 季度检查 | 2 项 LOOK CLOSER | 0 项 |

之前的研究脚本统一按季末后 45 天算公布日，新代码用真实公布日，所以会有小差别。

**必须有的测试：** 不偷看未来的营收；拆股前后 P/S 连续；三个档位和边界值；窗口不一致时“把握低”；历史不够；SEC 失败时用旧数据；“偏低”警告的两种触发；两种语言的行数和数字一致；不合格的 `notes.json` 被拒绝；通知不超过 200 个字符且按顺序缩短；同一提醒当天不重复；检查运行不写快照；休市只写一份说明。

## 8. 合并之后（每一步都要主人同意）

1. 合并 PR。它会改变线上定时任务，因为任务从 `main` 读 `ROUTINE_PROMPT.md`。
2. 更新定时任务的提示词。现在写着“只写事实快照”和“条件照抄 conditions.py 的输出”，要改成“结论和数字照抄 snapshot.py 的输出”。直接推送到 `main` 的那一段保留。更新时要把整个 `job_config` 一起发，避免丢掉其他设置。
3. 试跑一次，确认：快照进了 `main`；手机只收到一条中文通知；`land-routine-runs` 没有报错。收盘后试跑会被当成完整运行，正好用来验证。
4. 第二天看 10:30 的检查运行：不应该写快照，没事不应该通知。

## 9. 风险

- **结论看起来比实际更有把握。** 对策：始终显示“灵不灵”和“把握低”，README 写明依据和局限。
- **只看 P/S 会漏掉利润率变化。** 第二段的季度检查补一部分。
- **接近分界时来回跳。** 只在和上一份完整快照不同且当天没发过时提醒，并标“接近分界”。
- **模型翻译出错。** 数字都由脚本生成，模型只翻译新闻。
- **检查运行也会提交。** 状态文件必须存进 `main`，否则下一次没法比较。
- **通知长度。** 股票增加到四五只时，一条里只剩代码和档位。

## 10. 不在这次范围内

- 卖出的判断。
- 用中文重写季度报告。
- 打开新闻原文（云端网络挡住了大多数新闻网站）。
- 给每只股票单独设置窗口。
