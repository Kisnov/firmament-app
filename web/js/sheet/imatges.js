// Imatges comparatives: whole frames of the source and the encode, in a folder. The person uploads them; the links become the comparison of the description.
import { h, notice, say, clock, dialog, num, heat } from '../ui.js';
import { get, post, id, stars } from '../api.js';
import { words16 } from '../ribbon.js';

const BLOCK = /(?:\[b\]\[size=16\][^\n]*\n(?:[^[\n][^\n]*\n)?)?\[comparison=[^\]]*\][\s\S]*?\[\/comparison\]/;
/** The text with this comparison in the place of the one it had, or at the end. */
export const withBlock = (text, block) => BLOCK.test(text) ? text.replace(BLOCK, () => block) : `${text.trimEnd()}\n\n${block}\n`;
/** The links that the text has already, one per line. */
export const linksOf = text => (text.match(/\[comparison=[^\]]*\]([\s\S]*?)\[\/comparison\]/)?.[1].match(/[^\s,]+/g) ?? []).join('\n');

const NONE = 65535;                                                         // a frame with no VMAF, as the stars keep it
const KIND = { weakest: 'La més diferent', dark: 'Escena fosca', typical: 'Escena típica' };
function travels(t, snap) {
  if (snap.nas.state === 'off') return null;
  if (t.nas?.state !== 'done') return 'Si el títol va al NAS, les imatges hi van també.';
  return !t.nas.pictures ? 'Aniran al NAS al costat de l’encode.' : t.nas.pictures === 'done' ? 'També són al NAS, al costat de l’encode.' : `No han anat al NAS. ${t.nas.pictures}`;
}

/** One pair, large: a click on the picture, or the buttons, goes from one to the other in the same place. What was chosen stays from pair to pair. */
function look(url, pairs, score, i, side = 'source', real = false, focus = 'encode') {
  const p = pairs[i], NAMES = { source: 'Font', encode: 'Encode' }, pics = {}, seg = {}, label = h('b');
  const show = to => { side = to; label.textContent = NAMES[to]; for (const k in NAMES) { seg[k].setAttribute('aria-pressed', k === to); pics[k].classList.toggle('off', k !== to); } };
  for (const k in NAMES) {
    pics[k] = h('img', { src: `/api/v1${url}/${id(p[k])}`, alt: NAMES[k], draggable: 'false', onclick: () => !moved && show(k === 'source' ? 'encode' : 'source') });
    seg[k] = h('button', { type: 'button', 'data-k': k, onclick: () => show(k) }, NAMES[k]);
  }
  /** At its real size it moves with the mouse too, and that is not a click. */
  let held = null, moved = false;
  const stage = h('div.big-pair', { tabIndex: real ? 0 : -1, onpointerdown: e => { moved = false; held = real && e.pointerType === 'mouse' && [e.clientX, e.clientY, stage.scrollLeft, stage.scrollTop]; }, onpointerup: () => { held = null; }, onpointerleave: () => { held = null; },
    onpointermove: e => { if (!held) return; const [x, y, l, t] = held; moved ||= Math.hypot(e.clientX - x, e.clientY - y) > 4; stage.scrollTo(l + x - e.clientX, t + y - e.clientY); } }, pics.source, pics.encode);
  const go = (n, from) => pairs[n] && look(url, pairs, score, n, side, real, from), btn = (name, k, act, more) => h('button.btn', { type: 'button', 'data-k': k, onclick: act, ...more }, name);
  const size = btn('Mida real', 'real', () => { real = !real; size.setAttribute('aria-pressed', real); stage.classList.toggle('real', real); stage.tabIndex = real ? 0 : -1; if (real) stage.scrollTo((stage.scrollWidth - stage.clientWidth) / 2, (stage.scrollHeight - stage.clientHeight) / 2); }, { 'aria-pressed': String(real) });
  stage.classList.toggle('real', real); show(side);
  const d = dialog(`${i + 1} de ${pairs.length}. ${KIND[p.kind]}, ${p.ep ? p.ep + ', ' : ''}${clock(p.time)}${score.has(p) ? `, VMAF ${num(score.get(p), 1)}` : ''}`, h('button.btn.shut', { type: 'button', onclick: () => document.getElementById('dialog').close() }, 'Tanca'),
    h('div.viewer', { onkeydown: e => { const step = { ArrowLeft: -1, ArrowRight: 1 }[e.key], to = step < 0 ? 'source' : 'encode'; if (step && e.target.dataset.k in NAMES) { show(to); seg[to].focus(); } else if (step && e.target !== stage) { e.preventDefault(); go(i + step, e.target.dataset.k); } } }, h('div.big-frame', stage, label),
      h('div.actions', h('div.seg', seg.source, seg.encode), size, h('div.steps-two', btn('Anterior', 'prev', () => go(i - 1, 'prev'), { disabled: !i }), btn('Següent', 'next', () => go(i + 1, 'next'), { disabled: i === pairs.length - 1 })))));
  (d.querySelector(`[data-k="${focus}"]:not(:disabled)`) ?? seg.encode).focus();
}

/** text: {lang(), text(), put(block)} of the description, or null when it cannot change any more. The section has again(), for when that text changes. */
export async function imatges(t, app, text) {
  const url = `/titles/${id(t.id)}/pictures`; let d = await get(url), links = [], asked = 0; const score = new Map(); if (!d) return null;
  const box = h('section.compared'), wrong = h('p.wrong', { id: 'links-wrong', role: 'alert' }), count = h('p.muted.small', { id: 'links-count' }), status = h('p.muted');
  const area = h('textarea', { id: 'links', rows: 4, spellcheck: 'false', placeholder: 'https://…', 'data-k': 'links', 'aria-describedby': 'links-count links-wrong', oninput: () => { bad(''); pasted(); } }), bad = why => { wrong.textContent = why; count.hidden = !!why; area.setAttribute('aria-invalid', !!why); };
  const busy = (label, k, act, cls = '.btn') => { const b = h('button' + cls, { type: 'button', 'data-k': k, onclick: async () => { b.disabled = true; try { await act(); } catch (e) { notice(e.message, 12000); } b.disabled = false; } }, label); return b; };
  const wait = async () => { while (d?.state === 'making') { await new Promise(r => setTimeout(r, 500)); if (!box.isConnected) return; const had = d.pairs.length; try { d = await get(url); } catch { /* it will answer later */ } if (d?.state === 'making' && d.pairs.length !== had) { draw(); say(status.textContent); } } again(); measured(); say(d?.state === 'done' ? 'Les imatges ja hi són.' : 'No s’han pogut fer les imatges.'); };
  const take = label => busy(label, 'take', async () => { d = await post(url); draw(); wait(); });
  const block = async () => (await post(url + '/block', { links: area.value, lang: text.lang() })).block;
  const put = async () => {
    let made; try { made = await block(); } catch (e) { bad(e.message); return area.focus(); }
    bad(''); text.put(made); links = linksOf(made).split('\n'); draw(); say('La comparació ja és al text. Encara no està desada.');
  };
  /** Once there are enough links, the server says which picture each one is, and it shows under it before anything goes to the text. */
  const pasted = async () => {
    const two = d.pairs.length * 2, n = new Set(area.value.match(/https?:\/\/[^\s,[\]"'<>()]+/gi)).size, turn = ++asked; count.textContent = `${n} de ${two} enllaços`; let now = [];
    if (n >= two) try { now = linksOf(await block()).split('\n'); if (turn === asked) bad(''); } catch (e) { if (turn === asked) bad(e.message); }
    if (turn === asked && now.join() !== links.join()) { links = now; draw(); }
  };
  /** The VMAF of each of these frames, from the same file as the stars. */
  const measured = async () => { for (const ep of new Set(d?.pairs.map(p => p.ep))) { const e = app.entry(t.id, ep); if (e) try { const raw = words16(await stars(e.url)); for (const p of d.pairs) if (p.ep === ep && (raw[p.frame * 2] ?? NONE) !== NONE) score.set(p, raw[p.frame * 2] / 600); } catch { /* the pictures are worth seeing without it */ } } if (score.size) draw(); };
  const shape = e => { const i = e.target; if (i.naturalWidth) box.style.setProperty('--shape', `${i.naturalWidth} / ${i.naturalHeight}`); };
  const card = (p, i) => {
    const pic = [h('img', { src: `/api/v1/titles/${id(t.id)}/frame?${p.ep ? `ep=${id(p.ep)}&` : ''}n=${p.frame}`, alt: '', onload: shape }), h('span', `${i + 1}. ${KIND[p.kind]}`)], v = score.get(p);
    return h('li', d.state === 'done' ? h('button', { type: 'button', 'data-k': 'pair' + i, 'aria-label': `Mira la parella ${i + 1}: ${KIND[p.kind]}, ${clock(p.time)}`, onclick: () => look(url, d.pairs, score, i) }, pic) : pic,
      h('small', `${p.ep ? p.ep + ', ' : ''}${clock(p.time)}`), v == null ? null : h('small', h('i.dot-of', { style: { background: heat(v) } }), `VMAF ${num(v, 1)}`),
      links.length === d.pairs.length * 2 ? ['Font', 'Encode'].map((side, n) => { const u = links[i * 2 + n]; return h('small.link', h('span', side), h('a', { href: u, target: '_blank', rel: 'noreferrer', title: u }, u.split(/[?#]/)[0].split('/').pop())); }) : null);
  };
  const draw = () => {
    const n = d.pairs.length, two = n * 2;
    const at = document.activeElement?.dataset?.k, inside = box.contains(document.activeElement);
    if (d.state === 'making') status.textContent = `S’estan fent: ${n === 1 ? '1 feta' : `${n} fetes`}, de 5 com a màxim. Mentrestant pots continuar amb el text.`;
    box.replaceChildren(...[h('h2', 'Imatges comparatives'),
      ...(d.state === 'done' ? [
        h('p.muted', `${n === 1 ? 'Hi ha 1 parella' : `Hi ha ${n} parelles`} de fotogrames sencers, la font i l’encode. Prem-ne una per comparar-la en gran.${d.pairs.some(p => p.hdr) ? ' Són HDR passat a color normal, totes dues igual.' : ''}`),
        h('ol.pairs', d.pairs.map(card)),
        d.stale ? h('div.note.warn', h('p', 'Són d’abans de l’última verificació de l’encode. Per fer-ne de noves, esborra o mou abans aquesta carpeta.')) : null,
        h('p.path', { title: d.folder }, h('span', 'Són a ', d.folder.split(/[\\/]/).slice(-2).join(d.folder.includes('\\') ? '\\' : '/')), busy('Obre la carpeta', 'open', () => post(url + '/open'), '.quiet')),
        text ? h('div.links', h('label', { for: 'links' }, `Enllaços directes de les ${two} imatges`), h('p.muted.small', `Puja-les a un allotjament i enganxa’ls aquí, un per línia: primer la font i després l’encode de cada parella (${d.pairs[0].source}, ${d.pairs[0].encode}${n > 1 ? `, ${d.pairs[1].source}…` : ''}). Si l’allotjament manté el nom dels fitxers, no cal seguir l’ordre.`), area, count, wrong) : null,
        text ? h('div.actions', busy('Posa la comparació al text', 'block', put)) : null]
        : d.state === 'making' ? [status, h('ol.pairs', d.pairs.map(card), Array.from({ length: 5 - n }, (_, i) => h('li', { 'aria-hidden': 'true' }, h('i.empty' + (i ? '' : '.next')))))]
          : d.state === 'failed' ? [h('div.note.warn', h('p', d.reason)), h('div.actions', take('Torna-ho a provar'))]
            : [h('p.muted', 'Encara no n’hi ha. Són fins a 5 parelles de fotogrames sencers, la font i l’encode, per ensenyar-les on el publiquis.'), h('div.actions', take('Fes les imatges'))]),
      travels(t, app.snap) ? h('p.muted.small', travels(t, app.snap)) : null].filter(Boolean));
    if (inside && at) box.querySelector(`[data-k="${at}"]`)?.focus();
  };
  /** The links that the text has are the ones of the box, unless others are being pasted. */
  const again = () => { const saved = text ? linksOf(text.text()) : ''; if (!area.value) area.value = saved; if (d.pairs.length && text) pasted(); draw(); };
  again(); if (d.state === 'making') setTimeout(wait); else measured();
  return Object.assign(box, { again });
}
