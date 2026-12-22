// State, address, keyboard. The address is the truth: #/t/<title>/<episode>/<frame>, #/crops/<title>/<set>/<n>, #/nou, #/serie/<source>, #/decisions/<title>, #/audio/<id>, #/nas
import { h, num, pct, clock, heat, ask, dialog, notice, say, store, lower } from './ui.js';
import { get, post, stars, watch, id } from './api.js';
import { Sky } from './sky/engine.js';
import { Marks } from './marks.js';
import { ara, link, pending } from './sheet/ara.js';
import { ends } from './sheet/live.js';
import { titol, worstOf, plate, isFinal, stageOf } from './sheet/titol.js';
import { Crops } from './sheet/crops.js';
import { nou, decisions } from './sheet/nou.js';
import { serie, turns } from './sheet/serie.js';
import { nas, turnOf } from './sheet/cua.js';
import { audio, closeBench, benchKey } from './audio/audio.js';
import { glyph } from './glyph.js';

const $ = i => document.getElementById(i), E = encodeURIComponent;
let snap = null, detail = null, detailKey = null, route = { page: 'ara' }, query = '', sky = null, marks = null, entries = [], poll = () => {}, form = null, season = null, down = false;
const crops = new Crops($('stage'), { up, help: () => help('crops') });

const parse = () => {
  const p = location.hash.replace(/^#\/?/, '').split('/').map(decodeURIComponent);
  if (p[0] === 't') return { page: 't', title: p[1], ep: p[2] && !/^\d+$/.test(p[2]) ? p[2] : null, frame: p[3] ? +p[3] : /^\d+$/.test(p[2] ?? '') ? +p[2] : null };
  if (p[0] === 'crops') return { page: 'crops', title: p[1], set: p[2] === 'final' ? 'final' : +p[2] || 0, n: +p[3] || 0 };
  if (p[0] === 'nou') return { page: 'nou', source: p[1] };
  if (p[0] === 'serie' && p[1]) return { page: 'serie', source: p[1] };
  if (p[0] === 'decisions') return { page: 'decisions', title: p[1] };
  if (p[0] === 'nas') return { page: 'nas' };
  if (p[0] === 'audio') return { page: 'audio', id: p[1] || null, ref: p[2], dub: p[3] };
  return { page: 'ara' };
};
const titleOf = i => snap?.titles.find(t => t.id === i);
/** Whose sky it is: a title, or the folder that is about to be one. */
const here = () => route.page === 'serie' ? route.source : route.page === 'nou' && !route.source ? 'nou' : route.title;
const entryOf = r => entries.find(e => e.titleId === r.title && (e.ep ?? null) === (r.ep ?? null)) ?? (r.ep ? null : entries.filter(e => e.titleId === r.title).length === 1 ? entries.find(e => e.titleId === r.title) : null);

const hides = () => store.list('hides');
const app = {
  get snap() { return snap; },
  render, refresh: async () => { await poll(); detailKey = null; await loadDetail(); },
  measured: x => measured.find(e => e.id === (x?.id ?? x)),
  low: id => { const i = sky?.items.get(id); return i?.vm && !i.live && i.count ? i.bad / i.count : null; },
  arrived: () => { render(); route.frame != null ? aim(700) : written(); },
  glyph: (titleId, px) => { const t = titleOf(titleId); return glyph(sky, titleId, px, t?.step && t.step !== 'done' ? stageOf(t) : null); },
  /** The episodes of a series that has no star yet: {key, name, turns}. The sky draws the path they will take. */
  season(s) { season = s; place(900); if (!form) render(); }, get path() { return season?.key === here() ? season : null; },
  /** Lights the turns of these episodes while somebody points at them in the panel. */
  point(eps) { const it = app.path && sky?.items.get(`ghost:${season.key}`); if (it) { it.lit = eps; sky.touch(); } },
  hidden: key => hides().includes(key), hide: key => { store.set('hides', JSON.stringify([...hides(), key].slice(-200))); render(); }, unhide: () => { store.set('hides', '[]'); render(); },
  toFrame(skyId, frame) { const e = entries.find(x => x.id === skyId); if (e) location.hash = `#/t/${E(e.titleId)}${e.ep ? '/' + E(e.ep) : ''}/${frame}`; },
};

// ---- navigation ----
/** One level up: [name, address]. What Esc does, and the link beside the brand. */
function parent() {
  const r = route, name = titleOf(r.title)?.name ?? 'Títol';
  if (r.page === 'crops' || r.page === 'decisions') return [name, link(r.title)];
  if (r.page === 'serie' || (r.page === 'nou' && r.source)) return ['Nou títol', '#/nou'];
  if (r.page === 'audio' && r.id) return r.dub ? ['Tria de fitxer', `#/audio/nou/${E(r.ref)}`] : ['Afegeix àudio', '#/audio'];
  if (r.page === 't' && r.frame != null) return [r.ep ?? name, link(r.title, r.ep)];
  if (r.page === 't' && r.ep) return [name, link(r.title)];
  return r.page === 'ara' ? null : ['Ara', '#/'];
}
function up() { const p = parent(); if (p) location.hash = p[1]; }
const FORMS = new Set(['nou', 'serie', 'decisions', 'audio', 'nas']);
const dirty = () => !!form?.at(-1)?.dirty?.();
let back = null;
async function navigate() {
  if (dirty() && location.hash !== back) {                          // the form is still on screen: ask before losing it
    const to = location.hash; history.replaceState(null, '', back); if (!await ask('Surts sense desar?', 'Els canvis d’aquest formulari es perdran.', 'Surt sense desar')) return; form = null; location.hash = to; return;
  }
  back = location.hash; const old = route; route = parse(); form = null; if (season?.key === 'nou') season = null;
  document.body.classList.toggle('wide', route.page === 'decisions'); document.body.classList.toggle('form', ['nou', 'serie', 'nas'].includes(route.page) || (route.page === 'audio' && (!route.id || route.id === 'nou')));
  if (route.page !== 'crops') crops.close(); closeBench();
  for (const n of [$('sky-area'), $('sheet')]) n.inert = route.page === 'crops';
  if (route.title !== old.title) { detail = null; detailKey = null; }
  inset(); if (snap) place(); aim(old.page === 'crops' ? 0 : undefined);
  if (FORMS.has(route.page)) {
    const mine = route; form = [h('p.muted', 'Llegint.')]; render(true);
    try { const f = route.page === 'audio' ? await audio(route, () => help('audio')) : route.page === 'nas' ? nas(app) : route.page === 'nou' ? await nou(route.source, poll, app) : route.page === 'serie' ? await serie(route.source, poll, app) : titleOf(route.title) ? await decisions(titleOf(route.title), poll, app) : [h('p.note.bad', 'Aquest títol no existeix.')]; if (route === mine) { form = f; render(true); if (snap && !$('dialog').open && !$('sheet').contains(document.activeElement)) $('sheet').focus({ preventScroll: true }); } else if (route.page !== 'audio') closeBench(); }
    catch (e) { if (route === mine) { form = [h('p.note.bad', e.message), h('div.actions', h('button.btn', { onclick: navigate }, 'Torna-ho a provar'))]; render(true); } }
    if (route === mine && route.title) loadDetail();
  } else { const same = old.title === route.title && (old.page === 'crops' || (old.ep === route.ep && old.page === route.page)); render(!same); loadDetail(); if (!same && snap && !$('dialog').open) $('sheet').focus({ preventScroll: true }); }   // back from the crops, or another scene: same place
}
async function loadDetail() {
  const t = titleOf(route.title); if (!t) return;
  const key = `${t.id}|${t.mtime}|${t.step}|${t.cropsDone}|${t.cropsSeen}|${snap.active.some(a => a.titleId === t.id)}`; if (key === detailKey) return; detailKey = key;
  try { const d = await get(`/titles/${id(t.id)}`); if (route.title === t.id) { detail = d; place(900); render(); written(); } if (t.kind === 'series' && !measured.some(e => e.titleId === t.id)) get(`/titles/${id(t.id)}/episodes`).then(m => route.title === t.id && m.groups.length && app.season({ key: t.id, name: t.name, ...turns(m.groups, m.sample) }), () => {}); }
  catch (e) { detailKey = null; notice(e.message); }
}

// ---- sheet ----
/** Rebuilds the sheet but keeps what the person had: scroll, focus, open details. */
const keyOf = n => n.dataset.k ?? n.getAttribute('href') ?? n.tagName + (n.getAttribute('aria-label') ?? n.textContent), twins = (el, key) => [...el.querySelectorAll('button,a,input,summary,[tabindex]')].filter(n => keyOf(n) === key);
let pressed = false, waiting = false;
function render(fresh) {
  const el = $('sheet'); if (!snap && !form) return;
  if (!fresh && pressed) return void (waiting = true);                 // a rebuild under the finger would swallow the click
  if (!fresh && form?.at(-1)?.update) { const act = document.activeElement, key = el.contains(act) ? keyOf(act) : null; form.at(-1).update(snap); if (key && !act.isConnected) twins(el, key)[0]?.focus({ preventScroll: true }); }
  crumbs();
  if (route.page === 'crops') {
    const t = titleOf(route.title); if (route.set === 'final' && detail) route.set = detail.crops.findIndex(c => c.items.length && isFinal(c) && !/episodes\//.test(c.dir));
    const set = detail?.crops[route.set];
    if (set?.items.length) { crops.show(t, set, route.n, n => { history.replaceState(null, '', `#/crops/${E(route.title)}/${route.set}/${n}`); route.n = n; render(); }, meaning(t, set)); }
    else if (detail) { notice('Aquests crops ja no hi són.'); up(); }
    return;
  }
  if (form) { if (fresh) { el.replaceChildren(...form.flat(9).filter(Boolean)); el.scrollTop = 0; } return; }
  const top = fresh ? 0 : el.scrollTop, act = document.activeElement, key = el.contains(act) ? keyOf(act) : null, nth = key ? twins(el, key).indexOf(act) : 0, caret = act?.selectionStart, caretEnd = act?.selectionEnd;
  const kept = new Map([...el.querySelectorAll('details[data-k]')].map(d => [d.dataset.k, d]));
  const t = titleOf(route.title), ep = route.ep ? t?.episodes?.find(e => e.ep === route.ep) : null;
  const view = route.page === 'ara' ? ara(snap, query, app) : !t || (route.ep && !ep) ? [h('h1', 'No hi és'), h('p.muted', 'Aquest títol o episodi ja no existeix.'), h('div.actions', h('a.btn', { href: '#/' }, 'Torna a Ara'))]
    : titol({ snap, title: t, detail, ep, app, frame: route.frame });
  el.replaceChildren(...view.flat(9).filter(Boolean)); legend(); stage();
  for (const d of el.querySelectorAll('details[data-k]')) { const o = !fresh && kept.get(d.dataset.k); if (!o) continue; if (o.open && o.querySelector('pre')) d.replaceWith(o); else d.open = o.open; }   // open or closed, as the person left it
  el.scrollTop = top;
  const s = $('search'); if (s) s.oninput = () => { query = s.value; render(); };
  if (key) { const f = twins(el, key).at(nth) ?? twins(el, key)[0]; f?.focus({ preventScroll: true }); if (caret != null && f?.setSelectionRange) f.setSelectionRange(caret, caretEnd); }
}
/** What saying yes to these crops does. Null when it was already said, or when they are only history. */
function meaning(t, set) {
  const crf = /samples_crf(\d+(?:\.\d+)?)/.exec(set.ranking)?.[1], ep = /episodes\/([^/]+)/.exec(set.dir)?.[1], e = ep && t.episodes?.find(x => x.ep === ep), c = String(crf).replace('.', ',');
  const send = async (body, done, next) => { try { await post(`/titles/${id(t.id)}/approve`, { rankingHash: set.rankingHash, ...body }); notice(done); await app.refresh(); next ? location.hash = next() : up(); } catch (x) { notice(x.message, 12000); } };
  const past = { note: 'Són d’un encode que ja no hi és.' }, said = no => ({ note: 'Ja els vas donar per bons.', no }), lost = (body, next) => async () => { try { await post(`/titles/${id(t.id)}/approve`, { rankingHash: set.rankingHash, reject: true, ...body }); await app.refresh(); notice(next); up(); } catch (x) { notice(x.message, 12000); } };
  if (t.gone) return past; if (set.ranking === 'crops_moments') return { note: 'Són els moments que has demanat. El veredicte es dona als crops finals.' };
  if (ep) return !e ? null : e.cropsSeen ? said(lost({ ep }, `Apuntat: hi has vist pèrdua a ${ep}. El veredicte passa a «No publicar». Si canvies d’idea, torna als crops i digues-ho.`)) : { lost: set.bad, label: `No hi veig pèrdua a ${ep.replace(/^S\d+/, '')}`, no: lost({ ep }, `Apuntat: hi has vist pèrdua a ${ep}. El veredicte passa a «No publicar». Si canvies d’idea, torna als crops i digues-ho.`),
    yes: () => send({ ep }, `${ep}, crops mirats.`, () => { const i = detail.crops.findIndex(x => { const k = /episodes\/([^/]+)/.exec(x.dir)?.[1], y = k && titleOf(t.id).episodes?.find(z => z.ep === k); return y && y.cropsDone && !y.cropsSeen && !/samples/.test(x.ranking); }); return i >= 0 ? `#/crops/${E(t.id)}/${i}/0` : link(t.id); }) };
  if (crf) return t.crf === +crf && t.cropsSeen || !(t.step === 'crf' || (t.kind === 'series' && t.crf === +crf)) || set.dir !== 'crops' ? null : { lost: set.bad, label: `No hi veig pèrdua: aprova el CRF ${c}`, no: lost({ crf: +crf }, `Apuntat: amb CRF ${c} hi ha pèrdua. Ara es proposa el següent més baix.`), yes: () => send({ crf: +crf }, `CRF ${c} aprovat.`) };
  if (t.cropsSeen && t.crf != null && t.kind === 'film') return said(lost({ crf: t.crf }, 'Apuntat: hi has vist pèrdua. El veredicte passa a «No publicar». Si canvies d’idea, torna als crops i digues-ho.'));
  return t.crf == null || t.kind !== 'film' ? null : { lost: set.bad, label: 'No hi veig pèrdua', no: lost({ crf: t.crf }, 'Apuntat: hi has vist pèrdua. El veredicte passa a «No publicar». Si canvies d’idea, torna als crops i digues-ho.'), yes: () => send({ crf: t.crf }, 'Crops revisats.') };
}
function crumbs() {
  const t = titleOf(route.title), p = parent(), e = route.frame != null && entryOf(route);          // the panel says where you are: here, only the way back
  $('crumbs').replaceChildren(...(p ? [h('a', { href: p[1] }, h('svg', { viewBox: '0 0 16 16', 'aria-hidden': 'true' }, h('path', { d: 'M10 3L5 8l5 5', fill: 'none', stroke: 'currentColor', 'stroke-width': 2, 'stroke-linecap': 'round', 'stroke-linejoin': 'round' })), h('span', p[0]))] : []), ...(e ? [h('span', `${e.fps ? clock(route.frame / e.fps) + ', ' : ''}frame ${num(route.frame)}`)] : []));
  const a = snap?.active[0], n = snap?.alerts.length;
  document.title = a?.pct != null ? `${Math.floor(a.pct * 100)} % ${titleOf(a.titleId)?.name ?? ''}` : n ? `(${n}) Firmament` : t ? `${route.ep ?? t.name}, Firmament` : FORMS.has(route.page) ? `${$('sheet').querySelector('h1')?.textContent ?? 'Nou títol'}, Firmament` : 'Firmament';
}

// ---- sky ----
function aim(ms) {
  if (!sky) return; const e = route.title && entryOf(route), key = here(), known = key && entries.some(x => x.titleId === key);
  sky.dimmed = FORMS.has(route.page) || (route.page === 't' && !known); sky.carta(chart && charted()); press();
  const near = route.frame != null && e ? worstOf(e.id)?.find(w => w.frame === route.frame) ?? { from: Math.max(0, route.frame - 12), to: Math.min(e.frames - 1, route.frame + 12) } : {};
  const a = document.body.classList.contains('far') && snap?.active.find(x => entries.some(y => y.titleId === x.titleId));
  sky.look(a ? { titleId: a.titleId } : known ? { titleId: key, id: e?.id, frame: route.frame, from: near.from, to: near.to } : null, ms); written(); hideTip(); marks.hover = null;
}
const finalOf = c => isFinal(c) && (!route.ep || c.dir.split('/').includes(route.ep));
/** What marks.js writes over the stars of the open title: the numbered worst scenes and where there is a crop. */
function written() {
  if (!marks) return; const e = route.title && entryOf(route), list = e && worstOf(e.id), set = detail?.crops.find(finalOf);
  marks.worst = list ? { sky: e.id, list } : null; marks.crops = e && set ? [...new Set(set.items.map(i => i.minute).filter(m => m != null))] : []; sky.touch();
}
let reading = null;
function legend() {
  const c = $('count'), path = app.path && entries.some(e => e.titleId === season.key && e.turns); if (!c) return; document.body.classList.toggle('mapped', !!path);
  if (path) { const has = k => season.turns.some(t => k === 'odd' ? t.odd : t.kind === k), say = (k, w) => has(k) ? h('span.dot.' + k, w) : null; $('legend').hidden = true; return void c.replaceChildren(h('span', season.turns.some(t => t.minutes) ? 'Cada volta és un episodi; cada punt, un minut.' : 'Cada volta és un episodi.'), h('span.dots', say('sample', 'mostra'), say('odd', 'pistes diferents'), say('gap', 'hi falta'))); }
  $('legend').hidden = !!route.title && !charted() && !growing().some(e => e.titleId === route.title); if (reading) return void (c.textContent = reading);
  const its = sky ? [...sky.items.values()] : [], e = route.title && entryOf(route), use = e ? its.filter(i => i.id === e.id) : route.title ? its.filter(i => i.titleId === route.title) : its;
  const m = use.filter(i => !i.live && i.vm), n = m.reduce((a, i) => a + i.count, 0), low = m.reduce((a, i) => a + i.bad, 0), live = use.filter(i => i.live).reduce((a, i) => a + (i.done ?? 0), 0);
  c.replaceChildren(...(route.title && !n && !live ? ['Aquest títol no té cap frame mesurat.', ...(use[0]?.fps ? [h('span', 'Cada volta del camí són 15 minuts.')] : [])] : !its.length ? ['Encara no hi ha cap encode verificat. Cada frame mesurat serà una estrella.'] : [n ? h('span', `${num(n)} frames, ${low ? `${pct(low / n, low / n < .1 ? 1 : 0)} per sota de 95${chart ? '' : ', ressaltats'}` : 'cap per sota de 95'}`) : null, chart && use.length > 1 ? h('span', 'Marques de sota: frames que surten del gràfic') : null, live ? h('span', h('i.grey'), `${num(live)} encara sense mesurar`) : null].filter(Boolean)));
}
function inset() { if (document.body.classList.contains('far')) return sky?.inset(0, 0, innerWidth * .5); const s = $('sheet'), r = s.getBoundingClientRect(), small = innerWidth <= 900; document.documentElement.style.setProperty('--panel', r.width + 'px'); sky?.inset(small ? 0 : r.width, small ? innerHeight - parseFloat(getComputedStyle(s).paddingTop) + (route.page === 'ara' ? 134 : 94) : sky.morphTo ? 112 : route.page === 't' ? 128 : 84, 0, small ? 58 : 0); }
/** The chart is of one title: what the person asked for is kept, and shows where there is something to chart. */
let chart = false;
function carta(on) {
  if (!sky) return; if (on && !charted()) return notice(route.title ? 'Aquest títol encara no té cap frame mesurat per posar en un gràfic.' : 'La Carta és d’un sol títol. Obre’n un i la veuràs.');
  chart = on; legend(); aim(1700); inset(); aim(1700);
}
const charted = () => entries.some(e => e.titleId === route.title && !e.ghost);
const press = () => { const can = charted(), on = chart && can; $('to-carta').setAttribute('aria-pressed', on); $('to-cel').setAttribute('aria-pressed', !on); $('to-carta').setAttribute('aria-disabled', !can); $('to-carta').title = can ? '' : 'Obre un títol mesurat per veure’n la carta'; };
/** Choosing a CRF needs a big chart, and a title without stars leaves the room for it. */
function stage() {
  const el = $('plate'), t = titleOf(route.title), body = route.page === 't' && !route.ep && innerWidth > 900 && detail && t ? plate({ title: t, detail, app, w: el.clientWidth || innerWidth * .6, h: innerHeight - 200 }) : null;
  document.body.classList.toggle('plated', !!body); el.hidden = !body; const act = document.activeElement?.closest?.('#plate .pt')?.getAttribute('aria-label'); el.replaceChildren(...(body ?? []).flat(9).filter(Boolean)); if (act) [...el.querySelectorAll('.pt')].find(n => n.getAttribute('aria-label') === act)?.focus();
}

/** Running encodes join the sky as galaxies that grow. */
let measured = [];
function growing() {
  return snap.active.filter(a => a.total && a.pct != null && !measured.some(e => e.titleId === a.titleId && (e.ep ?? null) === a.ep))
    .map(a => ({ id: `live:${a.titleId}:${a.ep ?? ''}`, url: 'live', live: true, titleId: a.titleId, title: titleOf(a.titleId)?.name ?? '', ep: a.ep, frames: a.total, fps: a.rate, done: Math.round(a.pct * a.total) }));
}
/** What has no star yet and still has its place: the queue, and the title that is open. Its path is as long as its film. */
function waits(live) {
  const want = new Map(snap.queue.items.filter(i => i.state === 'waiting').map(i => [i.titleId, i.length])), t = titleOf(route.title), has = k => measured.some(e => e.titleId === k) || live.some(e => e.titleId === k);
  if (t && detail && (t.kind === 'film' || t.kind === 'series')) want.set(t.id, detail.length);
  return [...want].filter(([k]) => titleOf(k) && !has(k)).map(([k, len]) => { const x = titleOf(k), series = x.kind === 'series'; return { id: `ghost:${k}`, url: 'ghost', ghost: true, titleId: k, title: x.name, ep: null, fps: series ? 0 : 24, frames: Math.round((series ? (x.expected ?? 1) * 900 : len ?? 900) * 24) }; }).filter(e => e.titleId !== app.path?.key)
    .concat(app.path && !has(season.key) ? { id: `ghost:${season.key}`, url: 'ghost', ghost: true, titleId: season.key, title: season.name, ep: null, fps: 0, frames: season.turns.length * 900 * 24, turns: true } : []);
}
function place(ms) {
  if (!sky) return; const live = growing(), next = [...measured, ...live.map(({ done, ...e }) => e), ...waits(live)], ids = l => l.map(e => e.id + e.url + e.frames + !!e.turns).join();
  if (ids(next) !== ids(entries)) { entries = next; sky.setEntries(next); aim(ms); }
  const path = app.path && sky.items.get(`ghost:${season.key}`); if (path) { path.turns = season.turns; path.lit = []; sky.touch(); }
  for (const e of live) sky.setLive(e.id, Math.max(1, e.done)); marks.line = new Map(snap.titles.map(t => [t.id, turnOf(snap, t)]).filter(x => x[1])); marks.sync(); legend();
}

let skyTag = '', loading = false;
async function loadSky() {
  if (!sky || loading) return; const tag = JSON.stringify(snap.sky) + snap.titles.map(t => [t.sky, t.episodes?.map(e => e.sky).join()]).join(); if (tag === skyTag) return;
  loading = true;
  try {
    const list = (await get('/sky')).entries; skyTag = tag; const first = !measured.length, had = new Map(entries.map(e => [e.id, e.url]));
    measured = list; place(first ? 0 : 1200);
    const todo = list.filter(e => had.get(e.id) !== e.url || !sky.items.get(e.id)?.raw); let n = list.length - todo.length;
    const more = snap.sky.ready < snap.sky.total;
    const count = () => { reading = more && n >= list.length ? `Mesurant el cel: ${num(snap.sky.ready)} de ${num(snap.sky.total)} encodes` : n < list.length ? `Llegint estrelles: ${num(n)} de ${num(list.length)} encodes` : null; legend(); };
    count(); const next = async () => { for (let e; (e = todo.shift());) { try { sky.setStars(e.id, await stars(e.url)); } catch (x) { notice(x.message); } n++; count(); } };
    await Promise.all([next(), next(), next(), next()]); if (route.title) aim(0); render();
  } catch (e) { notice(e.message); } finally { loading = false; }
}
const tip = $('tip'), hideTip = () => { tip.hidden = true; $('sky').classList.remove('over'); };
function hover(e) {
  const crop = marks.cropAt(e.offsetX, e.offsetY); if (crop) { marks.hover = null; sky.touch(); $('sky').classList.add('over'); tip.replaceChildren(h('b', `Crop del minut ${clock(crop.minute * 60).replace(/:00$/, '')}`), h('div.muted.small', 'Clica per comparar-lo')); tip.hidden = false; tip.style.transform = `translate(${Math.round(crop.x - tip.offsetWidth / 2)}px, ${Math.round(crop.y - tip.offsetHeight - 10)}px)`; return; }
  const t = sky.hitTest(e.offsetX, e.offsetY); marks.hover = t; sky.touch(); $('sky').classList.toggle('over', !!t); if (!t) return hideTip();
  tip.replaceChildren(h('b', { style: { color: heat(t.vmaf) } }, t.vmaf == null ? 'Sense mesurar' : `VMAF ${num(t.vmaf, 1)}`), `${t.item.ep ? t.item.ep + ', ' : ''}${t.t == null ? `frame ${num(t.frame)}` : clock(t.t)}`, h('div.muted.small', route.title ? `frame ${num(t.frame)}` : t.item.title));
  tip.hidden = false; const x = t.screen[0], y = t.screen[1], w = tip.offsetWidth, hh = tip.offsetHeight, lim = innerWidth - sky.cam.insetR;
  tip.style.transform = `translate(${Math.round(x + 18 + w > lim ? x - w - 18 : x + 18)}px, ${Math.round(Math.min(innerHeight - hh - 8, Math.max(8, y - hh / 2)))}px)`;
}
function bindSky() {
  const cv = $('sky'), pts = new Map(); let moved = 0, raf = 0, last = null;
  const drag = (dx, dy, orbit) => {
    const c = sky.cam; c.fly = null;
    if (orbit && sky.morph < .5) { c.yaw -= dx * .005; c.pitch = Math.min(1.55, Math.max(.06, c.pitch + dy * .005)); }
    else { const k = c.dist / c.pxPerUnit(), { right, up } = c.basis(), flat = sky.morph < .5 ? [-Math.sin(c.yaw), 0, -Math.cos(c.yaw)].map(v => v / Math.max(.35, Math.sin(c.pitch))) : up; c.at = c.at.map((v, i) => v - right[i] * dx * k + flat[i] * dy * k); }
    sky.touch();
  };
  const zoom = (f, x, y) => { const c = sky.cam, map = sky.morph > .5, a = c.hit(x, y, map); c.fly = null; c.dist = Math.min(600, Math.max(2.5, c.dist * f)); const b = c.hit(x, y, map); if (a && b) c.at = c.at.map((v, i) => v + a[i] - b[i]); sky.touch(); };
  cv.addEventListener('pointerdown', e => { cv.setPointerCapture(e.pointerId); pts.set(e.pointerId, [e.clientX, e.clientY]); moved = pts.size > 1 ? 99 : 0; hideTip(); });
  cv.addEventListener('pointermove', e => {
    const p = pts.get(e.pointerId); last = e;
    if (!p) { if (!raf) raf = requestAnimationFrame(() => { raf = 0; if (!pts.size) hover(last); }); return; }
    const dx = e.clientX - p[0], dy = e.clientY - p[1]; moved += Math.abs(dx) + Math.abs(dy);
    if (pts.size === 2) { const o = [...pts].find(([k]) => k !== e.pointerId)[1]; zoom(Math.hypot(p[0] - o[0], p[1] - o[1]) / (Math.hypot(e.clientX - o[0], e.clientY - o[1]) || 1), (e.clientX + o[0]) / 2, (e.clientY + o[1]) / 2); drag(dx / 2, dy / 2); }
    else if (moved > 4) { cv.classList.add('drag'); marks.hover = null; drag(dx, dy, e.shiftKey || e.buttons === 2); }
    pts.set(e.pointerId, [e.clientX, e.clientY]);
  });
  const end = e => { const click = pts.has(e.pointerId) && moved <= 4 && e.type === 'pointerup' && e.button === 0; pts.delete(e.pointerId); cv.classList.remove('drag'); if (click) choose(e); };
  cv.addEventListener('pointerup', end); cv.addEventListener('pointercancel', end);
  cv.addEventListener('pointerleave', () => { if (!pts.size) { hideTip(); marks.hover = null; sky.touch(); } });
  cv.addEventListener('contextmenu', e => e.preventDefault());
  cv.addEventListener('wheel', e => { e.preventDefault(); hideTip(); zoom(Math.exp(e.deltaY * .0013), e.offsetX, e.offsetY); }, { passive: false });
}
function choose(e) {
  const crop = marks.cropAt(e.offsetX, e.offsetY), set = crop ? detail?.crops.findIndex(finalOf) ?? -1 : -1; if (set >= 0) return void (location.hash = `#/crops/${E(route.title)}/${set}/${detail.crops[set].items.findIndex(i => i.minute === crop.minute)}`);
  const t = sky.hitTest(e.offsetX, e.offsetY, 20); if (!t) return; const { titleId, ep } = t.item;
  if (route.title !== titleId) location.hash = link(titleId);
  else if (ep && route.ep !== ep) location.hash = link(titleId, ep);
  else app.toFrame(t.item.id, t.frame);
}

const sketch = (label, H, ...kids) => h('svg.sketch', { viewBox: `0 0 520 ${H}`, role: 'img', 'aria-label': label }, kids);
/** The sky in one drawing: a thread that turns, a plane at 95 and a scene that hangs under it. */
function skySketch() {
  const P = (t, up = 0) => { const a = t * Math.PI * 2 - 2.1, r = 12 + t * 38; return [190 + Math.cos(a) * r * 1.25, 70 + Math.sin(a) * r * .5 + up]; }, d = (a, b, f = () => 0) => 'M' + Array.from({ length: 121 }, (_, i) => { const t = a + (b - a) * i / 120; return P(t, f(t)).map(v => v.toFixed(1)).join(' '); }).join('L');
  const at = 2.62, hang = t => 30 * Math.exp(-(((t - at) / .05) ** 2)), low = P(at, 30), base = P(at), side = P(2.36), T = (x, y, t, end) => h('text', { x, y, 'text-anchor': end ? 'end' : 'start' }, t), rule = (...p) => h('polyline', { points: p.map(q => q.join()).join(' '), fill: 'none', stroke: '#5a6da8' });
  return sketch('Una espiral vista de costat. El fil comença al centre i una escena fluixa penja per sota del pla.', 176,
    h('path', { d: d(0, 3, hang), fill: 'none', stroke: '#bfd6ff', 'stroke-width': 3, 'stroke-linecap': 'round', opacity: .9 }), h('path', { d: d(at - .11, at + .11, hang), fill: 'none', stroke: '#ffa04a', 'stroke-width': 4, 'stroke-linecap': 'round' }),
    h('line', { x1: base[0], y1: base[1], x2: low[0], y2: low[1], stroke: '#f2d479', 'stroke-dasharray': '2 3' }), h('circle', { cx: low[0], cy: low[1], r: 5, fill: '#ff6a3d' }),
    rule([low[0] + 8, low[1]], [372, low[1]]), T(378, low[1] + 4, 'escena fluixa'), h('circle', { cx: P(0)[0], cy: P(0)[1], r: 3, fill: '#f2d479' }), rule([P(0)[0] + 5, P(0)[1] - 4], [250, 14], [372, 14]), T(378, 18, 'aquí comença'), rule([side[0] + 7, side[1]], [372, side[1]]), T(378, side[1] + 4, 'pla de VMAF 95'));
}
/** Two waves that match, but for a voice: what each colour says. */
function waveSketch() {
  const f = (x, a) => a * (.35 + .65 * Math.abs(Math.sin(x / 23) * Math.sin(x / 7.3))), env = x => 34 * Math.exp(-(((x - 95) / 60) ** 2)) + 30 * Math.exp(-(((x - 420) / 55) ** 2)) + 6, band = (g, fill) => h('path', { d: 'M' + Array.from({ length: 131 }, (_, i) => `${i * 4} ${(48 - f(i * 4, g(i * 4))).toFixed(1)}`).join('L') + 'L' + Array.from({ length: 131 }, (_, i) => `${520 - i * 4} ${(48 + f(520 - i * 4, g(520 - i * 4))).toFixed(1)}`).join('L') + 'Z', fill }), bump = (c, h0) => x => env(x) + h0 * Math.exp(-(((x - c) / 34) ** 2)), T = (x, t) => h('text', { x, y: 108, 'text-anchor': 'middle' }, t);
  return sketch('Una ona gris on tots dos sonen igual, blava on el teu fitxer sona més i taronja on ho fa la pista nova.', 116, band(bump(200, 30), '#5892ff'), band(bump(300, 30), '#ff9e38'), band(env, '#a3b0da'), T(95, 'tots dos igual'), T(200, 'només el teu'), T(300, 'només el nou'), T(420, 'tots dos igual'));
}
/** What the screen in front of you means, and its keys. */
function help(page) {
  const K = (...k) => k.map((x, i) => [i ? ' ' : null, h('kbd', x)]), keys = l => h('dl.keys', l.map(([k, v]) => [h('dt', K(...k)), h('dd', v)])), words = l => h('dl', l.map(([k, v]) => [h('dt', k), h('dd', v)]));
  const [title, left, right] = page === 'audio' ? ['Com es llegeixen les ones', [
    h('p', 'Les dues pistes van una sobre l’altra, al rellotge del teu fitxer. Si estan quadrades, els cops cauen junts i quasi tot és gris.'), waveSketch(),
    words([['Gris', 'Els dos sonen igual de fort en aquell moment.'], ['Blau', 'Només hi ha so al teu fitxer, o hi és més fort.'], ['Taronja', 'Només hi ha so a la pista nova, o hi és més fort. Les veus solen quedar així: són en un altre idioma.'], ['Volum', 'El so nou es dibuixa igualat al teu fitxer, amb els dB que diu la llegenda, els mateixos per a tota la durada. El fitxer final no canvia de volum.'], ['Franja', 'Sota l’ona petita, l’error de cada punt comparat. Dins la franja compta com a quadrat; un punt vermell és un lloc per escoltar.'], ['Tall', 'Clica l’etiqueta d’un tall per apropar-t’hi. De prop, arrossega-la per moure’l.'], ['Talls', 'Els dos fitxers no tenen el mateix muntatge. Entre tall i tall, cada tros té el seu decalatge.']])],
    keys([[['Espai'], 'escolta i atura'], [['←', '→'], 'mou el cursor, amb Maj més de pressa'], [[',', '.'], 'mou el so nou 1 ms, amb Maj 10 ms'], [['F'], 'ajusta’l al so del cursor'], [['+', '−'], 'apropa i allunya'], [['0'], 'tota la durada'], [['S'], 'superposades o separades'], [['Z'], 'desfés']])]
    : page === 'crops' ? ['Com es comparen els crops', [
      h('p', 'Cada crop és el tros de la imatge on l’encode difereix més de la font, a mida real. Comencen pel que difereix més.'),
      words([['Diferència', 'Quant canvia de mitjana cada píxel, en nivells de 0 a 1.023. No diu si es nota: això ho has de veure tu.'], ['×48', 'La vista de diferència està amplificada 48 vegades. Un gris uniforme és gra; una silueta és detall perdut.'], ['Fosc', 'Zones on el VMAF és massa optimista. Mira-hi si hi ha bandes.']])],
      keys([[['←', '→'], 'crop anterior i següent'], [['Espai'], 'alterna font i encode al mateix lloc'], [['1', '2', '3', '4'], 'manera de comparar'], [['0'], 'encaixa a la finestra'], [['Esc'], 'tanca']])]
    : ['Com es llegeix el cel', [
      h('p', 'Cada estrella és un frame d’un encode teu, amb el VMAF que va mesurar la verificació. Un encode en marxa hi creix en gris: aquells frames encara no s’han mesurat.'), skySketch(),
      words([['Color', 'Blau i blanc, fidel a la font. Taronja i vermell, hi ha pèrdua.'], ['Alçada', 'El pla de la galàxia és VMAF 95. Les escenes que no hi arriben pengen per sota.'], ['Volta', 'Un episodi, o 15 minuts de pel·lícula, del centre cap enfora. El que es repeteix a cada episodi, com l’opening, dibuixa un braç.'], ['Camí de punts', 'El que encara no té estrelles: el que falta d’un encode, o un títol que espera a la cua.'],
        ['Gruix', 'Com més moviment té l’escena, més s’escampen les estrelles.'], ['Llum', 'Els frames per sota de 95 són més grossos i brillen més, perquè no s’amaguin.'], ['Números', 'Les escenes més fluixes, en el mateix ordre que a la llista.'], ['Carta', 'Les mateixes estrelles en un gràfic: temps i VMAF. Els triangles són crops: clica’ls.']])],
      keys([[['Arrossega'], 'mou el cel'], [['Maj', 'Arrossega'], 'gira’l'], [['Roda'], 'apropa i allunya'], [['C'], 'canvia entre Cel i Carta'], [['Esc'], 'puja un nivell'], [['0'], 'torna a enquadrar'], [['[', ']'], 'escena fluixa anterior i següent'], [['A'], 'Ara'], [['N'], 'nou títol'], [['L'], 'vista de lluny'], [['/'], 'cerca']])];
  dialog(title, h('button.btn.shut', { onclick: () => $('dialog').close() }, 'Tanca'), h('div.two', h('div', left), h('div', h('h3', 'Teclat i ratolí'), right)));
}
function key(e) {
  if (e.ctrlKey || e.metaKey || e.altKey || $('dialog').open) return;
  const typing = /^(SELECT|TEXTAREA)$/.test(e.target.tagName) || (e.target.tagName === 'INPUT' && !/^(checkbox|radio)$/.test(e.target.type));
  if (e.key === 'Escape') { if (typing) return e.target.blur(); if (document.body.classList.contains('far')) return far(false); e.preventDefault(); return up(); }
  if (typing) return;
  const k = e.key.toLowerCase();
  if (k === '?') { e.preventDefault(); return help(route.page); }
  if (route.page === 'crops') return crops.key(e);
  if (e.target.closest?.('form')) return;                                              // a letter there must not leave the form
  if (document.body.classList.contains('audio')) return void benchKey(e);              // here every key belongs to the waves
  if (k === 'c' && route.page === 't') carta($('to-carta').getAttribute('aria-pressed') !== 'true');
  else if (k === '0') aim();
  else if (k === 'a') location.hash = '#/'; else if (k === 'n') location.hash = '#/nou'; else if (k === 'l') far(!document.body.classList.contains('far'));
  else if (k === '/') { if (route.page !== 'ara') location.hash = '#/'; setTimeout(() => $('search')?.focus(), 60); }
  else if (k === '[' || k === ']') { const b = [...document.querySelectorAll('.moments button')], i = b.findIndex(x => x.dataset.k === 'w' + route.frame); b[i < 0 ? 0 : (i + (k === ']' ? 1 : -1) + b.length) % b.length]?.click(); }
  else return;
  e.preventDefault();
}
function far(on) { if (on && dirty()) return void (location.hash = '#/'); document.body.classList.toggle('far', on); if (on && route.page !== 'ara') location.hash = '#/'; $('far-view').hidden = !on; farView(); stage(); setTimeout(() => { inset(); aim(900); }, 60); }
/** Read from the sofa: what is running, how far, when it ends, and at most one thing that went wrong. */
function farView() {
  const el = $('far-view'); if (el.hidden || !snap) return; const a = snap.active[0], todo = pending(snap).filter(p => !app.hidden(p.key)), bad = todo.filter(p => p.kind === 'bad'), after = !snap.queue.paused && snap.queue.items.find(i => i.state === 'waiting'), name = i => titleOf(i)?.name ?? '';
  const stuck = [snap.queue.paused && snap.queue.items.some(i => i.state === 'waiting') ? 'La cua està en pausa' : null, snap.nas.state === 'away' ? 'El NAS no respon' : null].filter(Boolean).map(t => h('p.after.stuck', t));
  el.replaceChildren(h('button.btn', { onclick: () => far(false) }, 'Surt'), ...(a ? [h('p.who', name(a.titleId), a.ep ? ` ${a.ep}` : ''), h('p.pct', a.pct != null ? pct(a.pct) : a.waiting ? 'Esperant' : 'En marxa'), a.pct != null ? h('div.track', h('i', h('b', { style: { width: a.pct * 100 + '%' } }))) : null, h('p.when', a.eta != null ? `Acaba ${ends(snap.now, a.eta)}` : 'Encara no se sap quan acabarà'), after ? h('p.after', `Després: ${after.name}`) : null, ...stuck].filter(Boolean)
    : [h('p.who', 'Res en marxa'), h('p.when', bad.length || stuck.length ? '' : todo.length ? `${num(todo.length)} ${todo.length === 1 ? 'cosa pendent' : 'coses pendents'} de tu` : 'Tot tranquil'), ...stuck]), ...(bad.length ? [h('p.trouble', `${bad[0].t.name}: ${lower(bad[0].text)}${bad.length > 1 ? ` I ${num(bad.length - 1)} més.` : ''}`)] : []));
}

// ---- start ----
let told = '';
function onSnapshot(s) {
  if (down) { down = false; notice(null); } if (!s) return;
  const first = !snap; snap = s;
  const news = s.alerts.filter(a => a.level === 'bad').map(a => `${titleOf(a.titleId)?.name}: ${lower(a.text)}`).join('. '); if (news !== told) { told = news; if (!first && news) say(news); }
  if (first) navigate(); else { render(); loadDetail(); } place(1200); loadSky(); farView();
}
function onDown() { if (!snap) $('sheet').replaceChildren(h('h1', 'Firmament no respon'), h('p.muted', 'No s’ha pogut llegir res del servidor. Ho torno a provar cada pocs segons; si no torna, engega firmament.cmd.')); if (!down) { down = true; notice(`Firmament no respon. Un encode en marxa continua igualment.${snap ? ` Dades de les ${new Date(snap.now * 1000).toLocaleTimeString('ca', { hour: '2-digit', minute: '2-digit' })}.` : ''}`, 0); } }

try {
  sky = new Sky($('sky'), { draw: m => marks?.draw(m), lost: () => notice('S’ha perdut la targeta gràfica. El tauler continua funcionant.', 0), restored: () => { notice(null); sky.touch(); } });
  marks = new Marks($('marks'), $('names'), sky, t => { location.hash = link(t); }); bindSky();
} catch { $('foot').hidden = true; notice('El cel no es pot dibuixar aquí. Tot el que cal és al tauler.', 0); }
$('to-cel').onclick = () => carta(false); $('to-carta').onclick = () => carta(true); $('help-btn').onclick = () => help(route.page); $('far-btn').onclick = () => far(true);
addEventListener('beforeunload', e => { if (dirty()) e.preventDefault(); });
$('sheet').addEventListener('pointerdown', () => { pressed = true; }); for (const t of ['pointerup', 'pointercancel']) addEventListener(t, () => setTimeout(() => { pressed = false; if (waiting) { waiting = false; render(); } }, 0));
addEventListener('hashchange', navigate); addEventListener('keydown', key); addEventListener('resize', () => { inset(); aim(0); stage(); });
new ResizeObserver(inset).observe($('sheet')); $('sheet').addEventListener('transitionend', e => { if (e.target === $('sheet')) { inset(); aim(500); } }); inset();
poll = watch(onSnapshot, onDown);
if (new URLSearchParams(location.search).has('debug')) window.firmament = { sky, get snap() { return snap; } };
