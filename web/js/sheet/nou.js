// New title: pick a source, then the decisions that belong to a person. Proposals follow the workspace's naming standard.
import { h, num, size, day, span, clock, lower, state, notice, words } from '../ui.js';
import { get, post, run, id } from '../api.js';
import { go, verb } from './cua.js';
import { dots } from './charts.js';
import { boxes, retall } from './retall.js';
import { scene } from './escena.js';
import { outline, surveyed, shared, follower, differences, presence, ranges } from './serie.js';

const E = encodeURIComponent;
export const fps = v => num(v, Number.isInteger(+v.toFixed(3)) ? 0 : 3);
export const LANGS = [['cat', 'Català'], ['spa', 'Castellano'], ['es-419', 'Latino'], ['eng', 'English'], ['jpn', '日本語'], ['eus', 'Euskara'], ['glg', 'Galego'], ['fra', 'Français'], ['ita', 'Italiano'], ['deu', 'Deutsch'], ['por', 'Português'], ['kor', '한국어'], ['zho', '中文']];
export const PROFILES = [
  ['film', 'Pel·lícula amb gra', 'calibrat.'], ['digital', 'Imatge real neta', 'punt de partida, sense calibrar.'],
  ['anim2d', 'Anime i dibuixos', 'calibrat.'], ['anim3d', 'Animació 3D', 'calibrat.'],
];

// ---- track proposals ----
const LANG = { cat: ['Català', 'Forçats', 'Complets', 'Comentaris'], spa: ['Castellano', 'Forzados', 'Completos', 'Comentarios'], 'es-419': ['Latino', 'Forzados', 'Completos', 'Comentarios'], eng: ['English', 'Forced', 'Full', 'Commentary'], jpn: ['日本語', 'Forced', 'Full', 'Commentary'], glg: ['Galego', 'Forzados', 'Completos', 'Comentarios'] };
/** The words for a track in its own language; English ones after its name where we have no others. */
const own = l => LANG[l] ?? (LANGS.some(([k]) => k === l) ? [LANGS.find(([k]) => k === l)[1], 'Forced', 'Full', 'Commentary'] : null);
const ALIAS = { ca: 'cat', es: 'spa', en: 'eng', ja: 'jpn', 'es-ES': 'spa', 'es-MX': 'es-419' };
const some = (n, one, many) => `${num(n)} ${n === 1 ? one : many}`;
const lang = l => ALIAS[l] ?? l ?? 'und';
function codec(c = '') {
  if (/E-AC-3/i.test(c)) return /atmos/i.test(c) ? 'DD+ Atmos' : 'DD+';
  if (/AC-3/i.test(c)) return 'DD';
  if (/TrueHD/i.test(c)) return /atmos/i.test(c) ? 'TrueHD Atmos' : 'TrueHD';
  if (/DTS-HD Master/i.test(c)) return 'DTS-HD MA'; if (/DTS-HD High/i.test(c)) return 'DTS-HD HRA'; if (/DTS:X/i.test(c)) return 'DTS:X'; if (/DTS/i.test(c)) return 'DTS';
  if (/PCM/i.test(c)) return 'LPCM'; if (/PGS/i.test(c)) return 'PGS'; if (/SRT|SubRip/i.test(c)) return 'SRT'; if (/ASS|SSA|SubStation/i.test(c)) return 'ASS';
  return /^(FLAC|AAC|Opus|MP3)/i.exec(c)?.[1].toUpperCase().replace('OPUS', 'Opus') ?? c;
}
/** FLAC keeps all of a DTS-HD MA track, but not the objects of DTS:X, that mkvmerge calls the same (`profile` = what ffprobe says). */
export const exact = t => t.profile === 'DTS-HD MA', objects = t => /DTS:X/.test(t.profile ?? '');
/** The name of a track after it goes to FLAC, or comes back. What the person wrote besides stays. */
export const recoded = (name, flac) => flac ? name.replace(/\bDTS-HD MA\b/, 'FLAC') : name.replace(/\bFLAC\b/, 'DTS-HD MA');
const chan = n => ({ 1: '1.0', 2: '2.0', 3: '2.1', 6: '5.1', 7: '6.1', 8: '7.1' })[n] ?? (n ? String(n) : '');
export function nameOf(t) {
  const L = own(lang(t.language)); if (!L) return t.name ?? '';
  if (t.type === 'audio') return [t.commentary ? L[3] : L[0], t.flac ? 'FLAC' : codec(t.codec), chan(t.channels)].filter(Boolean).join(' ');
  return `${t.commentary ? L[3] : L[0]} ${t.hi ? 'SDH' : t.forced ? L[1] : L[2]} (${codec(t.codec)})`;
}
const rank = t => { const i = ['cat', 'spa'].indexOf(lang(t.language)); return i >= 0 ? i : t.original ? 2 : 3; }, kind = t => t.commentary ? 3 : t.forced ? 0 : t.hi ? 2 : 1;
/** Which of two tracks of the same type goes first, as a sort does. */
export const order = (a, b) => (a.type === 'audio' ? a.commentary - b.commentary : kind(a) - kind(b)) || rank(a) - rank(b);
/** Tracks with a proposed name, flags, order and, when one is dropped, the reason. */
export function propose(tracks) {
  const out = tracks.filter(t => t.type !== 'video').map(t => { const said = t.words ?? t.name ?? ''; return { ...t, was: t.was ?? t.name, language: lang(t.language), forced: t.type === 'subtitles' && (t.forced || /for[cçz]|forced/i.test(said)), hi: t.hi || /\bSDH\b|\bsord[oae]?s\b|\bdeaf\b/i.test(said), commentary: t.commentary || /comment|comenta/i.test(said), keep: true, default: false }; });
  for (const t of out) {
    t.name = nameOf(t);
    if (t.language === 'und') t.why = 'Idioma sense identificar. Escolta-la i tria.';
    if (t.type === 'subtitles' && codec(t.codec) === 'PGS') {
      const twins = out.filter(o => o !== t && o.type === 'subtitles' && codec(o.codec) === 'SRT' && o.language === t.language && o.forced === t.forced && o.hi === t.hi && o.commentary === t.commentary);
      if (twins.some(o => t.events && o.events && Math.abs(t.events / o.events - 2) < .35)) { t.keep = false; t.why = 'Es treu: ja hi ha el mateix subtítol en SRT.'; }
      else if (twins.length) t.why = 'Potser és el mateix que el SRT, però no quadra o no es pot comptar. Compara-ho.';
    }
    const whole = codec(t.codec) === 'DTS' && out.find(o => o.type === 'audio' && /^DTS[-:]/.test(codec(o.codec)) && o.language === t.language && o.commentary === t.commentary && o.channels >= t.channels);
    if (whole) t.why ??= `Potser és la còpia que el ${codec(whole.codec)} ja porta a dins, o una altra mescla. Compara-les.`;
  }
  const audio = out.filter(t => t.type === 'audio').sort(order), subs = out.filter(t => t.type === 'subtitles').sort(order);
  const main = audio.find(t => !t.commentary && t.language !== 'und'); if (main) main.default = true;
  const f = subs.find(t => t.keep && t.forced && t.language === main?.language); if (f) f.default = true;
  return [...audio, ...subs];
}

export const MEANS = { default: 'El que es posa sol en obrir el fitxer', original: 'La llengua en què es va rodar', forced: 'Només tradueix cartells i frases en una altra llengua', hi: 'Per a persones sordes: també diu els sorolls', commentary: 'Comentaris del director o de l’equip' };
export const FLAGS = { audio: [['default', 'Per defecte'], ['commentary', 'Comentaris'], ['original', 'Original']], subtitles: [['default', 'Per defecte'], ['commentary', 'Comentaris'], ['forced', 'Forçats'], ['hi', 'SDH']] };
/** How much a subtitle track holds, and the episodes where it is empty. Pictures (PGS) come in pairs, one to show and one to clear: about half of them are seen. */
export function amount(t) {
  const n = t.type === 'subtitles' && (t.lines ?? (t.events == null ? null : [t.events, t.events])); if (!n) return null;
  const pics = codec(t.codec) === 'PGS', [a, b] = pics ? n.map(x => Math.round(x / 2)) : n, unit = ['subtítol', 'subtítols'];
  return !n[1] ? 'Buida' : `${pics ? '≈ ' : ''}${a === b ? some(a, ...unit) : `${num(a)} a ${num(b)}`}${t.lines && (a !== b || t.empty?.length) ? ' per episodi' : ''}${pics ? ', en imatges' : ''}`;
}
/** An episode where every track is empty is said once, above; here, what is of this track only stands out. */
const hollow = t => t.empty?.length && t.lines?.[1] ? h('span', { class: t.forced || t.empty.every(e => t.silent?.includes(e)) ? null : 'miss' }, `, buida a ${at(t.empty)}`) : null;
const at = eps => `${eps.length === 1 && /E\d+$/.test(eps[0]) ? 'l’' : ''}${ranges(eps)}`;
/** The episodes where no subtitle track has anything, though they have tracks. */
export function silent(tracks) {
  const l = tracks.filter(t => t.type === 'subtitles' && !t.forced && t.lines); return l.length ? (l[0].empty ?? []).filter(e => l.every(t => t.empty?.includes(e))) : [];
}
export const canPeek = t => t.type === 'subtitles' && ['SRT', 'ASS', 'PGS'].includes(codec(t.codec));
/** Sounds and who speaks, as in server/subs.py. */
const NOISE = /\[[^\]]+\]|\([^)]+\)|(?<=^-?\s*)[A-ZÀ-Ý][A-ZÀ-Ý .'’\d]+:/gm;
/** The text with those parts marked. */
const noisy = text => { const out = []; let at = 0; for (const m of text.matchAll(NOISE)) { out.push(text.slice(at, m.index), h('mark', m[0])); at = m.index + m[0].length; } return [...out, text.slice(at)]; };
/** Some lines of a track, from its first to its last, or its pictures. `mark`: what marks it as a track for the deaf, when it is not. */
export function lines({ count, noise, rows }, mark, language) {
  if (count && !rows.length) return [h('p.small.muted', 'No se n’ha pogut dibuixar cap.')];
  if (rows[0]?.image) return [h('ol.drawn', rows.map(r => h('li', h('time', clock(r.t)), h('img', { src: r.image, alt: `El subtítol de ${clock(r.t)}, en imatge`, width: Math.round(r.w * .45), height: Math.round(r.h * .45) })))),
    count > rows.length ? h('p.small.muted', 'Amb unes quantes imatges no se sap si tots són forçats: tingues en compte també quants n’hi ha.') : null].filter(Boolean);
  const deaf = noise / count >= .1;
  return [deaf ? h('p.small.hue', mark ? h('b', 'Sembla per a persones sordes. ') : null, `${num(noise)} de ${num(count)} diuen sorolls o qui parla: són les parts marcades.`) : null, deaf && mark ? h('button.btn.mark', { type: 'button', onclick: mark }, 'Marca-la com a SDH') : null,
    h('ol', { lang: language }, rows.map(r => h('li', h('time', clock(r.t)), h('span', deaf ? noisy(r.text) : r.text))))].filter(Boolean);
}
/** How many of them are shown. */
export const shown = ({ count, rows }) => (!count ? 'Cap subtítol amb text.' : count <= rows.length ? `${count === 1 ? 'L’únic subtítol' : `Els ${num(count)} subtítols`} que té.` : `${num(rows.length)} dels ${num(count)} subtítols, repartits de principi a final.`);
/** The tracks of a file, audio and subtitles apart: what each one is called, how it is marked and in which order they go. `peek(t, ep)` reads what a text track says; `peek.eps`, the episodes to choose from, and `peek.ep` the first one. `flac`: whether a track can be asked to go to FLAC. `after`: what goes below the audio. */
export function trackTable(tracks, onchange, first, peek, flac, after) {
  const box = h('div'), focus = k => { const el = box.querySelector(`[data-k="${k}"]`); (el?.disabled ? el.parentNode.querySelector('button:not(:disabled)') : el)?.focus({ preventScroll: true }); };
  /** What the kept tracks add to the final file, and what is saved by leaving the others out. */
  const fact = (k, bytes, what) => h('div', h('dt', k), h('dd', size(bytes), h('small', what)));
  const total = () => {
    const sum = on => tracks.filter(t => !t.keep === !on).reduce((a, t) => a + (t.bytes ?? 0), 0), left = tracks.filter(t => !t.keep), dumb = tracks.filter(t => t.keep && t.type === 'audio' && t.bytes == null).length;
    return !tracks.some(t => t.bytes) ? null : h('div.weigh', { role: 'status' }, h('dl.facts', fact('Pistes que conserves', sum(true), `${num(tracks.length - left.length)} de ${num(tracks.length)}`), left.length ? fact(left.length === 1 ? 'La que treus' : 'Les que treus', sum(false), left.length < 4 ? words(left.map(t => t.name || `pista ${t.tid}`)) : `${num(left.length)} pistes`) : null),
      h('p.muted.small', 'El CRF no les fa més petites.', dumb ? ` No hi compta ${dumb === 1 ? 'una pista d’àudio, que no diu' : `${num(dumb)} pistes d’àudio, que no diuen`} quant pesa${dumb === 1 ? '' : 'n'}.` : null, tracks.some(t => t.keep && t.flac) ? ' El que passa a FLAC hi compta pel que pesa ara: el pes nou només se sap quan està fet.' : null));
  };
  const top = Math.max(...tracks.map(t => t.bytes ?? 0));
  const draw = () => { const act = document.activeElement, k = box.contains(act) ? act.dataset.k : null; box.replaceChildren(...['audio', 'subtitles'].filter(x => tracks.some(t => t.type === x)).flatMap(x => [table(x), first && x === 'audio' && !after && !tracks.some(t => t.type === x && t.keep && t.original) ? h('p.muted.small.unmarked', 'Cap pista marcada com a original. La font no ho diu: marca-la tu si ho saps.') : null, x === 'audio' && flac && tracks.some(t => t.type === x && t.keep && (exact(t) || t.flac)) ? h('p.muted.small.unmarked', 'En FLAC, una pista DTS-HD MA sona exactament igual, i la llegeixen els televisors que no poden amb el DTS.') : null, x === 'audio' && tracks.some(t => t.type === 'subtitles') ? after : null]).concat(total(), tracks.some(t => t.type === 'subtitles') ? null : after).filter(Boolean)); if (k) focus(k); else if (box.contains(act)) act.focus({ preventScroll: true }); };
  /** Two kept tracks with one name cannot be told apart in a player. Said in place: drawing again would take the button that is being pressed. */
  const same = t => t.keep && !!t.name && tracks.slice(0, tracks.indexOf(t)).some(o => o.keep && o.type === t.type && o.name.trim() === t.name.trim()), named = () => { for (const el of box.querySelectorAll('.same')) el.hidden = !same(tracks.find(t => String(t.tid) === el.dataset.t)); };
  const twin = t => tracks.find(o => o !== t && o.keep && ['type', 'language', 'forced', 'hi', 'commentary'].every(k => (o[k] || false) === (t[k] || false)));
  /** The name that goes with its marks, unless a kept track has it already: then the old one stays, that tells them apart. */
  const renew = t => { const n = nameOf(t); if (!tracks.some(o => o !== t && o.keep && o.type === t.type && o.name.trim() === n)) t.name = n; };
  const fill = t => t.peek?.done && t.peek.body.replaceChildren(...lines(t.peek.done, t.hi ? null : () => { t.hi = true; renew(t); draw(); onchange?.(t); focus(`${t.tid}:peek`); }, t.language));
  const look = async t => {
    if (t.peek?.open) { t.peek.open = false; return draw(); }
    // The cell is filled where it stands: reading takes long, and drawing the table again would lose a name half written.
    const p = t.peek ??= { ep: peek.ep, said: h('p.small.muted', { role: 'status' }), body: h('div') };
    if (peek.eps?.length > 1) p.pick ??= h('select', { 'aria-label': 'Episodi que es mira', onchange: e => { p.ep = e.target.value; learn(t); } }, peek.eps.map(e => h('option', { value: e, selected: e === p.ep }, `${ranges([e])}${t.empty?.includes(e) ? ', buida' : ''}`)));
    p.open = true; draw(); if (!p.done && !p.busy) learn(t);
  };
  const learn = async t => {
    const p = t.peek, ep = p.ep; p.busy = true; p.done = null; p.body.replaceChildren(); p.said.textContent = `Llegint els subtítols de la font. ${codec(t.codec) === 'PGS' ? 'Sol trigar uns segons.' : 'En un 4K pot trigar mig minut.'}`;
    const read = await peek(t, ep).catch(x => x); if (p.ep !== ep) return;       // another episode was chosen meanwhile
    p.busy = false; if (read instanceof Error) return p.said.replaceChildren(state('bad', read.message)); p.done = read; p.said.textContent = shown(read); fill(t);
  };
  const row = t => {
    const i = tracks.indexOf(t), k = c => `${t.tid}:${c}`, what = t.name || `pista ${t.tid}`, holds = amount(t), say = peek && canPeek(t) && !(t.lines ? !t.lines[1] : t.events === 0); if (t.peek?.open) fill(t);
    const upd = (key, v, rename) => { t[key] = v; if (key === 'default' && v) tracks.forEach(o => { if (o !== t && o.type === t.type) o.default = false; }); if (rename) key === 'language' ? t.name = nameOf(t) : renew(t); draw(); onchange?.(t); };
    const move = (d, c) => { const j = i + d; if (tracks[j]?.type !== t.type) return; [tracks[i], tracks[j]] = [tracks[j], tracks[i]]; draw(); onchange?.(); focus(k(c)); };
    const tick = (key, l, rename) => h('label.flag' + (key === 'keep' ? '' : '.chip'), { title: MEANS[key] }, h('input', { type: 'checkbox', checked: !!t[key], 'data-k': k(key), 'aria-label': `${l}: ${what}`, onchange: e => upd(key, e.target.checked, rename) }), h('span', l));
    const lossless = !flac || !t.keep ? null : exact(t) || t.flac ? h('label.flac.small', h('input', { type: 'checkbox', checked: !!t.flac, 'data-k': k('flac'), 'aria-label': `Passa a FLAC: ${what}`, onchange: e => { t.name = recoded(t.name, e.target.checked); upd('flac', e.target.checked); } }), h('span', 'Passa-la a FLAC, sense pèrdua'))
      : objects(t) ? h('div.small.muted', 'Porta DTS:X. Es copia tal com és: en FLAC perdria el so amb objectes.') : null;
    return [h('tr', { class: [t.keep ? '' : 'off', t.peek?.open ? 'opened' : ''].filter(Boolean).join(' ') || null }, h('td', tick('keep', 'Conserva')),
      h('td', h('input', { type: 'text', value: t.name, 'data-k': k('name'), 'aria-label': `Nom de la pista ${t.tid}`, onchange: e => { t.name = e.target.value; named(); onchange?.(t); } }), h('div.small.miss.same', { 'data-t': t.tid, hidden: !same(t) }, 'Ja hi ha una pista amb aquest nom: canvia-li, o al reproductor no les distingiràs.'), h('div.muted.small', t.from ? [h('span.from', t.from), ' '] : null, [t.names?.length > 1 ? `Ara ${t.was}` : t.was ? `Es deia «${t.was}»` : null, `${t.codec}${t.kbps ? `, ${num(t.kbps)}\u00a0kb/s` : ''}`].filter(Boolean).join('. ')), t.type === 'audio' && t.bytes !== undefined ? h('div.heft.small', t.bytes == null ? h('span.muted', 'No diu quant pesa') : [h('b', `${t.rough ? '≈ ' : ''}${size(t.bytes)}`), h('i', { 'aria-hidden': 'true', style: { '--w': t.bytes / top } }), t.flac ? h('span.muted', 'ara, en DTS') : null, t.names ? h('span.muted', ' entre tots els episodis') : null]) : null, lossless, t.warned ? h('button.quiet.small.warned', { type: 'button', onclick: t.warned.show }, state('warn', t.warned.text)) : null, holds || say ? h('div.holds.small', holds ? h('span.muted', holds, hollow(t)) : null, say ? h('button.quiet', { type: 'button', 'data-k': k('peek'), 'aria-expanded': String(!!t.peek?.open), 'aria-label': `Mira què diu: ${what}`, onclick: () => look(t) }, 'Mira què diu') : null) : null, t.why && (t.keep || !t.why.startsWith('Potser és la còpia')) ? h('div.small.why.' + (t.keep ? 'miss' : 'muted'), t.why) : t.keep ? null : twin(t) ? h('div.small.muted', `Ja hi va «${twin(t).name}», del mateix idioma.`) : null),
      h('td', h('select.lang', { 'data-k': k('language'), 'aria-label': `Idioma: ${what}`, onchange: e => { t.why = null; upd('language', e.target.value, true); } }, t.language === 'und' ? h('option', { value: 'und', selected: true }, 'Tria’l') : null, [...LANGS, ...(t.language === 'und' || LANGS.some(l => l[0] === t.language) ? [] : [[t.language, t.language]])].map(([v, n]) => h('option', { value: v, selected: v === t.language }, n)))),
      h('td.marks', h('div', FLAGS[t.type].map(([key, l]) => tick(key, l, key !== 'default' && key !== 'original')))),
      h('td.order', [['up', 'Puja', 'M3 10l5-5 5 5', -1], ['down', 'Baixa', 'M3 6l5 5 5-5', 1]].map(([c, l, p, d]) => h('button.mini', { type: 'button', 'data-k': k(c), 'aria-label': `${l}: ${what}`, title: l, disabled: tracks[i + d]?.type !== t.type, onclick: () => move(d, c) }, h('svg', { viewBox: '0 0 16 16', 'aria-hidden': 'true' }, h('path', { d: p, fill: 'none', stroke: 'currentColor', 'stroke-width': 2, 'stroke-linecap': 'round', 'stroke-linejoin': 'round' })))))), t.peek?.open ? h('tr.saying', h('td'), h('td', { colSpan: 4 }, h('div', h('div.which', t.peek.pick, t.peek.said), t.peek.body))) : null];
  };
  const table = type => h('table.tracks', h('caption', type === 'audio' ? 'Àudio' : 'Subtítols'), h('colgroup', ['c-keep', '', 'c-lang', 'c-marks', 'c-order'].map(c => h('col', { class: c || null }))),
    h('thead', h('tr', [h('th', { scope: 'col' }, 'Conserva'), h('th', { scope: 'col' }, 'Nom'), h('th', { scope: 'col' }, 'Idioma'), h('th', { scope: 'col' }, 'Marques'), h('th.order', { scope: 'col' }, 'Ordre')])), h('tbody', tracks.filter(t => t.type === type).map(row)));
  draw(); return Object.assign(box, { draw });
}

// ---- screens ----
/** A release file name, read as a person would: title, episode, and the technical tags apart. */
export function readable(path) {
  const base = path.split('/').pop().replace(/\.[^.]+$/, ''), tags = [...base.matchAll(/\[([^\]]+)\]/g)].map(m => m[1]).filter(t => !/^tmdbid/i.test(t)), plain = base.replace(/\s*\[[^\]]*\]/g, ' ').replace(/\s+-\s*$|-\w+$/, '').replace(/\s+/g, ' ').trim();
  const ep = /S\d+E\d+/i.exec(plain)?.[0].toUpperCase(), title = (ep ? plain.slice(0, plain.search(/S\d+E\d+/i)) : plain).replace(/[\s-]+$/, ''), rest = ep ? plain.slice(plain.search(/S\d+E\d+/i) + ep.length).replace(/^[\s-]+/, '') : '';
  return { title: title || (ep ? [ep, rest].filter(Boolean).join(' ') : plain), ep: title ? ep : null, rest, tags: tags.join(', ') };
}
export function sourceList(list, hrefOf, usedText, whole, onopen) {
  const rows = h('div'), q = h('input', { type: 'search', placeholder: 'Cerca un fitxer', 'aria-label': 'Cerca un fitxer', oninput: () => draw() }), open = new Set();
  const when = x => x.profile ? 9e9 : x.mtime;                             // a copy from the NAS keeps its old date, but it has just come
  /** Inside a folder a file is one line; its tags only show when they are not the usual ones there. */
  const row = (x, usual) => { const n = readable(x.name), inside = usual != null; return h('li' + (inside ? '.short' : ''), h('a.item.src', { href: hrefOf(x), title: x.name }, h('span.name', inside && n.ep ? [n.ep, n.rest ? h('span.muted', ` ${n.rest}`) : null] : [n.title, n.ep ? h('span.muted', ` ${n.ep}`) : null]), h('span.muted.small.cut', [x.profile && !inside ? 'Del NAS' : null, inside && n.tags !== usual ? n.tags : null, size(x.size), inside || x.profile ? null : day(x.mtime), inside ? null : n.tags].filter(Boolean).join(', ')), x.copying ? h('span.small', state('warn', 'Encara s’està copiant')) : null)); };
  const called = p => { const n = readable((p.l.find(x => readable(x.name).ep) ?? p.l[0]).name); return /^S\d+E\d+/i.test(n.title) ? p.d.split('/').pop() : n.title; };
  const usual = l => { const by = new Map(); for (const x of l) { const t = readable(x.name).tags; by.set(t, (by.get(t) ?? 0) + 1); } return [...by].sort((a, b) => b[1] - a[1])[0][0]; };
  /** What is in a folder: «Temporada 1, 23 episodis; temporada 2, 12 episodis; 1 fitxer solt». */
  const holds = l => {
    const by = new Map(); let loose = 0; for (const x of l) { const s = /S(\d+)E\d+/i.exec(readable(x.name).ep ?? readable(x.name).title)?.[1]; s ? by.set(+s, (by.get(+s) ?? 0) + 1) : loose++; }
    const eps = n => `${num(n)} ${n === 1 ? 'episodi' : 'episodis'}`; if (!by.size) return `${num(l.length)} fitxers`;
    return [by.size === 1 ? eps([...by][0][1]) : `${num(by.size)} temporades, ${words([...by].sort((a, b) => a[0] - b[0]).map(e => num(e[1])))} episodis`, loose ? `${num(loose)} ${loose === 1 ? 'fitxer' : 'fitxers'} de més` : null].filter(Boolean).join(', ');
  };
  const block = xs => {
    const dirs = new Map(); for (const x of xs) { const d = x.name.includes('/') ? x.name.slice(0, x.name.lastIndexOf('/')) : ''; (dirs.get(d) ?? dirs.set(d, []).get(d)).push(x); }
    const parts = [...dirs].flatMap(([d, l]) => d && l.length > 1 ? [{ t: Math.max(...l.map(when)), d, l }] : l.map(x => ({ t: when(x), x }))).sort((a, b) => b.t - a.t);
    return h('ul.list', parts.map(p => p.x ? row(p.x) : h('li', h('details', { open: open.has(p.d) || !!q.value, ontoggle: e => { e.target.open ? open.add(p.d) : open.delete(p.d); onopen?.(e.target.open ? p.l : null); } }, h('summary.item', h('span.name', called(p)), h('span.muted.small', [p.l.some(x => x.profile) ? 'Del NAS' : null, holds(p.l), size(p.l.reduce((a, x) => a + x.size, 0)), usual(p.l), p.d === called(p) ? null : `carpeta ${p.d}`].filter(Boolean).join(', '))), whole?.(p.l), h('ul.list.in', [...p.l].sort((a, b) => !readable(a.name).ep - !readable(b.name).ep).map((u => x => row(x, u))(usual(p.l))))))));
  };
  const draw = () => {
    const f = list.filter(x => x.name.toLowerCase().includes(q.value.toLowerCase())), fresh = f.filter(x => !x.titleId), used = f.filter(x => x.titleId);
    rows.replaceChildren(...[fresh.length ? block(fresh) : h('p.muted', q.value ? `Cap font nova amb «${q.value}».` : 'Totes les fonts d’entrada ja tenen un títol. Copia-hi un remux nou i sortirà aquí.'),
      used.length ? h('details.used', { open: !!q.value }, h('summary', `${usedText} (${num(used.length)})`), block(used)) : null].filter(Boolean));
  };
  draw(); return [h('div', { style: { margin: '18px 0 14px' } }, q), rows];
}
/** The group that the newest finished title signs with: what is proposed for the next one. */
export const signed = snap => snap.titles.filter(t => t.step === 'done' && t.group).sort((a, b) => b.mtime - a.mtime)[0]?.group;
/** The name of a release, or the end of it, as ours: what the video becomes, and the group if there is one. */
export const renamed = (s, group) => s.replace(/\[Remux-(\d+p)\]/i, '[Bluray-$1]').replace(/\[(?:8|10)-?bits?\]/i, '').replace(/\[(AVC|HEVC|VC-?1|[xh]\.?26[45])[^\]]*\]/i, '[x265 10bit]').replace(/\b(AVC|HEVC|VC-?1|[xh]\.?26[45])(?=(-\w+)?$)/i, 'x265').replace(/(?<=\]|x265)-\w+$/, '') + (group ? `-${group}` : '');
/** What a source, or the groups of a series, say of having been encoded before. It blocks nothing, and no mark proves nothing: then there is no line. */
export function marked(...groups) {
  const made = groups.map(g => g.made).filter(Boolean), of = groups.reduce((n, g) => n + (g.eps?.length ?? 1), 0), eps = made.flatMap(m => m.eps ?? []), n = eps.length || made.length; if (!n) return null;
  const crf = made.every(m => m.crf === made[0].crf) ? made[0].crf : null, who = of === 1 ? 'Porta' : n === of ? 'Tots els episodis porten' : `${num(n)} de ${num(of)} episodis (${ranges(eps)}) ${n === 1 ? 'porta' : 'porten'}`;
  return h('p.note.warn', n < of ? h('span.speck', { 'aria-hidden': 'true' }) : null, h('b', `${who} la marca de ${[...new Set(made.map(m => m.encoder))].join(' i ')}${crf == null ? '' : `, CRF ${num(crf, crf % 1 ? 1 : 0)}`}.`), ' Pot ser que ja sigui un encode, i tornar-lo a comprimir perd més qualitat. No és segur: alguns discos també la porten.');
}
/** «2 àudios i 1 subtítol» */
export const tally = tracks => [['audio', 'àudio', 'àudios'], ['subtitles', 'subtítol', 'subtítols']].map(([k, ...names]) => some(tracks.filter(t => t.type === k).length, ...names)).join(' i ');
/** Nothing to pick yet: where the files go, with its whole path. */
function inbox(root) {
  const path = `${root}${root.includes('\\') ? '\\' : '/'}entrada`;
  return [h('p', { style: { 'margin-top': '14px' } }, 'Copia un remux en aquesta carpeta. És la pel·lícula del disc en un fitxer MKV, sense recomprimir. Una sèrie va en una carpeta amb tots els episodis.'),
    h('p.note', { style: { 'overflow-wrap': 'anywhere' } }, path), h('div.actions', h('button.btn.main', { onclick: () => navigator.clipboard.writeText(path).then(() => notice('Camí copiat.'), () => notice('No s’ha pogut copiar. Selecciona’l i copia’l a mà.')) }, 'Copia el camí')), h('p.muted.small', { style: { 'margin-top': '10px' } }, 'Quan hi hagi un fitxer sortirà aquí tot sol.')];
}
/** The folder that is open, in the sky: its episodes in order, and the holes. */
function preview(app, l) {
  const eps = l?.map(x => readable(x.name).ep ?? /^S\d+E\d+/i.exec(readable(x.name).title)?.[0]).filter(Boolean) ?? [], by = Map.groupBy(eps, e => e.split('E')[0]);
  app.season(eps.length > 1 ? { key: 'nou', name: readable(l[0].name).title, turns: [...by].sort().flatMap(([, x]) => outline(x)) } : null);
}
export async function nou(sourceId, poll, app) {
  let list = await get('/sources'); const s = sourceId && list.find(x => x.id === sourceId);
  /** Something is still to come: look again by itself until `done` says that it is here. */
  const again = (el, done) => setTimeout(async () => { if (!el.isConnected) return; try { list = await get('/sources'); if (done()) return; } catch { /* the next look will tell */ } again(el, done); }, 10000);
  const pick = () => [h('p.muted', list.length ? 'Tria una font d’entrada. Les més noves, primer.' : 'Encara no hi ha cap font.'), list.length ? sourceList(list, x => x.titleId ? `#/t/${E(x.titleId)}` : `#/nou/${E(x.id)}`, 'Ja tenen un títol', l => l[0].titleId ? null : h('div.actions.whole', h('a.btn.main', { href: `#/serie/${E(l[0].id)}` }, 'Prepara la sèrie'), h('span.muted.small', 'o tria un sol episodi')), l => preview(app, l)) : inbox(app.snap.health.root)];
  if (!s) {
    const body = h('div', pick()), none = () => !list.some(x => !x.titleId);
    if (none()) again(body, () => { if (none()) return false; body.replaceChildren(...pick().flat(9).filter(Boolean)); return true; });
    return [h('h1', 'Nou títol'), body];
  }
  const base = s.name.split(/[\\/]/).pop().replace(/\.[^.]+$/, ''), film = /^(.*?\(\d{4}\))/.exec(base)?.[1] ?? base;
  const name = h('input', { type: 'text', value: film, required: true }), out = h('textarea', { rows: 1, required: true, onkeydown: e => { if (e.key === 'Enter') { e.preventDefault(); e.target.form.requestSubmit(); } } }, renamed(base, signed(app.snap)) + '.mkv'), first = [name.value, out.value];   // the end of a long name is what has to be read
  let made = false;
  const btn = h('button.btn.main', { disabled: s.copying }, 'Crea’l i analitza la font'), info = h('p.muted', 'Llegint les pistes.');
  const late = s.copying ? h('p.note.warn', 'Encara s’està copiant. Quan acabi, es podrà crear.') : null; if (late) again(late, () => { const x = list.find(x => x.id === s.id); if (!x || x.copying) return false; late.remove(); btn.disabled = false; return true; });
  get(`/sources/${id(s.id)}/probe`).then(p => { info.textContent = `${p.width}×${p.height}, ${fps(p.fps)} fps, ${span(p.duration)}${p.dovi ? ', Dolby Vision' : ''}${p.hdr ? ', HDR' : ''}. ${tally(p.tracks)}.`; const m = marked(p); if (m) info.after(m); }).catch(e => { info.textContent = e.message; });
  return [h('h1', readable(s.name).title), h('p.muted.small', { style: { 'overflow-wrap': 'anywhere' } }, s.name), info, late,
    h('form.fields', { onsubmit: async e => { e.preventDefault(); btn.disabled = true; try { const r = await post('/titles', { sourceId: s.id, name: name.value.trim(), output: out.value.trim() }); made = true; await run(r.id, 'analyze').catch(x => notice(x.message, 12000)); await poll(); location.hash = `#/t/${E(r.id)}`; } catch (x) { notice(x.message, 12000); btn.disabled = false; } } },
      h('label', h('span', 'Nom de la carpeta de feina'), name), h('label', h('span', 'Nom del fitxer final, a sortida'), out), h('p.muted.small', 'La font no es toca. Si ja hi ha un fitxer amb aquest nom, no se’n sobreescriu cap.'), h('div.actions', btn, h('a.btn', { href: '#/nou' }, 'Tria una altra font'))),
    Object.assign(h('span', { hidden: true }), { dirty: () => !made && (name.value !== first[0] || out.value !== first[1]) })];
}

/** What was saved before wins over the proposal. Null when job.json has no tracks from this form. */
export function saved(config, tracks) {
  const a = config?.mkvmerge_source_args ?? [], more = config?.mkvmerge_extra ?? [], at = k => a[a.indexOf(k) + 1], place = more.indexOf('--track-order'); if (place < 0) return null;
  // Besides the source there are the tracks that go to FLAC: a file each, after its options.
  const files = []; for (let i = 0, own = []; i < more.length; i++) if (more[i].startsWith('--')) own.push(more[i], more[++i]); else { files.push({ tid: +/audio_(\d+)\.flac\.mka$/.exec(more[i])?.[1], own }); own = []; }
  const only = t => { const k = t.type === 'audio' ? '--audio-tracks' : '--subtitle-tracks'; return a.includes(k) ? at(k).split(',').includes(String(t.tid)) : null; };
  const order = more[place + 1].split(',').map(x => x.split(':').map(Number)).filter(([n]) => n).map(([n, tid]) => n > 1 ? files[n - 2]?.tid : tid), FLAG = { '--default-track-flag': 'default', '--forced-display-flag': 'forced', '--hearing-impaired-flag': 'hi', '--commentary-flag': 'commentary', '--original-flag': 'original' };
  const out = tracks.filter(t => t.type !== 'video').map(t => ({ ...t, was: t.was ?? t.name, language: lang(t.language), flac: files.some(f => f.tid === t.tid), keep: order.includes(t.tid) && (files.some(f => f.tid === t.tid) || !a.includes(t.type === 'audio' ? '--no-audio' : '--no-subtitles') && (only(t) ?? true)) })), by = new Map(out.map(t => [t.tid, t]));
  const read = (l, tid) => l.forEach((k, i) => {
    const m = /^(\d+):(.*)$/s.exec(l[i + 1] ?? ''), t = m && by.get(tid ?? +m[1]); if (!t) return;
    if (k === '--language') t.language = m[2]; else if (k === '--track-name') t.name = m[2]; else if (FLAG[k]) t[FLAG[k]] = /^(1|yes)$/.test(m[2]);
  });
  read(a); for (const f of files) read(f.own, f.tid); for (const t of out) if (t.type === 'audio') t.forced = false;
  const rank = t => t.keep ? order.indexOf(t.tid) : 1e6;
  return out.sort((x, y) => (x.type === 'subtitles') - (y.type === 'subtitles') || rank(x) - rank(y));
}

/** What defects.py suspects, in words. The whole line is in the report below. */
const DOUBTS = [[/outside video range/, 'Hi ha zones grans fora del rang de vídeo. Potser els nivells són complets i estan mal marcats.'], [/no frame reaches black or white/, 'Cap frame no arriba al negre ni al blanc. Potser els nivells estan comprimits, o és volgut.'], [/plane offset/, 'El color sembla desplaçat respecte de la imatge.'],
  [/range tagged FULL/, 'La font diu que és de rang complet, i un disc hauria de ser limitat.'], [/ tag |HDR transfer with/, 'Les etiquetes de color no són les que tocarien.']];
/** What analyze.py found, as facts a person can act on. */
export function findings(text) {
  const out = [], add = (k, v, kind = 'fact', what) => out.push({ k, v, kind, what }), m = r => r.exec(text);
  const crop = m(/consistent crop: (\d+):(\d+):(\d+):(\d+)/), bad = /crop NOT consistent/.test(text), v = m(/== Video: (\S+) (\d+)x(\d+) (\S+) ([\d.]+) fps/), i = m(/== Interlacing: (\d+)\/(\d+) .*-> (.*)/), g = m(/== Grain PSNR.*?: ([\d.]+(?:, [\d.]+)*) dB -> (.+?) grain/), d = m(/== Darkness .*?median YAVG (\d+) \| <60: ([\d.]+)%/), hdr = m(/HDR10: mastering \S+ nits, MaxCLL\/MaxFALL (\S+),/);
  if (v) add('Vídeo', `${v[2]}×${v[3]}, ${fps(+v[5])} fps, ${/10/.test(v[4]) ? '10' : '8'} bits`);
  if (bad) add('Retall', 'No és igual a tota la pel·lícula', 'warn', 'Tria’l més avall, sobre sis imatges de la font.'); else if (crop) add('Retall', v && crop[1] === v[2] && crop[2] === v[3] ? 'Cap: la imatge omple tot el quadre' : `${crop[1]}×${crop[2]}, igual en tots els punts`, 'ok');
  if (i) { const f = +i[1] / +i[2]; /NEEDED/.test(i[3]) ? add('Entrellaçat', `${num(f * 100)} % dels frames`, 'bad', 'Aquest flux no desentrellaça. No l’encodis així: revisa la font o busca’n una de progressiva.') : add('Entrellaçat', 'No, és progressiva', 'ok'); }
  if (/HDR=True/.test(text)) add('HDR', hdr ? `${/DOLBY VISION present/.test(text) ? 'Dolby Vision i ' : ''}HDR10, ${/^0\/0$/.test(hdr[1]) ? 'sense MaxCLL ni MaxFALL' : `MaxCLL i MaxFALL ${hdr[1]}`}` : 'Sí. Es conserva'); else if (/HDR=False/.test(text)) add('HDR', 'No, és SDR');
  if (g) add('Gra', { heavy: 'Molt', strong: 'Molt', medium: 'Moderat', moderate: 'Moderat', light: 'Poc', low: 'Poc', little: 'Poc', no: 'Gens' }[g[2].split(/[\s/]/)[0].toLowerCase()] ?? g[2]);
  if (d) add('Foscor', `${d[2]} % d’escenes fosques`);
  const sus = [...text.matchAll(/^\s+(.+?): SUSPECT (.+)$/gm)]; if (/== Source defects/.test(text)) sus.length ? sus.forEach(x => add('Possible defecte', DOUBTS.find(([r]) => r.test(x[2]))?.[1] ?? 'De color o de nivells.', 'warn', 'És un indici, i el detall és a l’informe. Confirma-ho mirant crops abans de corregir res.')) : /no suspect/.test(text) && add('Defectes', 'Cap indici', 'ok');
  return out;
}

/** «0,9 s al 2:20», the first ones of a long list. */
const moments = l => words([...l.slice(0, 6).map(j => `${num(j.long, 1)}\u00a0s al ${clock(j.at)}`), ...(l.length > 6 ? [`${num(l.length - 6)} més`] : [])]);
/** Pieces that the source lacks, as gaps.py wrote them; `many`: said by episode. An analysis from before it says nothing.
    With Dolby Vision the picture is written again at a constant pace (encode.py): the jump closes there, and the sound goes on where it was. */
export function jumps(text, many) {
  if (!/^== Jumps:/m.test(text)) return [];
  const all = [...text.matchAll(/^ {2}(.+) \| jump at ([\d.]+) of ([\d.]+) s \| (no )?picture \| audio (\S+) of (\d+)\s*$/gm)].map(m => ({ ep: m[1], at: +m[2], long: +m[3], seen: !m[4], heard: m[5] === 'none' ? 0 : m[5].split(',').length, of: +m[6] })), lost = [...text.matchAll(/^ {2}(.+) \| jumps not known/gm)].map(m => m[1]);
  const where = l => many && new Set(l.map(j => j.ep)).size > 1 ? [...Map.groupBy(l, j => j.ep)].map(([ep, x]) => `${ranges([ep])}: ${moments(x)}`).join('. ') : `Són ${moments(l)}`;
  /** `todo`: what a person has to do about it. */
  const tell = (l, v, what, todo) => !l.length ? [] : [{ k: 'Trossos que falten', v: v + (many ? ` a ${at([...new Set(l.map(j => j.ep))])}` : ''), when: `${where(l)}.`, kind: 'warn', what, todo }];
  const whole = all.filter(j => j.seen && (j.heard || !j.of)), still = all.filter(j => j.seen && !j.heard && j.of), mute = all.filter(j => !j.seen), look = 'Mira-ho en un reproductor: si no es nota, pots seguir; si es nota, busca una altra edició.';
  const times = (n, one) => `${one} ${n === 1 ? 'un cop' : `${num(n)} cops`}`;
  return [
    ...tell(whole, whole.length === 1 ? 'Sembla que en falta un' : `Sembla que en falten ${num(whole.length)}`, `${whole.every(j => j.heard === j.of) ? 'La imatge i el so hi salten alhora.' : 'La imatge hi salta, però no totes les pistes de so.'} L’encode farà el mateix que la font, i el VMAF no ho notarà.`, look),
    ...tell(still, times(still.length, 'La imatge s’encalla'), 'Hi falten frames, però el so continua. L’encode farà el mateix que la font.', look),
    ...tell(mute, times(mute.length, 'El so es talla'), 'La imatge continua. Pot ser un silenci sense dades o un tall.', 'Escolta-ho: si és un silenci, pots seguir.'),
    ...(lost.length ? [{ k: 'Trossos que falten', v: many ? `No s’ha pogut mirar a ${ranges(lost)}` : 'No s’ha pogut mirar', kind: 'warn' }] : []),
    ...(all.length || lost.length ? [] : [{ k: 'Trossos que falten', v: 'Cap salt a la imatge ni al so', kind: 'ok' }])];
}
/** What the files say by themselves, without an analysis: metadata that the encode cannot keep, and episodes without chapters. */
export function carried(groups, many) {
  const plus = groups.some(g => g.plus), bare = many ? groups.flatMap(g => g.bare ?? []).sort((a, b) => a.localeCompare(b, 'en', { numeric: true })) : [], n = groups.reduce((s, g) => s + (g.eps?.length ?? 1), 0);
  const mute = many ? groups.flatMap(g => silent(g.tracks ?? [])) : [];
  return [mute.length ? { k: 'Subtítols', v: `${at(mute).replace(/^l/, 'L')} no en ${mute.length === 1 ? 'té' : 'tenen'} cap`, kind: 'warn', what: 'Hi ha les pistes, però són buides.', todo: 'Si no et calen, pots seguir; si et calen, busca una altra edició.' } : null,
    plus ? { k: 'HDR10+', v: 'La font en porta, i es perdrà', kind: 'info', brief: 'es perd l’HDR10+', what: `Pots seguir: Firmament conserva l’HDR10${groups.some(g => g.dovi) ? ' i la Dolby Vision' : ''}, però no sap copiar l’HDR10+. Només ho nota qui té una pantalla que el fa servir.` } : null,
    bare.length ? { k: 'Capítols', v: bare.length === n ? 'Cap episodi en porta' : `No en ${bare.length === 1 ? 'porta' : 'porten'} ${ranges(bare)}`, kind: 'info', brief: `${some(bare.length, 'episodi', 'episodis')} sense capítols`, what: 'Pots seguir: sortiran sense. Si en vols, posa’ls a les fonts abans d’encodar, perquè un cop comparteixis els fitxers finals ja no els podràs tocar.' } : null].filter(Boolean);
}

/** The log of the last finished analysis. */
export const analysisLog = d => { const r = d.runs.find(x => ['analyze', 'survey'].includes(x.tool) && x.code === 0); return r && d.logs.find(l => l.name === r.log); };

export async function decisions(t, poll, app) {
  const many = t.kind === 'series', [d, more] = await Promise.all([get(`/titles/${id(t.id)}`), many ? get(`/titles/${id(t.id)}/episodes`) : get('/sources')]), s = !many && more.find(x => x.titleId === t.id), head = [h('h1', 'Decisions'), h('p.muted', h('a', { href: `#/t/${E(t.id)}` }, t.name))];
  if (many && t.episodes.length) return [...head, h('p.note', 'La sèrie ja ha començat: tots els episodis han de seguir les mateixes decisions, i ja no es poden canviar.')];
  if (many ? !more.groups.length : !s) return [...head, h('p.note.bad', many ? 'Els episodis d’aquesta sèrie ja no són a entrada. Torna’ls a copiar per decidir-ne les pistes.' : 'La font d’aquest títol ja no és a entrada. Torna-la a copiar per decidir-ne les pistes.')];
  const config = (many ? d.config.job : d.config) ?? {}, analysis = analysisLog(d), text = analysis && await get(`/logs/${id(analysis.id)}`).then(r => r.text.trim(), e => e), read = typeof text === 'string', survey = many && read ? surveyed(text) : null;
  // One table of tracks for a film, or one for each group of episodes that have the same ones.
  const sources = many ? more.groups : [await get(`/sources/${id(s.id)}/probe`)], groups = sources.map((g, i) => { const list = many ? shared(g.tracks) : g.tracks, before = saved(many && d.config.overrides?.[g.eps[0]]?.job || (i ? null : config), list); return { eps: g.eps, before, tracks: before ?? propose(list) }; });
  const [main, ...others] = groups; let profile = config.profile ?? d.proposed ?? null, dirty = false, known = false;
  const crop = h('input.crop', { type: 'text', value: config.profile ? config.crop ?? '' : survey?.crop ?? '', placeholder: many ? 'Sense retall' : 'Automàtic', pattern: '\\d+:\\d+:\\d+:\\d+', oninput: () => { dirty = true; frames?.draw(); check(); } });
  const save = h('button.btn.main', { type: 'submit' }), just = h('button.btn', { type: 'submit' }, 'Només desa'), hint = h('p.small', { role: 'status' }), profiles = h('div', { role: 'radiogroup', 'aria-label': 'Perfil' });
  /** Whether these decisions need new measurements: then saving them and measuring is one step. */
  const measure = () => profile !== config.profile || (crop.value.trim() || null) !== (config.crop || null) || (config.crf == null && !d.calibrations.some(c => c.dir === '.' && c.results?.length));
  /** What asks for a look goes first. */
  const urgent = f => ({ bad: 2, warn: 2, info: 1 })[f.kind] ?? 0;
  const files = carried(sources, many), seen = read ? jumps(text, many) : [], found = [...read ? [...survey?.facts ?? [], ...findings(text).filter(f => !survey || !['Retall', 'Entrellaçat'].includes(f.k)), ...seen] : [], ...files].sort((a, b) => urgent(b) - urgent(a)), heed = [2, 1].map(n => words([...new Set(found.filter(f => urgent(f) === n).map(f => f.brief ?? lower(f.k)))])), wrong = found.find(f => f.kind === 'bad'), grain = !config.profile && found.find(f => f.k === 'Gra');
  const all = groups.reduce((n, g) => n + (g.eps?.length ?? 1), 0), whole = f => survey?.facts.includes(f) || seen.includes(f) || files.includes(f);
  /** The analysis found no single crop, or looks for none: a person has to say it, and sees the source to do so. */
  const byHand = !many && found.some(f => f.k === 'Retall' && f.kind === 'warn' || f.k === 'Entrellaçat' && f.kind === 'bad'), choices = !many && read && sources[0].width ? boxes(text, sources[0].width, sources[0].height) : [];
  if (byHand) crop.placeholder = 'Per triar';
  const frames = choices.length ? retall(`/titles/${id(t.id)}/look?v=${s.size}-${s.mtime}`, sources[0], choices, crop, () => { dirty = true; check(); }) : null;
  if (files.some(f => f.k === 'HDR10+')) for (const f of found) if (f.k === 'HDR') f.v = f.v.replace(/HDR10\b/, 'HDR10 i HDR10+');
  const finding = f => h('div.' + f.kind, h('dt', f.k), h('dd', urgent(f) ? h('span.sr', urgent(f) > 1 ? 'Avís: ' : 'Per saber: ') : null, f.kind === 'fact' ? h('span.under', f.v) : state(f.kind, f.v), many && urgent(f) && !whole(f) ? h('span.small.muted', ` Mirat només a ${at([more.sample])}.`) : null, f.what && f !== wrong ? h('p.small.muted.under', f.when ? h('b', f.when, ' ') : null, f.what, f.todo ? h('b.todo', f.todo) : null) : null));
  for (const g of groups) { const none = silent(g.tracks); for (const x of g.tracks) x.silent = none; }
  const know = h('label.flag', { hidden: !wrong }, h('input', { type: 'checkbox', onchange: e => { known = e.target.checked; check(); } }), ' Ho sé, continua');
  /** What is missing says where it is. */
  const jump = (text, find) => h('button.quiet', { type: 'button', onclick: () => { const el = find(); el?.closest('details')?.setAttribute('open', ''); el?.scrollIntoView({ block: 'center' }); el?.focus({ preventScroll: true }); } }, text);
  const check = failed => {
    const u = groups.flatMap(g => g.tracks).filter(x => x.keep && x.language === 'und').length, m = measure(), q = verb(app.snap, '', 'calibrate'), typed = byHand && !crop.value.trim();   // auto.py stops there
    save.disabled = !profile || u > 0 || (!!wrong && !known) || typed;
    hint.replaceChildren(failed ? h('span.state-lost', failed) : wrong && !known ? 'Hi ha un avís a dalt de tot.' : typed ? jump('Falta triar el retall', () => frames?.first() ?? crop) : !profile ? jump('Tria un perfil', () => profiles.querySelector('input')) : u ? jump(`Falta l’idioma ${u === 1 ? 'd’una pista' : `de ${num(u)} pistes`}`, () => [...document.querySelectorAll('.lang')].find(x => x.value === 'und')) : dirty ? 'Hi ha canvis per desar.' : '');
    save.textContent = !m ? 'Desa les decisions' : q ? 'Desa i posa el calibratge a la cua' : 'Desa i calibra'; just.hidden = !m; just.disabled = save.disabled;
  };
  const map = others.length ? presence(groups) : null, aside = h('div.weights'), film = !many && sources[0].tracks.find(t => t.type === 'video' && t.bytes);
  /** In the place of the sky, that has nothing to show yet: the weight of every track. */
  const weigh = w => { if (w) aside.w = w; const l = main.tracks.filter(t => t.type === 'audio' && t.bytes).map(t => ({ name: t.name, bytes: t.bytes, off: !t.keep, flac: t.flac })); if (aside.w && l.length) aside.replaceChildren(...dots([...film ? [{ name: 'Vídeo', bytes: film.bytes, video: true }] : [], ...l], aside.w).flat()); return l.length ? aside : null; };
  const change = () => { dirty = true; map?.draw(); weigh(); called(); check(); };
  /** The server changes the name of the finished file when no DTS-HD MA is left in it, and gives it back: said before it happens. */
  const label = h('p.small.muted', { role: 'status' }), names = many ? d.config.rename?.map(r => r[1]) ?? [] : [d.config.output?.split(/[\\/]/).pop() ?? ''], called = () => {
    const dts = groups.flatMap(g => g.tracks).filter(x => x.keep && /DTS-HD Master/i.test(x.codec)), all = dts.length > 0 && dts.every(x => x.flac), some = dts.some(x => x.flac);
    label.textContent = all && names.some(n => /\bDTS-HD[ .]?MA\b/.test(n)) ? `Al nom ${many ? 'dels fitxers finals' : 'del fitxer final'}, «DTS-HD MA» passarà a ser «FLAC».` : some && !all ? `El nom ${many ? 'dels fitxers finals' : 'del fitxer final'} no canvia, perquè encara hi queda una pista DTS-HD MA.` : '';
  };
  /** Of a group of episodes, the one that is measured if it is there. */
  const peek = eps => Object.assign((t2, ep) => get(`/titles/${id(t.id)}/subs?tid=${t2.tid}${ep ? `&ep=${E(ep)}` : ''}`), { eps, ep: eps && (eps.includes(more.sample) ? more.sample : eps[0]) });
  for (const g of others) { g.lead = follower(main.tracks, g.tracks, g.before); if (!g.before) g.lead.follow(); g.table = trackTable(g.tracks, x => { g.lead.touch(x); change(); }, false, peek(g.eps), true); g.diff = h('div', differences(main.tracks, g.tracks)); }
  const place = many || main.tracks.filter(x => x.type === 'audio').length < 2 ? null : scene(t, main.tracks, app, () => main.table.draw());
  main.table = trackTable(main.tracks, () => { for (const g of others) { g.lead.follow(); g.table.draw(); g.diff.replaceChildren(...differences(main.tracks, g.tracks)); } place?.changed(); change(); }, true, peek(main.eps), true, place); called();
  const said = g => ({ tracks: g.tracks.map(({ tid, keep, name, language, default: df, forced, hi, commentary, original, flac }) => ({ tid, keep, name, language, default: !!df, forced: !!forced, hi: !!hi, commentary: !!commentary, original: !!original, flac: !!flac })), order: g.tracks.filter(x => x.keep).map(x => x.tid) });
  check();
  return [...head, wrong ? h('p.note.bad', h('b', `${wrong.k}: ${wrong.v.toLowerCase().replace(/\be(?=\d)/g, 'E')}. `), [wrong.when, wrong.what, wrong.todo].filter(Boolean).join(' ')) : null, more.unread?.length ? h('p.note.bad', `No es poden llegir ${ranges(more.unread)}. Mira si són sencers abans de decidir.`) : null, marked(...sources),
    h('form', { onkeydown: e => { if (e.key === 'Enter' && e.target.type === 'text') { e.preventDefault(); e.target.dispatchEvent(new Event('change', { bubbles: true })); } }, onsubmit: async e => { e.preventDefault(); const next = measure() && e.submitter !== just; save.disabled = just.disabled = true;
      try { await post(`/titles/${id(t.id)}/decisions`, { rev: d.rev, profile, crop: crop.value.trim() || null, ...(many ? { groups: groups.map(g => ({ eps: g.eps, ...said(g) })) } : said(main)) }); dirty = false; await poll(); notice('Decisions desades.'); if (next) await go(t, 'calibrate', {}, app); location.hash = `#/t/${E(t.id)}`; }
      catch (x) { check(x.message); } } },
      h('h2', 'Què diu l’anàlisi'), !analysis ? h('p.note.warn', 'Encara no s’ha analitzat. Fes-ho abans de decidir: diu el retall, el gra, si hi ha defectes i si falta cap tros.') : !read ? h('p.note.bad', text.message)
        : null, heed[0] || heed[1] ? h('p.lead-in', heed[0] ? h('b', `Abans d’encodar, mira: ${heed[0]}. `) : null, heed[1] ? h('span', `Només per saber: ${heed[1]}.`) : null) : null,
      ...(many ? [[found.filter(f => urgent(f))], [found.filter(f => !urgent(f) && whole(f)), `Mirat als ${num(survey?.count ?? all)} episodis`], [found.filter(f => !urgent(f) && !whole(f)), `Mirat només a ${at([more.sample])}, l’episodi de mostra`]] : heed[0] || heed[1] ? [[found.filter(urgent)], [found.filter(f => !urgent(f)), 'La resta']] : [[found]]).filter(([l]) => l.length).map(([l, of]) => [of ? h('h3.scope', of) : null, h('dl.findings', l.map(finding))]).flat(), read ? h('details', h('summary.muted.small', 'Informe sencer'), h('pre.log', { tabindex: 0, 'aria-label': 'Informe sencer' }, text)) : null,
      h('h2', 'Perfil'), d.proposed ? h('p.muted.lead-in', `La carpeta del NAS d’on ve proposa ${d.proposed}.`) : null, grain ? h('p.muted.lead-in', `Gra ${grain.v.toLowerCase()}${many ? ' a l’episodi de mostra' : ''}. Si és imatge real, ${/molt|moderat/i.test(grain.v) ? 'el perfil que guarda el gra és «Pel·lícula amb gra»' : 'sol anar bé «Imatge real neta»'}.`) : null, (profiles.append(...PROFILES.map(([k, n, note]) => h('label.choice', h('input', { type: 'radio', name: 'profile', value: k, checked: profile === k, onchange: () => { profile = k; change(); } }), h('span', n, h('small', `Perfil ${k}, ${note}`))))), profiles),
      h('h2', 'Retall'), h('label', h('span', many ? 'Amplada:alçada:x:y, el mateix per a tots els episodis. Buit, no es retalla res.' : byHand ? 'Amplada:alçada:x:y. Tria’n un aquí sota o escriu-lo.' : 'Amplada:alçada:x:y. Buit, el busca sol i s’atura si no és clar.'), crop),
      !frames ? null : byHand ? frames.show() : h('details', { ontoggle: e => { if (e.target.open && e.target.children.length < 2) e.target.append(frames.show()); } }, h('summary', 'Mira’l sobre la font')),
      h('h2', 'Pistes'), h('p.muted', main.before ? 'Tal com ho vas desar.' : 'Noms, marques i ordre proposats segons el teu estàndard. Repassa-ho.', !many ? null : others.length ? '' : ' Tots els episodis porten les mateixes.'), map, others.length ? h('p.group-of', h('b', `${ranges(main.eps)}: ${num(main.eps.length)} episodis`), h('span.muted', 'El que triïs aquí també val per als altres, que són a sota.')) : null, main.table, label,
      others.map(g => h('section.group', h('p.group-of', h('b', g.eps.length === 1 ? `Només ${ranges(g.eps)}` : `${ranges(g.eps)}: ${num(g.eps.length)} episodis`)), g.diff, h('details', { open: g.tracks.some(x => x.keep && x.language === 'und') }, h('summary', 'Les seves pistes'), g.table))),
      h('div.savebar', save, just, know, hint)), Object.assign(h('span', { hidden: true }), { dirty: () => dirty, aside: weigh })];
}
