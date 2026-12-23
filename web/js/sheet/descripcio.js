// Descripció: the Spanish text to publish it with. The measures are in it; what only a person knows is asked for, one box each.
import { h, num, day, state, ask, notice, say } from '../ui.js';
import { get, post, id } from '../api.js';
import { link } from './ara.js';

const GAP = /\{FALTA:([^}]*)\}/g, gaps = text => [...new Set([...text.matchAll(GAP)].map(m => m[1].trim()))];
const upper = s => s ? s[0].toUpperCase() + s.slice(1) : 'Dada sense nom', things = n => n === 1 ? 'Falta 1 dada' : `Falten ${num(n)} dades`;
const url = t => `/titles/${id(t.id)}/description`;

/** In the page of the title. */
export function descBlock(t, d) {
  const s = d?.description; if (!s) return null;
  const [text, verb] = { new: ['L’esborrany surt amb les mesures posades. Hi poses el que només saps tu.', 'Fes la descripció'], draft: ['Hi ha un esborrany desat.', 'Continua la descripció'], final: ['Feta, en castellà.', 'Mira-la i copia-la'] }[s.state];
  return h('section', h('h2', 'Descripció per publicar'), h('p.muted', text, s.stale ? ' És d’abans de l’última verificació: comprova’n les mesures.' : null),
    h('div.actions', h('a.btn', { href: `#/descripcio/${encodeURIComponent(t.id)}`, 'data-k': 'desc' }, verb)));
}

/** Where it goes besides the clipboard. */
function travels(t, snap, final) {
  if (snap.nas.state === 'off') return null;
  if (t.kind === 'series') return 'Les descripcions de les sèries no van soles al NAS: copia-la.';
  if (t.nas?.state === 'copying') return 'La pel·lícula ja s’està copiant al NAS. Una descripció acabada després de començar no hi va sola: copia-la.';
  if (t.nas?.state === 'done') return 'La pel·lícula ja és al NAS, i la descripció ja no hi va sola: copia-la.';
  return final ? 'Anirà al NAS al costat de la pel·lícula.' : 'Quan la donis per bona, anirà al NAS al costat de la pel·lícula. L’esborrany no hi va mai.';
}

export async function descripcio(t, app) {
  let d = await get(url(t)), base = d.text, dirty = false, busy = false; const values = new Map(), final = d.state === 'final';
  const area = h('textarea.desc', { spellcheck: 'false', lang: 'es', readOnly: final, 'data-k': 'text' }), fields = h('div.fields.gaps'), left = h('h2'), hint = h('span', { role: 'status' });
  const filled = () => base.replace(GAP, (mark, what) => values.get(what.trim())?.trim() || mark);
  const copy = h('button.btn' + (final ? '.main' : ''), { type: 'button', 'data-k': 'copy', onclick: async () => {
    const n = gaps(area.value).length;
    try { await navigator.clipboard.writeText(area.value); notice(n ? `Copiada, però encara no està acabada. ${things(n)}.` : 'Copiada.'); } catch { area.focus(); area.select(); notice('No s’ha pogut copiar sola. El text està seleccionat: prem Ctrl+C.', 12000); }
  } }, 'Copia');
  const send = (last, done) => async () => {
    if (last && !await ask('Dones la descripció per bona?', 'Es desa com a definitiva i des d’aquí ja no es podrà canviar.', 'Dona-la per bona')) return;
    const text = area.value; busy = true; check();
    try { await post(url(t), { text, final: last }); dirty = !last && area.value !== text; notice(done); await app.refresh(); if (last) return location.hash = link(t.id); } catch (e) { notice(e.message, 12000); }
    busy = false; check();
  };
  const save = h('button.btn', { type: 'button', 'data-k': 'save', onclick: send(false, 'Esborrany desat.') }, 'Desa l’esborrany'), good = h('button.btn.main', { type: 'button', 'data-k': 'good', onclick: send(true, 'Descripció feta.') }, 'Dona-la per bona');
  const check = () => { const n = gaps(area.value).length; good.disabled = busy || n > 0 || !area.value.trim(); save.disabled = busy || !dirty; if (hint.dataset.n !== String(n)) { hint.dataset.n = n; hint.replaceChildren(...(n ? [h('button.quiet', { type: 'button', onclick: () => ([...fields.querySelectorAll('textarea')].find(e => !e.value.trim()) ?? area).focus() }, things(n))] : [])); } };
  const draw = () => {
    const list = gaps(base); left.textContent = list.length ? 'El que només saps tu' : ''; left.hidden = !list.length;
    fields.replaceChildren(...list.map((what, i) => h('label', h('span', upper(what)), h('textarea', { rows: 1, lang: 'es', 'data-k': 'gap' + i,
      onkeydown: e => { if (e.key === 'Enter') { e.preventDefault(); (e.target.closest('label').nextElementSibling?.querySelector('textarea') ?? area).focus(); } },
      oninput: e => { values.set(what, e.target.value.replace(/\s*\n\s*/g, ' ').replace(/[{}]/g, '')); area.value = filled(); dirty = true; check(); } }))));
  };
  area.oninput = () => { dirty = true; check(); };
  area.onchange = () => { base = area.value; values.clear(); draw(); };                     // written by hand: the boxes ask for what is still missing in it
  const again = h('button.btn', { type: 'button', onclick: async () => {
    if (!await ask('Tornes a fer l’esborrany?', 'Es torna a escriure amb les mesures d’ara. El que hi has escrit es perdrà quan el desis.', 'Torna’l a fer')) return;
    try { d = await get(url(t) + '?new=1'); base = d.text; values.clear(); area.value = base; dirty = true; draw(); check(); say('Esborrany refet.'); } catch (e) { notice(e.message, 12000); }
  } }, 'Torna’l a fer');
  area.value = base; draw(); check(); const where = travels(t, app.snap, final);
  return [h('h1', 'Descripció per publicar'), h('p.muted', t.name), final ? h('p.lead', state('ok', `Donada per bona el ${day(d.at)}. Només es pot llegir i copiar.`)) : null,
    d.stale ? h('div.note.warn', h('p', `${final ? 'La descripció' : 'L’esborrany'} és d’abans de l’última verificació de l’encode: les mesures poden haver canviat.${final ? ' Per fer-ne una de nova, treu abans descripcion_es.txt de la carpeta del títol.' : ''}`), final ? null : h('div.actions', again)) : null,
    final ? null : [h('p.lead', 'Les mesures ja hi són. Escriu en castellà el que falta i s’afegeix sol al text de sota.'), left, fields],
    h('label.whole-text', h('span', final ? 'El text' : 'El text. També el pots retocar a mà, i el que hi canviïs es conserva.'), area),
    where ? h('p.muted.small', where) : null,
    h('div.savebar.last', final ? copy : [good, save, copy, hint]), Object.assign(h('span', { hidden: true }), { dirty: () => dirty })];
}
