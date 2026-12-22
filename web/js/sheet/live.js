// The running encode, as shown in Ara, in Títol and in the far view.
import { h, num, pct, span, ask, notice } from '../ui.js';
import { post, id } from '../api.js';

const TOOL = { encode: 'Encode', verify: 'Verificació', calibrate: 'Calibratge', crops: 'Crops', analyze: 'Anàlisi', survey: 'Anàlisi', series: 'Sèrie', auto: 'Flux automàtic', FLAC: 'Àudio a FLAC', audio_flac: 'Àudio a FLAC', chain: 'Encode i verificació', episodes: 'Crops dels episodis', audio: 'Àudio', patch: 'Retoc', trim: 'Tall', moments: 'Crops' };
/** fps heard since the page opened, per run: enough to see a slowdown. */
const heard = new Map();
function pulse(a) {
  const k = a.titleId + (a.ep ?? ''), l = heard.get(k) ?? []; if (a.fps && l.at(-1)?.[0] !== a.lastNews) l.push([a.lastNews, a.fps]); if (l.length > 90) l.shift(); heard.set(k, l); if (l.length < 6) return null;
  const v = l.map(p => p[1]), hi = Math.max(...v) * 1.1, W = 120, H = 26;
  return h('svg.pulse', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': `Velocitat: entre ${num(Math.min(...v), 1)} i ${num(Math.max(...v), 1)} fps` }, h('polyline', { points: v.map((y, i) => `${i / (v.length - 1) * W},${H - y / hi * (H - 3)}`).join(' '), fill: 'none', stroke: '#bfd6ff', 'stroke-width': 1.5, 'vector-effect': 'non-scaling-stroke' }));
}
export const ends = (now, eta) => { const d = new Date((now + eta) * 1000), t = d.toLocaleTimeString('ca', { hour: '2-digit', minute: '2-digit' }), days = Math.round((new Date(d).setHours(0, 0, 0, 0) - new Date(now * 1000).setHours(0, 0, 0, 0)) / 864e5); return (days === 1 ? 'demà a les ' : days > 1 ? d.toLocaleDateString('ca', { weekday: 'long' }) + ' a les ' : 'cap a les ') + t; };
export const toolName = t => TOOL[t] ?? t ?? 'Feina';

export function live(a, title, now) {
  const stage = toolName(a.stage ?? a.tool), chunks = a.chunks || 0;
  const big = a.waiting ? 'Esperant' : a.joining ? 'Unint' : a.pct != null ? pct(a.pct) : stage;
  const line = a.waiting ? `${num(a.done)} de ${num(a.expected)} fets. Esperant més fonts; torna a mirar cada 5 min.`
    : a.joining ? 'S’ajunten els chunks i es munta el fitxer final.'
    : chunks ? a.total && a.pct != null ? `Frame ${num(Math.round(a.pct * a.total))} de ${num(a.total)}, chunk ${a.chunk} de ${chunks}` : `Chunk ${a.chunk} de ${chunks}` : a.tool === 'series' && !a.ep ? 'Comprovant que els fitxers siguin sencers. Triga mig minut.' : a.lastLine || 'En marxa. Encara no ha escrit res.';
  const act = (fn, done) => async () => { try { await fn(); notice(done); } catch (e) { notice(e.message); } };
  const stopNow = async () => {
    if (await ask('Atura ara?', chunks ? 'Es perdrà el chunk en curs. Els acabats es conserven i podràs reprendre des d’allà.' : 'La feina en curs s’haurà de tornar a començar.', 'Atura ara'))
      act(() => post(`/runs/${id(a.runId)}/stop`), 'Aturat.')();
  };
  const fill = i => i + 1 < a.chunk || a.joining ? 100 : i + 1 === a.chunk ? Math.min(100, Math.max(0, (a.pct * chunks - i) * 100)) : 0;
  return h('section.live',
    h('div.row-between', h('div.big', big), h('div', { style: { 'text-align': 'right' } },
      a.eta != null && !a.waiting ? [h('div.ends', `Acaba ${ends(now, a.eta)}`), h('div.muted', `Queden uns ${span(a.eta)}`)] : null, a.fps ? h('div.muted.fps', pulse(a), `${num(a.fps, 1)} fps`) : null)),
    chunks ? h('div.track', { role: 'progressbar', 'aria-label': 'Encode', 'aria-valuemin': 0, 'aria-valuemax': 100, 'aria-valuenow': Math.round((a.pct ?? 0) * 100) },
      Array.from({ length: chunks }, (_, i) => h('i', h('b', { style: { width: fill(i) + '%' } })))) : null,
    h('p.muted', [a.ep ? `${a.ep}, ${stage.toLowerCase()}. ` : big === stage ? '' : stage + '. ', line].join('')),
    a.expected ? h('p.muted', `Episodi ${num(Math.min(a.done + 1, a.expected))} de ${num(a.expected)}. ${a.etaAll != null ? `Tota la sèrie: uns ${span(a.etaAll)}.` : 'Temps total: encara sense dades.'}`) : null,
    a.stale && a.lastNews ? h('p.note.warn', `Sense notícies des de fa ${span(now - a.lastNews)}. ${a.stage === 'encode' ? 'Pot estar unint chunks o haver-se aturat' : 'Pot haver-se aturat'}.`) : null,
    title?.stopPending ? h('p.note', `S’aturarà en acabar ${a.ep ?? 'l’episodi'}.`) : null,
    h('div.actions',
      a.expected && !title?.stopPending ? h('button.btn', { onclick: act(() => post(`/titles/${id(a.titleId)}/stop-after-episode`), 'S’aturarà en acabar l’episodi.') }, 'Atura en acabar l’episodi') : null,
      a.runId && !a.external ? h('button.btn', { onclick: stopNow }, 'Atura ara') : null,
      a.external ? h('p.muted.small.outside', 'Engegat des de fora: atura’l a la seva finestra.') : null));
}
