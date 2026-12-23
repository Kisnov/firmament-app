// Configuració: what the app does by itself. Every change is saved at once.
import { h, notice } from '../ui.js';
import { post } from '../api.js';

export const LANGS = { es: ['Castellà', 'en castellà'], ca: ['Català', 'en català'], en: ['Anglès', 'en anglès'] };

export function config(app) {
  const auto = h('input', { type: 'checkbox', 'data-k': 'auto', onchange: () => put({ auto: auto.checked }) });
  const langs = Object.entries(LANGS).map(([key, [name]]) => [key, h('input', { type: 'radio', name: 'lang', value: key, 'data-k': 'lang' + key, onchange: () => put({ lang: key }) }), name]);
  let kept = app.snap.describe, turn = Promise.resolve();
  const show = d => { kept = d; auto.checked = d.auto; for (const [key, box] of langs) box.checked = key === d.lang; };
  const put = body => turn = turn.then(async () => { try { show(await post('/describe', body)); notice('Desat.'); await app.refresh(); } catch (e) { show(kept); notice(e.message, 12000); } });
  const shots = h('input', { type: 'checkbox', 'data-k': 'shots', checked: app.snap.pictures.auto, onchange: async () => { const was = !shots.checked; try { await post('/pictures', { auto: shots.checked }); notice('Desat.'); await app.refresh(); } catch (e) { shots.checked = was; notice(e.message, 12000); } } });
  show(kept); const share = app.snap.nas.share;
  return [h('h1', 'Configuració'), h('p.muted', 'Els canvis es desen sols.'),
    h('section.config', h('h2', 'Descripció per publicar'),
      h('label.flag', auto, h('span', 'Fes l’esborrany sol quan un encode estigui verificat')),
      h('p.muted.small.under-flag', 'Surt amb les mesures, les pistes i les proves ja posades. El que només saps tu, com la direcció o l’edició, t’ho demana a la pàgina del títol. En 4K HDR es fa quan has mirat els crops finals.'),
      h('fieldset', h('legend', 'Llengua'), h('div.radios', langs.map(([, box, name]) => h('label', box, name))), h('p.muted.small', 'Val per a les descripcions noves. En cada títol la pots canviar.'))),
    h('section.config', h('h2', 'Imatges comparatives'),
      h('label.flag', shots, h('span', 'Fes-les soles quan un encode estigui verificat')),
      h('p.muted.small.under-flag', 'Són fins a 5 parelles de fotogrames sencers, la font i l’encode, en una carpeta al costat de l’encode. Si el títol va al NAS, hi van també. Firmament no les puja enlloc.')),
    h('section.config', h('h2', 'NAS'), h('p.muted', share ? 'Hi ha una carpeta connectada.' : 'No hi ha cap carpeta connectada.'), h('div.actions', h('a.btn', { href: '#/nas' }, share ? 'Carpeta del NAS' : 'Connecta la carpeta del NAS')))];
}
