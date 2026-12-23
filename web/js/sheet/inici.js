// Inici: what runs, what waits for a person and what can be watched, each with its picture and the button that does it.
import { h, matches, num, pct, span, size, state, heat } from '../ui.js';
import { id } from '../api.js';
import { live } from './live.js';
import { queueList, nasBlock, turnOf, queued } from './cua.js';
import { bell } from '../avis.js';
import { link, pending, answers, describe, troubles, tied } from './ara.js';
import { spiral } from '../glyph.js';
import { ribbon, near, words16 } from '../ribbon.js';

const E = encodeURIComponent, FEW = 4, ENDED = ['done', 'low', 'bad'];
let all = false;                                                      // the whole list of what waits is open

/** Pictures come two at a time, so that a slow one never holds the rest of the page, and are kept between renders. */
const kept = new Map(), wait = []; let going = 0;
const next = () => { while (going < 2 && wait.length) { const [img, src] = wait.shift(), end = () => { going--; next(); }; going++; img.addEventListener('load', end, { once: true }); img.addEventListener('error', () => { img.closest('.pic')?.classList.add('empty'); img.remove(); end(); }, { once: true }); img.src = src; } };
function picture(t, ep) {
  const key = `${t.id}|${ep?.ep ?? ''}|${(ep ?? t).size ?? 0}`; if (kept.has(key)) return kept.get(key);
  const img = h('img', { alt: '', decoding: 'async' }), el = h('span.pic', img); kept.set(key, el);
  if (t.gone || t.kind === 'other') { el.classList.add('empty'); img.remove(); } else { wait.push([img, `/api/v1/titles/${id(t.id)}/poster?v=${(ep ?? t).size ?? 0}${ep ? `&ep=${E(ep.ep)}` : ''}`]); next(); }
  return el;
}

/** What can be watched: a film, or of a series the first episode whose crops nobody has looked at. */
function watchable(t) {
  if (t.gone) return null; if (t.kind === 'film') return t.size != null && ['verify', 'crops', 'done'].includes(t.step) ? { t } : null;
  const done = t.kind === 'series' ? t.episodes.filter(e => ENDED.includes(e.state) && e.size != null) : []; return done.length ? { t, ep: done.find(e => e.cropsDone && !e.cropsSeen) ?? done[0], n: done.length } : null;
}
const strips = new Map();
/** The whole film in a strip. A click goes to that moment; the keyboard, to the weakest one. */
function strip(name, base, e, weak, app, why) {
  const key = base, old = strips.get(key), raw = e && app.raw(e.id), D = e?.fps ? e.frames / e.fps : null, worst = weak?.length ? weak.reduce((a, b) => b.vmaf < a.vmaf ? b : a) : null, tag = `${!!raw}|${e?.url}|${weak?.length}|${innerWidth}`;
  if (old?.tag === tag) return old.el;
  if (!e) { const el = h('a.franja.blank', { href: base, tabindex: -1 }, why); strips.set(key, { tag, el }); return el; }
  const cv = h('canvas', { 'aria-hidden': 'true' }), at = s => base + (s > 2 ? '/' + Math.floor(s - 2) : '');
  const el = h('a.franja', { href: worst ? at(worst.t) : base, 'data-k': 'strip' + base, 'aria-label': worst ? `Mira l’escena més fluixa de ${name}` : `Mira ${name}`, onclick: ev => { if (!ev.detail || !D || ev.ctrlKey || ev.metaKey) return; ev.preventDefault(); const r = cv.getBoundingClientRect(), x = ev.clientX - r.left, m = near(weak, D, r.width, x); location.hash = at(m ? m.t : x / r.width * D); } }, cv);
  strips.set(key, { tag, el }); requestAnimationFrame(() => cv.clientWidth && ribbon(cv, raw && words16(raw), e?.fps, D, weak ?? [])); return el;
}
const PLAY = () => h('svg', { viewBox: '0 0 16 16', 'aria-hidden': 'true' }, h('path', { d: 'M4 2.5v11l9-5.5z', fill: 'currentColor' }));
function card({ t, ep, n }, app) {
  const vm = (ep ?? t).vmaf, e = app.measured((ep ?? t).sky), weak = e && app.weak(e), name = ep ? `${t.name}, ${ep.ep.replace(/^S\d+(?=E)/, '')}` : t.name, base = `#/mira/${E(t.id)}/${ep ? E(ep.ep) : '-'}`;
  const crops = (ep ?? t).cropsDone, low = weak?.length, worst = low ? Math.min(...weak.map(m => m.vmaf)) : null;
  return h('li.card' + (vm ? '' : '.plain'), h('a.look', { href: base, tabindex: -1, 'aria-hidden': 'true' }, picture(t, ep), h('span.play', PLAY())), strip(name, base, e, weak, app, t.hdr4k ? 'Sense VMAF: és 4K HDR' : vm ? 'Sense la mesura de cada frame' : 'Sense VMAF mesurat'), h('p.row-between.small.muted.lims', e?.fps ? [h('span', '0:00'), h('span', span(e.frames / e.fps))] : null),
    h('h3', h('a', { href: link(t.id, ep?.ep) }, name)),
    h('p.row-between.small', !vm ? h('span.muted', ep ? 'Encodat' : describe({ ...t, size: null })) : vm.hmean >= (t.target ?? 95) ? state('ok', 'Molt fidel a la font') : state('warn', 'Per sota de l’objectiu'), vm ? h('span.muted', `VMAF ${num(vm.hmean, 1)}`) : null),
    h('p.small.muted.weakest', !vm || !weak ? null : low ? [h('i', { style: { background: heat(worst) } }), low === 1 ? `1 escena fluixa, a ${num(worst)}` : `${num(low)} escenes fluixes, la pitjor a ${num(worst)}`] : 'Cap escena fluixa'),
    h('div.actions', h('a.btn.soft', { href: base, 'data-k': 'mira' + base, 'aria-label': `Mira ${name}` }, PLAY(), 'Mira'), crops ? h('a.btn', { href: `#/crops/${E(t.id)}/final${ep ? '@' + E(ep.ep) : ''}/0`, 'data-k': 'cmp' + base, 'aria-label': `Compara ${name} amb la font` }, 'Compara amb la font') : null, n > 1 ? h('a.btn', { href: link(t.id), 'aria-label': `${num(n)} episodis fets de ${t.name}` }, `${num(n)} episodis`) : null));
}

function running(s, app) {
  const T = new Map(s.titles.map(t => [t.id, t]));
  return h('section.now-on', h('h2', 'En marxa'), s.active.length ? s.active.map(a => { const t = T.get(a.titleId), href = ['audio', 'tracks'].includes(a.tool) ? `#/${a.tool === 'audio' ? 'audio' : 'pistes'}/${E(a.titleId)}` : link(a.titleId);
    const far = a.pct != null && !a.waiting && !a.joining && a.stage !== 'rehearse';      // its stars light up as its frames are done, over its own picture
    return h('div.run' + (far ? '.hero-run' : '') + (t ? '' : '.bare'), t ? h('a.look', { href, tabindex: -1, 'aria-hidden': 'true' }, picture(t, t.episodes?.find(e => e.ep === a.ep && e.size != null))) : null, far ? h('div.orbit', { 'aria-hidden': 'true' }, spiral(a.pct, 216, 1400, .5), h('b', pct(a.pct))) : null, h('div', h('h3', h('a', { href }, t?.name ?? 'Títol desconegut')), live(a, t, s.now, app))); })
    : h('p.muted', s.titles.length ? ['Ara mateix no hi ha res en marxa.', tied(s)] : 'Encara no hi ha cap títol. Comença amb «Nou títol».'), bell(app), queueList(s, app), nasBlock(s, app));
}
function yours(s, app) {
  const every = pending(s), todo = every.filter(p => !app.hidden(p.key)), away = every.length - todo.length, shown = all ? todo : todo.slice(0, FEW), rest = todo.length - FEW;
  return h('section.yours', h('h2', 'Et toca a tu'), todo.length ? h('ul', shown.map((p, i) => h('li', h('div', h('h3', h('a', { href: link(p.t.id) === p.href || p.key.startsWith('nas') ? p.href : link(p.t.id) }, p.t.name)), h('p.small', state(p.kind, p.text))),
      h('div.do', answers(p, i ? '.soft' : '.main', app).reverse())))) : h('p.muted', 'No hi ha res que t’esperi.'),
    rest > 0 ? h('button.quiet', { 'data-k': 'more', 'aria-expanded': String(all), onclick: () => { all = !all; app.render(); } }, all ? 'Ensenya’n menys' : `Ensenya’n ${num(rest)} més`) : null,
    away ? h('p.small', h('button.quiet', { onclick: () => app.unhide() }, `${num(away)} ${away === 1 ? 'avís amagat' : 'avisos amagats'}. Torna’ls a mostrar`)) : null);
}
const titles = (rows, s, app, wrong = troubles(s)) => h('ul.titles', rows.map(t => h('li', h('a', { href: link(t.id) }, app.glyph(t.id, 34), h('span', h('span.name', t.name), h('span.muted.small', queued(s, t) ? turnOf(s, t) : describe(t, s.active.some(a => a.titleId === t.id), wrong.get(t.id), s.now))), t.vmaf ? h('span.score', { style: { color: heat(t.vmaf.hmean) } }, h('small', 'VMAF '), num(t.vmaf.hmean, 1)) : null))));

/** Inici or Cel: the same titles as things to do, or as a sky. */
export const views = now => h('nav.seg.views', { 'aria-label': 'Vista' }, [['Inici', '#/'], ['Cel', '#/cel']].map(([w, href]) => h('a', { href, 'aria-current': w === now ? 'page' : null }, w)));

export function inici(s, q, app) {
  const newest = [...s.titles].sort((a, b) => (b.mtime ?? 0) - (a.mtime ?? 0)), find = q.trim(), all = newest.filter(t => find ? matches(t.name, find) : t.kind !== 'other'), can = all.map(watchable).filter(Boolean);
  const fit = Math.max(1, Math.floor(((document.getElementById('sheet').clientWidth || innerWidth) - 38) / 306)), cols = Math.min(fit, Math.max(can.length, 4)), cards = find ? can : can.slice(0, fit === 1 ? 4 : 2 * fit), on = new Set(cards.map(c => c.t.id)), rows = all.filter(t => !on.has(t.id));
  const lib = cards.length ? h('ul.cards', { style: { '--cols': cols } }, cards.map(c => card(c, app))) : null;
  return [
    h('header.start', h('h1.brand', spiral(2, 30, 90), 'Firmament'), views('Inici'), h('input', { type: 'search', id: 'search', placeholder: 'Cerca un títol', 'aria-label': 'Cerca un títol', value: q, 'data-k': 'search' }), h('nav.actions', { 'aria-label': 'Començar' }, h('a.quiet', { href: '#/configuracio' }, 'Configuració'), h('a.btn', { href: '#/pistes' }, 'Pistes i àudio'), h('a.btn' + (s.titles.length ? '.soft' : '.main'), { href: '#/nou' }, 'Nou títol'))),
    ...(find ? [h('section', h('h2', all.length ? `${num(all.length)} ${all.length === 1 ? 'títol' : 'títols'} amb «${q.trim()}»` : `Cap títol amb «${q.trim()}»`), lib, rows.length ? [cards.length ? h('h2', 'No es poden mirar encara') : null, titles(rows, s, app)] : null)] : [
      s.health.inJob && (s.active.length || s.queue.items.length) ? h('p.note.warn', 'Si es tanca l’aplicació que ha engegat Firmament, s’aturaran els encodes. Obre’l amb doble clic.') : null,
      s.alerts.filter(a => !a.titleId).map(a => h('p.note.' + a.level, a.text)),
      h('div.halves' + (s.active.length || s.queue.items.length || s.nas.copy || s.nas.rows.length || s.nas.state === 'away' ? '' : '.calm'), running(s, app), yours(s, app)),
      cards.length ? h('section.lib', h('div.row-between.lead', h('h2', 'Per mirar'), h('p.muted.small', 'La franja és tot el vídeo, un punt per frame. On en pengen, s’hi perd qualitat: clica-hi i ho veuràs.')), lib) : null,
      rows.length ? h('section.lib', h('h2', cards.length ? 'Els altres títols' : 'Títols'), titles(rows, s, app)) : null]),
    find ? null : h('p.muted.small.end', `${size(s.disk.free)} lliures al disc. `, h('a.quiet', { href: '#/nas' }, s.nas.state === 'off' ? 'Connecta la carpeta del NAS' : 'Carpeta del NAS')),
    find ? null : bell(app, true),
  ];
}
