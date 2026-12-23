// Neteja: what a finished encode no longer needs, to the Recycle Bin. Only when asked, and never the film nor its source.
import { h, size, ask, notice } from '../ui.js';
import { post, id } from '../api.js';
import { act } from './cua.js';

export function neteja(t, d, app) {
  const bytes = d?.clean?.bytes; if (!bytes) return null;
  const all = t.kind === 'series', final = all ? 'els episodis acabats' : t.trim ? 'el vídeo acabat' : 'la pel·lícula acabada', much = size(bytes);
  const label = 'Envia’ls a la Paperera', go = async e => {
    const b = e.currentTarget;
    if (!await ask('Envies els trossos intermedis a la Paperera?', `Són ${much}: els trams de l’encode i el vídeo sense so. No es toquen ni ${final}, ni ${all ? 'les fonts' : 'la font'}, ni les mesures, els registres i els crops. Si mai vols tornar a fer l’encode sencer, començarà de zero. L’espai no torna fins que buidis la Paperera.`, label, true)) return;
    b.textContent = 'S’hi estan enviant…';
    await act(async () => { await post(`/titles/${id(t.id)}/clean`, { bytes }); notice(`${much} a la Paperera. L’espai tornarà quan la buidis.`, 12000); }, null, app, 'h1')({ currentTarget: b }); b.textContent = label;
  };
  return h('section', h('h2', 'Espai al disc'), h('p.muted', `L’encode ha deixat ${much} de trossos intermedis, que ja són dins ${all ? 'dels episodis acabats' : t.trim ? 'del vídeo acabat' : 'de la pel·lícula acabada'}. Ja no calen, tret que vulguis tornar a fer l’encode sencer.`),
    h('div.actions', h('button.btn', { 'data-k': 'neteja', onclick: go }, label)));
}
