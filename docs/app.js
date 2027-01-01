// The page has no data of its own. It reads what the routine writes to research/ on the main branch, each time it is opened
// and every 5 minutes after that, so a new snapshot shows up without publishing the page again.
import { el, markdown } from './markdown.js';

const REPO = 'jingyu-xiang/investment-watcher';
const LOCAL = ['localhost', '127.0.0.1'].includes(location.hostname);
const DATA = LOCAL ? '../' : `https://raw.githubusercontent.com/${REPO}/main/`;
const BLOB = `https://github.com/${REPO}/blob/main/`;
const REFRESH = 5 * 60 * 1000;

const BAND = { low: '偏低', normal: '正常', high: '偏高' };
// The names of the eight checks, as in tools/snapshot.py. tests/test_website.py compares them.
const CHECKS = {
  'where the profit comes from': '利润是不是主业赚的',
  'where the growth comes from': '增长有多少是收购来的',
  'cash behind the profit': '利润有没有变成现金',
  'cash left over': '投资和股权激励之后还剩多少现金',
  'unpaid sales': '客户还没付的钱',
  'customer concentration': '客户集中度',
  'new shares': '股数增加了多少',
  'promised payments': '答应要付的钱多不多',
};
const STATUS = { OK: '正常', 'LOOK CLOSER': '要细看', 'NOT CHECKED': '还没检查' };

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
    quarter: Object.keys(filings?.quarters ?? {}).sort().at(-1) ?? null,
  };
}

async function loadAll() {
  const list = (await read('watchlist.json')).stocks.filter(s => s.enabled !== false);
  return Promise.all(list.map(s => loadStock(s.slug).catch(error => ({ slug: s.slug, error }))));
}

// ---------------------------------------------------------------- words and numbers

const usd = v => 'US$' + v.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const day = iso => { const [, m, d] = iso.split('-'); return d ? `${+m} 月 ${+d} 日` : `${+m} 月`; };
const torontoToday = () => new Intl.DateTimeFormat('en-CA', { timeZone: 'America/Toronto' }).format(new Date());

/** Same rounding and words as rank_zh() in tools/snapshot.py. */
function rank(p) {
  if (p === 0) return '两年里最便宜';
  if (p === 1) return '两年里最贵';
  const share = v => Math.min(99, Math.max(1, Math.round(100 * v)));
  return p >= 0.5 ? `比 ${share(p)}% 的日子贵` : `比 ${share(1 - p)}% 的日子便宜`;
}

function change(pct) {
  const shown = Math.abs(pct).toFixed(1);
  const way = shown === '0.0' ? 'flat' : pct > 0 ? 'up' : 'down';
  return el('span', { class: `change ${way}` }, { up: '▲ +', down: '▼ -', flat: '' }[way] + shown + '%');
}

const priceTime = t => t.last_bar_is_partial ? `${day(t.last_bar_date)} ${t.generated_at.slice(11, 16)} 盘中` : `${day(t.last_bar_date)}收盘`;

function marks(level) {
  return [level.low_confidence && '把握低', level.near_edge && '接近分界'].filter(Boolean).join('，');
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
  return el('div', { class: 'rail', role: 'img', 'aria-label': `和自己过去两年比，${rank(p)}` },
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
  const box = el('div', { class: 'plot', tabindex: 0, role: 'group', 'aria-label': `近一年收盘价，最低 ${usd(lo)}，最高 ${usd(hi)}。用左右方向键看每一天` },
    svg('svg', { viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: 'none', 'aria-hidden': 'true' },
      svg('line', { x1: 0, x2: W, y1: y(hi), y2: y(hi), class: 'grid' }), svg('line', { x1: 0, x2: W, y1: y(lo), y2: y(lo), class: 'grid' }),
      svg('path', { d: path }), cross),
    el('span', { class: 'hi' }, `最高 ${usd(hi)}`), el('span', { class: 'lo' }, `最低 ${usd(lo)}`));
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
  return el('figure', { class: 'chart' }, el('figcaption', {}, el('span', {}, '近一年收盘价'), read), box,
    el('div', { class: 'ends' }, el('span', {}, bars[0].d), el('span', {}, bars[end].d)));
}

// ---------------------------------------------------------------- the list

function row(s) {
  if (s.error) return el('li', {}, el('div', { class: 'row' }, el('span', { class: 'who' }, el('strong', {}, s.slug)), el('span', { class: 'none' }, '这只没有读到，稍后会再试')));
  const { tech, level, conditions } = s;
  const ranked = level?.band && level.pct['2y'] != null;
  return el('li', {}, el('a', { class: 'row', href: `#/${s.slug}` },
    el('span', { class: 'who' }, el('strong', {}, s.ticker), el('small', {}, s.name)),
    tech ? el('span', { class: 'price' }, el('strong', {}, usd(tech.live_price)), change(tech.last.chg_pct)) : el('span', { class: 'price' }, '没有股价'),
    tech ? spark(tech.chart) : el('span'),
    ranked
      ? el('span', { class: 'rank' }, el('span', { class: 'said' }, el('strong', { class: `band ${level.band}` }, BAND[level.band]), el('span', {}, rank(level.pct['2y'])), marks(level) && el('small', {}, marks(level))), rail(level))
      : el('span', { class: 'none' }, level ? '数据不足，无法判断' : '还没有快照，下一个交易日才有结论'),
    el('span', { class: 'met' }, conditions ? [el('small', {}, '你的条件'), `满足 ${conditions.met_count} / ${conditions.total}`] : '')));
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
  return el('section', { class: 'coming' }, el('h2', {}, '接下来 60 天'), el('ol', {}, list.map(d => el('li', {},
    el('time', { datetime: d.date }, day(d.date)),
    el('span', { class: 'tick' }, d.tickers.length > 1 && d.tickers.length >= count - 1 ? '大盘' : d.tickers.join('、')),
    el('span', {}, d.zh, !d.confirmed && el('small', {}, '未确认'), ' ', el('a', { href: d.source, target: '_blank', rel: 'noopener noreferrer' }, '来源'))))));
}

function overview(all) {
  const runs = all.map(s => s.snapshot?.run).filter(Boolean).sort();
  const techs = all.map(s => s.tech).filter(Boolean).sort((a, b) => a.generated_at < b.generated_at ? -1 : 1);
  const last = runs.at(-1);
  document.title = '观察名单';
  return [
    el('header', { class: 'top' }, el('h1', {}, '观察名单'), el('p', {},
      techs.length ? `股价：${priceTime(techs.at(-1))}。` : '', last ? `最近一次快照：${day(last.slice(0, 10))} ${last.slice(11, 16)}（多伦多时间）。` : '',
      '交易日 9:30、12:30、14:30、15:30 各更新一次。')),
    el('div', { class: 'heads', 'aria-hidden': 'true' }, el('span', {}, '股票'), el('span', {}, '股价'), el('span', {}, '近一年'),
      el('span', { class: 'scale' }, el('span', {}, '便宜'), el('span', {}, '和自己过去两年比'), el('span', {}, '贵')), el('span')),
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
    return path === `${s.dir}quarterly/${s.quarter}.md` ? `#/${s.slug}/report` : BLOB + path;
  };
}

async function snapshotView(s) {
  if (!s.snapshot) return [el('p', { class: 'state' }, '还没有快照。加入名单后的第一个交易日会写第一份。财报分析已经可以看了。')];
  const text = await read(`${s.dir}snapshots/${s.snapshot.file}`, 'text');
  if (!text) return [el('p', { class: 'state' }, '这份快照没有读到，几分钟后再试。')];
  // English comes first and Chinese after the line; the title is on the page already.
  const zh = text.split(/\n---\n/).at(-1).trim().replace(/^# .*\n/, '');
  return [markdown(zh, linker(s, 'snapshots')), source(`${s.dir}snapshots/${s.snapshot.file}`, '这份快照的原文（中英文）')];
}

async function reportView(s) {
  const path = `${s.dir}quarterly/${s.quarter}.md`;
  const text = s.quarter && await read(path, 'text');
  if (!text) return [el('p', { class: 'state' }, '还没有财报分析。')];
  const checks = s.level?.quarter_end === s.quarter && s.level.checks;
  return [
    el('p', { class: 'lead' }, `截至 ${s.quarter} 的一季。“要细看”表示碰到了一条固定规则，值得弄清原因，不等于有问题。`),
    checks && el('ul', { class: 'checks' }, checks.map(c => el('li', { class: c.status === 'OK' ? 'ok' : 'look' }, el('span', {}, CHECKS[c.short] ?? c.short), el('strong', {}, STATUS[c.status] ?? c.status)))),
    el('p', { class: 'lead' }, '下面是完整的分析，原文是英文。'),
    el('div', { lang: 'en' }, markdown(text.trim().replace(/^# .*\n/, ''), linker(s, 'quarterly'))),
    source(path, '这份分析的原文'),
  ];
}

const source = (path, text) => el('p', { class: 'source' }, el('a', { href: BLOB + path, target: '_blank', rel: 'noopener noreferrer' }, text));

async function detail(s, tab) {
  const { tech, level } = s;
  document.title = `${s.ticker} · 观察名单`;
  const body = await (tab === 'report' ? reportView(s) : snapshotView(s));
  const link = (key, text, href) => el('a', { href, 'aria-current': tab === key ? 'page' : null }, text);
  return [
    el('nav', { class: 'back' }, el('a', { href: '#/' }, '← 观察名单')),
    el('header', { class: 'stock' },
      el('div', {}, el('h1', {}, s.ticker, el('small', {}, s.name)),
        level?.band && el('p', { class: 'said' }, el('strong', { class: `band ${level.band}` }, BAND[level.band]), level.pct['2y'] != null && el('span', {}, rank(level.pct['2y'])), marks(level) && el('small', {}, marks(level)))),
      tech && el('div', { class: 'price' }, el('strong', {}, usd(tech.live_price)), change(tech.last.chg_pct), el('small', {}, priceTime(tech)))),
    tech && chart(tech.chart),
    el('nav', { class: 'tabs', 'aria-label': '内容' }, link('snapshot', s.snapshot ? `快照 ${s.snapshot.date.slice(5)} ${s.snapshot.time}` : '快照', `#/${s.slug}`), link('report', '财报分析', `#/${s.slug}/report`)),
    el('article', {}, body),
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
    const again = el('button', { type: 'button' }, '再试一次');
    again.addEventListener('click', () => draw({ reload: true }));
    app.replaceChildren(el('p', { class: 'state' }, '没有读到数据，可能是网络或 GitHub 暂时有问题。'), again);
  }
}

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
draw();
