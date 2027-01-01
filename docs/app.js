// The page has no data of its own. It reads what the routine writes to research/ on the main branch, each time it is opened
// and every 5 minutes after that, so a new snapshot shows up without publishing the page again.
import { el, markdown } from './markdown.js';

const REPO = 'jingyu-xiang/investment-watcher';
const LOCAL = ['localhost', '127.0.0.1'].includes(location.hostname);
const DATA = LOCAL ? '../' : `https://raw.githubusercontent.com/${REPO}/main/`;
const BLOB = `https://github.com/${REPO}/blob/main/`;
const TREE = `https://github.com/${REPO}/tree/main/`;
const REFRESH = 5 * 60 * 1000;

// Everything the page itself says. The names of the verdicts and the checks are those of tools/snapshot.py; tests/test_website.py
// compares them.
const WORDS = {
  zh: {
    title: '观察名单', other: 'English', switchTo: '切换到英文',
    band: { low: '偏低', normal: '正常', high: '偏高' },
    checks: {
      'where the profit comes from': '利润是不是主业赚的',
      'where the growth comes from': '增长有多少是收购来的',
      'cash behind the profit': '利润有没有变成现金',
      'cash left over': '投资和股权激励之后还剩多少现金',
      'unpaid sales': '客户还没付的钱',
      'customer concentration': '客户集中度',
      'new shares': '股数增加了多少',
      'promised payments': '答应要付的钱多不多',
    },
    status: { OK: '正常', 'LOOK CLOSER': '要细看', 'NOT CHECKED': '还没检查' },
    cheapest: '两年里最便宜', dearest: '两年里最贵', dearer: n => `比 ${n}% 的日子贵`, cheaper: n => `比 ${n}% 的日子便宜`,
    lowConfidence: '把握低', nearEdge: '接近分界', comma: '，', and: '、',
    day: (m, d) => d ? `${m} 月 ${d} 日` : `${m} 月`, close: d => `${d}收盘`, live: (d, time) => `${d} ${time} 盘中`,
    prices: when => `股价：${when}。`, lastRun: (d, time) => `最近一次快照：${d} ${time}（多伦多时间）。`, schedule: '交易日 9:30、12:30、14:30、15:30 各更新一次。',
    heads: ['股票', '股价', '近一年'], scale: ['便宜', '和自己过去两年比', '贵'], ranked: said => `和自己过去两年比，${said}`,
    unread: '这只没有读到，稍后会再试', noPrice: '没有股价', noVerdict: '数据不足，无法判断', noSnapshotYet: '还没有快照，下一个交易日才有结论',
    conditions: '你的条件', met: (n, all) => `满足 ${n} / ${all}`,
    coming: '接下来 60 天', market: '大盘', open: '未确认', source: '来源',
    year: '近一年收盘价', highest: '最高', lowest: '最低', keys: (lo, hi) => `近一年收盘价，最低 ${lo}，最高 ${hi}。用左右方向键看每一天`,
    back: '← 观察名单', content: '内容', snapshot: '快照', report: '财报分析',
    noSnapshot: '还没有快照。加入名单后的第一个交易日会写第一份。财报分析已经可以看了。', snapshotUnread: '这份快照没有读到，几分钟后再试。',
    snapshotSource: '这份快照的原文（中英文）', olderSnapshots: '以前的快照', noReport: '还没有财报分析。', onlyEnglish: '这份分析的中文版还没有写好，下面是英文原文。', reportSource: '这份分析在 GitHub 上的原文',
    loading: '正在读取最新数据…', failed: '没有读到数据，可能是网络或 GitHub 暂时有问题。', again: '再试一次',
    advice: '这是信息，不是投资建议。结论只和这只股票自己的过去两年比，不预测涨跌。新闻由 AI 整理，可能有错，请以原文为准。',
    from: '股价来自雅虎财经，公司数据来自美国证监会（SEC）。', github: '数据和代码在 GitHub',
  },
  en: {
    title: 'Watchlist', other: '中文', switchTo: 'Switch to Chinese',
    band: { low: 'low', normal: 'normal', high: 'high' },
    checks: {},
    status: { OK: 'OK', 'LOOK CLOSER': 'Look closer', 'NOT CHECKED': 'Not checked' },
    cheapest: 'cheapest in two years', dearest: 'most expensive in two years', dearer: n => `more expensive than on ${n}% of days`, cheaper: n => `cheaper than on ${n}% of days`,
    lowConfidence: 'low confidence', nearEdge: 'close to a limit', comma: ', ', and: ', ',
    day: (m, d) => ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'][m - 1] + (d ? ` ${d}` : ''), close: d => `${d} close`, live: (d, time) => `${d} ${time}, market open`,
    prices: when => `Prices: ${when}. `, lastRun: (d, time) => `Last snapshot: ${d} ${time}, Toronto time. `, schedule: 'Updated on trading days at 9:30, 12:30, 14:30 and 15:30.',
    heads: ['Stock', 'Price', 'Past year'], scale: ['Cheap', 'Against its own past two years', 'Expensive'], ranked: said => `Against its own past two years: ${said}`,
    unread: "Couldn't be loaded; will try again", noPrice: 'No price', noVerdict: 'Not enough data for a verdict', noSnapshotYet: 'No snapshot yet; the verdict comes on the next trading day',
    conditions: 'Your conditions', met: (n, all) => `${n} of ${all} met`,
    coming: 'The next 60 days', market: 'Market', open: 'not confirmed', source: 'source',
    year: 'Closing price, past year', highest: 'High', lowest: 'Low', keys: (lo, hi) => `Closing price over the past year, lowest ${lo}, highest ${hi}. Use the left and right arrow keys to read each day`,
    back: '← Watchlist', content: 'Content', snapshot: 'Snapshot', report: 'Quarterly report',
    noSnapshot: 'No snapshot yet. The first one comes on the first trading day after the stock was added. The quarterly report is ready.', snapshotUnread: "This snapshot couldn't be loaded. Try again in a few minutes.",
    snapshotSource: 'This snapshot on GitHub, in both languages', olderSnapshots: 'Older snapshots', noReport: 'No quarterly report yet.', onlyEnglish: '', reportSource: 'This report on GitHub',
    loading: 'Loading the latest data…', failed: "The data couldn't be loaded. The network or GitHub may have a problem.", again: 'Try again',
    advice: "Information, not investment advice. The verdict compares a stock only with its own past two years and doesn't predict its price. An AI model collects the news and can be wrong: check the source.",
    from: 'Prices come from Yahoo Finance, company figures from the SEC.', github: 'Data and code on GitHub',
  },
};
const saved = () => { try { return localStorage.getItem('language'); } catch { return null; } }; // blocked storage: Chinese
let lang = saved() === 'en' ? 'en' : 'zh';
let T = WORDS[lang];

const app = document.getElementById('app');
let stocks = null;
let drawn = 0; // the newest request to draw; an older one that finishes late is dropped

// ---------------------------------------------------------------- data

/** A file of the repo; null if it isn't there (a new stock has no snapshot yet). Any other failure throws. */
async function read(path, kind = 'json') {
  const r = await fetch(DATA + path, { cache: 'no-cache' });
  if (r.status === 404) return null;
  if (!r.ok) throw new Error(`${path}: HTTP ${r.status}`);
  return r[kind]();
}

async function loadStock(slug) {
  const dir = `research/${slug}/`;
  const config = await read(`${dir}watch_config.json`);
  const safe = config.underlying.replace(/[^A-Za-z0-9]/g, '_');
  const [tech, level, conditions, state, dates, filings] = await Promise.all([
    `technicals/${safe}_technicals_latest.json`, `technicals/${safe}_price_level_latest.json`,
    'technicals/conditions_state.json', 'technicals/snapshot_state.json', 'dates.json', 'filing_notes.json',
  ].map(f => read(dir + f)));
  return {
    slug, dir, name: config.name, ticker: config.underlying, tech, level, conditions,
    snapshot: state?.latest ?? null, dates: dates?.dates ?? [],
    quarters: Object.keys(filings?.quarters ?? {}).sort().reverse(),
  };
}

async function loadAll() {
  const list = (await read('watchlist.json')).stocks.filter(s => s.enabled !== false);
  return Promise.all(list.map(s => loadStock(s.slug).catch(error => ({ slug: s.slug, error }))));
}

// ---------------------------------------------------------------- words and numbers

const usd = v => 'US$' + v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const day = iso => { const [, m, d] = iso.split('-'); return T.day(+m, d && +d); };
const torontoToday = () => new Intl.DateTimeFormat('en-CA', { timeZone: 'America/Toronto' }).format(new Date());

/** Same rounding as day_share() in tools/price_level.py, and in Chinese the same words as rank_zh() in tools/snapshot.py. */
function rank(p) {
  if (p === 0) return T.cheapest;
  if (p === 1) return T.dearest;
  const share = v => Math.min(99, Math.max(1, Math.round(100 * v)));
  return p >= 0.5 ? T.dearer(share(p)) : T.cheaper(share(1 - p));
}

function change(pct) {
  const shown = Math.abs(pct).toFixed(1);
  const way = shown === '0.0' ? 'flat' : pct > 0 ? 'up' : 'down';
  return el('span', { class: `change ${way}` }, { up: '▲ +', down: '▼ -', flat: '' }[way] + shown + '%');
}

const priceTime = t => t.last_bar_is_partial ? T.live(day(t.last_bar_date), t.generated_at.slice(11, 16)) : T.close(day(t.last_bar_date));

function marks(level) {
  return [level.low_confidence && T.lowConfidence, level.near_edge && T.nearEdge].filter(Boolean).join(T.comma);
}

// ---------------------------------------------------------------- pictures

const svg = (tag, attrs, ...children) => {
  const node = document.createElementNS('http://www.w3.org/2000/svg', tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  node.append(...children);
  return node;
};

function line(bars, width, height, pad) {
  const closes = bars.map(b => b.c);
  const [lo, hi] = [Math.min(...closes), Math.max(...closes)];
  const x = i => pad + i * (width - 2 * pad) / (bars.length - 1);
  const y = v => height - pad - (v - lo) * (height - 2 * pad) / (hi - lo || 1);
  return { lo, hi, x, y, path: 'M' + closes.map((c, i) => `${x(i).toFixed(1)} ${y(c).toFixed(1)}`).join('L') };
}

function spark(bars) {
  const { path, x, y } = line(bars, 120, 36, 3);
  const end = bars.length - 1;
  return svg('svg', { viewBox: '0 0 120 36', class: 'spark', 'aria-hidden': 'true' },
    svg('path', { d: path }), svg('circle', { cx: x(end), cy: y(bars[end].c), r: 2.5 }));
}

/** Where the price stands among the past two years: the same scale for every stock, so the rows can be compared. */
function rail(level) {
  const p = level.pct['2y'];
  return el('div', { class: 'rail', role: 'img', 'aria-label': T.ranked(rank(p)) },
    el('i'), el('i'), el('i'), el('b', { class: level.band, style: `left:${(100 * p).toFixed(1)}%` }));
}

function chart(bars) {
  const W = 960, H = 240, { lo, hi, x, y, path } = line(bars, W, H, 8);
  const cross = svg('line', { y1: 0, y2: H, class: 'cross' });
  const dot = svg('circle', { r: 5, class: 'dot' });
  const end = bars.length - 1;
  const read = el('p', { class: 'readout' });
  const show = i => {
    const b = bars[i];
    cross.setAttribute('x1', x(i)); cross.setAttribute('x2', x(i));
    dot.setAttribute('cx', x(i)); dot.setAttribute('cy', y(b.c));
    read.replaceChildren(el('strong', {}, usd(b.c)), ` ${b.d}`);
  };
  let at = end;
  const box = el('div', { class: 'plot', tabindex: 0, role: 'group', 'aria-label': T.keys(usd(lo), usd(hi)) },
    svg('svg', { viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: 'none', 'aria-hidden': 'true' },
      svg('line', { x1: 0, x2: W, y1: y(hi), y2: y(hi), class: 'grid' }), svg('line', { x1: 0, x2: W, y1: y(lo), y2: y(lo), class: 'grid' }),
      svg('path', { d: path }), cross),
    el('span', { class: 'hi' }, `${T.highest} ${usd(hi)}`), el('span', { class: 'lo' }, `${T.lowest} ${usd(lo)}`));
  box.addEventListener('pointermove', e => {
    const r = box.getBoundingClientRect();
    at = Math.min(end, Math.max(0, Math.round(((e.clientX - r.left) / r.width * W - 8) / (W - 16) * end)));
    show(at);
  });
  const rest = () => show(at = end);
  box.addEventListener('pointerleave', rest);
  box.addEventListener('blur', rest);
  box.addEventListener('keydown', e => {
    const step = { ArrowLeft: -1, ArrowRight: 1, PageUp: -20, PageDown: 20 }[e.key];
    if (!step) return;
    e.preventDefault();
    show(at = Math.min(end, Math.max(0, at + step)));
  });
  rest();
  return el('figure', { class: 'chart' }, el('figcaption', {}, el('span', {}, T.year), read), box,
    el('div', { class: 'ends' }, el('span', {}, bars[0].d), el('span', {}, bars[end].d)));
}

// ---------------------------------------------------------------- the list

function row(s) {
  if (s.error) return el('li', {}, el('div', { class: 'row' }, el('span', { class: 'who' }, el('strong', {}, s.slug)), el('span', { class: 'none' }, T.unread)));
  const { tech, level, conditions } = s;
  const ranked = level?.band && level.pct['2y'] != null;
  return el('li', {}, el('a', { class: 'row', href: `#/${s.slug}` },
    el('span', { class: 'who' }, el('strong', {}, s.ticker), el('small', {}, s.name)),
    tech ? el('span', { class: 'price' }, el('strong', {}, usd(tech.live_price)), change(tech.last.chg_pct)) : el('span', { class: 'price' }, T.noPrice),
    tech ? spark(tech.chart) : el('span'),
    ranked
      ? el('span', { class: 'rank' }, el('span', { class: 'said' }, el('strong', { class: `band ${level.band}` }, T.band[level.band]), el('span', {}, rank(level.pct['2y'])), marks(level) && el('small', {}, marks(level))), rail(level))
      : el('span', { class: 'none' }, level ? T.noVerdict : T.noSnapshotYet),
    el('span', { class: 'met' }, conditions ? [el('small', {}, T.conditions), T.met(conditions.met_count, conditions.total)] : '')));
}

/** The dates of all stocks in one list; the Fed's is in every stock's file but appears once. */
function coming(all) {
  const today = torontoToday(), limit = new Date(Date.parse(today) + 60 * 864e5).toISOString().slice(0, 10);
  const found = new Map();
  for (const s of all) for (const d of s.dates ?? []) {
    if (d.date < today.slice(0, d.date.length) || d.date > limit) continue;
    const key = d.date + d.zh, seen = found.get(key);
    if (seen) seen.tickers.push(s.ticker); else found.set(key, { ...d, tickers: [s.ticker] });
  }
  const list = [...found.values()].sort((a, b) => a.date.padEnd(10, '~') < b.date.padEnd(10, '~') ? -1 : 1);
  if (!list.length) return null;
  const count = all.filter(s => !s.error).length;
  return el('section', { class: 'coming' }, el('h2', {}, T.coming), el('ol', {}, list.map(d => el('li', {},
    el('time', { datetime: d.date }, day(d.date)),
    el('span', { class: 'tick' }, d.tickers.length > 1 && d.tickers.length >= count - 1 ? T.market : d.tickers.join(T.and)),
    el('span', {}, d[lang], !d.confirmed && el('small', {}, T.open), ' ', /^https?:\/\//.test(d.source) && el('a', { href: d.source, target: '_blank', rel: 'noopener noreferrer' }, T.source))))));
}

function overview(all) {
  const runs = all.map(s => s.snapshot?.run).filter(Boolean).sort();
  const techs = all.map(s => s.tech).filter(Boolean).sort((a, b) => a.generated_at < b.generated_at ? -1 : 1);
  const last = runs.at(-1);
  document.title = T.title;
  return [
    el('header', { class: 'top' }, el('h1', {}, T.title), el('p', {},
      techs.length ? T.prices(priceTime(techs.at(-1))) : '', last ? T.lastRun(day(last.slice(0, 10)), last.slice(11, 16)) : '', T.schedule)),
    el('div', { class: 'heads', 'aria-hidden': 'true' }, T.heads.map(h => el('span', {}, h)), el('span', { class: 'scale' }, T.scale.map(h => el('span', {}, h))), el('span')),
    el('ul', { class: 'list' }, all.map(row)),
    coming(all),
  ];
}

// ---------------------------------------------------------------- one stock

/** Addresses inside a snapshot or report are relative to its folder. The quarterly report opens here, everything else on GitHub. */
function linker(s, folder) {
  return href => {
    if (/^https?:\/\//.test(href)) return href;
    if (/^[a-z][a-z0-9+.-]*:/i.test(href) || href.startsWith('#')) return null;
    const path = new URL(href, `https://x/${s.dir}${folder}/`).pathname.slice(1);
    return s.quarters[0] && path === `${s.dir}quarterly/${s.quarters[0]}.md` ? `#/${s.slug}/report` : BLOB + path;
  };
}

async function snapshotView(s) {
  if (!s.snapshot) return [el('p', { class: 'state' }, T.noSnapshot)];
  const path = `${s.dir}snapshots/${s.snapshot.file}`;
  const text = await read(path, 'text');
  if (!text) return [el('p', { class: 'state' }, T.snapshotUnread)];
  // English comes first and Chinese after the line; the title is on the page already.
  const both = text.split(/\n---\n/);
  return [markdown(body(lang === 'en' ? both[0] : both.at(-1)), linker(s, 'snapshots')),
    el('p', { class: 'source' }, source(path, T.snapshotSource), source(`${s.dir}snapshots`, T.olderSnapshots))];
}

async function reportView(s) {
  // The notes for a new quarter are written a little before its report: then the quarter before is the newest one to read.
  let quarter, path, zh, text;
  for (quarter of s.quarters.slice(0, 2)) {
    path = `${s.dir}quarterly/${quarter}.md`;
    zh = lang === 'zh' ? await read(path.replace(/md$/, 'zh.md'), 'text') : null;
    text = zh ?? await read(path, 'text');
    if (text) break;
  }
  if (!text) return [el('p', { class: 'state' }, T.noReport)];
  const checks = s.level?.quarter_end === quarter && s.level.checks;
  // Until the Chinese version of a new report is there: the checks in Chinese, then the English text.
  return [
    lang === 'zh' && !zh && [
      el('p', { class: 'lead' }, T.onlyEnglish),
      checks && el('ul', { class: 'checks' }, checks.map(c => el('li', { class: c.status === 'OK' ? 'ok' : 'look' }, el('span', {}, T.checks[c.short] ?? c.short), el('strong', {}, T.status[c.status] ?? c.status)))),
    ],
    el('div', { lang: zh ? 'zh-CN' : 'en' }, markdown(body(text), linker(s, 'quarterly'))),
    el('p', { class: 'source' }, source(zh ? path.replace(/md$/, 'zh.md') : path, T.reportSource)),
  ];
}

const body = text => text.trim().replace(/^# .*\n/, '');
const source = (path, text) => el('a', { href: (path.endsWith('.md') ? BLOB : TREE) + path, target: '_blank', rel: 'noopener noreferrer' }, text);

async function detail(s, tab) {
  const { tech, level } = s;
  document.title = `${s.ticker} · ${T.title}`;
  const content = await (tab === 'report' ? reportView(s) : snapshotView(s));
  const link = (key, text, href) => el('a', { href, 'aria-current': tab === key ? 'page' : null }, text);
  return [
    el('nav', { class: 'back' }, el('a', { href: '#/' }, T.back)),
    el('header', { class: 'stock' },
      el('div', {}, el('h1', {}, s.ticker, el('small', {}, s.name)),
        level?.band && el('p', { class: 'said' }, el('strong', { class: `band ${level.band}` }, T.band[level.band]), level.pct['2y'] != null && el('span', {}, rank(level.pct['2y'])), marks(level) && el('small', {}, marks(level)))),
      tech && el('div', { class: 'price' }, el('strong', {}, usd(tech.live_price)), change(tech.last.chg_pct), el('small', {}, priceTime(tech)))),
    tech && chart(tech.chart),
    el('nav', { class: 'tabs', 'aria-label': T.content }, link('snapshot', s.snapshot ? `${T.snapshot} ${s.snapshot.date.slice(5)} ${s.snapshot.time}` : T.snapshot, `#/${s.slug}`), link('report', T.report, `#/${s.slug}/report`)),
    el('article', {}, content),
  ];
}

// ---------------------------------------------------------------- drawing

async function draw({ reload = false } = {}) {
  const mine = ++drawn;
  try {
    if (!stocks || reload) stocks = await loadAll();
    const [, slug, tab] = location.hash.split('/');
    const s = stocks.find(x => x.slug === slug && !x.error);
    const page = s ? await detail(s, tab === 'report' ? 'report' : 'snapshot') : overview(stocks);
    if (mine === drawn) app.replaceChildren(...page.filter(Boolean));
  } catch (error) {
    console.error(error);
    if (mine !== drawn || (reload && app.querySelector('h1'))) return; // keep what is on the screen; the next refresh tries again
    const again = el('button', { type: 'button' }, T.again);
    again.addEventListener('click', () => draw({ reload: true }));
    app.replaceChildren(el('p', { class: 'state' }, T.failed), again);
  }
}

/** The parts of the page around the content: the switch and the footer. */
function frame() {
  document.documentElement.lang = lang === 'zh' ? 'zh-CN' : 'en';
  const button = document.getElementById('language');
  button.textContent = T.other;
  button.lang = lang === 'zh' ? 'en' : 'zh-CN';
  button.setAttribute('aria-label', T.switchTo);
  document.getElementById('advice').textContent = T.advice;
  document.getElementById('from').replaceChildren(T.from, ' ', el('a', { href: `https://github.com/${REPO}` }, T.github));
  if (!app.querySelector('h1')) app.replaceChildren(el('p', { class: 'state' }, T.loading));
}

document.getElementById('language').addEventListener('click', () => {
  lang = lang === 'zh' ? 'en' : 'zh';
  T = WORDS[lang];
  try { localStorage.setItem('language', lang); } catch { /* it then lasts until the page is closed */ }
  frame();
  draw();
});

let place = location.hash.split('/')[1];
addEventListener('hashchange', async () => {
  const next = location.hash.split('/')[1];
  await draw();
  if (next !== place) scrollTo(0, 0);
  place = next;
});
let loaded = Date.now();
const refresh = () => { if (!document.hidden && Date.now() - loaded >= REFRESH) { loaded = Date.now(); draw({ reload: true }); } };
setInterval(refresh, 30 * 1000);
document.addEventListener('visibilitychange', refresh);
frame();
draw();
