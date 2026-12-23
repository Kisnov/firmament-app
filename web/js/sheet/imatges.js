// Imatges comparatives: whole frames of the source and the encode, in a folder. The person uploads them; the links become the comparison of the description.
import { h, notice, say } from '../ui.js';
import { get, post, id } from '../api.js';

const BLOCK = /(?:\[b\]\[size=16\][^\n]*\n(?:[^[\n][^\n]*\n)?)?\[comparison=[^\]]*\][\s\S]*?\[\/comparison\]/;
/** The text with this comparison in the place of the one it had, or at the end. */
export const withBlock = (text, block) => BLOCK.test(text) ? text.replace(BLOCK, () => block) : `${text.trimEnd()}\n\n${block}\n`;
/** The links that the text has already, one per line. */
export const linksOf = text => (text.match(/\[comparison=[^\]]*\]([\s\S]*?)\[\/comparison\]/)?.[1].match(/[^\s,]+/g) ?? []).join('\n');

function travels(t, snap) {
  if (snap.nas.state === 'off') return null;
  if (t.nas?.state !== 'done') return 'Si el títol va al NAS, les imatges hi van també.';
  return !t.nas.pictures ? 'Aniran al NAS al costat de l’encode.' : t.nas.pictures === 'done' ? 'També són al NAS, al costat de l’encode.' : `No han anat al NAS. ${t.nas.pictures}`;
}

/** text: {lang(), text(), put(block)} of the description, or null when it cannot change any more. */
export async function imatges(t, app, text) {
  const url = `/titles/${id(t.id)}/pictures`; let d = await get(url); if (!d) return null;
  const box = h('section.shots'), area = h('textarea', { rows: 4, spellcheck: 'false', 'data-k': 'links' }, text ? linksOf(text.text()) : null);
  const busy = (label, k, act, main) => { const b = h('button.btn' + (main ? '.main' : ''), { type: 'button', 'data-k': k, onclick: async () => { b.disabled = true; try { await act(); } catch (e) { notice(e.message, 12000); } b.disabled = false; } }, label); return b; };
  const wait = async () => { while (d?.state === 'making') { await new Promise(r => setTimeout(r, 2000)); if (!box.isConnected) return; try { d = await get(url); } catch { /* it will answer later */ } } draw(); say(d?.state === 'done' ? 'Les imatges ja hi són.' : 'No s’han pogut treure les imatges.'); };
  const take = label => busy(label, 'take', async () => { d = await post(url); draw(); wait(); });
  const draw = () => {
    const n = d.pairs.length, two = n * 2;
    box.replaceChildren(...[h('h2', 'Imatges comparatives'),
      ...(d.state === 'done' ? [
        h('p.muted', `${n === 1 ? 'Hi ha 1 parella' : `Hi ha ${n} parelles`} de fotogrames sencers, la font i l’encode.${d.pairs.some(p => p.hdr) ? ' Són HDR passat a color normal, totes dues igual.' : ''}`),
        d.stale ? h('div.note.warn', h('p', 'Són d’abans de l’última verificació de l’encode. Per fer-ne de noves, treu abans aquesta carpeta.')) : null,
        h('p.path', d.folder), h('div.actions', busy('Obre la carpeta', 'open', () => post(url + '/open'))),
        text ? h('label.links', h('span', `Puja les ${two} imatges a un allotjament i enganxa aquí els ${two} enllaços directes, en l’ordre dels noms.`), area) : null,
        text ? h('div.actions', busy('Posa la comparació al text', 'block', async () => { const { block } = await post(url + '/block', { links: area.value, lang: text.lang() }); text.put(block); notice('La comparació ja és al text. Encara no està desada.'); })) : null]
        : d.state === 'making' ? [h('p.muted', { role: 'status' }, 'S’estan traient de la font i de l’encode. Pots continuar amb el text.')]
          : d.state === 'failed' ? [h('div.note.warn', h('p', d.reason)), h('div.actions', take('Torna-ho a provar'))]
            : [h('p.muted', 'Encara no n’hi ha. Són unes 5 parelles de fotogrames sencers, la font i l’encode, per ensenyar-les on el publiquis.'), h('div.actions', take('Treu les imatges'))]),
      travels(t, app.snap) ? h('p.muted.small', travels(t, app.snap)) : null].filter(Boolean));
  };
  draw(); if (d.state === 'making') setTimeout(wait);
  return box;
}
