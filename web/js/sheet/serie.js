// A whole series: the form that makes its title, and how one set of decisions covers episodes that are not all alike.
import { h, num, size, span, state, notice, words } from '../ui.js';
import { get, post, run, id } from '../api.js';
import { readable, renamed, signed, tally, marked, fps, exact, recoded } from './nou.js';

const E = encodeURIComponent, S = /^S(\d+)E(\d+)$/, some = (n, one, many) => `${num(n)} ${n === 1 ? one : many}`;
/** [S01E01, S01E02, S01E03, S01E05] as «E01 a E03 i E05». */
export function ranges(eps) {
  const m = eps.map(e => S.exec(e)); if (!m.every(Boolean)) return eps.length > 4 ? `${eps.slice(0, 3).join(', ')} i ${num(eps.length - 3)} més` : eps.join(', ');
  const one = m.every(x => x[1] === m[0][1]), name = x => one ? `E${x[2]}` : x[0], runs = [];
  for (const x of m) { const r = runs.at(-1); if (r && r.at(-1)[1] === x[1] && +x[2] === +r.at(-1)[2] + 1) r.push(x); else runs.push([x]); }
  return runs.flatMap(r => r.length > 2 ? [`${name(r[0])} a ${name(r.at(-1))}`] : r.map(name)).join(', ').replace(/, ([^,]+)$/, ' i $1');
}
const path = eps => places(eps.map(ep => ({ ep })));
/** The same from the names alone, before the files are read. */
export const outline = eps => path([...new Set(eps)].sort((a, b) => a.localeCompare(b, 'en', { numeric: true }))).map(c => ({ ep: c.ep, minutes: 0, odd: false, kind: c.gap ? 'gap' : null }));
/** Every episode in its place, and a hole where one is missing. */
function places(eps) {
  const m = eps.map(e => S.exec(e.ep)); if (!m.length || !m.every(x => x && x[1] === m[0][1])) return eps;
  const by = new Map(m.map((x, i) => [+x[2], eps[i]])), a = +m[0][2], b = +m.at(-1)[2]; if (b - a > 400 || by.size < eps.length) return eps;
  return Array.from({ length: b - a + 1 }, (_, i) => by.get(a + i) ?? { ep: `S${m[0][1]}E${String(a + i).padStart(m[0][2].length, '0')}`, gap: true });
}

// ---- a new series ----
/** The end of a file name that says what the release is: its last tags, or what all the names finish with. */
function tails(stems) {
  const tag = stems.map(s => /(?:\[[^\]]*\]\s*)+(?:-\S+)?$/.exec(s)?.[0] ?? null); if (tag.every(Boolean)) return [...new Set(tag)].sort((a, b) => b.length - a.length);
  if (stems.length < 2) return []; let end = stems[0]; for (const s of stems) while (!s.endsWith(end)) end = end.slice(1);
  const cut = end.search(/[ .[(]/); end = cut < 0 ? '' : end.slice(cut); return /\w{3}/.test(end) ? [end] : [];
}
/** What series.py does to a name: each pair, one after the other. */
const final = (stem, pairs) => pairs.reduce((s, [a, b]) => s.split(a).join(b), stem);
const bad = v => /[<>:"/\\|?*]/.test(v);

const many = (n, one, more) => n === 1 ? one : more, short = ep => ep.replace(/^S\d+(?=E\d)/, '');
/** What a group carries, in few words. */
const holds = g => tally(g.tracks);
/** Pointing at it here lights its turns in the sky. */
const points = (app, eps) => ({ onpointerenter: () => app.point(eps), onpointerleave: () => app.point([]), onfocusin: () => app.point(eps), onfocusout: () => app.point([]) });
/** The path its stars will take, for the sky: a turn per episode with its minutes, and which ones are not like the rest. */
export function turns(groups, sample) {
  const odd = new Set(groups.slice(1).flatMap(g => g.eps)), long = new Map(groups.flatMap(g => g.eps.map((e, i) => [e, Math.round((g.durations?.[i] ?? 0) / 60)]))), eps = [...long.keys()].sort((a, b) => a.localeCompare(b, 'en', { numeric: true }));
  return { turns: path(eps).map(c => ({ ep: c.ep, minutes: long.get(c.ep) ?? 0, odd: odd.has(c.ep), kind: c.gap ? 'gap' : c.ep === sample ? 'sample' : null })) };
}

/** The form for one season: its episodes, the one that is measured for all, and how the finished files are called. */
function season(s, { show, coming, left, seasons, poll, typed, picked, app, source, sent, look }) {
  const eps = s.episodes, n = eps.length, stems = eps.map(e => e.name.replace(/\.[^.]+$/, '')), main = s.groups[0], odd = new Set(s.groups.slice(1).flatMap(g => g.eps)), coded = new Set(s.groups.flatMap(g => g.made?.eps ?? []));
  const twice = [...new Set(eps.map(e => e.ep).filter((e, i, a) => a.indexOf(e) !== i))], pairs = tails(stems).map(t => [t, typed.get(s.season + t) ?? renamed(t, signed(app.snap))]), uses = p => eps.filter((_, i) => stems[i].endsWith(p[0])), tail = [...pairs].sort((a, b) => uses(b).length - uses(a).length);
  const stop = arriving(s, coming) ? 'Encara s’hi estan copiant episodis. Quan acabin d’arribar la podràs crear.'
    : s.unread.length ? `No es poden llegir ${ranges(s.unread)}. Potser són a mig copiar o estan malament.`
    : twice.length ? `Hi ha dos fitxers per a ${ranges(twice)}. Deixa’n només un a la carpeta.` : null;
  const text = (key, value) => h('input', { type: 'text', value: typed.get(s.season + key) ?? value, required: true, oninput: e => { typed.set(s.season + key, e.target.value); check(); } });
  const home = () => [show, s.season, tail[0]?.[1].trim()].filter(Boolean).join(' ');
  const name = text('name', [show, s.season && (seasons.length > 1 || +s.season.slice(1) !== 1) ? s.season : null].filter(Boolean).join(' ')), out = text('out', home());
  const ends = tail.map(p => h('input', { type: 'text', value: p[1], oninput: e => { p[1] = e.target.value; typed.set(s.season + p[0], p[1]); if (!typed.has(s.season + 'out')) out.value = home(); check(); } }));
  // the one of middle size among those with the usual tracks: neither the easiest nor the hardest
  const usual = eps.filter(e => main?.eps.includes(e.ep)).sort((a, b) => a.size - b.size), sample = () => eps.find(e => e.name === picked.get(s.season)) ?? usual[usual.length >> 1] ?? eps[0];
  const btn = h('button.btn.main', seasons.length > 1 ? `Crea la temporada ${+s.season.slice(1)} i analitza’n ${n === 1 ? 'l’episodi' : `els ${num(n)} episodis`}` : 'Crea la sèrie i analitza’n els episodis'), why = h('p.small', { role: 'status' }), names = h('div'), edit = h('details.edit', { 'data-k': 'edit' }, h('summary', 'Canvia els noms')), key = h('ul.keys');
  const label = e => S.test(e.ep) ? short(e.ep) : num(eps.indexOf(e) + 1);
  /** A finished name with what every episode shares put out, so that the eye goes to what changes; `row`: only what changes. */
  const dress = (stem, row) => { const made = final(stem, pairs), p = pairs.find(p => stem.endsWith(p[0])), end = p && made.endsWith(p[1]) ? p[1] : '', head = made.slice(0, made.length - end.length), at = Math.max(0, head.search(/S\d+E\d+/i)); const rest = head.slice(at).trimEnd(), cut = /^(S\d+E\d+)[\s-]*(.*)$/i.exec(rest), other = p && p !== tail[0]; return row ? h('li', { title: made }, h('b', cut ? short(cut[1]) : ''), h('span', cut ? cut[2] : rest, other ? h('span.end.other', ` ${end.trim()}`) : null)) : h('span.made', h('span.muted', head.slice(0, at)), h('b', rest), ' ', h('span.end' + (other ? '.other' : ''), end.trim())); };
  const check = () => {
    const made = stems.map(x => final(x, pairs)), wrong = [name, out, ...ends].filter(i => bad(i.value) || ([name, out].includes(i) && !i.value.trim())), first = Math.max(0, eps.indexOf(sample()));
    for (const i of [name, out, ...ends]) i.setAttribute('aria-invalid', String(wrong.includes(i)));
    names.replaceChildren(h('dl.names', h('dt', 'Font'), h('dd.muted', stems[first]), h('dt', 'Serà'), h('dd', dress(stems[first])), h('dt', 'A'), h('dd', h('span.muted', 'sortida/'), out.value.trim())), ...(n > 1 ? [h('details', { open: names.querySelector('details')?.open }, h('summary', `Mira els ${num(n)} títols`), h('p.muted.small', `Tots comencen i acaben com el de dalt${tail.length > 1 ? ', menys el final marcat' : ''}.`), h('ul.become', stems.map(x => dress(x, true))))] : []));
    if (wrong.length) edit.open = true;
    why.textContent = stop ? 'Hi ha un problema, a dalt de tot.' : wrong.some(i => bad(i.value)) ? 'Un nom no pot portar cap d’aquests signes: < > : " / \\ | ? *' : wrong.length ? 'Falta un nom.' : new Set(made).size < n ? 'Hi hauria dos fitxers amb el mateix nom.' : ''; btn.disabled = !!stop || !!why.textContent;
  };
  const submit = async e => {
    e.preventDefault(); btn.disabled = true;
    try {
      const r = await post('/series', { sourceId: eps[0].id, season: s.season, name: name.value.trim(), output: out.value.trim(), sample: sample().name, rename: pairs });
      sent(); await run(r.id, 'analyze').catch(x => notice(x.message, 12000)); await poll(); location.hash = `#/t/${E(r.id)}`;
    } catch (x) { why.textContent = x.message; btn.disabled = false; }
  };
  const cells = places(eps), holes = cells.filter(c => c.gap).map(c => c.ep);
  const tile = e => h('button' + (odd.has(e.ep) ? '.odd' : '') + (coded.has(e.ep) && coded.size < n ? '.coded' : ''), { type: 'button', title: e.name, 'data-n': e.name, 'aria-label': `${label(e)}, ${size(e.size)}${odd.has(e.ep) ? ', pistes diferents' : ''}${coded.has(e.ep) ? ', porta la marca d’un encode' : ''}. Fes-lo de mostra`, onclick: () => { picked.set(s.season, e.name); choose(); check(); }, ...points(app, [e.ep]) }, label(e), h('small', size(e.size)));
  const grid = h('div.eps.pick', cells.map(e => e.gap ? h('span.gap', { title: `${e.ep}: no és a la carpeta` }, short(e.ep), h('small', 'falta')) : tile(e)));
  const line = (k, on, ...b) => h('li', on ? points(app, on) : {}, h('i.' + k, { 'aria-hidden': 'true' }), h('span', b));
  const choose = () => {
    const x = sample(); for (const b of grid.querySelectorAll('button')) b.setAttribute('aria-pressed', String(b.dataset.n === x.name));
    app.season({ key: source, name: show, ...turns(s.groups, x.ep) });
    key.replaceChildren(...[holes.length ? line('gap', holes, h('b', `${many(holes.length, 'Falta l’', 'Falten ')}${ranges(holes)}.`), ' La sèrie es farà sense. Si arriba abans de desar les decisions, també hi entrarà.') : null,
      ...s.groups.slice(1).map(g => line('odd', g.eps, h('b', `${ranges(g.eps)}: pistes diferents.`), ` ${many(g.eps.length, 'Porta', 'Porten')} ${holds(g)}; els altres, ${holds(main)}. A les decisions es veuen a part.`)),
      line('sample', [x.ep], h('b', `${label(x)}: episodi de mostra.`), ` S’hi mesura el CRF que faran servir tots. ${picked.has(s.season) ? 'Si' : 'És el de mida mitjana: si'} n’hi ha un amb molta més acció o molt més gra, tria’l.`),
      left.length ? line('file', null, h('b', left.length === 1 ? left[0] : `${num(left.length)} fitxers sense número d’episodi`), left.length === 1 ? ' no té número d’episodi i no hi entra.' : ` no hi entren: ${left.join(', ')}.`) : null,
      seasons.length > 1 ? line('file', null, `Cada temporada es prepara a part, amb el seu CRF: ${words(seasons.filter(q => q !== s).map(q => `la ${+q.season.slice(1)}`))} no ${many(seasons.length - 1, 'entra', 'entren')} en aquesta.`) : null].filter(Boolean));
  };
  choose(); check();
  return [stop ? h('p.note.warn', stop, ' ', h('button.quiet', { type: 'button', onclick: look }, 'Torna-ho a mirar')) : null, h('form', { onsubmit: submit },
    h('p.lead', `${some(n, 'episodi', 'episodis')}, ${size(eps.reduce((a, e) => a + e.size, 0))}${main?.duration ? `, ${span(main.duration)}${n > 1 ? ' cada un' : ''}` : ''}.`,
      main ? h('span.muted', ` ${main.width}×${main.height}, ${fps(main.fps)} fps${main.dovi ? ', Dolby Vision' : ''}${main.hdr ? ', HDR' : ''}. ${holds(main)}.`) : null), marked(...s.groups),
    grid, key,
      h('h2', 'Noms'), names, (edit.append(h('div.fields', h('label', h('span', 'Carpeta de feina, dins de ', h('code', 'jobs')), name), h('label', h('span', 'Carpeta dels fitxers finals, dins de ', h('code', 'sortida')), out),
        tail.map((p, i) => h('label', h('span', 'Final del nom, en comptes de ', h('code', p[0].trim()), tail.length > 1 ? ` (${uses(p).length > 6 ? `${num(uses(p).length)} episodis` : ranges(uses(p).map(e => e.ep))})` : ''), ends[i])))), edit),
      h('p.muted.small', { style: { 'margin-top': '14px' } }, 'La mostra i els noms es trien ara: un cop creada, des de l’app ja no es canvien. Les fonts no es toquen, i cap fitxer que ja hi sigui no se sobreescriu.'),
      h('div.savebar.last', btn, why))];
}
const arriving = (s, coming) => coming || s.episodes.some(e => e.copying);
export async function serie(sourceId, poll, app) {
  const typed = new Map(), picked = new Map(), body = h('div'), read = () => get(`/sources/${id(sourceId)}/series`); let data = await read();
  const { folder, seasons } = data, n = readable(seasons[0].episodes[0].name), show = n.ep ? n.title : folder.split('/').pop(); let at = Math.max(0, seasons.findIndex(s => s.episodes.some(e => e.id === sourceId)));
  const draw = () => body.replaceChildren(...season(data.seasons[at], { ...data, show, poll, typed, picked, app, source: sourceId, sent: () => typed.clear(), look: () => read().then(next => { data = next; at = Math.min(at, next.seasons.length - 1); draw(); again(); }, e => notice(e.message)) }).flat(9).filter(Boolean)); draw();
  /** The files are still arriving: look again by itself, and open the way when they are all here. */
  const again = () => setTimeout(async () => {
    if (!body.isConnected || !arriving(data.seasons[at], data.coming)) return;
    try { const next = await read(); if (next.seasons.length === data.seasons.length) { data = next; if (!arriving(data.seasons[at], data.coming)) return draw(); } } catch { /* the next look will tell */ }
    again();
  }, 10000);
  again();
  return [h('h1', show), folder === show ? null : h('p.muted.small', { style: { 'overflow-wrap': 'anywhere' } }, `Carpeta ${folder}`),
    seasons.length > 1 ? h('div.seg.seasons', { role: 'group', 'aria-label': 'Temporada' }, seasons.map((s, i) => h('button', { type: 'button', 'aria-pressed': String(i === at), onclick: e => { at = i; for (const b of e.currentTarget.parentNode.children) b.setAttribute('aria-pressed', String(b === e.currentTarget)); draw(); again(); } }, `Temporada ${+s.season.slice(1)}`))) : null,
    body, Object.assign(h('span', { hidden: true }), { dirty: () => typed.size > 0 })];
}

// ---- decisions for all of them ----
/** What the analysis measured in every episode: the picture they all fit in, and those that differ. */
export function surveyed(text) {
  const eps = [...text.matchAll(/^ {2}(.+?) \| picture (\d+):(\d+):(\d+):(\d+) of (\d+)x(\d+) \| (\d+)\/(\d+) interlaced\s*$/gm)].map(([, ep, ...v]) => { const [w, t, x, y, W, H, i, n] = v.map(Number); return { ep, w, t, x, y, W, H, wave: i / n > .05 }; }); if (!eps.length) return null;
  const x = Math.min(...eps.map(e => e.x)), y = Math.min(...eps.map(e => e.y)), w = Math.max(...eps.map(e => e.x + e.w)) - x, t = Math.max(...eps.map(e => e.y + e.t)) - y, sizes = new Set(eps.map(e => `${e.W}×${e.H}`)), whole = eps.every(e => w === e.W && t === e.H);
  const less = eps.filter(e => w - e.w > 8 || t - e.t > 8), small = less.map(e => e.ep), wave = eps.filter(e => e.wave).map(e => e.ep), mixed = sizes.size > 1;
  return { count: eps.length, crop: mixed || whole ? '' : `${w}:${t}:${x}:${y}`, facts: [
    mixed ? { k: 'Retall', kind: 'warn', v: `Hi ha mides diferents: ${[...sizes].join(' i ')}`, what: 'Un sol retall no els serviria a tots.' }
      : { k: 'Retall', kind: small.length ? 'warn' : 'ok', v: whole ? 'Cap: la imatge omple tot el quadre' : `${w}×${t}${small.length ? '' : ', igual a tots els episodis'}`, what: small.length ? `${many(small.length, 'A l’episodi', 'Als episodis')} ${ranges(small)} la imatge és més petita, ${words([...new Set(less.map(e => `${e.w}×${e.t}`))])}, i hi quedarà una vora negra. És el retall més gran: no talla imatge a cap episodi.` : null },
    wave.length ? { k: 'Entrellaçat', kind: 'bad', v: `Sí, ${many(wave.length, 'a l’episodi', 'als episodis')} ${ranges(wave)}`, what: 'Aquest flux no desentrellaça. No els encodis així: busca’n una font progressiva.' }
      : { k: 'Entrellaçat', kind: 'ok', v: 'No, tots són progressius' }] };
}
/** Tracks of a group as the form shows them: with what is not the same in all its episodes. */
export const shared = tracks => tracks.map(t => ({ ...t, was: t.names.length > 1 ? `el nom canvia segons l’episodi (${t.names.slice(0, 3).map(n => n || 'sense nom').join(', ')}${t.names.length > 3 ? '…' : ''})` : t.name || null, words: t.names.join(' '),
  why: t.lines && t.lines[1] > 60 && t.lines[1] > t.lines[0] * 4 ? `Entre ${num(t.lines[0])} i ${num(t.lines[1])} línies segons l’episodi. Potser no és la mateixa mena de subtítol a tots.` : null }));

const COPY = ['keep', 'name', 'language', 'default', 'forced', 'hi', 'commentary', 'original', 'flac'], like = (a, b) => COPY.every(k => (a[k] || false) === (b[k] || false));
/** The other groups do as the first one, except where the person said otherwise there. */
export function follower(main, other, before) {
  const own = new Set(before ? other.filter(o => { const m = main.find(x => x.key === o.key); return m && !like(m, o); }).map(o => o.key) : []);
  return {
    touch: t => own.add(t ? t.key : 'order'),
    follow() {
      for (const o of other) { const m = !own.has(o.key) && main.find(x => x.key === o.key); if (!m) continue; for (const k of [...COPY, 'why']) o[k] = m[k]; if (o.flac && !exact(o)) { o.flac = false; o.name = recoded(o.name, false); } }
      if (!own.has('order')) { const at = new Map(main.map((m, i) => [m.key, i])), place = new Map(other.map((o, i) => [o, at.get(o.key) ?? i - .5])); other.sort((a, b) => (a.type === 'subtitles') - (b.type === 'subtitles') || place.get(a) - place.get(b)); }
      for (const kind of ['audio', 'subtitles']) { const on = other.filter(o => o.type === kind && o.keep && o.default), one = on.find(o => own.has(o.key)) ?? on.find(o => main.some(m => m.key === o.key)) ?? on[0]; for (const o of on) o.default = o === one; }
      const audio = other.filter(o => o.type === 'audio' && o.keep); if (audio.length && !audio.some(o => o.default)) (audio.find(o => !o.commentary) ?? audio[0]).default = true;
    },
  };
}
/** Every track against every episode: who has it, and which one plays by itself. `draw` after a change. */
export function presence(groups) {
  const box = h('div.presence'), of = new Map(groups.flatMap(g => g.eps.map(e => [e, g]))), cells = places([...of.keys()].sort((a, b) => a.localeCompare(b, 'en', { numeric: true })).map(ep => ({ ep }))), n = cells.length, main = groups[0], no = c => +(/E(\d+)$/.exec(c.ep)?.[1] ?? 0);
  const draw = () => {
    const rows = []; for (const g of groups) for (const t of g.tracks) if (!rows.some(r => r.key === t.key)) rows.push(t); rows.sort((a, b) => (a.type === 'subtitles') - (b.type === 'subtitles'));
    const head = cells.map((c, i) => { const odd = of.get(c.ep) && of.get(c.ep) !== main; return h('span' + (odd ? '.odd' : ''), { style: { '--c': i + 1 } }, i === 0 || no(c) % 5 === 0 || (odd && of.get(cells[i - 1]?.ep) === main) ? h('b', short(c.ep)) : null); });
    box.style.setProperty('--n', n);
    box.replaceChildren(h('div', { role: 'img', 'aria-label': 'Quines pistes porta cada episodi. El mateix, en paraules, és a cada grup.' }, h('div.line.head', head), rows.map(r => h('div.line', h('span.what', r.name || r.codec), cells.map(c => { const t = of.get(c.ep)?.tracks.find(x => x.key === r.key); return h('i' + (!of.has(c.ep) ? '.gap' : !t ? '.no' : !t.keep ? '.cut' : t.default ? '.def' : '.on') + (of.has(c.ep) && of.get(c.ep) !== main ? '.odd' : '')); })))),
      h('p.small.muted.dots', h('span.dot.on', 'hi és'), h('span.dot.def', 'per defecte'), h('span.dot.no', 'no hi és'), groups.some(g => g.tracks.some(t => !t.keep)) ? h('span.dot.cut', 'no la conserves') : null));
  };
  draw(); return Object.assign(box, { draw });
}
/** What a group has and the first one does not, and the other way round. */
export function differences(main, other) {
  const say = t => t.name || t.was || t.codec, more = other.filter(o => !main.some(m => m.key === o.key)).map(say), less = main.filter(m => m.keep && !other.some(o => o.key === m.key)).map(say);
  const plays = l => l.find(t => t.type === 'audio' && t.keep && t.default), a = plays(main), b = plays(other);
  return [b && a?.key !== b.key ? h('p', state('warn', `Per defecte hi sonarà ${say(b)}${a ? `, i no ${say(a)}` : ''}.`)) : null, less.length ? h('p', state('warn', `Hi ${less.length === 1 ? 'falta' : 'falten'} ${words(less)}.`)) : null, more.length ? h('p', state('idle', `Només aquí: ${words(more)}.`)) : null, !more.length && !less.length ? h('p', state('idle', main.map(t => t.tid + t.key).join() === other.map(t => t.tid + t.key).join() ? 'Les mateixes pistes, però el fitxer hi escriu l’idioma d’una altra manera.' : 'Les mateixes pistes, en un altre ordre.')) : null].filter(Boolean);
}
