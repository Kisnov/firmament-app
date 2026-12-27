// The running encode, as shown in Ara, in Títol and in the far view.
import { halted } from '../avis.js';
import { h, num, pct, span, ask, notice } from '../ui.js';
import { post, id } from '../api.js';

const TOOL = { encode: 'Encode', verify: 'Verificació', calibrate: 'Calibratge', crops: 'Crops', analyze: 'Anàlisi', survey: 'Anàlisi', elsewhere: 'Comparació dels àudios', series: 'Sèrie', auto: 'Flux automàtic', FLAC: 'Àudio a FLAC', audio_flac: 'Àudio a FLAC', chain: 'Encode i verificació', rehearse: 'Assaig de Dolby Vision', episodes: 'Crops dels episodis', audio: 'Àudio', tracks: 'Pistes', patch: 'Retoc', trim: 'Tall', moments: 'Crops', pair: 'Comparació de dos CRF' };
/** fps heard since the page opened, per run: enough to see a slowdown. */
const heard = new Map();
function pulse(a) {
  const k = a.titleId + (a.ep ?? ''), l = heard.get(k) ?? []; if (a.fps && l.at(-1)?.[0] !== a.lastNews) l.push([a.lastNews, a.fps]); if (l.length > 90) l.shift(); heard.set(k, l); const v = l.map(p => p[1]); if (l.length < 6 || Math.max(...v) - Math.min(...v) < .02 * v[0]) return null;      // a flat line says nothing
  const hi = Math.max(...v) * 1.1, W = 120, H = 26;
  return h('svg.pulse', { viewBox: `0 0 ${W} ${H}`, role: 'img', 'aria-label': `Velocitat: entre ${num(Math.min(...v), 1)} i ${num(Math.max(...v), 1)} fps` }, h('polyline', { points: v.map((y, i) => `${i / (v.length - 1) * W},${H - y / hi * (H - 3)}`).join(' '), fill: 'none', stroke: '#bfd6ff', 'stroke-width': 1.5, 'vector-effect': 'non-scaling-stroke' }));
}
export const ends = (now, eta) => { const d = new Date((now + eta) * 1000), t = d.toLocaleTimeString('ca', { hour: '2-digit', minute: '2-digit' }), days = Math.round((new Date(d).setHours(0, 0, 0, 0) - new Date(now * 1000).setHours(0, 0, 0, 0)) / 864e5); return (days === 1 ? 'demà a les ' : days > 1 ? d.toLocaleDateString('ca', { weekday: 'long' }) + ' a les ' : 'cap a les ') + t; };
/** The last line of a log, in words, when it says how far a calibration is. */
const said = l => { const down = /trying CRF (\d+)$/.exec(l ?? ''); if (down) return `Cap CRF mesurat no arriba a l’objectiu: ara prova el ${down[1]}.`; const m = /^min\s+(\d+) .*?CRF ([\d.]+)\s+VMAF\s+([\d.]+)/.exec(l ?? ''); return m ? `Última prova: minut ${m[1]}, CRF ${m[2].replace('.', ',')}, VMAF ${num(+m[3], 1)}.` : null; };
export const toolName = t => TOOL[t] ?? t ?? 'Feina';

/** A redraw must not start the movement again. */
const beat = () => ({ 'animation-delay': `-${Math.round(performance.now() % 3600)}ms` });

export function live(a, title, now) {
  const stage = a.stage === 'auto' ? 'Preparant' : toolName(a.stage ?? a.tool), chunks = a.chunks || 0;
  const big = a.waiting ? 'Esperant' : a.joining ? 'Unint' : a.pct != null ? pct(a.pct) : a.stage === 'rehearse' ? 'En marxa' : stage;
  const trial = a.stage === 'rehearse', after = a.stage === 'crops' && a.expected, second = trial && /trying/.test(a.lastLine);
  const line = a.waiting ? `${num(a.done)} de ${num(a.expected)} fets. Esperant més fonts; torna a mirar cada 5 min.`
    : a.joining ? 'S’ajunten els chunks i es munta el fitxer final.'
    : a.stage === 'rehearse' ? `${second ? 'Prova les metadades en un tros curt del començament' : 'Llegeix les metadades de tota la font'}. ${a.pct == null ? `Hi treballa des de fa ${span(Math.max(0, now - a.since))}. ` : ''}Si falla, l’encode no comença.`
    : after ? `Compara amb la font ${a.expected === 1 ? 'l’episodi acabat' : `els episodis acabats: ${num(a.done + 1)} de ${num(a.expected)}`}.`
    : chunks ? a.total && a.pct != null ? `Frame ${num(Math.round(a.pct * a.total))} de ${num(a.total)}, chunk\u00a0${a.chunk}\u00a0de\u00a0${chunks}` : `Chunk ${a.chunk} de ${chunks}` : a.stage === 'elsewhere' ? 'Busca si alguna pista sona a una altra escena. Només llegeix la font.' : a.stage === 'FLAC' ? 'Es comprova que quedi exactament igual que l’original. Són uns minuts.' : a.tool === 'series' && !a.ep ? 'Comprovant que els fitxers siguin sencers. Triga mig minut.' : said(a.lastLine) ?? (a.lastLine ? 'En marxa. El detall és als registres del títol.' : 'En marxa. Encara no ha escrit res.');
  const act = (fn, done) => async () => { try { await fn(); notice(done); } catch (e) { notice(e.message); } };
  const stopNow = async () => {
    if (await ask('Atura ara?', chunks ? 'Es perdrà el chunk en curs. Els acabats es conserven i podràs reprendre des d’allà.' : after ? 'Els crops ja fets es conserven. Els que faltin es poden fer després, des de la sèrie.' : 'La feina en curs s’haurà de tornar a començar.', 'Atura ara', true))
      act(async () => { halted.add(a.runId); try { await post(`/runs/${id(a.runId)}/stop`); } catch (e) { halted.delete(a.runId); throw e; } }, 'Aturat.')();
  };
  const fill = i => i + 1 < a.chunk || a.joining ? 100 : i + 1 === a.chunk ? Math.min(100, Math.max(0, (a.pct * chunks - i) * 100)) : 0;
  return h('section.live',
    trial ? h('p.step', `Assaig de Dolby Vision, pas ${second ? 2 : 1} de 2`) : null,
    h('div.row-between', h('div.big' + (/\d/.test(big) ? '' : '.word'), big), h('div', { style: { 'text-align': 'right' } },
      a.eta != null && !a.waiting ? [h('div.ends', trial ? `Temps restant: ${span(a.eta)}` : `Acaba ${ends(now, a.eta)}`), h('div.muted', trial ? 'i després, l’encode' : `Temps restant: ${span(a.eta)}`)] : null, a.fps ? h('div.muted.fps', pulse(a), `${num(a.fps, 1)} fps`) : null)),
    chunks ? h('div.track', { role: 'progressbar', 'aria-label': 'Encode', 'aria-valuemin': 0, 'aria-valuemax': 100, 'aria-valuenow': Math.round((a.pct ?? 0) * 100) },
      Array.from({ length: chunks }, (_, i) => h('i', h('b', { style: { width: fill(i) + '%' } })))) : null,
    trial ? h('div.track', { 'aria-hidden': 'true' }, h('i', h('b' + (a.pct == null ? '.busy' : ''), { style: a.pct == null ? beat() : { width: a.pct * 100 + '%' } }))) : null,
    h('p.muted', [a.ep ? `${a.ep}, ${stage.toLowerCase()}. ` : big === stage || trial ? '' : stage + '. ', line].join('')),
    a.expected && !after ? h('p.muted', `Episodi ${num(Math.min(a.done + 1, a.expected))} de ${num(a.expected)}. ${a.etaAll != null ? `Tota la sèrie: ${span(a.etaAll)}.` : 'Temps total: encara sense dades.'}`) : null,
    a.stale && a.lastNews ? h('p.note.warn', `Sense notícies des de fa ${span(now - a.lastNews)}. ${a.stage === 'encode' ? 'Pot estar unint chunks o haver-se aturat' : 'Pot haver-se aturat'}.`) : null,
    title?.stopPending ? h('p.note', `S’aturarà en acabar ${a.ep ?? 'l’episodi'}.`) : null,
    h('div.actions',
      a.expected && !after && !title?.stopPending ? h('button.btn', { onclick: act(() => post(`/titles/${id(a.titleId)}/stop-after-episode`), 'S’aturarà en acabar l’episodi.') }, 'Atura en acabar l’episodi') : null,
      a.runId && !a.external ? h('button.btn', { onclick: stopNow }, trial ? 'Atura l’assaig' : a.stage === 'encode' ? 'Atura l’encode' : 'Atura ara') : null,
      a.external ? h('p.muted.small.outside', 'Engegat des de fora: atura’l a la seva finestra.') : null));
}
