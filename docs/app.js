// The page has no data of its own. It reads what the routine writes to research/ on the main branch, each time it is opened
// and every 5 minutes after that, so a new snapshot shows up without publishing the page again.
import { el, markdown } from './markdown.js';
import * as rules from './rules.js';
import { WORDS } from './words.js';

const REPO = 'jingyu-xiang/investment-watcher';
const LOCAL = ['localhost', '127.0.0.1'].includes(location.hostname);
const DATA = LOCAL ? '../' : `https://raw.githubusercontent.com/${REPO}/main/`;
const BLOB = `https://github.com/${REPO}/blob/main/`;
const TREE = `https://github.com/${REPO}/tree/main/`;
const REFRESH = 5 * 60 * 1000;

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
  // Only the snapshot says that a low price may have a reason.
  const low = level?.band === 'low' && state?.latest ? await read(`${dir}snapshots/${state.latest.file}`, 'text') : null;
  return {
    slug, dir, name: config.name, ticker: config.underlying, tech, level, conditions: rules.conditionsNow(conditions, tech),
    cheapForAReason: low?.includes('\n> 便宜可能有原因') ?? false, snapshot: state?.latest ?? null, dates: dates?.dates ?? [],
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

const rank = p => rules.rank(p, T);

function change(pct) {
  const { way, text } = rules.change(pct);
  return el('span', { class: `change ${way}` }, text);
}

const priceTime = t => t.last_bar_is_partial ? T.live(day(t.last_bar_date), t.generated_at.slice(11, 16)) : T.close(day(t.last_bar_date));

/** The verdict, its rank and what weakens it, or why there is none. With lastRun, its time is only given if it is from a run before that. */
function verdict(s, lastRun) {
  const { level, tech } = s, age = rules.verdictAge(level, tech);
  if (!age) return el('span', { class: 'none' }, level ? T.noVerdict : T.noSnapshotYet);
  const when = day(level.date);
  if (age === 'old') return el('span', { class: 'none' }, T.oldVerdict(when));
  const marks = [level.low_confidence && T.lowConfidence, s.cheapForAReason && T.cheapMark, level.near_edge && T.nearEdge,
    age === 'earlier' && rules.fromAnEarlierRun(level, lastRun) && T.computed(level.partial ? `${when} ${level.generated_at.slice(11, 16)}` : T.close(when))].filter(Boolean).join(T.comma);
  return el('span', { class: 'said' }, el('strong', { class: `band ${level.band}` }, T.band[level.band]), el('span', {}, rank(level.pct['2y'])), marks && el('small', {}, marks));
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

function row(s, top, lastRun) {
  if (s.error) return el('li', {}, el('div', { class: 'row' }, el('span', { class: 'who' }, el('strong', {}, s.slug)), el('span', { class: 'none' }, T.unread)));
  const { tech, level, conditions } = s;
  const fits = ['same', 'earlier'].includes(rules.verdictAge(level, tech));
  return el('li', {}, el('a', { class: 'row', href: `#/${s.slug}` },
    el('span', { class: 'who' }, el('strong', {}, s.ticker), el('small', {}, s.name)),
    tech ? el('span', { class: 'price' }, el('strong', {}, usd(tech.live_price)), change(tech.last.chg_pct), rules.behind(tech, top) && el('small', { class: 'late' }, priceTime(tech))) : el('span', { class: 'price' }, T.noPrice),
    tech ? spark(rules.pastYear(tech.chart)) : el('span'),
    fits ? el('span', { class: 'rank' }, verdict(s, lastRun), rail(level)) : verdict(s),
    el('span', { class: 'met' }, conditions ? [el('small', {}, T.conditions), T.met(conditions.met_count, conditions.total)] : level ? [el('small', {}, T.conditions), T.noConditions] : '')));
}

function coming(all) {
  const list = rules.coming(all, torontoToday());
  if (!list.length) return null;
  return el('section', { class: 'coming' }, el('h2', {}, T.coming), el('ol', {}, list.map(d => el('li', {},
    el('time', { datetime: d.date }, day(d.date)),
    el('span', { class: 'tick' }, d.market ? T.market : d.tickers.join(T.and)),
    el('span', {}, d[lang], !d.confirmed && el('small', {}, T.open), ' ', /^https?:\/\//.test(d.source) && el('a', { href: d.source, target: '_blank', rel: 'noopener noreferrer' }, T.source))))));
}

function overview(all) {
  const runs = all.map(s => s.snapshot?.run).filter(Boolean).sort();
  const techs = all.map(s => s.tech).filter(Boolean), top = techs.length ? rules.newest(techs) : null;
  const last = runs.at(-1);
  document.title = T.title;
  return [
    el('header', { class: 'top' }, el('h1', {}, T.title), el('p', {},
      top ? T.prices(priceTime(top)) : '', last ? T.lastRun(day(last.slice(0, 10)), last.slice(11, 16)) : '', T.schedule), el('p', {}, T.measure)),
    el('div', { class: 'heads', 'aria-hidden': 'true' }, T.heads.map(h => el('span', {}, h)), el('span', { class: 'scale' }, T.scale.map(h => el('span', {}, h))), el('span')),
    el('ul', { class: 'list' }, all.map(s => row(s, top, last))),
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
  const { tech } = s;
  document.title = `${s.ticker} · ${T.title}`;
  const content = await (tab === 'report' ? reportView(s) : snapshotView(s));
  const link = (key, text, href) => el('a', { href, 'aria-current': tab === key ? 'page' : null }, text);
  return [
    el('nav', { class: 'back' }, el('a', { href: '#/' }, T.back)),
    el('header', { class: 'stock' },
      el('div', {}, el('h1', {}, s.ticker, el('small', {}, s.name)),
        el('p', {}, verdict(s))),
      tech && el('div', { class: 'price' }, el('strong', {}, usd(tech.live_price)), change(tech.last.chg_pct), el('small', {}, priceTime(tech)))),
    tech && chart(rules.pastYear(tech.chart)),
    el('nav', { class: 'tabs', 'aria-label': T.content }, link('snapshot', s.snapshot ? `${T.snapshot} ${s.snapshot.date.slice(5)} ${s.snapshot.time ?? T.atClose}` : T.snapshot, `#/${s.slug}`), link('report', T.report, `#/${s.slug}/report`)),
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
