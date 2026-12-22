// Small DOM and formatting helpers. Text always goes in as text nodes, never as HTML.
export function h(tag, props, ...kids) {
  const [name, ...cls] = tag.split('.'), svg = SVG.has(name), el = svg ? document.createElementNS('http://www.w3.org/2000/svg', name) : document.createElement(name);
  if (props && (typeof props !== 'object' || props instanceof Node || Array.isArray(props))) { kids.unshift(props); props = null; }
  if (cls.length) el.setAttribute('class', cls.join(' '));
  for (const [k, v] of Object.entries(props ?? {})) {
    if (v == null || v === false) continue;
    if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k === 'style' && typeof v === 'object') for (const [p, x] of Object.entries(v)) el.style.setProperty(p, x);
    else if (!svg && k in el && typeof v !== 'string') el[k] = v;
    else el.setAttribute(k, v === true ? '' : v);
  }
  el.append(...kids.flat(9).filter(k => k != null && k !== false).map(k => k instanceof Node ? k : String(k)));
  return el;
}
const SVG = new Set(['svg', 'g', 'path', 'line', 'circle', 'rect', 'text', 'polyline', 'polygon', 'tspan', 'defs', 'linearGradient', 'stop', 'ellipse', 'title']);

const nf = (d) => new Intl.NumberFormat('ca', { minimumFractionDigits: d, maximumFractionDigits: d, useGrouping: 'always' });
const F = [0, 1, 2, 3].map(nf);
export const NA = 'Sense dada';
export const num = (v, d = 0) => v == null ? NA : F[d].format(v);
export const pct = (v, d = 0) => v == null ? NA : F[d].format(v * 100) + ' %';
export const size = b => b == null ? NA : b >= 1e12 ? num(b / 1e12, 2) + ' TB' : b >= 1e9 ? num(b / 1e9, b < 1e10 ? 2 : 1) + ' GB' : b >= 1e6 ? num(b / 1e6) + ' MB' : num(b / 1e3) + ' kB';
export const clock = s => { s = Math.max(0, Math.floor(s)); const p = x => String(x).padStart(2, '0'), H = Math.floor(s / 3600); return (H ? H + ':' : '') + (H ? p(Math.floor(s / 60) % 60) : Math.floor(s / 60)) + ':' + p(s % 60); };
export const span = s => s == null ? NA : s < 60 ? 'menys d\u2019un minut' : (s = Math.round(s / 60)) < 60 ? `${s}\u00a0min` : `${Math.floor(s / 60)}\u00a0h\u00a0${String(s % 60).padStart(2, '0')}\u00a0min`;
export const day = t => t == null ? NA : new Date(t * 1000).toLocaleString('ca', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
export const de = w => /^[aeiouàèéíòóúh]/i.test(w) ? 'd\u2019' + w : 'de ' + w;

/** A big screen is read from farther away: what is drawn on a canvas grows like the panel does. */
export const big = () => innerWidth >= 2200 ? 1.2 : 1;
export const lower = s => s && /^.[a-zà-ú\s’]/.test(s) ? s[0].toLowerCase() + s.slice(1) : s;          // after a colon
/** The three lowest of a long list, and whoever ties with them as shown. */
export const weakest = (list, val) => { const r = x => Math.round(val(x) * 10), l = list.filter(x => val(x) != null).sort((a, b) => val(a) - val(b)); return l.length > 8 ? l.filter(x => r(x) <= r(l[2])) : []; };

/** A series with no episode begun yet: it is prepared step by step, like a film. */
/** «A, B i C» */
export const words = l => l.length > 1 ? `${l.slice(0, -1).join(', ')} i ${l.at(-1)}` : l[0] ?? '';
export const preparing = t => t.kind === 'series' && !t.gone && !t.episodes.length;

/** Quality colour on the sheet: same scale as the stars. */
export const heat = v => v == null ? 'var(--rule2)' : v < 85 ? '#ff6a3d' : v < 91 ? '#ffa04a' : v < 95 ? '#ffc98a' : v < 97 ? '#d6e4ff' : '#8fb2ff';

const ICON = { ok: 'M2 8.5l4 4 8-9', warn: 'M8 2l6.5 12h-13zM8 6.5v3.5M8 12v.2', bad: 'M3 3l10 10M13 3L3 13', idle: 'M8 2a6 6 0 100 12A6 6 0 008 2', turn: 'M8 2a6 6 0 100 12A6 6 0 008 2M8 7a1 1 0 100 2 1 1 0 000-2', run: 'M4 2.5v11l9-5.5z' };
export const state = (kind, text) => h('span.state.' + (kind === 'run' ? 'idle' : kind), h('svg', { viewBox: '0 0 16 16', 'aria-hidden': 'true' }, h('path', { d: ICON[kind], fill: kind === 'run' ? 'currentColor' : 'none', stroke: 'currentColor', 'stroke-width': 2, 'stroke-linecap': 'round', 'stroke-linejoin': 'round' })), h('span', text));
export const VERDICT = { publish: ['ok', 'Publicable'], review: ['warn', 'Revisar'], reject: ['bad', 'No publicar'], pending: ['idle', 'Encara no es pot dir'] };

export function dialog(title, ...body) {
  const d = document.getElementById('dialog');
  d.replaceChildren(h('h2', { id: 'dlg-title' }, title), ...body.flat()); d.setAttribute('aria-labelledby', 'dlg-title');
  if (!d.open) d.showModal(); d.scrollTop = 0;
  d.onclick = e => { if (e.target === d) d.close(); };
  return d;
}
/** Resolves true only when the person presses the action button. */
export const ask = (title, text, action) => new Promise(res => {
  const d = dialog(title, h('p', text), h('div.actions', h('button.btn.main', { onclick: () => { d.returnValue = 'yes'; d.close(); } }, action), h('button.btn', { onclick: () => d.close() }, 'Deixa-ho com està')));
  d.returnValue = ''; d.onclose = () => res(d.returnValue === 'yes');
});
/** What this browser remembers for you. Nothing the server needs. */
export const store = {
  get: k => { try { return localStorage.getItem(k); } catch { return null; } }, set: (k, v) => { try { localStorage.setItem(k, v); } catch { /* private window */ } },
  list: k => { try { return JSON.parse(store.get(k) ?? '[]'); } catch { return []; } },
};
let noticeT;
/** act: [label, handler], one way to take back what was just done. */
export function notice(text, ms = 7000, act) {
  const n = document.getElementById('notice'); n.replaceChildren(...(text ? [text, act ? h('button.btn', { onclick: act[1] }, act[0]) : ''] : [])); n.hidden = !text; clearTimeout(noticeT);
  if (text && ms) noticeT = setTimeout(() => { n.hidden = true; }, ms);
}
export const say = text => { document.getElementById('live').textContent = text; };
