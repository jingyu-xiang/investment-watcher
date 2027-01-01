// Shows the repo's own snapshots and reports: headings, paragraphs, lists, tables, quotes, bold, italics, code and links.
// It builds DOM nodes and never uses innerHTML, because the news in the snapshots comes from other websites.

export function el(tag, attrs = {}, ...children) {
  const node = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) if (v != null && v !== false) node.setAttribute(k, v === true ? '' : v);
  node.append(...children.flat(Infinity).filter(c => c != null && c !== false));
  return node;
}

const INLINE = /\*\*(.+?)\*\*|\*([^*\s][^*]*?)\*|`([^`]+)`|\[([^\]]+)\]\(((?:[^()\s]|\([^()\s]*\))+)\)/;

export function inline(text, link) {
  const out = [];
  for (let m; (m = INLINE.exec(text)); text = text.slice(m.index + m[0].length)) {
    out.push(text.slice(0, m.index));
    if (m[1]) out.push(el('strong', {}, inline(m[1], link)));
    else if (m[2]) out.push(el('em', {}, inline(m[2], link)));
    else if (m[3]) out.push(el('code', {}, m[3]));
    else {
      const href = link(m[5]);
      out.push(href ? el('a', { href, ...(href.startsWith('#') ? {} : { target: '_blank', rel: 'noopener noreferrer' }) }, inline(m[4], link)) : m[4]);
    }
  }
  return [...out, text];
}

const cells = line => line.trim().replace(/^\||\|$/g, '').split('|').map(c => c.trim());

function table(rows, link) {
  const head = cells(rows[0]);
  const wide = head.length > 3;
  const body = rows.slice(2).map(r => el('tr', {}, cells(r).map((c, i) => el('td', { 'data-label': head[i] }, inline(c, link)))));
  return el('div', wide ? { class: 'scroll', tabindex: 0, role: 'region', 'aria-label': head.join('、') } : {},
    el('table', { class: wide ? 'wide' : head.length === 3 && !head[0] ? 'narrow compare' : 'narrow' }, el('thead', {}, el('tr', {}, head.map(h => el('th', { scope: 'col' }, inline(h, link))))), el('tbody', {}, body)));
}

/** `link` turns an address in the text into the one to use, or null for plain text. */
export function markdown(source, link) {
  const out = document.createDocumentFragment();
  const lines = source.split(/\r?\n/);
  const START = /^(#{1,6} |\||> ?|- |\d+\. |---+$)/;
  const take = test => { const got = []; while (i < lines.length && test(lines[i])) got.push(lines[i++]); return got; };
  let i = 0;
  while (i < lines.length) {
    const line = lines[i];
    let m;
    if (!line.trim()) i++;
    else if ((m = /^(#{1,6}) (.*)/.exec(line))) { out.append(el(`h${m[1].length}`, {}, inline(m[2], link))); i++; }
    else if (/^---+$/.test(line)) { out.append(el('hr')); i++; }
    else if (line.startsWith('|')) out.append(table(take(l => l.startsWith('|')), link));
    else if (line.startsWith('>')) out.append(el('blockquote', {}, inline(take(l => l.startsWith('>')).map(l => l.replace(/^> ?/, '')).join(' '), link)));
    else if (/^- /.test(line)) out.append(el('ul', {}, take(l => /^- /.test(l)).map(l => el('li', {}, inline(l.slice(2), link)))));
    else if (/^\d+\. /.test(line)) out.append(el('ol', {}, take(l => /^\d+\. /.test(l)).map(l => el('li', {}, inline(l.replace(/^\d+\. /, ''), link)))));
    else { i++; out.append(el('p', {}, inline([line, ...take(l => l.trim() && !START.test(l))].join(' '), link))); }
  }
  return out;
}
