// The tracks of a finished file: put them right, or bring in the ones another file has. The picture is never touched and the result is a new file.
import { h, num, pct, size, span, state, notice, ask, words, day } from '../ui.js';
import { get, post, id } from '../api.js';
import { nameOf, order, propose, readable, sourceList, trackTable, FLAGS, MEANS } from './nou.js';
import { fitter } from './quadra.js';
import { step } from './temps.js';

const E = encodeURIComponent, MARKS = ['default', 'forced', 'hi', 'commentary', 'original'];
const title = p => { const n = readable(p); return [n.title, n.ep].filter(Boolean).join(' '); };
const of = p => { const n = readable(p); return n.tags || p.split('/').pop(); };
const ms = v => `${v < 0 ? '−' : ''}${num(Math.abs(v))} ms`;
const far = s => { const x = Math.abs(s); return `${x >= 60 ? span(x) : `${num(x)} s`} ${s > 0 ? 'més' : 'menys'}`; };
const PLACE = { entrada: 'És a la carpeta entrada', sortida: 'És a la carpeta sortida', pc: 'El tens instal·lat en aquest PC', file: 'El porta' };
const some = (n, one, many) => `${num(n)} ${n === 1 ? one : many}`;

export async function pistes(route) {
  if (!route.id) return start();
  if (route.id === 'nou') return work(null, route.source);
  if (route.add === 'afegeix') return route.source ? add(route.id, route.source) : pick(route.id);
  return work(route.id);
}

async function start() {
  const [works, list] = await Promise.all([get('/tracks'), get('/tracks/sources')]), films = list.filter(x => /\.mkv$/i.test(x.name));
  return [h('h1', 'Pistes i àudio'), h('p.muted', 'Arregla els àudios i els subtítols d’un fitxer, o posa-hi els que té una altra versió. La imatge no es toca i sempre en surt un fitxer nou.'),
    works.length ? [h('h2', 'Les teves feines'), h('ul.list', works.map(w => h('li', h('a.item.src.job', { href: `#/pistes/${E(w.id)}`, title: w.base }, h('span.name', title(w.base), h('span.muted', ` ${of(w.base)}`)), state(w.running ? 'run' : w.made ? 'ok' : w.doubt ? 'warn' : 'idle', w.running ? 'En marxa' : w.made ? 'Fet' : w.doubt ? 'Has de decidir' : 'A mig fer'), h('span.small.plus', [w.files.length ? `+ ${words(w.files.map(f => title(f) === title(w.base) ? of(f) : title(f)))}` : 'Només les seves pistes']), h('span.muted.small.dated', day(w.mtime)), w.made ? h('span.muted.small.made', w.made) : null))))] : null,
    h('h2', 'Quin fitxer?'), h('p.muted', 'El que té la imatge que et vols quedar.'),
    films.length ? sourceList(films, x => `#/pistes/nou/${E(x.id)}`, '') : h('p', 'No hi ha cap MKV a entrada ni a sortida.'),
    h('p.small.muted', { style: { 'margin-top': '26px' } }, 'Les feines del taller d’àudio són ', h('a', { href: '#/audio' }, 'aquí'), '.')];
}

async function pick(wid) {
  const [d, list, works] = await Promise.all([get(`/tracks/${id(wid)}`), get('/tracks/sources'), get('/tracks')]), ours = new Set(works.map(w => w.made)), used = new Set([d.base, ...d.files].map(f => f.id)), left = list.filter(x => !used.has(x.id));
  const key = p => title(p).toLowerCase().replace(/[^\p{L}\p{N}]+/gu, ' ').trim(), same = left.filter(x => key(x.name) === key(d.base.file)), to = x => `#/pistes/${E(wid)}/afegeix/${E(x.id)}`;
  const has = await Promise.all(same.map(x => get(`/tracks/sources/${E(x.id)}/probe`).then(p => [...['audio', 'subtitles'].map(k => [k, words([...new Set(propose(p.tracks).filter(t => t.type === k).map(t => t.name || nameOf(t) || t.codec))])]).filter(e => e[1]).map(([k, l]) => h('span.small.has', h('span.muted', k === 'audio' ? 'Àudio: ' : 'Subtítols: '), l)), p.duration && d.base.duration ? h('span.small.has', h('span.muted', 'Durada: '), Math.abs(p.duration - d.base.duration) > 1 ? `${far(p.duration - d.base.duration)} que el teu` : 'igual que el teu') : null, p.fps && d.base.fps && Math.abs(p.fps - d.base.fps) > .01 ? h('span.small', state('warn', `Va a ${num(p.fps, 3)} fps i el teu a ${num(d.base.fps, 3)}: s’haurà de canviar la velocitat`)) : null], () => null)));
  const rows = same.map((x, i) => ({ x, has: has[i], ours: ours.has(x.name) })).sort((a, b) => a.ours - b.ours);
  return [h('h1', 'De quin altre fitxer?'), h('p.muted', 'Una altra versió de ', h('b', title(d.base.file)), ', o un subtítol o un àudio solt. Després tries quines pistes n’agafes.'),
    same.length ? [h('h2', 'Altres versions del mateix títol'), h('ul.list', rows.map(({ x, has, ours }) => h('li', h('a.item.src', { href: to(x), title: x.name }, h('span.name', of(x.name)), h('span.muted.small.made', x.name), has, h('span.muted.small', [size(x.size), ours ? 'fet aquí mateix' : null].filter(Boolean).join(', ')))))), ] : null,
    left.length > same.length ? same.length ? h('details.used', h('summary', `Qualsevol altre fitxer, o un subtítol o àudio solt (${num(left.length - same.length)})`), sourceList(left.filter(x => !same.includes(x)), to, '')) : sourceList(left, to, '') : same.length ? h('p.muted', 'Cap més.') : h('p', 'No hi ha cap altre fitxer a entrada ni a sortida.')];
}

// ---- rows: what the table edits ----
const rowsOf = tracks => tracks.map(({ bytes, rough, ...t }, n) => ({ ...t, tid: n, src: { file: t.file, tid: t.tid }, why: t.keep && t.language === 'und' ? 'Idioma sense identificar. Escolta-la i tria.' : null }));
/** Nothing is left out by itself: here the person came to change something in particular. */
const proposed = tracks => propose(tracks).map(t => t.keep ? t : { ...t, keep: true, why: 'És el mateix subtítol que el SRT. El pots treure.' });
const body = (rows, output) => ({ output, tracks: rows.map(t => ({ ...t.src, keep: t.keep, reencode: !!t.reencode, name: t.name, language: t.language, ...Object.fromEntries(MARKS.map(k => [k, !!t[k]])) })) });
/** The tracks of another file, among those there are: kept when nobody else says that in that language. */
function merge(rows, news) {
  const kind = t => [t.type, t.language, t.forced, t.hi, t.commentary].join(), have = new Set(rows.filter(t => t.keep).map(kind));
  for (const t of news) {
    t.keep = t.language !== 'und' && !t.commentary && !have.has(kind(t)); t.default = false; if (!t.keep) t.why = null; else have.add(kind(t));
    const after = rows.findIndex(o => o.type === t.type && order(o, t) > 0), last = rows.findLastIndex(o => o.type === t.type);
    rows.splice(after >= 0 ? after : last >= 0 ? last + 1 : t.type === 'audio' ? 0 : rows.length, 0, t);
  }
  const plays = rows.filter(t => t.type === 'audio' && t.keep && !t.commentary), old = plays.find(t => t.default), best = plays[0];
  if (best && best !== old && (!old || order(best, old) < 0)) {
    for (const t of rows) if (t.type === 'audio') t.default = t === best;
    const forced = rows.find(t => t.type === 'subtitles' && t.keep && t.forced && t.language === best.language);
    for (const t of rows) if (t.type === 'subtitles') t.default = t === forced;
  }
}
async function add(wid, source) {
  let d = await get(`/tracks/${id(wid)}`);
  if (d.base.id !== source && !d.files.some(f => f.id === source)) {
    d = await post(`/tracks/${id(wid)}/files`, { rev: d.rev, add: source });
    const all = rowsOf(d.tracks), rows = all.filter(t => t.src.file !== source);
    merge(rows, propose(all.filter(t => t.src.file === source).map(t => ({ ...t, type: t.type }))));
    await post(`/tracks/${id(wid)}/save`, { rev: d.rev, ...body(rows, d.output) });
  }
  location.replace(`#/pistes/${E(wid)}`); return [h('p.muted', 'Llegint.')];
}

// ---- one work ----
const HOW = { flac: 'S’ha de tallar per quadrar: passa a FLAC, sense pèrdua.', pcm: 'Es talla per quadrar, sense pèrdua.', frames: 'Es copia, amb silenci on la imatge té més metratge. No es recodifica.', sync: 'Es copia tal com és i només en canvia l’hora.' };

async function work(wid, source) {
  const el = h('div.pistes'); let d = null, rows, output, timer, chain = Promise.resolve(), at = location.hash, sending = 0, held = null, redo = false; const fits = new Map();
  const url = () => `/tracks/${id(wid)}`, fail = e => notice(e.message ?? String(e), 12000);
  const take = x => { d = x; rows = rowsOf(d.tracks); output = d.output; };
  if (wid) take(await get(url()));
  else {
    const [list, p] = await Promise.all([get('/tracks/sources'), get(`/tracks/sources/${id(source)}/probe`)]), s = list.find(x => x.id === source), base = s?.name.split('/').pop().replace(/\.[^.]+$/, '') ?? '';
    if (!s) return [h('h1', 'Pistes'), h('p.note.bad', 'Aquest fitxer ja no hi és.')];
    d = { base: { id: source, file: s.name, place: s.place, size: s.size, duration: p.duration, fps: p.fps }, files: [], tracks: [], reference: null }; output = base.replace(/(?<=\])(-\w+)?$|(?<!\])$/, (m, g) => `${/\]$/.test(base) || g ? '' : ' '}[pistes]${g ?? ''}`) + '.mkv';
    rows = rowsOf(proposed(p.tracks).map(t => ({ ...t, file: source })));
  }
  /** One thing at a time, in order. The first change of a new file makes its folder. */
  const send = fn => { sending++; bar(); chain = chain.then(fn).catch(async e => { fail(e); if (wid) await get(url()).then(take).then(draw, () => {}); }).finally(() => { sending--; bar(); }); return chain; };
  const keep = async () => {
    if (!wid) { const { id: made } = await post('/tracks', { sourceId: source }); wid = made; if (location.hash === at) history.replaceState(null, '', `#/pistes/${E(wid)}`); d.rev = (await get(url())).rev; }
    d = await post(`${url()}/save`, { rev: d.rev, ...body(rows, output.trim()) });
  };
  const changed = () => { clearTimeout(held); held = setTimeout(flush, 500); };
  const flush = () => { if (held == null) return chain; clearTimeout(held); held = null; return send(async () => { await keep(); for (const x of others.querySelectorAll('.letters')) x.replaceWith(letters(d.files.find(f => f.id === x.dataset.file))); extras(); bar(); }); };
  /** Something that makes the server answer with the whole work again. */
  const act = fn => { flush(); return send(async () => { if (!wid || !d.rev) await keep(); const x = await fn(); if (x) { take(x); draw(); } }); };

  const said = sync => {
    const off = sync?.offs?.map(x => x * 1000), many = off?.length > 1;
    return !sync?.ready ? null : sync.ms != null ? (sync.ms ? `L’has mogut ${step(sync.ms)}.${d.doubt ? ' No s’ha pogut comprovar.' : ''}` : 'Has dit que ja quadra.')
      : sync.measured ? `${sync.edited ? 'Ajustat al taller' : `Mesurat a ${some(sync.points, 'punt', 'punts')}`}. ${many ? off.length < 4 ? `Té un altre muntatge i s’ha mogut en ${num(off.length)} trossos: ${words(off.map(step))}.` : `Té un altre muntatge i va en ${num(off.length)} trossos, de ${ms(Math.min(...off))} a ${ms(Math.max(...off))}.` : Math.abs(off[0]) < 1 ? 'Ja va a temps.' : `S’ha mogut ${step(off[0])}.`}${sync.k !== 1 ? ' També canvia de velocitat.' : ''}` : sync.edited ? 'Ajustat a mà al taller.' : 'No s’ha trobat prou so en comú. Ajusta’l al taller o escriu quant s’ha de moure.';
  };
  /** The fonts of a loose ASS: the ones that the new file would lack, and where they can be taken from. It never stops anything. */
  const letters = f => {
    const box = h('div.letters', { 'data-file': f.id }), x = f.fonts; if (!x) return box;
    const look = fn => act(fn).then(() => others.querySelector(`.letters[data-file="${f.id}"] p`)?.focus({ preventScroll: true })), set = change => look(() => post(`${url()}/fonts`, { rev: d.rev, ...change })), can = x.missing.filter(m => m.found), n = x.missing.length;
    box.append(...(!x.read ? [h('p', state('idle', 'No s’ha pogut mirar quins tipus de lletra porten els fitxers. El fitxer nou es pot crear igualment.'))] : [h('p', { tabindex: -1 }, n ? state('warn', n === 1 ? 'Falta un tipus de lletra d’aquest subtítol.' : `Falten ${num(n)} tipus de lletra d’aquest subtítol.`) : state('ok', x.added.length ? 'Amb els que hi afegeixes, no hi falta cap tipus de lletra.' : 'Els tipus de lletra d’aquest subtítol ja hi són tots.')),
      n ? h('p.muted.small', 'Si no van dins del fitxer, el reproductor en pot posar uns altres i el text es veurà diferent.') : null,
      n || x.added.length ? h('ul', x.missing.map(m => h('li', h('div', h('b', m.font), h('span.muted.small', `${some(m.lines, 'línia', 'línies')}. `, m.found ? `${PLACE[m.found.place]}${m.found.file ? ` «${called(d.files.concat(d.base).find(y => y.id === m.found.file))}»` : ''}.` : 'No l’he trobat.')), m.found ? h('button.btn', { type: 'button', 'aria-label': `Afegeix ${m.font}`, onclick: () => set({ add: [m.font] }) }, 'Afegeix-lo') : null)),
        x.added.map(a => h('li', h('div', h('b', a.font), h('span.muted.small', `S’hi afegirà: ${words(a.files)}.`)), h('button.quiet', { type: 'button', 'aria-label': `Treu ${a.font}`, onclick: () => set({ remove: a.font }) }, 'Treu-lo')))) : null,
      can.length < n ? h('p.muted.small', `Per afegir ${n - can.length === 1 ? 'el que no he trobat' : 'els que no he trobat'}, copia’n el fitxer (.ttf o .otf) a la carpeta entrada, o afegeix aquí un vídeo que el porti.`) : null,
      n ? h('div.verbs', can.length > 1 ? h('button.btn', { type: 'button', onclick: () => set({ add: can.map(m => m.font) }) }, can.length === n ? 'Afegeix-los tots' : `Afegeix els ${num(can.length)} que he trobat`) : null, can.length < n ? h('button.quiet', { type: 'button', onclick: () => look(() => get(url())) }, 'Torna-ho a mirar') : null) : null]).filter(Boolean));
    return box;
  };
  const file = f => {
    const sync = f.sync, mine = rows.filter(t => t.src.file === f.id), its = mine.filter(t => t.type === 'audio'), ours = rows.filter(t => t.src.file === d.base.id && t.type === 'audio'), used = mine.some(t => t.keep);
    const reference = ours.find(t => t.src.tid === d.reference) ?? ours[0], twin = its.find(t => t.language === reference?.language && !t.commentary) ?? its[0], pickOne = (l, on, label) => h('select', { 'aria-label': label }, l.map(t => h('option', { value: t.src.tid, selected: t === on }, t.name || nameOf(t) || t.codec)));
    const a = its.length && ours.length ? pickOne(its, twin, 'Àudio de l’altre fitxer') : null, b = a && pickOne(ours, reference, 'Àudio del teu fitxer'), hand = h('input', { type: 'number', step: 1, value: sync?.ms ?? 0, 'aria-label': 'Mil·lisegons' });
    const how = said(sync);
    const go = a && (() => act(async () => { const x = await post(`${url()}/compare`, { rev: d.rev, file: f.id, tid: +a.value, ref: +b.value }); d.rev = x.rev; await post(`/audio/${id(x.compare)}/runs`, { requestId: crypto.randomUUID(), action: 'measure' }).catch(fail); location.hash = `#/audio/${E(x.compare)}`; })), compare = a && h('button.btn', { type: 'button', onclick: go }, sync?.ready ? 'Torna-ho a mesurar' : 'Fes que quadri'); fits.set(f.id, go);
    const byHand = [h('div.pairing', h('label', h('span', 'Mou-ho tants mil·lisegons'), hand), h('button.btn', { type: 'button', onclick: () => { if (!/^-?\d+$/.test(hand.value)) return fail('Escriu els mil·lisegons amb un número.'); act(() => post(`${url()}/files`, { rev: d.rev, file: f.id, ms: +hand.value })); } }, 'Mou-ho')), h('p.muted.small', 'Un número positiu fa que surti més tard. Amb 0 es deixa com està.')];
    const pair = a && h('div.pairing', h('label', h('span', 'Àudio d’aquest fitxer'), a), h('label', h('span', 'Àudio del teu'), b), sync?.ready || used ? compare : null);
    const fit = !a && fitter(url(), f.id, mine.filter(t => t.type === 'subtitles'), rows.filter(t => t.src.file === d.base.id && t.type === 'subtitles'), sync?.ms ?? null, ms => act(() => post(`${url()}/files`, { rev: d.rev, file: f.id, ms })));
    const why = h('p.muted', fit ? 'Compara’l amb un subtítol del teu vídeo i et proposo quant s’ha de moure.' : !a ? its.length ? 'El teu fitxer no té cap àudio per comparar-hi. Digues tu quant s’ha de moure.' : 'No porta cap àudio i no es pot mesurar sol. Digues tu quant s’ha de moure.' : 'Compara els sons dels dos fitxers i troba sol quant s’ha de moure, i on hi ha talls.');
    const ways = h('div.ways', !a ? [why, fit, fit ? h('details', h('summary', 'Escriu-ho a mà'), byHand) : byHand] : sync?.ready ? [pair, byHand] : [used ? null : [why, h('div.verbs', compare, drop(f))], h('details', h('summary', 'Tria què es compara o fes-ho a mà'), h('p.muted.small', 'El millor és el mateix idioma als dos; si no, serveixen la música i els efectes.'), pair, byHand), used ? h('div.verbs', drop(f)) : null]);
    return h('section.file', { 'data-file': f.id }, h('h3', called(f)), h('p.muted.small.path', f.file, f.duration && d.base.duration && Math.abs(f.duration - d.base.duration) > 1 ? `. Dura ${far(f.duration - d.base.duration)} que el teu.` : null),
      sync?.ready ? [h('p', state((sync.ms != null || sync.measured || sync.edited) && !d.doubt?.some(t => t.file === f.id) ? 'ok' : 'warn', how)), h('div.verbs', sync.audio ? h('a.quiet', { href: `#/audio/${E(sync.audio)}` }, 'Mira-ho i escolta-ho') : null), h('details', { open: sync.ms == null && !sync.measured && !sync.edited }, h('summary', 'Altres maneres de quadrar-ho'), ways), letters(f), h('div.verbs', drop(f))]
        : [h('p', state(used ? 'warn' : 'idle', sync?.audio ? ['Encara no s’ha acabat de comparar. ', h('a.quiet', { href: `#/audio/${E(sync.audio)}` }, 'Mira com va')] : 'Encara no quadra amb la teva imatge.')), ways, letters(f), a ? null : h('div.verbs', drop(f))]);
  };
  /** Another version of the same title is told by what it is, not by its title. */
  const called = f => title(f.file) === title(d.base.file) ? of(f.file) : title(f.file);
  const drop = f => h('button.quiet', { type: 'button', onclick: () => act(() => post(`${url()}/files`, { rev: d.rev, remove: f.id })) }, 'No facis servir aquest fitxer');

  const run = async accept => { await flush(); if (!d.rev) await send(keep); await send(async () => { await post(`${url()}/runs`, { requestId: crypto.randomUUID(), action: 'create', rev: d.rev, ...(accept ? { accept: true } : {}) }); await load(); }); };
  const missing = () => {
    const kept = rows.filter(t => t.keep), f = d.files.find(x => !x.sync?.ready && kept.some(t => t.src.file === x.id)), redo = kept.find(t => t.method === 'reencode' && !t.reencode);
    return kept.some(t => t.language === 'und') ? 'Falta triar l’idioma d’una pista.' : f ? `Abans ha de quadrar «${called(f)}». Ho tens a dalt.` : redo ? 'Falta decidir si es recodifica una pista.' : !output.trim() ? 'Falta el nom del fitxer.' : d.doubt && !d.made ? 'Primer decideix què fas amb l’avís de dalt.' : d.made ? 'Ja està fet. Si canvies alguna cosa, en pots fer un altre amb un altre nom.' : null;
  };
  const saves = h('div.savebar'), more = h('div'), others = h('div');
  const bar = () => {
    if (d.runId) return; const why = missing();
    saves.replaceChildren(h('button.btn.main', { type: 'button', disabled: !!why || sending > 0, onclick: () => run() }, 'Crea el fitxer nou'), h('p.small.muted', { role: 'status' }, sending ? 'Desant.' : why ?? ['Sortirà ', h('b.path', output), '. El teu fitxer es queda com està.']));
  };
  /** What happens to each track, in words. */
  const extras = () => {
    for (const t of rows) t.method = d.tracks.find(x => x.file === t.src.file && x.tid === t.src.tid)?.method;
    const kept = rows.filter(t => t.keep), own = kept.filter(t => t.src.file === d.base.id), out = rows.filter(t => !t.keep && t.src.file === d.base.id), guests = kept.filter(t => t.src.file !== d.base.id), subs = guests.filter(t => t.type === 'subtitles');
    const has = more.contains(document.activeElement) ? document.activeElement.dataset.k : null;
    more.replaceChildren(h('h2', 'Què passarà'), h('ul.will', h('li', `La imatge${own.length ? ` i ${own.length === 1 ? 'una pista del teu fitxer es copien' : `${num(own.length)} pistes del teu fitxer es copien`}` : ' es copia'} sense recodificar res.${own.length ? ' Els noms i les marques queden com els veus aquí.' : ''}`),
      out.length ? h('li', `No hi seran: ${words(out.map(t => t.was || nameOf(t) || t.codec))}.`) : null,
      guests.filter(t => t.type === 'audio').map(t => h('li', h('b', t.name || nameOf(t)), '. ', !t.method ? 'Encara s’ha de fer quadrar.' : t.method === 'reencode' ? ['Té pèrdua i s’ha de tallar o canviar de velocitat: caldria recodificar-la i perdria una mica de qualitat.', h('label.flag', h('input', { type: 'checkbox', checked: !!t.reencode, 'data-k': 're' + t.tid, onchange: e => { t.reencode = e.target.checked; changed(); bar(); } }), h('span', 'Accepto recodificar-la'))] : [HOW[t.method], t.method === 'flac' && /atmos/i.test(t.codec) ? ' Es perden els efectes Atmos.' : null])),
      subs.length ? h('li', `${subs.length === 1 ? 'El subtítol que ve d’un altre fitxer va amb ell' : `Els ${num(subs.length)} subtítols que venen d’altres fitxers van amb ells`}: es copi${subs.length === 1 ? 'a' : 'en'} i només en canvia l’hora.`) : null,
      fonts('added').length ? h('li', `S’hi ${fonts('added').length === 1 ? 'afegeix el tipus de lletra' : 'afegeixen els tipus de lletra'} `, h('b', words(fonts('added'))), '.') : null,
      fonts('missing').length ? h('li', state('warn', `No hi ${fonts('missing').length === 1 ? 'serà el tipus de lletra' : 'seran els tipus de lletra'} ${words(fonts('missing'))}.`)) : null),
      h('label.outname', h('span', 'Nom del fitxer nou, a sortida'), h('textarea', { rows: 1, 'data-k': 'out', onkeydown: e => { if (e.key === 'Enter') e.preventDefault(); }, oninput: e => { output = e.target.value.replace(/\s*\n\s*/g, ' '); bar(); if (output.trim()) changed(); } }, output)));
    if (has) more.querySelector(`[data-k="${has}"]`)?.focus({ preventScroll: true });
  };
  const fonts = k => [...new Set(d.files.flatMap(f => f.fonts?.[k].map(x => x.font) ?? []))];
  const doubts = () => d.doubt && !d.made ? h('div.note.warn', h('p', `No s’ha pogut comprovar que ${words(d.doubt.map(t => `«${t.name}»`))} quadri${d.doubt.length > 1 ? 'n' : ''} amb el teu fitxer, i encara no s’ha creat res. ${d.doubt.map(t => d.files.find(f => f.id === t.file)?.sync?.ms).filter(Boolean).slice(0, 1).map(x => `L’has mogut ${step(x)}. `).join('')}Pot ser que no hi hagi prou so en comú o que vagi fora de temps.`),
    h('div.verbs', [...new Set(d.doubt.map(t => t.file))].map(k => d.files.find(f => f.id === k)).filter(f => f?.sync?.audio).map(f => h('a.btn.main', { href: `#/audio/${E(f.sync.audio)}` }, 'Escolta-ho')), d.doubt.some(t => !d.files.find(f => f.id === t.file)?.sync?.audio) ? h('button.btn.main', { type: 'button', onclick: () => seek(d.doubt[0].file) }, 'Canvia com quadra') : null,
      h('button.quiet', { type: 'button', onclick: async () => { if (await ask('El crees igualment?', 'Fes-ho només si ho has escoltat i va a temps. Sempre pots mirar el resultat i tornar-hi.', 'Crea’l')) run(true); } }, 'Crea’l sense comprovar-ho'))) : null;
  /** What comes first when a file is not in time yet: nothing can be made before that. */
  const lost = () => {
    const f = d.files.find(x => !x.sync?.ready && rows.some(t => t.keep && t.src.file === x.id)); if (!f) return null; const go = fits.get(f.id);
    return f.sync?.audio ? h('div.note', h('p', `S’està mirant com quadra «${called(f)}».`), h('div.verbs', h('a.go', { href: `#/audio/${E(f.sync.audio)}` }, 'Mira com va')))
      : h('div.note.warn', h('p', `«${called(f)}» encara no va a l’hora amb la teva imatge. `, go ? 'Firmament compara els sons dels dos fitxers i troba quant s’ha de moure.' : 'Digues quant s’ha de moure.'), h('div.verbs', h('button.btn.main', { type: 'button', onclick: go ?? (() => seek(f.id)) }, go ? 'Fes que quadri' : 'Digues-ho')));
  };
  const seek = k => { const x = others.querySelector(`[data-file="${k}"]`), more = x.querySelector('details'); if (more) more.open = true; x.scrollIntoView({ block: 'center' }); x.querySelector('.ways button, .ways input')?.focus({ preventScroll: true }); };
  const draw = () => {
    const head = [h('h1', title(d.base.file)), h('p.muted.small.path', d.made ? 'Fet a partir de ' : null, d.base.file)];
    if (d.runId) return el.replaceChildren(...head, h('div.live', h('p.big', d.pct != null ? pct(d.pct) : 'En marxa'), h('div.track', h('i', h('b', { style: { width: (d.pct ?? 0) * 100 + '%' } }))), h('p', d.stage ?? 'Començant'), h('p.muted.small', 'Pots tancar aquesta pàgina: la feina continua.')));
    for (const t of rows) t.from = t.src.file === d.base.id ? null : called(d.files.find(f => f.id === t.src.file));
    const table = trackTable(rows, () => { extras(); bar(); changed(); });
    others.replaceChildren(...d.files.map(file)); extras(); bar();
    const form = [h('h2', 'Com vols les pistes'), h('p.muted', wid ? 'Els canvis es desen sols.' : 'Noms, marques i ordre proposats segons el teu estàndard. Repassa-ho.'), rows.length ? [table, h('details.means', h('summary', 'Què vol dir cada marca'), h('dl', Object.entries(MEANS).map(([k, t]) => [h('dt', Object.values(FLAGS).flat().find(f => f[0] === k)[1]), h('dd', t)])))] : h('p.note', 'Aquest fitxer només té imatge.'),
      h('h2', 'D’altres fitxers'), d.files.length ? others : h('p.muted', 'Si una altra versió té un àudio o uns subtítols millors, els pots posar aquí.'),
      h('div.actions', h('button.btn', { type: 'button', onclick: () => act(async () => { location.hash = `#/pistes/${E(wid)}/afegeix`; }) }, 'Afegeix pistes d’un altre fitxer')), more, saves];
    el.replaceChildren(...[head, d.made ? [h('div.verdict.publish', state('ok', 'Fet'), h('p.path', d.made), h('p.muted', `És a sortida. La imatge i les pistes copiades són idèntiques a les del teu fitxer${d.checked?.length ? d.checked.every(c => c.ok) ? ', i l’àudio nou quadra' : ', i has acceptat àudio que no s’ha pogut comprovar' : ''}.`)),
      h('h2', 'Què hi ha'), h('ul.gets', rows.filter(t => t.keep).map(t => h('li', h('span', t.name || nameOf(t) || t.codec, t.from ? [' ', h('span.from', t.from)] : null), h('span.muted.small', [t.type === 'audio' ? 'Àudio' : 'Subtítols', t.default ? 'per defecte' : null, t.original ? 'original' : null, t.forced ? 'forçats' : null, t.hi ? 'SDH' : null].filter(Boolean).join(', '))))),
      d.files.filter(f => rows.some(t => t.keep && t.src.file === f.id)).map(f => h('p.muted', h('span.from', called(f)), ` ${said(f.sync)}`)), fonts('missing').length ? h('p.muted', `Tipus de lletra que no porta: ${words(fonts('missing'))}.`) : null, rows.some(t => !t.keep) ? h('p.muted', `No hi són: ${words(rows.filter(t => !t.keep).map(t => t.name || t.was || nameOf(t)))}.`) : null,
      h('div.actions', h('a.btn', { href: '#/pistes' }, 'Fes una altra feina')),
      h('details.re', { open: redo, ontoggle: e => { redo = e.target.open; } }, h('summary', 'Canvia alguna cosa i fes-ne un altre'), form)] : [doubts() ?? lost() ?? (d.error ? h('p.note.bad', d.error) : null), form]].flat(9).filter(Boolean));
  };
  /** The next look. One that fails, whoever asked for it, is tried again. */
  const later = ms => { clearTimeout(timer); timer = setTimeout(() => el.isConnected && load().catch(() => {}), ms); };
  const load = () => look().catch(e => { later(4000); throw e; });
  const look = async () => {
    clearTimeout(timer); take(await get(url())); draw();                  // a short run may be over by now
    if (d.runId) later(1000);
  };
  draw(); if (d.runId) later(500);
  return [el, Object.assign(h('span', { hidden: true }), { leave: flush })];
}
