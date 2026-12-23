// Descripció: the text to publish it with, in the language of the settings or another. The measures are in it; what only a person knows is asked for, one box each.
import { h, num, day, state, ask, notice, say } from '../ui.js';
import { get, post, id } from '../api.js';
import { link } from './ara.js';
import { LANGS } from './config.js';
import { imatges, withBlock } from './imatges.js';
import { marked, preview } from './bbcode.js';

const GAP = /\{FALTA:([^}]*)\}/g, gaps = text => [...new Set([...text.matchAll(GAP)].map(m => m[1].trim()))];
const upper = s => s ? s[0].toUpperCase() + s.slice(1) : 'Dada sense nom', things = n => n === 1 ? 'Falta 1 dada' : `Falten ${num(n)} dades`;
const FILE = { es: 'descripcion_es.txt', ca: 'descripcio_ca.txt', en: 'description_en.txt' }, url = t => `/titles/${id(t.id)}/description`;

/** In the page of the title. */
export function descBlock(t, d) {
  const s = d?.description; if (!s) return null;
  const [text, verb] = { new: ['L’esborrany surt amb les mesures posades. Hi poses el que només saps tu.', 'Fes la descripció'], draft: [`Hi ha un esborrany ${LANGS[s.lang][1]}. Hi poses el que només saps tu.`, 'Continua la descripció'], final: [`Feta, ${LANGS[s.lang][1]}.`, 'Mira-la i copia-la'] }[s.state];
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
  const area = h('textarea.desc', { spellcheck: 'false', lang: d.lang, readOnly: final, 'data-k': 'text', 'aria-labelledby': 'desc-text' }), fields = h('div.fields.gaps'), left = h('h2'), hint = h('span', { role: 'status' }), unsaved = h('span.unsaved', 'Canvis sense desar'), name = h('h2', { id: 'desc-text' }, 'El text');
  const under = h('div.under', { 'aria-hidden': 'true' }), written = h('div.written', under, area), seen = h('div.as-seen', { hidden: true, tabIndex: 0, role: 'region', 'aria-label': 'Com es veurà' });
  const view = h('div.seg', { role: 'group', 'aria-label': 'Com es mira el text' }, [['Text', false], ['Com es veurà', true]].map(([label, on]) => h('button', { type: 'button', 'data-k': on ? 'seen' : 'written', 'aria-pressed': String(!on), onclick: () => show(on) }, label)));
  const show = on => { written.hidden = on; seen.hidden = !on; [...view.children].forEach((b, i) => b.setAttribute('aria-pressed', !!i === on)); paint(); };
  /** Under the text, the same one with its marks quieter and what is missing lit; or as it will be seen. */
  const paint = () => { if (seen.hidden) under.replaceChildren(...marked(area.value)); else seen.replaceChildren(...preview(area.value)); };
  area.onscroll = () => { under.scrollTop = area.scrollTop; };
  const filled = () => base.replace(GAP, (mark, what) => values.get(what.trim())?.trim() || mark);
  const copy = h('button.btn' + (final ? '.main' : ''), { type: 'button', 'data-k': 'copy', onclick: async () => {
    const n = gaps(area.value).length;
    try { await navigator.clipboard.writeText(area.value); notice(n ? `Copiada, però encara no està acabada. ${things(n)}.` : 'Copiada.'); } catch { show(false); area.focus(); area.select(); notice('No s’ha pogut copiar sola. El text està seleccionat: prem Ctrl+C.', 12000); }
  } }, 'Copia');
  const send = (last, done) => async () => {
    if (last && !await ask('Dones la descripció per bona?', 'Es desa com a definitiva i des d’aquí ja no es podrà canviar.', 'Dona-la per bona')) return;
    const text = area.value; busy = true; check();
    try { await post(url(t), { text, final: last, lang: d.lang }); d.state = 'draft'; dirty = !last && area.value !== text; notice(done); await app.refresh(); if (last) return location.hash = link(t.id); } catch (e) { notice(e.message, 12000); }
    busy = false; check();
  };
  const save = h('button.btn', { type: 'button', 'data-k': 'save', onclick: send(false, 'Esborrany desat.') }, 'Desa l’esborrany'), good = h('button.btn.main', { type: 'button', 'data-k': 'good', onclick: send(true, 'Descripció feta.') }, 'Dona-la per bona');
  const check = () => { paint(); const n = gaps(area.value).length; good.disabled = busy || n > 0 || !area.value.trim(); save.disabled = busy || !dirty && d.state === 'draft'; unsaved.hidden = !dirty; save.classList.toggle('main', good.disabled && !save.disabled); if (hint.dataset.n !== String(n)) { hint.dataset.n = n; hint.replaceChildren(...(n ? [h('button.quiet', { type: 'button', onclick: () => ([...fields.querySelectorAll('textarea')].find(e => !e.value.trim()) ?? (show(false), area)).focus() }, things(n))] : [])); } };
  const draw = () => {
    const list = gaps(base); left.textContent = list.length ? 'El que només saps tu' : ''; left.hidden = !list.length;
    fields.replaceChildren(...list.map((what, i) => h('label', h('span', upper(what)), h('textarea', { rows: 1, lang: d.lang, 'data-k': 'gap' + i,
      onkeydown: e => { if (e.key === 'Enter') { e.preventDefault(); (e.target.closest('label').nextElementSibling?.querySelector('textarea') ?? area).focus(); } },
      oninput: e => { values.set(what, e.target.value.replace(/\s*\n\s*/g, ' ').replace(/[{}]/g, '')); area.value = filled(); dirty = true; check(); } }))));
  };
  area.oninput = () => { dirty = true; check(); };
  area.onchange = () => { base = area.value; values.clear(); draw(); shots?.again(); };                     // written by hand: the boxes ask for what is still missing in it
  const again = h('button.btn', { type: 'button', onclick: async () => {
    if (!await ask('Tornes a fer l’esborrany?', 'Es torna a escriure amb les mesures d’ara. El que hi has escrit es perdrà quan el desis.', 'Torna’l a fer')) return;
    try { d = await get(`${url(t)}?new=1&lang=${d.lang}`); base = d.text; values.clear(); area.value = base; dirty = true; draw(); check(); say('Esborrany refet.'); } catch (e) { notice(e.message, 12000); }
  } }, 'Torna’l a fer');
  const stale = h('div.note.warn'), told = h('span');
  const tongue = h('select', { 'data-k': 'lang', onchange: async () => {
    const to = tongue.value; tongue.value = d.lang;
    if (dirty && !await ask(`Passes a la descripció ${LANGS[to][1]}?`, 'Els canvis que no has desat es perdran.', 'Canvia de llengua')) return;
    try { d = await get(`${url(t)}?lang=${to}`); base = d.text; values.clear(); area.value = base; dirty = false; draw(); check(); dress(); shots?.again(); say(`Descripció ${LANGS[d.lang][1]}.`); } catch (e) { notice(e.message, 12000); }
  } }, Object.entries(LANGS).map(([key, [name]]) => h('option', { value: key }, name)));
  /** What depends on the language and on how old it is. */
  const dress = () => {
    tongue.value = d.lang; area.lang = d.lang; told.textContent = `Les mesures ja hi són. Escriu ${LANGS[d.lang][1]} el que falta i s’afegeix sol al text de sota.`;
    stale.hidden = !d.stale; stale.replaceChildren(h('p', `${final ? 'La descripció' : 'L’esborrany'} és d’abans de l’última verificació de l’encode: les mesures poden haver canviat.${final ? ` Per fer-ne una de nova, treu abans ${FILE[d.lang]} de la carpeta del títol.` : ''}`), ...(final ? [] : [h('div.actions', again)]));
  };
  area.value = base; const shots = await imatges(t, app, final ? null : { lang: () => d.lang, text: () => area.value, put: block => { area.value = base = withBlock(area.value, block); values.clear(); dirty = true; draw(); check(); show(false); const at = base.indexOf(block); area.focus({ preventScroll: true }); area.setSelectionRange(at, at + block.length); area.scrollIntoView({ block: 'end' }); } });
  draw(); check(); dress(); const where = travels(t, app.snap, final);
  return [h('h1', 'Descripció per publicar'), h('p.muted', t.name), final ? h('p.lead', state('ok', `Donada per bona el ${day(d.at)}. Només es pot llegir i copiar.`)) : null,
    final ? null : h('div.tongue', h('label', h('span', 'Llengua'), tongue), h('p.muted.small', 'Cada llengua té el seu esborrany. La que surt sola es tria a ', h('a.quiet', { href: '#/configuracio' }, 'Configuració'), '.')),
    stale,
    final ? null : [h('p', told), left, fields],
    shots,
    h('section.whole-text', h('div.headed', name, view), final ? null : h('p.muted.small', 'També el pots retocar a mà, i el que hi canviïs es conserva.'), written, seen),
    where ? h('p.muted.small', where) : null,
    h('div.savebar.last', final ? copy : [save, copy, good, hint, unsaved]), Object.assign(h('span', { hidden: true }), { dirty: () => dirty })];
}
