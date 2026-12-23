// Ara: what is running, what waits for a person (and the way there), and everything else.
import { h, matches, num, size, state, heat, lower, preparing, VERDICT } from '../ui.js';
import { live } from './live.js';
import { bell } from '../avis.js';
import { queueList, nasBlock, arrivals, queued, turnOf } from './cua.js';
import { cutText, cutShort, ready, why, resume, leave } from './tallat.js';
export const link = (t, ep) => `#/t/${encodeURIComponent(t)}${ep ? '/' + encodeURIComponent(ep) : ''}`;

const WAIT = { decisions: ['Falta triar el perfil i les pistes.', 'Tria les pistes'], crf: ['Les proves ja hi són. Falta triar la qualitat (CRF).', 'Tria la qualitat'], encode: ['CRF aprovat, a punt per encodar.', 'Ves a l’encode'], verify: ['Encodat, falta verificar.', 'Ves a verificar'], crops: ['Verificat, falten els crops finals.', 'Ves als crops'] };
const RANK = { bad: 0, warn: 1, turn: 2, idle: 3 };

/** One line per title: why it waits and the one thing to do. */
export function pending(s) {
  const busy = new Set(s.active.map(a => a.titleId)), out = [];
  for (const t of s.titles) {
    const line = queued(s, t), al = s.alerts.filter(a => a.titleId === t.id && (a.level === 'bad' || !line)).sort((a, b) => RANK[a.level] - RANK[b.level]), w = (t.kind === 'film' || preparing(t)) && !t.gone && !busy.has(t.id) && !line && !t.cut ? WAIT[t.step] : null;
    if (t.cut && !t.cut.leave && !t.gone && !busy.has(t.id) && !line && al[0]?.level !== 'bad') { out.push({ t, kind: 'warn', cut: true, text: cutText(t, s.now) + why(t), verb: ready(t) ? 'Reprèn' : t.stopPending ? 'Obre la sèrie' : t.cut.crops ? 'Mira els crops' : 'Obre’l', href: link(t.id), key: `${t.id}cut${t.cut.at}` }); continue; }
    if (!al.length && !w) continue;
    const bad = al[0]?.level === 'bad', final = t.step === 'crops' && t.cropsDone && !t.cropsSeen;
    const verb = bad ? 'Mira què ha passat' : final ? 'Compara i decideix' : t.kind === 'series' && !w ? 'Obre la sèrie' : w?.[1] ?? 'Obre’l';
    const text = [...al.slice(0, w && !bad && !final ? 1 : 2).map(a => a.text), w && !bad && !(['verify', 'crops'].includes(t.step) && al.length) ? w[0] : null].filter(Boolean).join(' ');   // the last sentence is what the verb answers
    out.push({ t, kind: bad ? 'bad' : al.length ? 'warn' : 'turn', text, verb, href: final && !bad && t.kind === 'film' ? `#/crops/${encodeURIComponent(t.id)}/final/0` : t.step === 'decisions' && !al.length ? `#/decisions/${encodeURIComponent(t.id)}` : link(t.id), key: t.id + text });
  }
  const rank = p => p.cut ? .5 : RANK[p.kind];                       // first what broke, then what was left half way
  return [...out, ...arrivals(s)].sort((a, b) => rank(a) - rank(b) || (b.t.mtime ?? 0) - (a.t.mtime ?? 0));
}

/** The two buttons of a line: what to do, and not to be told again. */
export const answers = (p, cls, app) => [
  p.cut && ready(p.t) ? h('button.btn' + cls, { 'data-k': 'do' + p.key, 'aria-label': `${p.verb}: ${p.t.name}`, onclick: resume(p.t, app) }, p.verb) : h('a.btn' + cls, { href: p.href, 'data-k': 'do' + p.key, 'aria-label': `${p.verb}: ${p.t.name}` }, p.verb),
  p.cut ? h('button.quiet.small', { 'data-k': 'hide' + p.key, 'aria-label': `Deixa-ho estar: ${p.t.name}`, onclick: leave(p.t, app) }, 'Deixa-ho estar') : h('button.quiet.small', { 'data-k': 'hide' + p.key, 'aria-label': `Amaga l’avís de ${p.t.name}`, onclick: () => app.hide(p.key) }, 'Amaga’l')];

/** What is further down and should not be missed: the worst of it in words, and how much more there is. */
function first(todo, s, app) {
  const bad = todo.filter(p => p.kind === 'bad'), n = todo.length - Math.min(1, bad.length);
  const nas = { away: `El NAS no respon${s.nas.held ? ' i la còpia està aturada' : ''}. `, folders: 'Al NAS no hi trobo les carpetes. ' }[s.nas.state], line = nas ? h('p.first', state('warn', [nas, h('a.quiet', { href: '#/nas' }, 'Mira-ho')])) : null; if (!todo.length) return line;
  const down = () => document.getElementById('todo')?.scrollIntoView({ block: 'start', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
  const more = n ? h('button.quiet', { 'data-k': 'first', onclick: down }, bad.length ? `${num(n)} ${n === 1 ? 'cosa pendent' : 'coses pendents'} més` : `${num(n)} ${n === 1 ? 'cosa pendent' : 'coses pendents'} de tu`) : null;
  return bad.length ? [h('div.note.bad', h('p', state('bad', [h('b', bad[0].t.name), `: ${lower(bad[0].text)}`])), h('div.verbs', h('a.go', { href: bad[0].href, 'data-k': 'worst' }, bad[0].verb), h('button.quiet.small', { 'data-k': 'hide' + bad[0].key, 'aria-label': `Amaga l’avís de ${bad[0].t.name}`, onclick: () => app.hide(bad[0].key) }, 'Amaga’l'))), line, more ? h('p.first', more) : null] : [line, h('p.first', more)];
}

export function ara(s, q, app) {
  const wrong = troubles(s);
  const busy = new Set(s.active.map(a => a.titleId)), T = new Map(s.titles.map(t => [t.id, t])), all = pending(s), todo = all.filter(p => !app.hidden(p.key)), away = all.length - todo.length, shown = new Set([...todo.map(p => p.t.id), ...busy]);
  const rows = s.titles.filter(t => q ? matches(t.name, q) : t.kind !== 'other' && !shown.has(t.id)).sort((a, b) => (b.mtime ?? 0) - (a.mtime ?? 0));
  const above = s.active.length || waitsHere(s) ? todo.find(p => p.kind === 'bad') : null, rest = todo.filter(p => p !== above);     // what the note on top says is not said twice
  return [
    h('div.row-between.head', h('h1', 'En marxa'), h('nav.actions.tight', { 'aria-label': 'Començar' }, h('a.btn', { href: '#/pistes' }, 'Pistes i àudio'), h('a.btn' + (s.titles.length ? '.soft' : '.main'), { href: '#/nou' }, 'Nou títol'))),
    s.health.inJob && (s.active.length || s.queue.items.length) ? h('p.note.warn', 'Si es tanca l’aplicació que ha engegat Firmament, s’aturaran els encodes. Obre’l amb doble clic.') : null,
    s.alerts.filter(a => !a.titleId).map(a => h('p.note.' + a.level, a.text)),
    s.active.length || waitsHere(s) ? first(todo, s, app) : null,
    s.active.length ? s.active.map(a => h('section.running', h('h2', h('a', { href: ['audio', 'tracks'].includes(a.tool) ? `#/${a.tool === 'audio' ? 'audio' : 'pistes'}/${encodeURIComponent(a.titleId)}` : link(a.titleId) }, T.get(a.titleId)?.name ?? 'Títol desconegut')), live(a, T.get(a.titleId), s.now, app)))
      : h('p.muted', { style: { 'margin-top': '6px' } }, 'Ara mateix no hi ha res en marxa.', tied(s)),
    bell(app),
    queueList(s, app), nasBlock(s, app),
    rest.length ? [h('h2', { id: 'todo' }, 'Et toca a tu'), h('ul.todo', rest.map((p, i) => h('li.' + p.kind, app.glyph(p.t.id), h('div', h('a.name', { href: p.key.startsWith('nas') ? p.href : link(p.t.id) }, p.t.name), preparing(p.t) ? h('span.muted.small.kind', `Sèrie de ${num(p.t.expected)} episodis`) : null, h('p', state(p.kind, p.text)), h('div.verbs', answers(p, i ? '.soft' : '.main', app))))))] : null,
    away ? h('p.small', { style: { 'margin-top': '10px' } }, h('button.quiet', { onclick: () => app.unhide() }, `${num(away)} ${away === 1 ? 'avís amagat' : 'avisos amagats'}. Torna’ls a mostrar`)) : null,
    h('h2', todo.length || busy.size ? 'Els altres títols' : 'Títols'),
    h('input', { type: 'search', id: 'search', placeholder: 'Cerca entre tots els títols', 'aria-label': 'Cerca entre tots els títols', value: q, 'data-k': 'search' }),
    rows.length ? h('ul.titles', rows.map(t => h('li', h('a', { href: link(t.id) }, app.glyph(t.id, 34), h('span', h('span.name', t.name), h('span.muted.small', queued(s, t) ? turnOf(s, t) : describe(t, busy.has(t.id), wrong.get(t.id), s.now))), t.vmaf ? h('span.score', { style: { color: heat(t.vmaf.hmean) } }, h('small', 'VMAF '), num(t.vmaf.hmean, 1)) : null))))
      : h('p.muted', { style: { 'margin-top': '12px' } }, q ? `Cap títol amb «${q}».` : s.titles.length ? 'Tots són aquí dalt.' : 'Encara no hi ha cap títol. Comença amb «Nou títol».'),
    h('p.muted.small', { style: { 'margin-top': '22px' } }, `${size(s.disk.free)} lliures al disc. `, h('a.quiet', { href: '#/nas' }, s.nas.state === 'off' ? 'Connecta la carpeta del NAS' : 'Carpeta del NAS'), ' ', h('a.quiet', { href: '#/configuracio' }, 'Configuració')),
    bell(app, true),
  ];
}
/** Started from another program: what it launches would end with it. Loud only while something runs. */
export const tied = s => s.health.inJob ? h('span.small', ' Abans d’encodar, obre Firmament amb doble clic: obert com ara, un encode s’aturaria en tancar l’altra aplicació.') : null;
const waitsHere = s => s.queue.items.length > 0 || !!s.nas.copy || s.nas.rows.length > 0;
/** What went wrong, by title: it goes before the step it is at. */
export const troubles = s => new Map(pending(s).filter(p => p.kind === 'bad').map(p => [p.t.id, p.text]));
export function describe(t, running, trouble, now = Date.now() / 1000) {
  if (t.kind === 'other') return 'Carpeta sense encode'; if (trouble && !running) return trouble; if (t.cut && !running && !t.gone) return cutShort(t, now);
  const done = t.episodes?.filter(e => ['done', 'low', 'bad'].includes(e.state)).length;
  const what = t.kind === 'series' && !preparing(t) ? `${num(done)} ${done === 1 ? 'episodi fet' : 'episodis fets'}${t.expected ? ` de ${num(t.expected)}` : ''}` : t.kind === 'calibration' ? 'Només calibratge'
    : running ? 'En marxa' : t.step === 'crops' && t.cropsDone ? 'Verificat, cal mirar els crops finals' : t.step === 'done' ? VERDICT[t.verdict?.state]?.[1] : WAIT[t.step]?.[0].replace(/\.$/, '') ?? 'A mig fer';
  return [what, t.size ? size(t.size) : null].filter(Boolean).join(', ') + (t.gone ? '. Carpeta reciclada.' : '');
}
