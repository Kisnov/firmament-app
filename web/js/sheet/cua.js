// What moves by itself: the queue of heavy runs, and the two NAS folders.
import { h, num, pct, size, span, day, state, ask, notice, VERDICT } from '../ui.js';
import { post, run, id } from '../api.js';
import { toolName } from './live.js';
import { readable } from './nou.js';

const E = encodeURIComponent, link = t => '#/t/' + E(t), crfText = c => String(c).replace('.', ',');
const LINE = { calibrate: 'Posa el calibratge a la cua', encode: 'Posa l’encode a la cua', verify: 'Posa la verificació a la cua', series: 'Posa la sèrie a la cua', crops: 'Posa els crops a la cua', patch: 'Posa el retoc a la cua', trim: 'Posa el tall a la cua' };
/** What came from the NAS, named as a person would: a file loses its technical tags, a folder is what it is. */
const called = n => /\.mkv$/i.test(n) ? readable(n).title : n;
const light = (action, options) => action === 'analyze' || action === 'elsewhere' || (action === 'crops' && !options?.missing);
const waiting = s => s.queue.items.filter(i => i.state === 'waiting');
/** Is there a line to stand in? Something runs, or others came first. */
export const line = s => s.active.length > 0 || (!s.queue.paused && waiting(s).length > 0);
/** What a button says: the plain verb, or that the work will wait its turn. */
export const verb = (s, text, action, options) => light(action, options) || !line(s) ? text : LINE[action];
/** The keyboard stays where it was: on the button that took this one's place, or on `next` when there is none. */
export const act = (fn, done, app, next) => async e => {
  const b = e?.currentTarget, had = b && document.activeElement === b, to = next ?? (b?.dataset.k ? `[data-k="${CSS.escape(b.dataset.k)}"]` : null); if (b) b.disabled = true;
  try { await fn(); if (done) notice(done); await app.refresh(); } catch (x) { notice(x.message, 12000); if (b) b.disabled = false; }
  if (had) (b.isConnected && !b.disabled ? b : to && document.querySelector(`#sheet :is(${to})`))?.focus({ preventScroll: true });
};
const going = new Set();
/** Starts a run now, or puts it in the queue when the machine is taken. A second click meanwhile is the same one. */
export const go = async (t, action, options, app) => {
  const key = t.id + action; if (going.has(key)) return; going.add(key);
  const wait = !light(action, options) && line(app.snap);
  try { await act(() => wait ? post(`/titles/${id(t.id)}/queue`, { requestId: crypto.randomUUID(), action, options }) : run(t.id, action, options), `${toolName(action)}: ${wait ? 'a la cua.' : 'en marxa.'}`, app)(); } finally { going.delete(key); }
};

// ---- queue ----
const what = (i, t) => ({ calibrate: i.options.crfs ? `Calibratge ${i.options.crfs.length > 1 ? 'dels' : 'del'} CRF ${i.options.crfs.map(crfText).join(', ').replace(/, ([^,]+)$/, ' i $1')}` : 'Calibratge', encode: `Encode${t?.crf != null ? ` amb CRF ${crfText(t.crf)}` : ''}${i.work ? ` (${span(i.work)})` : ''}, verificació i crops`, series: `La sèrie${t?.crf != null ? ` amb CRF ${crfText(t.crf)}` : ''}`, verify: 'Verificació', patch: 'Retoc, verificació i crops', trim: 'Tall i comprovació de les unions', crops: 'Crops dels episodis que falten' })[i.action] ?? toolName(i.action);
export const queued = (s, t) => { const n = waiting(s).findIndex(i => i.titleId === t.id); return n < 0 ? null : { n, item: waiting(s)[n] }; };
/** Its place in the line, as it is said under its name in the sky. */
export const turnOf = (s, t) => { const q = queued(s, t); return q && `${q.n + 1}${['r', 'n', 'r', 't'][q.n] ?? 'è'} de la cua`; };
/** Out of the line, and back to the same place for whoever did not mean it. */
const remove = (i, app) => e => { const w = waiting(app.snap), at = w.findIndex(x => x.id === i.id), by = w[at + 1] ?? w[at - 1]; return act(async () => {
  const n = waiting(app.snap).findIndex(x => x.id === i.id), back = crypto.randomUUID(); await post(`/queue/${id(i.id)}/remove`);
  notice(`${i.name} ja no és a la cua.`, 12000, ['Desfés', act(async () => { await post(`/titles/${id(i.titleId)}/queue`, { requestId: back, action: i.action, options: i.options }); await post(`/queue/${id(back)}/move`, { to: n }).catch(() => {}); notice(null); }, null, app)]);
}, null, app, by ? `[data-k="rm${by.id}"]` : '.queue summary')(e); };
export function queuedLine(s, t, app) {
  const q = queued(s, t); if (!q) return null;
  return h('div', h('p', state('idle', `${what(q.item, t)}: ${s.queue.paused ? 'a la cua, que està en pausa.' : q.n ? `a la cua, amb ${num(q.n)} al davant.` : 'és el següent de la cua.'}`)), t.step === 'crf' ? h('p.muted.small.under', 'Podràs triar el CRF quan s’acabi.') : null,
    h('div.actions', h('a.btn', { href: '#/' }, 'Mira la cua'), h('button.btn', { onclick: remove(q.item, app) }, 'Treu-lo de la cua')));
}
const ICON = { done: 'ok', failed: 'bad', stopped: 'warn', over: 'idle' };
function ended(i, t) {
  const end = i.state === 'failed' ? (i.reason ? `no ha començat. ${i.reason}` : 'ha fallat.') : i.state === 'stopped' ? 'aturat a mà.' : i.state === 'over' ? i.reason ?? 'ja no corre. Mira com ha quedat.' : 'fet.';
  const v = i.state === 'done' && i.action === 'encode' && t?.verdict && t.verdict.state !== 'pending' ? ` ${VERDICT[t.verdict.state][1]}.` : '';
  return h('li', state(ICON[i.state], [h('a', { href: link(i.titleId) }, i.name), `. ${toolName(i.action)}: ${end}${v} `, h('span.muted.small', day(i.ended))]));
}
export function queueList(s, app) {
  const T = new Map(s.titles.map(t => [t.id, t])), wait = waiting(s), past = s.queue.items.filter(i => !['waiting', 'running'].includes(i.state)).reverse().filter((i, n, all) => all.findIndex(x => x.titleId === i.titleId && x.action === i.action) === n), bad = past.filter(i => i.state === 'failed').length; if (!wait.length && !past.length) return null;
  const up = i => h('button.quiet.small', { 'data-k': 'up' + i.id, 'aria-label': `Passa ${i.name} al davant de tot`, onclick: act(() => post(`/queue/${id(i.id)}/move`, { to: 0 }), null, app, `[data-k="rm${i.id}"]`) }, 'Al davant');
  const pause = on => act(() => post('/queue/pause', { paused: on }), on ? 'La cua no engegarà res més. El que està en marxa continua.' : 'La cua continua.', app);
  return h('section.queue', h('div.row-between', h('h2', 'Cua'), wait.length && !s.queue.paused ? h('button.quiet', { 'data-k': 'pause', onclick: pause(true) }, 'Posa-la en pausa') : null),
    s.queue.paused && wait.length ? h('div.note.warn', h('p', 'En pausa: no començarà res fins que la reprenguis.'), h('div.actions', h('button.btn.main', { 'data-k': 'pause', onclick: pause(false) }, 'Reprèn la cua'))) : null,
    s.queue.why && !s.active.length && !s.queue.paused ? h('p.muted', `Encara no pot començar. ${s.queue.why}`) : null,
    wait.length ? h('ol', wait.map((i, n) => h('li', h('span.i', num(n + 1)), h('div', h('a.name', { href: link(i.titleId) }, i.name), h('p.muted.small', what(i, T.get(i.titleId)))), h('div.ops', n ? up(i) : null, h('button.quiet.small', { 'data-k': 'rm' + i.id, 'aria-label': `Treu ${i.name} de la cua`, onclick: remove(i, app) }, 'Treu'))))) : null,
    past.length ? h('details', { 'data-k': 'past', open: bad > 0 }, h('summary', `${num(past.length)} ${past.length === 1 ? 'acabada' : 'acabades'}${bad ? `, ${num(bad)} amb error` : ''}`), h('ul.past', past.map(i => ended(i, T.get(i.titleId)))), h('button.quiet.small', { onclick: act(() => post('/queue/clear'), null, app) }, 'Neteja la llista')) : null);
}

// ---- NAS ----
const STATE = {
  off: ['idle', 'Encara no hi ha cap carpeta triada.'], checking: ['idle', 'Buscant la carpeta.'], ok: ['ok', 'Connectat.'],
  away: ['warn', 'El NAS no respon.'], folders: ['warn', 'Hi ha la carpeta, però a dins no hi trobo «per-fer» i «fets».'],
};
/** How the connection is, and what a person can do about it. */
const status = (s, app) => { const n = s.nas; return n.state !== 'away' ? h('p', state(...STATE[n.state])) : h('div.note.warn', h('p', `El NAS no respon${n.seen ? ` (última resposta: ${day(n.seen)})` : ''}. Mira que estigui engegat i a la xarxa. Hi torno a provar cada mig minut, i les còpies seguiran des d’on s’han quedat.`), h('div.actions', h('button.btn', { 'data-k': 'now', onclick: again(s, app) }, 'Prova-ho ara'))); };
const again = (s, app) => act(() => post('/nas', { share: s.nas.share }), 'Ho torno a provar.', app);
function copying(c, s) {
  const left = c.rate ? (c.total - c.done) / c.rate : null, p = c.total ? c.done / c.total : 0;
  const still = c === s.nas.held, check = c.phase === 'check';
  return h('div.copy' + (still ? '.still' : ''), h('p.row-between', { title: c.name }, h('b', called(c.name)), h('span', pct(p))), h('div.track', { role: 'progressbar', 'aria-label': 'Còpia', 'aria-valuemin': 0, 'aria-valuemax': 100, 'aria-valuenow': Math.round(p * 100) }, h('i', h('b', { style: { width: p * 100 + '%' } }))),
    h('p.row-between.muted.small', h('span', still ? `${size(c.done)} de ${size(c.total)}, aturada fins que el NAS respongui` : check ? 'Comprovant que la còpia és igual' : `${c.what === 'in' ? 'Del NAS' : 'Cap al NAS'}: ${size(c.done)} de ${size(c.total)}${c.rate ? `, a ${size(c.rate)}/s` : ''}`), !still && !check && left != null ? h('span', `Queden ${span(left)}`) : null));
}
const ROW = { settling: 'Espero uns minuts per estar segur que ja és sencer.', next: 'A punt per copiar.' };
function drops(s, app) {
  const n = s.nas, rows = n.rows.filter(r => !(n.copy?.what === 'in' && n.copy.name === r.name));
  return rows.length ? h('ul.drops', rows.map(r => h('li', h('p.name.cut', { title: r.name }, called(r.name)), h('p.muted.small', `Perfil ${r.profile}, ${r.series ? `${num(r.count)} fitxers, ` : ''}${size(r.size)}`), h('p.small', state(r.state === 'problem' ? 'bad' : r.state === 'room' ? 'warn' : 'idle', r.reason ?? ROW[r.state])), r.state === 'problem' ? h('button.quiet.small', { 'data-k': 'again' + r.name, onclick: again(s, app) }, 'Torna-ho a provar') : null))) : null;
}
const pauseCopies = (on, app) => act(() => post('/nas', { paused: on }), on ? 'Còpies en pausa.' : 'Les còpies continuen.', app);
/** In Ara: only when there is something to say. */
export function nasBlock(s, app) {
  const n = s.nas, list = drops(s, app), trouble = ['away', 'folders'].includes(n.state), c = n.copy ?? n.held; if (n.state === 'off' || (!c && !list && !trouble && !n.paused)) return null;
  return h('section.nas', h('div.row-between', h('h2', 'NAS'), h('a.quiet', { href: '#/nas' }, 'Carpeta del NAS')),
    trouble ? status(s, app) : null, n.paused ? h('div.note.warn', h('p', 'Les còpies estan en pausa.'), h('div.actions', h('button.btn', { onclick: pauseCopies(false, app) }, 'Reprèn les còpies'))) : null,
    c ? copying(c, s) : null, list);
}
/** What arrived and has no title yet, as something that waits for a person. */
export const arrivals = s => s.nas.arrived.map(a => ({
  t: { id: a.sourceId, name: called(a.name), mtime: a.at }, kind: 'turn', key: 'nas' + a.sourceId, verb: a.count > 1 ? 'Prepara la sèrie' : 'Prepara’l', href: (a.count > 1 ? '#/serie/' : '#/nou/') + E(a.sourceId),
  text: a.count > 1 ? `Ha arribat del NAS: ${num(a.count)} fitxers, ${size(a.size)}. Falta preparar la sèrie.` : `Ha arribat del NAS, ${size(a.size)}. Falta crear-ne el títol.`,
}));
/** In a title: whether it is on the NAS, on its way, or can be sent. */
export function nasOf(t, s, app) {
  const v = t.verdict?.state, n = t.nas, share = s.nas.state !== 'off', c = s.nas.copy, send = accept => act(() => post(`/titles/${id(t.id)}/send`, accept ? { accept } : {}), 'Sortirà cap al NAS.', app);
  if (t.gone && !n) return null;
  const force = async e => { if (await ask('El portes al NAS igualment?', `${n?.reason ? `L’avís diu: «${n.reason}» ` : v === 'review' ? `El veredicte encara és «Revisar». ` : ''}Des d’allà el poden agafar altres programes.`, 'Porta’l al NAS')) send(true)(e); };
  const body = n?.state === 'done' ? h('p', state('ok', `És al NAS des del ${day(n.at)}.`)) : n?.state === 'copying' && c?.what === 'out' && c.name === t.name ? copying(c, s)
    : n && n.state !== 'failed' ? h('div', h('p', state('idle', s.nas.paused ? 'Sortirà cap al NAS quan reprenguis les còpies.' : s.nas.state === 'away' ? 'Sortirà cap al NAS quan torni a respondre.' : 'Sortirà cap al NAS de seguida.')),
      s.nas.paused || s.nas.state !== 'away' ? null : h('p.muted.small.under', `${s.nas.seen ? `Última resposta: ${day(s.nas.seen)}. ` : ''}Hi torno a provar cada mig minut.`),
      h('div.actions', s.nas.paused ? h('button.btn', { onclick: pauseCopies(false, app) }, 'Reprèn les còpies') : s.nas.state === 'away' ? h('button.btn', { onclick: again(s, app) }, 'Prova\u2011ho ara') : null, h('a.btn', { href: '#/nas' }, 'Carpeta del NAS')))
    : !share || t.gone || !['publish', 'review'].includes(v) ? null
    : n ? h('div.note.bad', h('p', state('bad', [`No ha sortit cap al NAS. ${n.reason}`, n.warned ? ' Corregeix-ho al fitxer, amb MKVToolNix, i torna\u2011ho a provar. O porta’l tal com està.' : ''])), h('div.actions', v === 'publish' || n.accept ? h('button.btn', { onclick: send(n.accept) }, 'Torna-ho a provar') : null, n.warned || (v === 'review' && !n.accept) ? h('button.btn', { onclick: force }, 'Porta’l al NAS igualment') : null))
    : h('div.actions', v === 'publish' ? h('button.btn', { onclick: send(false) }, 'Porta’l al NAS') : h('button.quiet', { onclick: force }, 'Porta’l al NAS igualment'));
  return body && h('section.nas.one', body);
}
export function nas(app) {
  const s0 = app.snap, field = h('input', { type: 'text', value: s0.nas.share ?? '', placeholder: s0.health.root.startsWith('/') ? '/mnt/nas/encodes' : '\\\\NAS\\data\\encodes', spellcheck: false, autocomplete: 'off', oninput: () => mark() }), conn = h('div'), now = h('div'), save = h('button.btn', { type: 'submit' }, 'Desa la carpeta');
  const dirty = () => field.value.trim() !== (app.snap.nas.share ?? ''), mark = () => { save.disabled = !dirty(); save.classList.toggle('main', dirty()); };
  const put = (body, done = 'Desat.') => act(async () => { const r = await post('/nas', body); if ('share' in body) field.value = r.share ?? ''; }, done, app);
  const leave = async e => { const b = e.currentTarget; if (await ask('Deixes d’usar el NAS?', 'No es copiarà res més, ni cap aquí ni cap allà. El que ja hi ha als dos llocs es queda on és.', 'Deixa d’usar-lo')) put({ share: null })({ currentTarget: b }); };
  const update = s => {
    const n = s.nas, c = n.copy ?? n.held, list = drops(s, app); mark(); conn.replaceChildren(status(s, app));
    now.replaceChildren(...(!n.share ? [] : [h('div.row-between', h('h2', 'Còpies'), n.paused ? null : h('button.quiet', { 'data-k': 'pause', onclick: pauseCopies(true, app) }, 'Posa-les en pausa')),
      n.paused ? h('div.note.warn', h('p', 'Les còpies estan en pausa.'), h('div.actions', h('button.btn.main', { 'data-k': 'pause', onclick: pauseCopies(false, app) }, 'Reprèn les còpies'))) : null,
      c ? copying(c, s) : null, list, !c && !list ? h('p.muted', n.state === 'ok' ? 'No n’hi ha cap de pendent.' : 'Res a mitges.') : null].filter(Boolean)));
  };
  update(s0);
  const dir = (path, title, ...text) => h('li', h('code', path), h('div', h('b', title), text.map(t => h('p.muted', t))));
  return [h('h1', 'Carpeta del NAS'), h('p.muted', 'Hi deixes el que vols encodar i hi trobes el que ja es pot publicar.'),
    h('form.one-field', { onsubmit: e => { e.preventDefault(); put({ share: field.value.trim() || null })(); } }, h('label', h('span', 'Camí de la carpeta que té a dins «per-fer» i «fets»'), field), save), conn, now,
    h('h2', 'Com funciona'), h('ul.dirs',
      dir('per-fer\\film', 'Una pel·lícula per encodar', 'Deixa-hi el MKV. Quan ja és sencer es copia a la carpeta entrada d’aquest ordinador, i surt a «Et toca a tu».', 'La carpeta diu el perfil que es proposarà: film, anim2d o anim3d. Els altres es trien a les decisions.'),
      dir('per-fer\\anim2d\\Sèrie', 'Una sèrie per encodar', 'Una carpeta amb els episodis. Quan és sencera es copia, i surt a «Et toca a tu» per preparar-la.'),
      dir('fets\\movies', 'Les pel·lícules acabades', 'Hi van automàticament les que han entrat per aquí, quan el veredicte és «Publicable» i les pistes són les que vas decidir. Les altres, si ho demanes des de la seva pàgina.'),
      dir('fets\\tv', 'Les sèries acabades', 'Quan ho demanes des de la pàgina de la sèrie.')),
    h('p.muted', 'Al NAS no s’hi esborra, mou ni sobreescriu cap fitxer teu. El que surt es torna a llegir sencer i es compara amb l’original abans de posar-li el nom definitiu.'),
    s0.nas.share ? h('p', { style: { 'margin-top': '18px' } }, h('button.quiet', { onclick: leave }, 'Deixa d’usar el NAS')) : null,
    Object.assign(h('span', { hidden: true }), { dirty, update })];
}
