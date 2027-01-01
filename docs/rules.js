// What the page concludes from the files, without drawing anything. tests/test_website.py runs these.

const MINUTES = 60 * 1000;
const SAME_RUN = 30 * MINUTES; // the stocks of one run are a few minutes apart
export const DAYS_AHEAD = 60;

/** A rank as a whole percentage, as day_share() in tools/price_level.py: halves go to the even number, and 0 and 100 are kept for "no day" and "every day". */
export function dayShare(p) {
  const v = 100 * p, down = Math.floor(v), half = v - down === 0.5;
  const n = half ? down + down % 2 : Math.round(v);
  return Math.min(99, Math.max(1, n));
}

export function rank(p, T) {
  if (p === 0) return T.cheapest;
  if (p === 1) return T.dearest;
  return p >= 0.5 ? T.dearer(dayShare(p)) : T.cheaper(dayShare(1 - p));
}

export function change(pct) {
  const shown = Math.abs(pct).toFixed(1);
  const way = shown === '0.0' ? 'flat' : pct > 0 ? 'up' : 'down';
  return { way, text: { up: '▲ +', down: '▼ -', flat: '' }[way] + shown + '%' };
}

/** The stock whose price is the newest. */
export const newest = techs => techs.reduce((a, b) => b.last_bar_date > a.last_bar_date || b.last_bar_date === a.last_bar_date && b.generated_at > a.generated_at ? b : a);

/** True if a price is older than the newest one, which the top of the page gives the time of. After the close only the day counts. */
export const behind = (t, top) => t.last_bar_date !== top.last_bar_date || t.last_bar_is_partial !== top.last_bar_is_partial
  || t.last_bar_is_partial && Math.abs(Date.parse(top.generated_at) - Date.parse(t.generated_at)) > SAME_RUN;

/**
 * Whether the verdict goes with the price shown: 'same' run; 'earlier' on the same trading day, so it is shown with its time;
 * 'old', from another day: a step of the run failed and left its old file, so it isn't shown. null: there is no verdict.
 */
export function verdictAge(level, tech) {
  if (!level?.band || level.pct['2y'] == null) return null;
  if (!tech || level.date !== tech.last_bar_date) return 'old';
  return Math.abs(Date.parse(tech.generated_at) - Date.parse(level.generated_at)) > SAME_RUN ? 'earlier' : 'same';
}

/** True if a verdict is from an earlier run than the last snapshot, which the top of the page gives the time of. */
export const fromAnEarlierRun = (level, lastRun) => !lastRun || Date.parse(lastRun) - Date.parse(level.generated_at) > SAME_RUN;

/** The conditions, if they were checked on the trading day of the price. */
export const conditionsNow = (conditions, tech) => conditions && tech && conditions.checked.slice(0, 10) >= tech.last_bar_date ? conditions : null;

/** The past year of a chart that may reach a little further back: the year the snapshot's highest and lowest price are from. */
export function pastYear(bars) {
  const [y, rest] = [bars.at(-1).d.slice(0, 4), bars.at(-1).d.slice(4)];
  return bars.filter(b => b.d >= y - 1 + rest);
}

/** The dates of all stocks in one list, in order. The same date in several files, such as the Fed's, appears once. */
export function coming(all, today) {
  const limit = new Date(Date.parse(today) + DAYS_AHEAD * 24 * 60 * MINUTES).toISOString().slice(0, 10);
  const found = new Map();
  for (const s of all) for (const d of s.dates ?? []) {
    if (d.date < today.slice(0, d.date.length) || d.date > limit) continue;
    const key = d.date + d.zh, seen = found.get(key);
    if (seen) seen.tickers.push(s.ticker); else found.set(key, { ...d, tickers: [s.ticker] });
  }
  const count = all.filter(s => !s.error).length;
  return [...found.values()].map(d => ({ ...d, market: d.tickers.length > 1 && d.tickers.length >= count - 1 }))
    .sort((a, b) => a.date.padEnd(10, '~') < b.date.padEnd(10, '~') ? -1 : 1); // a month without a day comes after its days
}
