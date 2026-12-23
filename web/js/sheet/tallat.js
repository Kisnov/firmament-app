// What was cut half way: when, what is left, and the two answers. Nothing goes on by itself.
import { h, num, pct, ask, notice } from '../ui.js';
import { post, id } from '../api.js';
import { act, go, line, verb } from './cua.js';

const vowel = d => d === 1 || d === 11;                                // «l’11 de desembre», but «el 13»
/** «avui», «ahir» or the date, with the article that follows `el` or `del`. */
function date(at, now, of) {
  const d = new Date(at * 1000), n = Math.round((new Date(now * 1000).setHours(0, 0, 0, 0) - new Date(d).setHours(0, 0, 0, 0)) / 864e5); if (n === 0 || n === 1) return (of ? 'des d’' : '') + (n ? 'ahir' : 'avui');
  const text = d.toLocaleDateString('ca', { day: 'numeric', month: 'long', ...(n > 300 ? { year: 'numeric' } : {}) }); return (of ? 'des de' : '') + (vowel(d.getDate()) ? `${of ? ' ' : ''}l’` : of ? 'l ' : 'el ') + text;
}
const hour = at => { const d = new Date(at * 1000), H = d.getHours(); return `${H === 1 ? 'a la' : 'a les'} ${H}:${String(d.getMinutes()).padStart(2, '0')}`; };
const hours = s => s < 5400 ? `uns ${num(Math.max(1, Math.round(s / 600)) * 10)} minuts` : `unes ${num(Math.round(s / 3600))} hores`;
/** What is left, in words, or '' when it is not known. */
function rest({ missing: n, left, secs }) {
  const time = secs ? `, ${hours(secs)}` : ''; if (left === 0) return 'Només falta unir els chunks i verificar-lo';
  return n ? `${n === 1 ? 'Falta 1 episodi' : `Falten ${num(n)} episodis`}${time}` : left != null ? `Falta el ${pct(left)}${time}` : '';
}
const dot = s => s ? ` ${s}.` : '';
export const cutText = (t, now) => { const c = t.cut, at = c.ep ? `, a l’episodi ${c.ep}` : c.chunk && c.left !== 0 ? `, al chunk ${num(c.chunk)} de ${num(c.chunks)}` : ''; return `${c.hand ? 'Aturat a mà' : 'Tallat'} ${date(c.at, now)} ${hour(c.at)}${at}.${dot(rest(c))}`; };
/** The same under a name in a list. */
export const cutShort = (t, now) => { const r = rest(t.cut); return `A mitges ${date(t.cut.at, now, true)}${r ? `. ${r}` : ''}`; };

const action = t => t.trim ? 'trim' : t.patch ? 'patch' : t.kind === 'series' ? 'series' : 'encode';
/** Whether it can go on from here, or something has to be looked at first. */
export const ready = t => !!(t.trim || t.patch || (t.cropsSeen && !t.stopPending));
export const why = t => ready(t) ? '' : t.stopPending ? ' Per reprendre’l, treu abans el fitxer STOP de la carpeta.' : t.cut.crops ? ` Per reprendre’l, mira abans els crops del CRF ${String(t.crf).replace('.', ',')}.` : ' Per reprendre’l, abans se n’han de mirar els crops, i encara no s’han fet.';
export const resume = (t, app) => async () => {
  const c = t.cut, wait = line(app.snap), text = [t.kind === 'series' ? 'Continuarà pel primer episodi pendent, des de l’últim chunk acabat.' : 'Continuarà des de l’últim chunk acabat.', c && rest(c) ? `${rest(c)}.` : '', wait ? 'Ara la màquina té feina: es posarà a la cua i començarà sol quan li toqui.' : ''].filter(Boolean).join(' ');
  if (await ask(`Reprens ${t.name}?`, text, verb(app.snap, 'Reprèn', action(t)))) go(t, action(t), {}, app);
};
const put = (t, leave) => post(`/titles/${id(t.id)}/leave`, { leave });
/** Not told again, with a way back for whoever did not mean it. */
export const leave = (t, app) => act(async () => { await put(t, true); notice('No t’ho tornaré a dir. El podràs reprendre quan vulguis des de la seva pàgina.', 12000, ['Desfés', act(async () => { await put(t, false); notice(null); }, null, app)]); }, null, app, '.yours h2 a, .yours a.btn, .todo a.btn');
/** In the page of the title. */
export const cutNote = (t, app) => {
  if (!t.cut) return null; const text = cutText(t, app.snap.now), quiet = t.cut.leave ? null : h('button.quiet', { 'data-k': 'leave', onclick: leave(t, app) }, 'Deixa-ho estar');
  return t.kind === 'series' && ready(t) ? h('div.note', h('p', text), h('div.actions', h('button.btn.main', { 'data-k': 'goon', onclick: resume(t, app) }, verb(app.snap, 'Reprèn la sèrie', 'series')), quiet)) : h('p.note', text, ' ', quiet);
};
