// Títol: where a film, series or episode is, whether it can be published, and the one thing to do next.
import { h, num, pct, size, clock, span, day, state, VERDICT, heat, notice, weakest, preparing, words } from '../ui.js';
import { get, id } from '../api.js';
import { live, toolName, ends } from './live.js';
import { points, calibration, scenes } from './charts.js';
import { link } from './ara.js';
import { analysisLog } from './nou.js';
import { ranges } from './serie.js';
import { go, line, verb, queued, queuedLine, nasOf } from './cua.js';
import { isFinal, epSet, unseen, pairOf, pairSet } from './mirar.js';
import { retoc } from './retoc.js';
import { talla } from './talla.js';
import { cutNote, ready, resume as goOn } from './tallat.js';
import { descBlock } from './descripcio.js';
import { neteja } from './neteja.js';

const SERIES = [['source', 'Fonts'], ['decisions', 'Decisions'], ['calibrate', 'Calibratge'], ['crf', 'Tria del CRF'], ['encode', 'Encode dels episodis']];
const STEPS = [['source', 'Font'], ['decisions', 'Decisions'], ['calibrate', 'Calibratge'], ['crf', 'Tria del CRF'], ['encode', 'Encode'], ['verify', 'Verificació'], ['crops', 'Crops finals'], ['done', 'Veredicte']];
const E = encodeURIComponent, crfText = c => String(c).replace('.', ',');

export function verdict(v, todo) {
  if (!v) return null;
  return h('section.verdict.' + v.state, state(...VERDICT[v.state]), v.reasons.length ? h('ul', v.reasons.map(r => h('li', r))) : null, todo);
}
const fact = (k, v, note) => h('div', h('dt', k), h('dd', v, note ? h('small', note) : null));
const LATE = ['verify', 'crops', 'done'];
/** How far along its steps a title is: [done, in all]. */
export const stageOf = t => { const l = t.kind === 'series' ? SERIES : STEPS, i = l.findIndex(s => s[0] === t.step); return i < 0 ? null : [i, l.length]; };
/** Measures of another time are of no use here, but they can be seen. */
const old = d => d?.calibrations.some(c => c.dir !== '.' && c.results?.length) ? ' Els antics són més avall.' : '';
const own = d => d?.calibrations.find(c => c.dir === '.' && c.results?.length);
/** What a finished file will weigh at a CRF: only the video shrinks, the other tracks are copied whole. Null when the source does not tell. */
const weight = (d, p) => { const w = d.weight; return w?.video ? { video: p.size * w.video, kept: w.kept, all: p.size * w.video + w.kept, sign: w.unknown ? 'més de' : '≈' } : null; };
/** What that figure leaves out or guesses, in words. */
const doubt = w => w?.unknown ? `Hi falta el pes ${w.unknown === 1 ? 'd’una pista d’àudio, que no el diu' : `de ${num(w.unknown)} pistes d’àudio, que no el diuen`}.` : w?.rough ? 'Alguna pista no diu el pes exacte: és una mica més aproximat.' : null;
/** What an encode at this CRF will take, from what its samples took: bytes and seconds. */
export function cost(t, d, crf) {
  const cal = own(d), p = cal && points(cal).find(p => p.set === t.profile && p.crf === crf); if (!p) return null;
  return { p, w: weight(d, p), secs: p.cost && cal.scenes?.duration ? p.cost * cal.scenes.duration * (t.kind === 'series' ? t.expected : 1) : null };
}
const about = s => s < 5400 ? `${Math.max(1, Math.round(s / 600)) * 10} min` : s < 172800 ? `${num(Math.round(s / 3600))} h` : `${num(s / 86400, s < 864000 ? 1 : 0)} dies`;
const epOf = name => /S\d+(E\d+)/i.exec(name ?? '')?.[1];
const sampleOf = cal => /S\d+E\d+/i.exec(cal?.scenes?.source ?? '')?.[0].replace(/^S\d+/i, '');
/** What a finished step left, in a line. */
function result(k, { title: t, detail: d }) {
  if (!d) return null; const cal = own(d), c = d.config, box = /^(\d+):(\d+)/.exec(c.crop ?? '');
  switch (k) {
    case 'source': return [t.kind === 'series' ? `${num(t.expected)} episodis` : null, t.srcSize ? size(t.srcSize) : null].filter(Boolean).join(', ') + (t.kind === 'series' && epOf(d.config.sample) ? `. Mostra: ${epOf(d.config.sample)}` : '');
    case 'decisions': return t.profile ? `Perfil ${t.profile}, ${box ? `${box[1]}×${box[2]}` : t.kind === 'film' && t.crf == null ? 'retall automàtic' : 'imatge sencera'}` : null;
    case 'calibrate': { const use = cal && points(cal).filter(p => p.set === t.profile); return use?.length ? `CRF ${words(use.map(p => crfText(p.crf)))}${sampleOf(cal) ? `, a ${/^E/.test(sampleOf(cal)) ? 'l’' : ''}${sampleOf(cal)}` : ''}` : null; }
    case 'crf': { const p = t.crf != null && cost(t, d, t.crf)?.p; return t.crf == null ? null : `CRF ${crfText(t.crf)}${p ? `, pitjor mostra ${num(p.worst, 1)}` : ''}`; }
  }
}

export function titol(ctx) {
  const { snap, title: t, detail: d, ep, app } = ctx, act = snap.active.find(a => a.titleId === t.id && (!ep || a.ep === ep.ep));
  const vm = ep ? ep.vmaf : t.vmaf, sky = ep ? ep.sky : t.sky, bytes = ep ? ep.size : t.size, prep = !ep && preparing(t), film = prep || (!ep && t.kind === 'film'), late = LATE.includes(t.step), blind = film && !!t.hdr4k && !vm && late, said = new Set(t.verdict?.reasons);
  const next = film && !act && !t.gone && late && t.step !== 'done' && d ? queuedLine(snap, t, app) ?? step(t.step, ctx) : !ep && !prep && t.kind === 'series' && !act && !t.gone && d ? queuedLine(snap, t, app) ?? seriesNext(ctx) : null, sent = ep || t.kind === 'other' || (film && !late) ? null : nasOf(t, snap, app);
  const versus = film && late && t.step !== 'crops' && !t.gone && d?.crops.some(c => c.items.length && isFinal(c) && !/episodes\//.test(c.dir));   // an episode, or a film in that step, has its own button
  return [
    h('h1', ep ? ep.ep : t.name),
    ep ? h('p.muted', h('a', { href: link(t.id) }, t.name)) : t.profile || prep ? h('p.muted', [prep ? `Sèrie de ${num(t.expected)} episodis` : null, t.profile ? `${prep ? 'p' : 'P'}erfil ${t.profile}` : null, t.crf != null ? `CRF ${crfText(t.crf)}${film && t.step === 'crf' ? ' per aprovar' : ''}` : null].filter(Boolean).join(', ')) : null,
    t.patch ? h('p.muted.small', 'Retoc de ', h('a', { href: link(t.patch.titleId, t.patch.ep ?? undefined) }, t.patch.name), `: ${num(t.patch.scenes)} ${t.patch.scenes === 1 ? 'tros' : 'trossos'} a CRF ${crfText(t.patch.crf)}, la resta copiada.`) : null,
    t.trim ? h('p.muted.small', 'Tall de ', h('a', { href: link(t.trim.titleId, t.trim.ep ?? undefined) }, t.trim.name), d?.fps ? `: en queden ${clock(t.trim.frames / d.fps)}${t.trim.parts > 1 ? `, en ${num(t.trim.parts)} parts seguides` : ''}.` : '.') : null,
    t.gone ? h('p.note', 'Carpeta reciclada. Es conserven les mesures, no els crops.') : null,
    act ? h('section.running', live(act, t, snap.now, app)) : !ep && !t.gone && !queued(snap, t) ? cutNote(t, app) : null,
    ep ? epVerdict(ctx, act) : t.kind === 'other' ? h('p.note', 'Aquesta carpeta no és cap encode. Firmament no hi toca res.') : film && !late ? null : verdict(t.verdict, next),
    playable(ctx) || versus ? h('div.actions', playable(ctx) ? h('a.btn', { href: watch(ctx), 'data-k': 'mira' }, ep ? 'Mira l’episodi' : t.trim ? 'Mira el vídeo' : 'Mira la pel·lícula') : null,
      versus ? h('a.btn', { href: `#/crops/${E(t.id)}/final/0`, 'data-k': 'compara' }, 'Compara amb la font') : null) : null,
    sent,
    ep ? null : snap.alerts.filter(a => a.titleId === t.id && !said.has(a.text) && !(sent && a.text.startsWith('No ha sortit cap al NAS.'))).map(a => told(a, d, a.step && film && !late ? first(t, a.step) : null, seeSpots(ctx, a.spots))),
    t.stopPending && !act && ep ? h('p.note.warn', 'Hi ha un fitxer STOP a la carpeta de la sèrie. Esborra’l a mà per poder reprendre.') : null,
    vm || bytes || blind ? h('section.quality', vm ? h('p.hero', h('b', { style: { color: heat(vm.hmean) } }, num(vm.hmean, 1)), h('span', 'VMAF, mitjana harmònica', h('small', `Objectiu ${crfText(t.target ?? 95)}`))) : null,
      h('dl.facts', blind ? fact('VMAF', 'Sense mesurar', 'És 4K HDR: es jutja pels crops') : null, vm ? [fact('Pitjor 1 %', num(vm.p1, 1)), fact('Mínim', num(vm.min, 1)), app.low(sky) != null ? fact('Sota 95', pct(app.low(sky), app.low(sky) && app.low(sky) < .1 ? 1 : 0), 'dels frames') : null] : null,
        bytes ? fact('Mida', size(bytes), !ep && !t.trim && t.srcSize ? `${pct(t.size / t.srcSize)} de la font` : null) : null,
        !ep && t.ssimu2 ? fact('SSIMULACRA2', num(t.ssimu2.mean, 1)) : null)) : null,
    film && !t.gone && !late ? h('section', h('h2.sr', 'Passos'), steps(ctx)) : null,
    !ep && !prep && t.kind === 'series' ? episodes(t) : null,
    sky ? h('section', h('h2', 'Escenes fluixes'), worstList(ctx, sky)) : null,
    !sky && blind && !act && !t.gone && d && t.size != null && t.align === 'ok' && d.fps ? h('div.actions', h('button.btn', { onclick: () => retoc(ctx, []) }, 'Refés només uns trossos')) : null,
    ep || act ? null : descBlock(t, d),
    cuttable(ctx, act) ? h('section', h('h2', 'Muntatge'), h('p.muted', 'Treu un tros del vídeo, o queda’t només amb una part.'), h('div.actions', h('button.btn', { 'data-k': 'talla', onclick: () => talla(ctx) }, 'Talla'))) : null,
    d ? extras(ctx) : t.gone ? null : h('p.muted', { style: { 'margin-top': '24px' } }, 'Llegint la carpeta.'),
    act ? null : neteja(t, d, app),
    film && !t.gone && late ? h('details.done-steps', { 'data-k': 'steps' }, h('summary', t.step === 'done' ? 'Tots els passos, fets' : `Passos: ${STEPS.findIndex(x => x[0] === t.step)} de ${STEPS.length} fets`), steps(ctx, true)) : null,
  ];
}

/** The player, at a second of what is open. */
const watch = ({ title: t, ep }, at = 0) => `#/mira/${E(t.id)}/${ep ? E(ep.ep) : '-'}${at ? '/' + Math.floor(at) : ''}`;
const playable = ({ title: t, ep }) => !t.gone && (ep ? ep.size != null && ['done', 'low', 'bad'].includes(ep.state) : t.kind === 'film' && t.size != null && LATE.includes(t.step));

/** A finished and aligned encode whose file is here. A cut is made again from the whole one. */
const cuttable = ({ title: t, ep, detail: d }, act) => d && !act && !t.gone && !t.trim && (ep ? ep.align === 'ok' && ep.size != null : t.kind === 'film' && t.align === 'ok' && t.size != null);

function epVerdict({ title: t, ep: e, detail: d, app }, act) {
  const W = { pending: ['idle', 'Pendent'], running: ['run', 'En marxa'], done: ['ok', 'Correcte'], low: ['warn', `Per sota de ${crfText(t.target ?? 95)}`], bad: ['bad', 'Desalineat. No el publiquis.'], failed: ['bad', 'Ha fallat'] }[e.state] ?? ['idle', e.state];
  const i = epSet(d, e.ep), ready = ['done', 'low'].includes(e.state);
  return h('section.verdict' + (e.cropsBad || e.state === 'bad' ? '.reject' : ready ? (e.state === 'done' && e.cropsSeen ? '.publish' : '.review') : ''), state(...(e.cropsBad ? ['bad', 'No publicar'] : ready && !e.cropsSeen && e.state === 'done' ? ['warn', 'Revisar'] : W)), ready ? h('ul', h('li', e.cropsBad ? 'Hi has vist pèrdua als crops.' : e.cropsSeen ? 'Crops mirats.' : e.cropsDone ? 'Cal mirar els crops.' : 'Falten els crops.')) : null,
    !ready || act || t.gone ? null : h('div.actions', i >= 0 && e.cropsDone ? h('a.btn' + (e.cropsSeen ? '' : '.main'), { href: `#/crops/${E(t.id)}/${i}/0` }, e.cropsSeen ? 'Compara amb la font' : 'Mira els crops') : h('button.btn.main', { onclick: () => go(t, 'crops', { ep: e.ep }, app) }, 'Fes els crops de l’episodi')));
}
/** The next useful thing for a whole series: resume, make the missing crops, or look at them one episode after another. */
function seriesNext(ctx) {
  const { title: t, detail: d, app, snap } = ctx, fin = t.episodes.filter(e => ['done', 'low'].includes(e.state)), none = fin.filter(e => !e.cropsDone).length, un = unseen(t, d);
  return [t.step === 'encode' && !(t.cut && ready(t)) ? resume(ctx) : null, none || un.length ? h('div.actions',
    un.length ? h('a.btn.main', { href: `#/crops/${E(t.id)}/${un[0].i}/0` }, un.length === 1 ? `Mira els crops de ${un[0].ep}` : `Mira els crops de ${num(un.length)} episodis`) : null,
    none ? h('button.btn' + (un.length || t.step === 'encode' ? '' : '.main'), { onclick: () => go(t, 'crops', { missing: true }, app) }, verb(snap, none === 1 ? 'Fes els crops de l’episodi que falta' : `Fes els crops dels ${num(none)} episodis`, 'crops', { missing: true })) : null) : null,
    un.length > 1 ? h('p.muted.small', { style: { 'margin-top': '8px' } }, `De més a menys diferència amb la font. Comença per ${un[0].ep}.`) : null];
}

const Q = v => Math.max(0, Math.min(100, (v - 85) / 15 * 100)) + '%';
function episodes(t) {
  const n = {}; for (const e of t.episodes) n[e.state] = (n[e.state] ?? 0) + 1; n.ahead = Math.max(0, (t.expected ?? 0) - t.episodes.length);
  const under = { bad: 'mal', failed: 'error', running: 'ara' }, S = /^(S\d+E)(\d+)$/, ns = t.episodes.map(e => S.exec(e.ep)), all = ns.length && ns.every(m => m && m[1] === ns[0][1]), have = new Map(t.episodes.map(e => [e.ep, e]));
  const cells = all ? Array.from({ length: +ns.at(-1)[2] - +ns[0][2] + 1 }, (_, i) => { const k = ns[0][1] + String(+ns[0][2] + i).padStart(ns[0][2].length, '0'); return have.get(k) ?? { ep: k, gap: true }; }) : t.episodes;
  const gaps = cells.filter(c => c.gap).map(c => c.ep.replace(/^S\d+/, '')), weak = weakest(t.episodes, e => e.vmaf?.p1), W = new Set(weak);
  const line = [['done', 'correctes', 'correcte'], ['low', 'per sota de l’objectiu'], ['bad', 'desalineats', 'desalineat'], ['failed', 'fallats', 'fallat'], ['running', 'en marxa'], ['pending', 'a mitges'], ['ahead', 'per començar']].filter(([k]) => n[k]).map(([k, w, one]) => `${num(n[k])} ${n[k] === 1 && one || w}`).join(', ');
  return h('section', h('h2', 'Episodis'), h('p.muted', `${line}.${gaps.length ? ` A la carpeta no hi ha ${gaps.length > 6 ? `${num(gaps.length)} episodis del mig` : gaps.join(', ')}.` : ''}`),
    t.episodes.some(e => e.vmaf?.p1 != null) ? h('p.muted.small.eps-key', 'A dalt la mitjana i a baix el pitjor 1 %, amb la barra de 85 a 100 i la marca al 95. ', weak.length ? [h('b', 'Contorn taronja'), ': els més fluixos.'] : null, t.episodes.some(e => e.cropsDone && !e.cropsSeen) ? ' Punt groc: hi ha crops per mirar.' : '') : null,
    h('div.eps', cells.map(e => e.gap ? h('span.gap', { title: `${e.ep}: no és a la carpeta` }, e.ep.replace(/^S0?1(?=E)/, '')) : h('a.' + e.state + (W.has(e) ? '.weak' : ''), { href: link(t.id, e.ep), title: `${e.ep}: ${e.vmaf ? `VMAF ${num(e.vmaf.hmean, 2)}, pitjor 1 % ${num(e.vmaf.p1, 1)}` : 'sense mesurar'}${e.cropsSeen ? ', crops mirats' : ''}` },
      e.ep.replace(/^S0?1(?=E)/, ''), h('small', under[e.state] ?? (e.vmaf ? num(e.vmaf.hmean, 1) : '–')), e.vmaf ? [h('i.range', { style: { '--a': Q(e.vmaf.p1), '--b': Q(e.vmaf.hmean), '--c': heat(e.vmaf.p1), '--d': heat(e.vmaf.hmean) } }), h('small.low', num(e.vmaf.p1, 1))] : null, e.cropsBad ? h('u.lost') : e.cropsDone && !e.cropsSeen ? h('u') : null))));
}

/** A series runs with one CRF: the same gate as a film, on the crops of its calibration. */
function resume({ title: t, detail: d, app, snap }) {
  const n = crfText(t.crf), i = d.crops.findIndex(c => c.ranking === `crops_samples_crf${t.crf}`), set = d.crops[i];
  if (t.cropsSeen) return h('div.actions', h('button.btn.main', { disabled: t.stopPending, onclick: goOn(t, app) }, verb(snap, 'Reprèn la sèrie', 'series')));
  if (!set) return h('p.note', `Per reprendre-la des d’aquí cal aprovar abans el CRF ${n}, i no hi ha crops de les mostres amb aquest CRF.`);
  return [h('p.note', `Per reprendre-la, mira i aprova abans els crops del CRF ${n}.`), h('div.actions', h('a.btn.main', { href: `#/crops/${E(t.id)}/${i}/0` }, `Mira els crops del CRF ${n}`))];
}

const cache = new Map();
function worstList(ctx, sky) {
  const key = `${sky}|${ctx.app.measured(sky)?.url}|${ctx.title.target}|${ctx.title.cropsDone}`, w = cache.get(key), S = ctx.snap.sky;
  if (!w || (w.failed != null && w.failed !== S.ready)) {              // a sky still being measured answers 404: ask again when it moves
    cache.set(key, { failed: S.ready, busy: true });
    get(`/sky/${id(sky)}/worst?n=12`).then(x => { cache.set(key, x); ctx.app.arrived(); }).catch(() => { cache.set(key, { failed: S.ready }); ctx.app.render(); });
    return h('p.muted', 'Buscant les escenes més fluixes.');
  }
  if (w.failed != null) return h('p.muted', w.busy ? 'Buscant les escenes més fluixes.' : S.ready < S.total ? 'Encara s’està llegint la mesura d’aquest encode.' : 'No s’han pogut llegir les escenes d’aquest encode.');
  const redo = () => h('button.btn', { 'data-k': 'retoc', disabled: ctx.snap.active.some(a => a.titleId === ctx.title.id), onclick: () => retoc(ctx, w, w.some(m => m.frame === ctx.frame) ? ctx.frame : null) }, 'Refés només uns trossos'), whole = !ctx.title.gone && ctx.detail && ctx.title.size != null;
  if (!w.length) return [h('p.muted', 'Cap escena no baixa de l’objectiu, deixant de banda el primer i l’últim segon.'), whole ? h('div.actions', redo()) : null];
  const fps = ctx.app.measured(sky)?.fps, set = f => ctx.detail?.crops.findIndex(c => f(c) && (!ctx.ep || c.dir.split('/').includes(ctx.ep.ep))) ?? -1, fin = set(isFinal), own = set(c => c.ranking === 'crops_moments'), items = ctx.detail?.crops[fin]?.items ?? [], mine = ctx.detail?.crops[own]?.items ?? [];
  const secs = m => (m.to - m.from + 1) / fps, near = m => m.cropMinute == null ? -1 : items.findIndex(c => c.minute === m.cropMinute), can = whole;
  /** The crop of this very frame if somebody asked for it, or the one the film's crops have close by. */
  const crop = m => { const i = mine.findIndex(c => c.frame === m.frame); if (i >= 0) return [own, i, mine[i]]; const j = near(m); return j >= 0 ? [fin, j, items[j]] : null; };
  const make = frames => go(ctx.title, 'crops', ctx.ep ? { frames, ep: ctx.ep.ep } : { frames }, ctx.app), none = w.filter(m => !crop(m)).map(m => m.frame), busy = ctx.snap.active.some(a => a.titleId === ctx.title.id);
  return [h('ol.moments', w.map((m, i) => {
    const on = ctx.frame === m.frame, c = crop(m), href = c ? `#/crops/${E(ctx.title.id)}/${c[0]}/${c[1]}` : null;
    return h('li', { 'aria-current': on ? 'true' : null }, h('button', { 'data-k': 'w' + m.frame, onclick: () => ctx.app.toFrame(sky, m.frame) },
      h('span.i', num(i + 1)), h('span', m.t == null ? num(m.frame) : clock(m.t)), h('span.v', { style: { color: heat(m.vmaf) } }, num(m.vmaf, 1)),
      h('span.muted', !fps ? `${num(m.len)} frames` : m.len === 1 ? 'un sol frame' : `${secs(m) >= 60 ? span(secs(m)) : num(secs(m), 1) + ' s'}, ${pct(m.low / m.len)} per sota de ${crfText(ctx.title.target ?? 95)}`)),
      href ? h('a.quiet.small', { href, 'aria-label': `Crop de l’escena ${i + 1}` }, 'Crop') : h('span'),
      on ? h('div.peek', href ? h('a', { href, 'aria-label': 'Obre la comparació' }, h('div', { style: { 'background-image': `url("${c[2].url}")` } }, h('span', 'Font'), h('span', 'Encode'))) : can ? h('button.btn', { disabled: busy, onclick: () => make([m.frame]) }, 'Fes el crop d’aquest moment') : h('p.muted.small', 'No hi ha cap crop d’aquest moment.'), m.t != null && playable(ctx) ? h('div.verbs', h('a.quiet', { href: watch(ctx, Math.max(0, m.t - 2)), 'data-k': 'mira' + m.frame }, 'Mira-ho en moviment')) : null) : null);
  })), can ? h('div.actions', redo(), none.length > 1 ? h('button.btn', { disabled: busy, onclick: () => make(none) }, none.length === w.length ? `Fes els crops de les ${num(none.length)} escenes` : `Fes els crops de les ${num(none.length)} que falten`) : null) : null];
}
/** Loaded worst scenes of an encode, or null: the sky lights the whole scene, not a single star. */
export const worstOf = sky => { for (const [k, v] of cache) if (k.startsWith(sky + '|') && Array.isArray(v)) return v; return null; };

/** When a step failed and an earlier one still waits for the person, that one goes first. */
const first = (t, step) => { const list = t.kind === 'series' ? SERIES : STEPS, at = list.findIndex(s => s[0] === t.step); return at >= 0 && at < list.findIndex(s => s[0] === step) ? `Abans, però, et toca el pas «${list[at][1]}».` : null; };
/** The way to the places where FFmpeg complained, once there is something to watch. */
const seeSpots = (ctx, spots = []) => {
  const can = spots.map(p => [p, p.ep ? ctx.title.episodes?.find(e => e.ep === p.ep) : null]).filter(([p, e]) => (!p.ep || e) && playable({ ...ctx, ep: e })).slice(0, 6);
  return can.length ? h('div.verbs', can.map(([p, e]) => h('a.quiet', { href: watch({ ...ctx, ep: e }, p.t), 'data-k': `spot${p.ep ?? ''}${p.t}` }, `Mira ${p.ep ? `${p.ep}, ` : ''}${clock(p.t)}`))) : null;
};
/** What went wrong or needs an eye, what to do about it, and its log. */
const told = (a, d, more, ways) => h('div.note.' + a.level, h('p', a.text), a.help || more ? h('p.muted', [a.help, more].filter(Boolean).join(' ')) : null, ways, a.logId && d?.logs.some(l => l.id === a.logId) ? h('button.quiet', { 'data-k': 'log' + a.logId, onclick: () => { const el = document.querySelector(`#sheet details[data-k="${a.logId}"]`); if (el) { el.open = true; el.scrollIntoView({ block: 'start' }); } } }, 'Obre’n el registre') : null);
/** The encode of this title failed and left chunks: launching it again goes on from them. */
const broke = (t, snap) => snap.alerts.some(a => a.titleId === t.id && a.kept);
function steps(ctx, folded) {
  const { title: t, snap, detail: d } = ctx, list = t.kind === 'series' ? SERIES : STEPS, at0 = t.step === 'decisions' && d && !analysisLog(d) ? 'source' : t.step === 'crf' && t.crf == null && d && !own(d) ? 'calibrate' : t.step, at = list.findIndex(s => s[0] === at0), busy = snap.active.some(a => a.titleId === t.id);
  return h('ol.steps', list.map(([k, name], i) => {
    const past = i < at || t.step === 'done', now = i === at && !past, bad = snap.alerts.some(a => a.titleId === t.id && a.level === 'bad' && a.step === k);
    return h('li.' + (past ? 'past' : now ? 'now' : 'next') + (bad ? '.bad' : ''), { 'aria-current': now ? 'step' : null }, h('span.mark', { 'aria-hidden': 'true' }), h('h3', name, bad ? h('span.fell', ' ha fallat') : past ? h('span.sr', ' fet') : null), past && !folded ? h('p.small.muted.left', result(k, ctx)) : null, k === 'encode' && !past && !now && (t.cut?.chunk || broke(t, snap)) ? h('p.small.muted.left', `${t.cut?.chunk ? `Començat i tallat al chunk ${num(t.cut.chunk)} de ${num(t.cut.chunks)}. ` : ''}El que ja és fet només val amb el CRF ${crfText(t.crf)}: per canviar-lo, abans has de reciclar a mà la carpeta chunks.`) : null, now && !folded && snap.active.some(a => a.titleId === t.id && a.stage === 'rehearse') ? h('p.small.muted.left', 'Abans, assaig de Dolby Vision: en marxa.') : null, now && !busy && !folded ? queuedLine(snap, t, ctx.app) ?? step(k, ctx) : null);
  }));
}
const LIGHT = ['source', 'crops'];
/** The longest job there is says first what it will take. */
function takes({ title: t, detail: d, snap }) {
  const c = cost(t, d, t.crf); if (!c || !(c.w || c.secs)) return null;
  const left = t.cut?.left ?? 1, room = snap.disk.free, w = c.w;
  // Besides the final file: the chunks still to make, the joined video and, with Dolby Vision, another copy of it (and two more for a while). They stay until a person takes them out.
  const dv = (d.config.job ?? d.config).dovi && !/^av1/.test(t.profile), need = w && w.video * left + (dv ? Math.max(4 * w.video, 3 * w.video + w.kept) : 2 * w.video + w.kept);
  return [h('dl.facts.takes', c.secs ? fact(t.cut ? 'Temps que falta' : broke(t, snap) ? 'Temps de tot l’encode' : 'Temps', `≈ ${about(c.secs * left)}`, snap.active.length ? 'sense cap altra feina' : `si comença ara, ${ends(snap.now, c.secs * left)}`) : null, w ? fact('Mida final', `${w.sign}\u00a0${size(w.all)}`, `${size(w.video)} de vídeo i ${size(w.kept)} de pistes copiades`) : null, need ? fact('Cal al disc', `≈\u00a0${size(need)}`, `${size(need - w.all)} de treball; ${size(room)} lliures`) : fact('Al disc', size(room), 'lliures ara')), w && doubt(d.weight) ? h('p.muted.small', doubt(d.weight)) : null, need > room ? h('p.note.warn', 'No hi cabrà: allibera espai abans de començar.') : null];
}
/** What is already known of the episodes, before deciding: the sky shows the same ones. */
function known(app) {
  const p = app.path?.turns, of = f => p.filter(f).map(t => t.ep), line = (k, eps, text) => eps.length ? h('li', { onpointerenter: () => app.point(eps), onpointerleave: () => app.point([]) }, h('i.' + k, { 'aria-hidden': 'true' }), h('span', h('b', `${ranges(eps)}: `), text)) : null;
  return p ? h('ul.keys', line('sample', of(t => t.kind === 'sample'), 'episodi de mostra.'), line('odd', of(t => t.odd), 'pistes diferents de les dels altres.'), line('gap', of(t => t.kind === 'gap'), 'no és a la carpeta.')) : null;
}
function step(k, ctx) { const other = line(ctx.snap) && k !== 'decisions' && !LIGHT.includes(k) && !(k === 'crf'); return h('div', body(k, ctx), other ? h('p.muted.small', { style: { 'margin-top': '8px' } }, 'Ara la màquina té feina. Aquesta començarà sola quan li toqui.') : null); }
function body(k, ctx) {
  const { title: t, detail: d, app } = ctx, all = t.kind === 'series', B = (text, action, o = {}, cls = '.btn.main') => h('button' + cls, { onclick: () => go(t, action, o, app) }, text.startsWith('Reprèn') && verb(ctx.snap, text, action, o) !== text ? `${text}, a la cua` : verb(ctx.snap, text, action, o)), acts = (...b) => h('div.actions', b);
  switch (k) {
    case 'source': return [h('p.muted', all ? 'Mira retall, entrellaçat i si falta cap tros a tots els episodis, i HDR, gra i defectes de l’episodi de mostra. No els modifica.' : 'Mira retall, entrellaçat, HDR, gra, defectes i si falta cap tros de la font. No la modifica.'), acts(B(all ? 'Analitza els episodis' : 'Analitza la font', 'analyze'), h('a.btn', { href: '#/decisions/' + E(t.id) }, 'Passa a les decisions'))];
    case 'decisions': return [h('p.muted', 'Perfil, retall i pistes. Són teves: Firmament proposa, però no decideix.'), known(app), acts(h('a.btn.main', { href: '#/decisions/' + E(t.id) }, 'Obre les decisions'), B('Torna a analitzar', 'analyze', {}, '.btn'))];
    case 'calibrate': return [h('p.muted', `Tria les mostres ${all ? 'dins de l’episodi de mostra' : 'de la font'}, les encoda amb diversos CRF i en mesura la qualitat.${all || /^av1/.test(t.profile) || t.crf != null ? '' : ' Si cap no arriba a l’objectiu, en prova de més baixos, fins al 18.'}${old(d)}`), acts(B('Calibra', 'calibrate'), h('a.btn', { href: '#/decisions/' + E(t.id) }, 'Revisa les decisions'))];
    case 'crf': return d ? crf(ctx) : null;
    case 'encode': return t.trim ? [ h('p.muted', 'Copia les parts que es queden i només encoda els frames del costat de cada tall. Després comprova les unions.'), acts(B(t.cut || broke(t, ctx.snap) ? 'Reprèn el tall' : 'Fes el tall', 'trim'))] : t.patch ? [ h('p.muted', 'Torna a encodar només els trossos triats i copia la resta. Després comprova les unions, mesura el que és nou i fa els crops.'), acts(B(t.cut || broke(t, ctx.snap) ? 'Reprèn el retoc' : 'Refés els trossos', 'patch'))] : all ? [takes(ctx), h('p.muted', 'Cada episodi s’encoda i es verifica, un darrere l’altre. Quan tots estan fets, es fan els crops.'), h('p.muted', 'Es pot aturar i reprendre. Quan comenci, les decisions i el CRF ja no es podran canviar. Fins llavors sí, però un altre perfil o retall demana tornar a calibrar.'), acts(B(`Encoda els ${num(t.expected)} episodis amb CRF ${crfText(t.crf)}`, 'series'), h('a.btn', { href: '#/decisions/' + E(t.id) }, 'Revisa les decisions'))] : [takes(ctx), h('p.muted', `${t.hdr4k ? 'És 4K HDR: es verifica l’alineament i es fan els crops, sense VMAF de tota la pel·lícula.' : 'Després de l’encode es verifica i es fan els crops, tot seguit.'}`), t.hdr4k && !t.cut && d?.config.dovi && !/^av1/.test(t.profile) ? h('p.muted', 'Abans, l’app assaja la Dolby Vision uns minuts, per no descobrir un problema al cap d’hores. No garanteix el final, que també es comprova.') : null, acts(B(t.cut || broke(t, ctx.snap) ? 'Reprèn l’encode' : `Encoda amb CRF ${crfText(t.crf)}`, 'encode'))];
    case 'verify': return [h('p.muted', 'Primer l’alineament. Sense això, el VMAF no vol dir res.'), acts(B('Verifica', 'verify'))];
    case 'crops': return t.cropsDone && d?.crops.some(isFinal) ? [t.cropsBad ? h('p.muted', 'Per refer-lo amb un CRF més baix, abans has de reciclar a mà els chunks i l’encode: Firmament no esborra res.') : null, acts(h('a.btn' + (t.cropsBad ? '' : '.main'), { href: `#/crops/${E(t.id)}/final/0` }, t.cropsBad ? 'Torna a mirar els crops' : 'Mira els crops finals'))] : [h('p.muted', 'Vint comparacions de la pel·lícula, on més difereixen font i encode.'), acts(B('Fes els crops', 'crops'))];
  }
}

const measuredOn = (t, cal) => { const n = new Set(cal.results.map(r => r.minute)).size, e = sampleOf(cal); return `Mesurat a ${t.kind === 'series' && e ? `l’${e}, l’episodi de mostra` : 'la font'}: ${num(n)} ${n === 1 ? 'mostra' : 'mostres'}${cal.scenes?.seconds === 60 ? ' d’un minut' : ''}. Les mides de tot són una estimació.`; };
const picked = new Map();                               // titleId -> crf the person is looking at
/** The proposal: the smallest that passes, below any CRF where the person saw loss. */
function choice(t, d, use, app) {
  const seen = d.crops.filter(c => c.bad && c.dir === 'crops' && !pairOf(c)).map(c => +/crf(\d+(?:\.\d+)?)/.exec(c.ranking)?.[1]).filter(Boolean), lost = seen.length ? Math.min(...seen) : Infinity, below = use.filter(p => p.crf < lost);
  const best = below.filter(p => p.full && p.worst >= (t.target ?? 95) && p.crf >= 18).sort((a, b) => a.size - b.size)[0];
  return { best, lost, below, sel: use.find(p => p.crf === (picked.get(t.id) ?? (t.cut || broke(t, app.snap) ? t.crf : null) ?? best?.crf)) ?? below[0] ?? use[0] };       // cut half way: the one that it had. None passes: the one that comes closest
}
/** The calibration drawn large, in the room the stars will take later. Null when there is nothing to choose. */
export function plate({ title: t, detail: d, app, w, h: high }) {
  if (t.step !== 'crf' || t.gone) return null; const cal = own(d), all = cal && points(cal), use = all?.filter(p => p.set === t.profile); if (!use?.length) return null;
  const { sel } = choice(t, d, use, app), sc = cal.scenes?.kbps ? cal.scenes : null, W = Math.round(w), pick = q => { if (use.includes(q)) { picked.set(t.id, q.crf); app.render(); } };
  return [h('h2', 'Qualitat segons la mida'), h('p.muted.small', measuredOn(t, cal)), calibration(all, { chosen: sel, whole: p => weight(d, p)?.all, onpick: pick, target: t.target ?? 95, W, H: Math.round(Math.max(260, high - (sc ? 218 : 28))) }), sc ? scenes(sc, W) : null];
}
/** A finished film that is judged by its comparisons and not by its stars: they take the room of the sky, as many as fit, the most different first. */
let hung = null;
export function gallery({ title: t, detail: d, w, h: high }) {
  const set = t.kind === 'film' && !t.gone ? d.crops.findIndex(c => c.items.length && isFinal(c)) : -1; if (set < 0) return null;
  const all = d.crops[set].items.map((x, n) => [x, n]).sort(([a], [b]) => b.m - a.m), cols = Math.max(2, Math.round(w / 230)), rows = Math.max(1, Math.floor((high - 70) / (w / cols * .5625 + 34))), some = all.slice(0, cols * rows), key = [t.id, set, cols, ...some.map(([x]) => x.url)].join('|'), when = x => x.minute == null ? null : `minut ${num(Math.floor(x.minute))}`;
  if (hung?.key === key) return hung;                                              // the same one: a new one at every reading would lose the focus
  return hung = Object.assign(h('div.hung', h('h2', 'Els crops finals'), h('p.muted.small', `${some.length < all.length ? `Els ${num(some.length)} que més difereixen, de ${num(all.length)}` : 'De més a menys diferència'}. Es veu l’encode; el percentatge és la diferència mitjana amb la font. Clica’n un per comparar-los.`),
    h('div.gallery', { style: { 'grid-template-columns': `repeat(${cols}, 1fr)` } }, some.map(([x, n]) => h('a', { href: `#/crops/${E(t.id)}/${set}/${n}`, 'aria-label': ['Crop ' + (n + 1), when(x), `diferència ${pct(x.m / 1023, 2)}`].filter(Boolean).join(', ') },
      h('span.pic', { style: { 'background-image': `url("${x.url}")` } }), h('span.small.muted', h('span', when(x)?.replace('m', 'M')), h('span', pct(x.m / 1023, 2))))))), { key });
}
function crf(ctx) {
  const { title: t, detail: d, app } = ctx, cal = own(d), target = t.target ?? 95;
  const again = (text, cls = '.main') => h('div.actions', h('button.btn' + cls, { onclick: () => go(t, 'calibrate', t.crf == null ? {} : { crfs: [18, 20, 22] }, app) }, verb(ctx.snap, text, 'calibrate')));
  if (!cal) return [h('p.muted', `Encara no hi ha cap mesura d’aquest calibratge.${old(d)}`), again('Calibra')];
  const all = points(cal), use = all.filter(p => p.set === t.profile);
  if (!use.length) return [h('p.muted', `Hi ha un calibratge, però no del perfil ${t.profile}.`), again(`Calibra el perfil ${t.profile}`)];
  const { best, sel, lost, below } = choice(t, d, use, app), n = crfText(sel.crf), lower = [use[0].crf - 1, use[0].crf - 2].filter(c => c >= 18);
  const set = d.crops.findIndex(c => c.dir === 'crops' && c.ranking === `crops_samples_crf${sel.crf}`); const pick = q => { picked.set(t.id, q.crf); app.render(); };
  const th = (x, i) => h('th' + (i ? '.n' : ''), { scope: 'col' }, x);
  const est = p => weight(d, p), kept = d.weight?.video ? d.weight.kept : 0, fails = v => v != null && v < target ? '.under' : '';
  return [
    lost < Infinity ? h('p.note', `Amb CRF ${crfText(lost)} hi has vist pèrdua: d’aquí en amunt ja no es proposa.`) : null,
    best ? null : lost < Infinity && !below.length ? [h('p.note.warn', 'No hi ha cap CRF més baix mesurat.'), h('div.actions', h('button.btn.main', { onclick: () => go(t, 'calibrate', { crfs: [lost - 1, lost - 2] }, app) }, verb(ctx.snap, `Mesura els CRF ${crfText(lost - 1)} i ${crfText(lost - 2)}`, 'calibrate')))] : lower.length ? [h('p.note.warn', `Cap CRF mesurat arriba a ${crfText(target)} a les mostres que decideixen. Encara se’n pot mesurar algun de més baix.`), h('div.actions', h('button.btn', { onclick: () => go(t, 'calibrate', { crfs: lower }, app) }, verb(ctx.snap, lower.length > 1 ? `Mesura els CRF ${crfText(lower[0])} i ${crfText(lower[1])}` : `Mesura el CRF ${crfText(lower[0])}`, 'calibrate')))]
      : h('p.note.warn', `Cap CRF de 18 o més arriba a ${crfText(target)} a les mostres que decideixen. Per sota de 18 sol pesar massa: mira els crops abans de decidir.`),
    h('div.inline-chart', calibration(all, { chosen: sel, W: Math.min(400, innerWidth - 90), whole: p => est(p)?.all, onpick: q => use.includes(q) && pick(q), target })),
    h('div.scroll-x', h('table.crf.choose', h('thead', h('tr', ['CRF', 'Mida estimada', 'Pitjor mostra', 'Pitjor 1\u00a0%', ...(use.some(p => p.dark != null) ? ['Fosca, no decideix'] : [])].map(th))),
      h('tbody', use.map(p => h('tr.pickable', { 'aria-selected': String(p === sel), onclick: () => pick(p) },
        h('td', h('button.pick', { 'data-k': 'crf' + p.crf, 'aria-label': `Tria CRF ${p.crf}` }, crfText(p.crf)), h('span.small.muted', p.crf >= lost ? ' amb pèrdua' : p === best ? ' proposat' : p.full ? '' : ' incomplet')),
        h('td.n', est(p) ? [`${est(p).sign}\u00a0${size(est(p).all)}`, h('small', `vídeo\u00a0${size(est(p).video)}`)] : [pct(p.size, 1), h('small', 'del vídeo')]), h('td.n' + fails(p.worst), num(p.worst, 1)), h('td.n', num(p.p1, 1)), use.some(p => p.dark != null) ? h('td.n.muted', p.dark == null ? '–' : num(p.dark, 1)) : null))))),
    kept || doubt(d.weight) ? h('p.muted.small', { style: { 'margin-top': '8px' } }, [kept ? `Cada mida ja inclou ${size(kept)} d’àudio i subtítols, que es copien sencers.` : null, doubt(d.weight)].filter(Boolean).join(' ')) : null,
    best ? h('p.muted.small', { style: { 'margin-top': '8px' } }, `Proposat: el fitxer més petit que arriba a ${crfText(target)}${best.worst - target < .5 ? `. Hi arriba just, per ${num(best.worst - target, 1)}${best === use[0] ? '' : `: si dubtes, tria el ${crfText(use[use.indexOf(best) - 1].crf)}`}` : ''}. Clica una altra fila per canviar-lo.`) : null,
    sel.dark != null && sel.dark < target ? h('p.note', `La mostra fosca es queda a ${num(sel.dark, 1)}. Si hi veus bandes o detall perdut, baixa el CRF. Si només és gra més suau que es nota aclarint la imatge, deixa’l.`) : null,
    d.darkGrids?.length ? h('details', { 'data-k': 'dark' }, h('summary', 'Comparació de la mostra fosca'), d.darkGrids.map(g => h('a', { href: g.url, target: '_blank', rel: 'noopener' }, h('img', { src: g.url, alt: `Minut ${g.minute}, ${g.mode}`, loading: 'lazy', style: { width: '100%', 'margin-top': '8px' } })))) : null,
    !sel.full ? [h('p.note.warn', `Al CRF ${n} li falten mostres per mesurar. Torna a calibrar abans d’aprovar-lo: el que ja està fet s’aprofita.`), again('Torna a calibrar')]
      : h('div.actions', set < 0 ? h('button.btn.main', { onclick: () => go(t, 'crops', { crf: sel.crf }, app) }, `Fes els crops del CRF ${n}`) : h('a.btn.main', { href: `#/crops/${E(t.id)}/${set}/0` }, `Mira els crops del CRF ${n}`), h('a.btn', { href: '#/decisions/' + E(t.id) }, 'Revisa les decisions')),
    sel.full ? h('p.muted.small', { style: { 'margin-top': '8px' } }, 'El CRF s’aprova al visor, quan has mirat els quatre crops que més difereixen.') : null,
    twoCrfs(ctx, use.filter(p => p.full), sel),
  ];
}
const pairs = new Map();                                // titleId -> the two CRFs that the person wants side by side
/** Two CRFs on the same pictures: only when asked, and only of what is already measured. */
function twoCrfs({ title: t, detail: d, app }, use, sel) {
  if (use.length < 2) return null;
  const crfs = use.map(p => p.crf).sort((a, b) => a - b), i = Math.max(0, crfs.indexOf(sel.crf)), kept = pairs.get(t.id)?.filter(c => crfs.includes(c));
  const [a, b] = kept?.length === 2 ? kept : i + 1 < crfs.length ? [crfs[i], crfs[i + 1]] : [crfs[i - 1], crfs[i]], set = pairSet(d, a, b), two = [a, b].sort((x, y) => x - y).map(crfText).join(' i ');
  const says = c => { const q = use.find(p => p.crf === c), w = weight(d, q); return `CRF ${crfText(c)}, ${w ? `${w.sign}\u00a0${size(w.all)}` : `${pct(q.size, 0)}`}`; };
  const pick = (mine, other, k, label) => h('select', { 'data-k': 'vs' + k, 'aria-label': label, onchange: e => { const c = +e.target.value; pairs.set(t.id, k ? [c === other ? mine : other, c] : [c, c === other ? mine : other]); app.render(); } }, crfs.map(c => h('option', { value: c, selected: c === mine }, says(c))));
  return h('section.twocrfs', h('h3', 'Dubtes entre dos CRF?'), h('p.muted.small', 'Posa’ls a la mateixa imatge, allà on cadascun hi perd més, i canvia de l’un a l’altre.'),
    h('div.which', pick(a, b, 0, 'Un CRF'), h('span.muted.small', 'amb'), pick(b, a, 1, 'L’altre CRF')),
      set < 0 ? h('button.btn', { 'data-k': 'versus', onclick: () => go(t, 'crops', { crfs: [a, b] }, app) }, `Compara els CRF ${two}`) : h('a.btn', { 'data-k': 'versus', href: `#/crops/${E(t.id)}/${set}/0` }, `Mira els CRF ${two}`));
}

function extras({ title: t, detail: d, ep }) {
  const out = [], cals = d.calibrations.filter(c => c.results?.length), mine = c => !ep || (c.dir ?? '').includes(ep.ep);
  const crops = d.crops.map((c, i) => [c, i]).filter(([c]) => c.items.length && mine(c) && (ep || !/episodes\//.test(c.dir)));
  const cropName = c => { const r = c.ranking, two = pairOf(c), m = /crf(\d+(?:\.\d+)?)/.exec(r); return two ? `CRF ${two.map(crfText).join(' i ')} a les mateixes imatges` : m ? `Mostres amb CRF ${crfText(m[1])}` : r === 'crops_moments' ? 'Moments triats' : 'Encode sencer'; };
  if (crops.length) out.push(h('h2', 'Crops'), h('ul.list', crops.map(([c, i]) => h('li', h('a.item', { href: `#/crops/${E(t.id)}/${i}/0` },
    h('span.name', cropName(c)), h('span.muted', `${num(c.items.length)} comparacions, diferència màxima ${pct(Math.max(...c.items.map(x => x.m)) / 1023, 2)}`))))));
  if (cals.length && (t.step !== 'crf' || !cals.some(c => c.dir === '.')) && !ep) out.push(h('h2', 'Calibratge'), cals.map(c => {
    const p = points(c), th = (x, i) => h('th' + (i > 1 ? '.n' : ''), { scope: 'col' }, x);
    return [calibration(p, { chosen: p.find(q => q.set === t.profile && q.crf === t.crf) }), h('details', { 'data-k': 'cal' + c.dir }, h('summary', 'Taula'), h('div.scroll-x', h('table', h('thead', h('tr', ['Perfil', 'CRF', 'Mida', 'Pitjor mostra', 'Pitjor 1 %', 'Fosca', 'SSIMULACRA2'].map(th))),
      h('tbody', p.map(q => h('tr', h('td', q.set), h('td', crfText(q.crf)), h('td.n', pct(q.size, 1)), h('td.n', num(q.worst, 2)), h('td.n', num(q.p1, 1)), h('td.n', q.dark == null ? '–' : num(q.dark, 2)), h('td.n', q.ssimu2 == null ? '–' : num(q.ssimu2, 1)))))))),
      c.scenes?.kbps ? scenes(c.scenes) : null];
  }));
  const logs = d.logs.filter(l => !ep || l.name.includes(ep.ep)).slice(0, 12);
  if (logs.length) out.push(h('h2', 'Registres'), h('ul.list', logs.map(l => h('li', h('details', { 'data-k': l.id, ontoggle: e => openLog(e.target, l) }, h('summary', logName(l, d.runs), h('span.muted.small', `  ${day(l.mtime)}`)))))));
  return out;
}
const logName = (l, runs) => { const r = runs.find(x => x.log === l.name); return r ? toolName(r.tool) + (r.running ? ', en marxa' : r.stopped ? ', aturat' : r.code ? `, error ${r.code}` : '') : l.name; };
function openLog(el, l) {
  if (!el.open || el.querySelector('pre')) return;
  const pre = h('pre.log', { tabindex: 0, 'aria-label': l.name }, 'Llegint.'); el.append(pre); let next = null;
  const pull = async () => {
    if (!el.isConnected || !el.open) return pre.remove();
    try {
      const r = await get(`/logs/${id(l.id)}${next == null ? '' : `?offset=${next}`}`), end = pre.scrollHeight - pre.scrollTop - pre.clientHeight < 30;
      if (next == null || r.reset) pre.textContent = r.text || 'Buit.'; else if (r.text) pre.append(r.text);
      if (end || next == null) pre.scrollTop = pre.scrollHeight;
      next = r.next;
    } catch (e) { if (next == null) pre.textContent = e.message; }          // what was read stays, and the next look goes on from there
    setTimeout(pull, 2000);
  };
  pull();
}
