// Ara: what is running, what waits for a person (and the way there), and everything else.
import { h, num, size, state, heat, lower, preparing, VERDICT } from '../ui.js';
import { live } from './live.js';
import { queueList, nasBlock, arrivals, queued, turnOf } from './cua.js';
export const link = (t, ep) => `#/t/${encodeURIComponent(t)}${ep ? '/' + encodeURIComponent(ep) : ''}`;

const WAIT = { decisions: ['Falten les decisions: perfil i pistes.', 'Decideix'], crf: ['El calibratge ja hi és. Falta triar el CRF.', 'Tria el CRF'], encode: ['CRF aprovat, a punt per encodar.', 'Ves a l’encode'], verify: ['Encodat, falta verificar.', 'Ves a verificar'], crops: ['Verificat, falten els crops finals.', 'Ves als crops'] };
const RANK = { bad: 0, warn: 1, turn: 2, idle: 3 };

/** One line per title: why it waits and the one thing to do. */
export function pending(s) {
  const busy = new Set(s.active.map(a => a.titleId)), out = [];
  for (const t of s.titles) {
    const line = queued(s, t), al = s.alerts.filter(a => a.titleId === t.id && (a.level === 'bad' || !line)).sort((a, b) => RANK[a.level] - RANK[b.level]), w = (t.kind === 'film' || preparing(t)) && !t.gone && !busy.has(t.id) && !line ? t.cut ? ['Els chunks acabats es conserven.', 'Reprèn l’encode'] : WAIT[t.step] : null;
    if (!al.length && !w) continue;
    const bad = al[0]?.level === 'bad', final = t.step === 'crops' && t.cropsDone && !t.cropsSeen;
    const verb = bad ? 'Mira què ha passat' : final ? 'Mira els crops' : t.kind === 'series' && !w ? 'Obre la sèrie' : w?.[1] ?? 'Obre’l';
    const text = [...al.slice(0, w && !bad && !final ? 1 : 2).map(a => a.text), w && !bad && !(final && al.length) ? w[0] : null].filter(Boolean).join(' ');   // the last sentence is what the verb answers
    out.push({ t, kind: bad ? 'bad' : al.length ? 'warn' : 'turn', text, verb, href: final && !bad && t.kind === 'film' ? `#/crops/${encodeURIComponent(t.id)}/final/0` : t.step === 'decisions' && !al.length ? `#/decisions/${encodeURIComponent(t.id)}` : link(t.id), key: t.id + text });
  }
  return [...out, ...arrivals(s)].sort((a, b) => RANK[a.kind] - RANK[b.kind] || (b.t.mtime ?? 0) - (a.t.mtime ?? 0));
}

/** What is further down and should not be missed: the worst of it in words, and how much more there is. */
function first(todo, s) {
  const bad = todo.filter(p => p.kind === 'bad'), n = todo.length - Math.min(1, bad.length);
  const nas = { away: `El NAS no respon${s.nas.held ? ' i la còpia està aturada' : ''}. `, folders: 'Al NAS no hi trobo les carpetes. ' }[s.nas.state], line = nas ? h('p.first', state('warn', [nas, h('a.quiet', { href: '#/nas' }, 'Mira-ho')])) : null; if (!todo.length) return line;
  const down = () => document.getElementById('todo')?.scrollIntoView({ block: 'start', behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth' });
  const more = n ? h('button.quiet', { 'data-k': 'first', onclick: down }, bad.length ? `${num(n)} ${n === 1 ? 'cosa pendent' : 'coses pendents'} més` : `${num(n)} ${n === 1 ? 'cosa pendent' : 'coses pendents'} de tu`) : null;
  return bad.length ? [h('div.note.bad', h('p', state('bad', [h('b', bad[0].t.name), `: ${lower(bad[0].text)}`])), h('div.verbs', h('a.go', { href: bad[0].href, 'data-k': 'worst' }, bad[0].verb), more)), line] : [line, h('p.first', more)];
}

export function ara(s, q, app) {
  const busy = new Set(s.active.map(a => a.titleId)), T = new Map(s.titles.map(t => [t.id, t])), all = pending(s), todo = all.filter(p => !app.hidden(p.key)), away = all.length - todo.length, shown = new Set([...todo.map(p => p.t.id), ...busy]);
  const rows = s.titles.filter(t => q ? t.name.toLowerCase().includes(q.toLowerCase()) : t.kind !== 'other' && !shown.has(t.id)).sort((a, b) => (b.mtime ?? 0) - (a.mtime ?? 0));
  return [
    h('div.row-between.head', h('h1', 'Ara'), h('nav.actions.tight', { 'aria-label': 'Començar' }, h('a.btn', { href: '#/audio' }, 'Afegeix àudio'), h('a.btn', { href: '#/nou' }, 'Nou títol'))),
    s.health.inJob ? h('p.note.warn', 'Firmament s’ha engegat des d’una altra aplicació: si aquella es tanca, els encodes moriran amb ella. Obre’l amb doble clic.') : null,
    s.active.length || waitsHere(s) ? first(todo, s) : null,
    s.active.length ? s.active.map(a => h('section.running', h('h2', h('a', { href: a.tool === 'audio' ? '#/audio/' + encodeURIComponent(a.titleId) : link(a.titleId) }, T.get(a.titleId)?.name ?? 'Títol desconegut')), live(a, T.get(a.titleId), s.now, app)))
      : h('p.muted', { style: { 'margin-top': '6px' } }, 'Ara mateix no hi ha res en marxa.'),
    queueList(s, app), nasBlock(s, app),
    todo.length ? [h('h2', { id: 'todo' }, 'Pendent de tu'), h('ul.todo', todo.map(p => h('li.' + p.kind, app.glyph(p.t.id), h('div', h('a.name', { href: p.href }, p.t.name), preparing(p.t) ? h('span.muted.small.kind', `Sèrie de ${num(p.t.expected)} episodis`) : null, h('p', state(p.kind, p.text)), h('div.verbs', h('a.go', { href: p.href, tabindex: -1, 'aria-hidden': 'true' }, p.verb), h('button.quiet.small', { 'data-k': 'hide' + p.key, 'aria-label': `Amaga l’avís de ${p.t.name}`, onclick: () => app.hide(p.key) }, 'Amaga’l'))))))] : null,
    away ? h('p.small', { style: { 'margin-top': '10px' } }, h('button.quiet', { onclick: () => app.unhide() }, `${num(away)} ${away === 1 ? 'avís amagat' : 'avisos amagats'}. Torna’ls a mostrar`)) : null,
    h('h2', todo.length || busy.size ? 'Els altres títols' : 'Títols'),
    h('input', { type: 'search', id: 'search', placeholder: 'Cerca entre tots els títols', 'aria-label': 'Cerca entre tots els títols', value: q, 'data-k': 'search' }),
    rows.length ? h('ul.titles', rows.map(t => h('li', h('a', { href: link(t.id) }, app.glyph(t.id, 34), h('span', h('span.name', t.name), h('span.muted.small', queued(s, t) ? turnOf(s, t) : describe(t, busy.has(t.id)))), t.vmaf ? h('span.score', { style: { color: heat(t.vmaf.hmean) } }, num(t.vmaf.hmean, 1)) : null))))
      : h('p.muted', { style: { 'margin-top': '12px' } }, q ? `Cap títol amb «${q}».` : s.titles.length ? 'Tots són aquí dalt.' : 'Encara no hi ha cap títol. Comença amb «Nou títol».'),
    h('p.muted.small', { style: { 'margin-top': '22px' } }, `${size(s.disk.free)} lliures al disc. `, h('a.quiet', { href: '#/nas' }, s.nas.state === 'off' ? 'Connecta la carpeta del NAS' : 'Carpeta del NAS')),
  ];
}
const waitsHere = s => s.queue.items.length > 0 || !!s.nas.copy || s.nas.rows.length > 0;
export function describe(t, running) {
  if (t.kind === 'other') return 'Carpeta sense encode';
  const done = t.episodes?.filter(e => ['done', 'low', 'bad'].includes(e.state)).length;
  const what = t.kind === 'series' && !preparing(t) ? `${num(done)} episodis fets${t.expected ? ` de ${num(t.expected)}` : ''}` : t.kind === 'calibration' ? 'Només calibratge'
    : running ? 'En marxa' : t.step === 'done' ? VERDICT[t.verdict?.state]?.[1] : WAIT[t.step]?.[0].replace(/\.$/, '') ?? 'A mig fer';
  return [what, t.size ? size(t.size) : null].filter(Boolean).join(', ') + (t.gone ? '. Carpeta reciclada.' : '');
}
