// How much a loose subtitle has to be moved, proposed from one of the video that is in time. A person compares the lines and says yes.
import { h, num, clock, state } from '../ui.js';
import { get } from '../api.js';
import { nameOf, canPeek } from './nou.js';
import { apart, partner, step } from './temps.js';

const PARTS = ['Al principi', 'Al mig', 'Al final'], label = t => t.name || nameOf(t) || t.codec;

const said = x => !x ? h('span.muted', '–') : x.image ? h('img', { src: x.image, alt: 'Subtítol en imatge', width: Math.round(x.w * .35), height: Math.round(x.h * .35) }) : h('span', x.text);
const table = parts => h('table.fit', h('thead', h('tr', ['Minut', 'Aquest subtítol', 'El del teu vídeo', 'Diferència'].map(x => h('th', { scope: 'col' }, x)))),
  parts.map((rows, n) => h('tbody', h('tr', h('th', { scope: 'rowgroup', colspan: 4 }, PARTS[n])), rows.map(r => h('tr', h('td', h('time', clock(r.t))), h('td', said(r.mine)), h('td', said(r.beside)), h('td', { class: r.gap == null ? 'miss' : 'muted' }, apart(r.gap)))))));

/** `url`: of the work. `its` and `ours`: the subtitles of the loose file and of the video. `now`: the milliseconds it is moved already, or null. `use(ms)` accepts the proposal. Null when there is nothing to compare. */
export function fitter(url, file, its, ours, now, use) {
  its = its.filter(canPeek); ours = ours.filter(canPeek); if (!its.length || !ours.length) return null;
  const pick = (l, on, name) => h('select', { 'aria-label': name }, l.map(t => h('option', { value: t.src.tid, selected: t === on }, label(t))));
  const first = partner(its), a = its.length > 1 ? pick(its, first, 'Subtítol d’aquest fitxer') : null, b = pick(ours, partner(ours, first), 'Subtítol del teu vídeo');
  const asked = () => `tid=${a ? a.value : first.src.tid}&ref=${b.value}`, out = h('div.proposal', { 'aria-live': 'polite' }), go = h('button.btn', { type: 'button', onclick: async () => {
    if (go.getAttribute('aria-disabled') === 'true') return;
    const pair = asked(); go.setAttribute('aria-disabled', 'true'); out.replaceChildren(h('p.muted', 'Llegint els dos subtítols. En un 4K pot trigar mig minut.'));
    try {
      const x = await get(`${url}/fit?file=${encodeURIComponent(file)}&${pair}`); if (pair !== asked()) return out.replaceChildren();          // the choice changed meanwhile: this is of another pair
      out.replaceChildren(...(x.ms == null ? [h('p', state('warn', 'No he trobat cap moviment que quadri prou.')), h('p.muted.small', 'Pot ser d’un altre muntatge, anar a una altra velocitat o tenir poques línies en comú. Prova-ho amb un altre subtítol teu o escriu els mil·lisegons a mà.')]
        : [h('p', h('b', x.ms ? `Proposta: ${step(x.ms)}.` : 'Proposta: deixar-lo com està.'), ` Així, ${num(x.same)} de les seves ${num(x.count)} línies comencen alhora que una del teu.`),
          h('p.muted.small', 'Comprova que les línies diguin el mateix a les tres parts. És normal que alguna no comenci alhora, perquè cada subtítol parteix les frases a la seva manera. Si una part sencera no lliga, té un altre muntatge i no serveix moure’l tot igual.'), table(x.parts),
          x.ms === now ? h('p', state('ok', 'És el que ja té posat.')) : h('div.verbs', h('button.btn', { type: 'button', onclick: () => use(x.ms) }, x.ms ? 'Quadra, mou-lo així' : 'Quadra, deixa’l així'))]));
    } catch (e) { if (pair === asked()) out.replaceChildren(h('p', state('bad', e.message ?? String(e)))); } finally { go.removeAttribute('aria-disabled'); }
  } }, 'Busca quant s’ha de moure');
  for (const s of [a, b]) s?.addEventListener('change', () => out.replaceChildren());
  return [h('div.pairing', a ? h('label', h('span', 'Subtítol d’aquest fitxer'), a) : null, h('label', h('span', 'Un subtítol teu que vagi a temps'), b), go), h('p.muted.small', 'Pot ser en una altra llengua: es comparen els moments en què surten les línies.'), out];
}
