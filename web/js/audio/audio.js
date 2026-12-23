// Adding a track of one file to another, in sync: pick both, look, listen, correct, add. The waves live in bench.js.
import { h, num, pct, clock, state, notice, ask, store } from '../ui.js';
import { get, post, id } from '../api.js';
import { nameOf, readable, sourceList, LANGS as NAMES } from '../sheet/nou.js';
import { Bench, ms } from './bench.js';

const E = encodeURIComponent;
const CODEC = { ac3: 'AC-3', eac3: 'E-AC-3', truehd: 'TrueHD', flac: 'FLAC', aac: 'AAC', opus: 'Opus', mp3: 'MP3', dts: 'DTS', vorbis: 'Vorbis' };
const sound = s => ({ type: 'audio', language: s.language, channels: s.channels, name: s.name, codec: s.codec?.startsWith('pcm') ? 'PCM' : s.codec === 'dts' && s.lossless ? 'DTS-HD Master' : CODEC[s.codec] ?? s.codec });
const label = s => nameOf(sound(s)) || [sound(s).codec, s.channels ? `${s.channels} canals` : ''].join(' ');
const LANGS = [...NAMES, ['und', 'Sense identificar']];
const STEP = { measure: 'Per mesurar', align: 'Per ajustar', add: 'Afegint', done: 'Fet' };
const base = p => p.split('/').pop().replace(/\.[^.]+$/, '');
let bench = null;
export const closeBench = () => { bench?.close(); bench = null; document.body.classList.remove('audio'); };
export const benchKey = e => bench?.key(e);

export async function audio(route, help) {
  if (route.id === 'nou') return pair(route); if (route.id) return work(route.id, help);
  const [works, list] = await Promise.all([get('/audio'), get('/audio/sources')]);
  return [h('h1', 'Afegeix àudio'), h('p.muted', 'Posa la pista d’un fitxer dins d’un altre, quadrada pels sons que tenen en comú.'),
    works.length ? [h('h2', 'Començats'), h('ul.list', works.map(w => h('li', h('a.item', { href: `#/audio/${E(w.id)}` }, h('span.name', w.name), h('span.muted.small', STEP[w.step])))))] : null,
    h('h2', 'On el vols afegir?'), h('p.muted', 'El fitxer que et quedes: el que té la imatge bona i li falta l’idioma.'),
    list.length ? sourceList(list, x => `#/audio/nou/${E(x.id)}`, '') : h('p', 'No hi ha cap fitxer a entrada ni a sortida.')];
}

// ---- choosing ----
async function pair({ ref, dub }) {
  const list = await get('/audio/sources'), R = list.find(x => x.id === ref), D = list.find(x => x.id === dub);
  if (!R) return [h('h1', 'Afegeix àudio'), h('p.note.bad', 'Aquest fitxer ja no hi és.'), h('div.actions', h('a.btn', { href: '#/audio' }, 'Tria’n un altre'))];
  if (!D) {
    const key = n => readable(n).title.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, ' ').trim(), others = list.filter(x => x.id !== ref), same = others.filter(x => key(x.name) === key(R.name) && (readable(x.name).ep ?? '') === (readable(R.name).ep ?? ''));
    return [h('h1', 'D’on surt l’àudio nou?'), h('p.muted', 'S’afegirà a ', h('b', readable(R.name).title), '. Tria el fitxer que té la pista que hi falta.'),
      same.length ? [h('h2', 'Del mateix títol'), h('ul.list', same.map(x => h('li', h('a.item', { href: `#/audio/nou/${E(ref)}/${E(x.id)}`, title: x.name }, h('span.name', readable(x.name).title), h('span.muted.small', readable(x.name).tags || x.name))))), h('h2', 'Tots els altres')] : null,
      sourceList(others.filter(x => !same.includes(x)), x => `#/audio/nou/${E(ref)}/${E(x.id)}`, '')];
  }
  const [a, b] = await Promise.all([get(`/audio/sources/${id(ref)}/probe`), get(`/audio/sources/${id(dub)}/probe`)]), of = p => p.tracks.filter(t => t.type === 'audio'), ra = of(a), da = of(b), cat = t => /^(ca|cat)/.test(t.language ?? '');
  const pick = { ref: (ra.find(t => t.original) ?? ra.find(t => t.default) ?? ra[0])?.tid, dub: (da.find(cat) ?? da.find(t => /^(es|spa)/.test(t.language ?? '')) ?? da[0])?.tid };
  const radios = (side, l) => l.length ? h('div.radios', l.map(t => h('label', h('input', { type: 'radio', name: side, checked: t.tid === pick[side], onchange: () => { pick[side] = t.tid; } }), h('span', nameOf(t) || t.codec, t.name && t.name !== nameOf(t) ? h('span.muted.small', ` ${t.name}`) : null)))) : h('p.note.bad', 'Aquest fitxer no té cap pista d’àudio.');
  const name = h('input', { type: 'text', value: readable(R.name).title + (readable(R.name).ep ? ` ${readable(R.name).ep}` : ''), id: 'aname' }), far = a.duration && b.duration ? Math.abs(a.duration - b.duration) : 0;
  const go = h('button.btn.main', { disabled: !ra.length || !da.length, onclick: async () => {
    go.disabled = true;
    try { const w = await post('/audio', { name: name.value.trim(), ref: { sourceId: ref, tid: pick.ref }, dub: { sourceId: dub, tid: pick.dub } }); await post(`/audio/${id(w.id)}/runs`, { requestId: crypto.randomUUID(), action: 'measure' }); location.hash = `#/audio/${E(w.id)}`; }
    catch (e) { notice(e.message, 12000); go.disabled = false; }
  } }, 'Compara-les');
  return [h('h1', 'Quines pistes es comparen?'),
    h('h2', 'El teu fitxer'), h('p.muted.small.path', R.name), radios('ref', ra), ra.length > 1 ? h('p.muted.small', 'Serveix per sincronitzar. L’original sol anar millor: comparteix música i efectes amb el so nou.') : null,
    h('h2', 'L’àudio que hi afegeixes'), h('p.muted.small.path', D.name), radios('dub', da),
    far > 5 ? h('p.note', `Una dura ${far > 90 ? `${num(far / 60, 1)} min` : `${num(far)} s`} més que l’altra. Pot ser un altre muntatge o una altra velocitat: es mesura igualment.`) : null,
    h('h2', h('label', { for: 'aname' }, 'Nom del treball')), name, h('div.actions', go)];
}

// ---- one work ----
async function work(wid, help) {
  const el = h('div.sync'), $ = id => document.getElementById(id); let d, timer, hit = null, form = null, sent = false; const heard = new Set(store.list('heard:' + wid));
  const fail = e => notice(e.message ?? e, 12000), url = `/audio/${id(wid)}`;
  const start = async (body, btn) => { if (btn) btn.disabled = true; try { await post(`${url}/runs`, { requestId: crypto.randomUUID(), ...body }); await load(); } catch (e) { fail(e); if (btn) btn.disabled = false; } };
  /** The next look. One that fails, whoever asked for it, is tried again. */
  const later = ms => { clearTimeout(timer); timer = setTimeout(() => el.isConnected && load().catch(() => {}), ms); };
  const load = () => look().catch(e => { later(4000); throw e; });
  const look = async () => {
    clearTimeout(timer); const x = await get(url); d = x; d.ref.label = label(d.ref); d.dub.label = label(d.dub);
    if (d.runId && bench?.player?.on) bench.toggle(); if (el.contains(document.activeElement) && document.activeElement.tagName === 'SELECT' && !d.runId) bench?.open(d); else show(); later(d.runId ? 1000 : 8000);
  };
  const change = async plan => { try { const x = await post(`${url}/plan`, { rev: d.rev, ...plan }); bench.held = false; Object.assign(d, x); d.ref.label = label(d.ref); d.dub.label = label(d.dub); bench.open(d); draw(); } catch (e) { fail(e); bench.held = false; await load(); } };
  const fit = async (span = 1) => {
    if (sent) return; sent = true; hit = { busy: true }; draw();
    try { hit = await bench.match(span); if (hit.clear && hit.corr >= .3) { bench.sel = hit.i; const all = bench.all; bench.shift(hit.off - hit.was); bench.all = all; hit.done = true; } } catch (e) { hit = { error: e.message }; } sent = false; draw();
  };
  const show = () => {
    const ready = d.plan && d.ref.samples && d.step !== 'measure'; document.body.classList.toggle('audio', !!ready);
    if (ready) { bench ??= new Bench($('bench'), { change, cursor: () => draw(), fail, help, fit: () => fit() }); const first = bench.tag !== d.ref.v + d.dub.v; bench.open(d); const x = first && failed() && listening().listen[0]; if (x) bench.go(x.T); } else if (bench) { bench.close(); bench = null; } draw();
  };

  /** Measured points that sit on the plan, and those that do not: neighbours that are off the same way make one stretch. */
  const points = () => {
    const w = bench.points, bad = w.filter(x => Math.abs(x.d) > bench.slack), runs = [];
    for (const x of w) { const r = runs.at(-1), off = Math.abs(x.d) > bench.slack; if (off && r?.open && Math.sign(r.d) === Math.sign(x.d) && x.T - r.T1 < 200) { r.T1 = x.T; r.n++; if (Math.abs(x.d) > Math.abs(r.d)) { r.d = x.d; r.T = x.T; } } else { if (r) r.open = false; if (off) runs.push({ T0: x.T, T1: x.T, T: x.T, d: x.d, n: 1, open: true }); } }
    return { w, bad, runs, mute: bench.windows.length - w.length };
  };
  const result = () => {
    if (!hit) return null; if (hit.busy) return h('p.muted', 'Comparant el so al voltant del cursor.'); if (hit.error) return h('p.note.bad', hit.error);
    const W = 420, H = 72, c = hit.curve, x = i => i / (c.length - 1) * W, y = v => H - 2 - Math.max(0, v) * (H - 16);
    const top = c.indexOf(Math.max(...c)), at = x(top) / W * 100, zero = Math.abs(at - 50) > 9;
    const curve = h('svg.curve', { viewBox: `0 0 ${W} ${H}`, preserveAspectRatio: 'none', 'aria-hidden': 'true' }, h('path', { d: `M${x(0)} ${H}L` + c.map((v, i) => `${x(i).toFixed(1)} ${y(v).toFixed(1)}`).join('L') + `L${W} ${H}Z`, fill: 'var(--hot)', opacity: .1 }), zero ? h('line', { x1: W / 2, x2: W / 2, y1: 0, y2: H, stroke: 'var(--muted)', 'stroke-dasharray': '2 4', 'vector-effect': 'non-scaling-stroke' }) : null, h('path', { d: 'M' + c.map((v, i) => `${x(i).toFixed(1)} ${y(v).toFixed(1)}`).join('L'), fill: 'none', stroke: 'var(--hot)', 'stroke-width': 1.5, 'vector-effect': 'non-scaling-stroke' }), h('line', { x1: x(top), x2: x(top), y1: y(c[top]) + 5, y2: H, stroke: 'var(--ecliptic)', 'stroke-width': 2, 'vector-effect': 'non-scaling-stroke' }));
    const text = hit.done ? state('ok', Math.abs(hit.off - hit.was) < .0005 ? 'Aquí ja quadrava.' : `Mogut ${ms(hit.off - hit.was)}. El so coincideix un ${pct(hit.corr)}.`) : state('warn', hit.corr < .3 ? 'Aquí no sonen igual: deu ser diàleg. Prova-ho en un cop, una porta o la música.' : 'Hi ha més d’un punt on encaixaria.');
    return h('div.hit', text, h('p.muted.small', 'Semblança dels dos sons segons quant es mou el nou. La ratlla groga és on més coincideixen.'), curve, h('p.axis.muted.small', [[0, `−${num(hit.span)} s`, 'start'], zero ? [50, 'abans', 'mid'] : null, [at, ms(hit.off - hit.was, 0), at < 14 ? 'start' : at > 86 ? 'end' : 'mid.on'], [100, `+${num(hit.span)} s`, 'end']].filter(q => q && !(q[1] !== 'abans' && q[0] % 100 === 0 && Math.abs(at - q[0]) < 16 && q[0] !== at)).map(([p, t, c]) => h('span.' + c, { style: { left: p + '%' } }, t))),
      hit.done ? null : h('div.verbs', hit.corr >= .15 ? h('button.quiet', { onclick: () => { bench.sel = hit.i; bench.shift(hit.off - hit.was); hit.done = true; draw(); } }, `Posa’l igualment a ${ms(hit.off)}`) : null, hit.span < 10 ? h('button.quiet', { onclick: () => fit(10) }, 'Busca fins a 10 s') : null));
  };
  const addForm = () => {
    if (!form) { const cat = /^(ca|cat)/.test(d.dub.language ?? ''), s = sound(d.dub); if (d.plan.method === 'flac') s.codec = 'FLAC'; if (d.plan.method === 'reencode' && d.plan.formatChange) s.codec = 'E-AC-3'; form = { name: nameOf(s) || label(d.dub), language: LANGS.find(([k]) => k === ({ ca: 'cat', es: 'spa', en: 'eng', ja: 'jpn', eu: 'eus', gl: 'glg', fr: 'fra', it: 'ita', de: 'deu', pt: 'por', ko: 'kor', zh: 'zho' }[d.dub.language] ?? d.dub.language))?.[0] ?? 'und', default: cat, output: `${base(d.ref.file)}${cat ? ' [+CAT]' : ''}`, reencode: false }; }
    const small = d.plan.method === 'reencode' && bench.plan.k !== 1 && bench.creep < .02;
    const f = form, upd = k => e => { f[k] = e.target.type === 'checkbox' ? e.target.checked : e.target.value; if (k === 'language' || k === 'reencode') draw(); }, how = { sync: 'La pista es copia tal com és, només amb el decalatge.', frames: 'Es copien els blocs originals i als talls s’hi posa silenci. No es recodifica res.', pcm: 'Les mostres es copien exactes i als talls s’hi posa silenci.', flac: d.plan.formatChange ? 'Per poder tallar-la sense pèrdua, la pista passa a FLAC amb les mateixes mostres.' : 'Es talla sense pèrdua i es torna a desar en FLAC.', reencode: `Aquesta pista té pèrdua i s’ha de tallar o canviar de velocitat: caldria recodificar-la${d.plan.formatChange ? ' en E-AC-3, perquè no hi ha cap bon codificador de DTS' : ''}, i hi perd una mica.` }[d.plan.method];
    const body = () => ({ action: 'add', rev: d.rev, track: { name: f.name.trim(), language: f.language, default: f.default }, output: f.output.trim(), ...(d.plan.method === 'reencode' ? { reencode: f.reencode } : {}) });
    const off = bench.held || (d.plan.method === 'reencode' && !f.reencode) || f.language === 'und';
    f.body = body; f.off = off;
    return [h('h2', { id: 'add-form' }, 'Com quedarà'), h('p.muted', small ? `La velocitat és quasi la mateixa: si es deixa córrer, el so no se separa mai més de ${num(bench.creep * 1000, 1)} ms, i no se sent. Així es pot copiar sense recodificar.` : how),
      small ? h('div.verbs', h('button.btn', { 'data-k': 'level', onclick: () => bench.level() }, 'Copia-la sense recodificar')) : null,
      d.plan.method === 'reencode' ? h('label.flag', h('input', { type: 'checkbox', checked: f.reencode, 'data-k': 'ren', onchange: upd('reencode') }), small ? ' O recodifica-la per clavar la velocitat' : ' Accepto recodificar aquesta pista') : null,
      h('div.fields.pair', h('label', 'Nom de la pista', h('input', { type: 'text', value: f.name, 'data-k': 'fn', oninput: upd('name') })), h('label', 'Idioma', h('select', { 'data-k': 'fl', onchange: upd('language') }, LANGS.map(([k, t]) => h('option', { value: k, selected: k === f.language }, t)))), h('label.whole', 'Fitxer nou, a sortida', h('input', { type: 'text', value: f.output, 'data-k': 'fo', oninput: upd('output') }))),
      h('label.flag', h('input', { type: 'checkbox', checked: f.default, 'data-k': 'fd', onchange: upd('default') }), ' Que soni per defecte'),
      f.language === 'und' ? h('p.note', 'Escolta la pista i tria’n l’idioma.') : null,
      h('p.muted.small', 'Es crea un fitxer nou. El teu no es toca.')];
  };
  const failed = () => !!d.verify && !d.verify.ok && d.verify.rev === d.rev;
  /** What a person should hear before saying yes: what does not match, then the cuts nobody could place well. The most doubtful first. */
  const listening = () => {
    const l = bench.list, at = t => { const q = l.findLast(y => t > y.a0 + .001) ?? l[0]; return bench.plan.k * t + q.off; }, notes = bench.notes.filter(n => !n.sure || n.uncertainty > .25);
    const listen = [...points().runs.map(x => ({ T: x.T, k: 'r' + Math.round(x.T), t: x.n > 1 ? `No quadra fins a ${clock(x.T1)}` : 'No quadra', from: x.T0, v: ms(x.d), w: 1e3 + Math.abs(x.d) * 1e3, hot: true })), ...notes.map(n => ({ T: at(n.t), from: at(n.t), k: 'c' + Math.round(n.t), t: n.sure ? 'Tall mesurat' : 'Tall dubtós', v: `±${num(n.uncertainty, 1)} s`, w: (n.sure ? 0 : 100) + n.uncertainty, hot: !n.sure }))].sort((a, b) => b.w - a.w).slice(0, 40);
    return { listen, left: listen.filter(x => !heard.has(x.k)) };
  };
  const hear = x => { bench.go(x.T - 2, 12); bench.listen(x.T - 2); heard.add(x.k); store.set('heard:' + wid, JSON.stringify([...heard])); draw(); };
  /** Always in sight: what is left to hear and the one button that ends the work. */
  const bar = (listen, left) => {
    if (d.mount) return h('div.savebar', h('a.btn.main', { href: `#/pistes/${E(d.mount)}` }, 'Accepta-ho i torna a les pistes'), h('p.small.muted', bench.held ? 'Desant els canvis.' : listen.length ? 'Escoltar-ho abans és opcional.' : 'Tot el que ve d’aquest fitxer es mourà igual.'));
    const refused = failed(), n = listen.length, why = form.language === 'und' ? 'Falta triar l’idioma.' : d.plan.method === 'reencode' && !form.reencode ? 'Falta decidir si es recodifica.' : bench.held ? 'Desant els canvis.' : null;
    const next = refused && left.length ? h('button.btn.main', { 'data-k': 'next', onclick: () => hear(left[0]) }, n === 1 ? 'Escolta el punt' : `Escolta el següent (${num(n - left.length + 1)} de ${num(n)})`) : null;
    const go = refused ? h('button.btn' + (next ? '' : '.main'), { disabled: form.off || left.length > 0, 'data-k': 'add', onclick: async e => { if (await ask('L’afegeixes igualment?', 'La comprovació ha trobat punts on el so no quadra amb el fitxer. Fes-ho només si els has escoltat i estan bé.', 'Afegeix-lo')) start({ ...form.body(), accept: true }, e.target); } }, 'Afegeix-lo igualment')
      : h('button.btn.main', { disabled: form.off, 'data-k': 'add', onclick: e => start(form.body(), e.target) }, 'Afegeix l’àudio');
    return h('div.savebar', next, next ? null : go, h('p.small.muted', next ? (left.length > 1 ? 'Abans, escolta’ls' : 'Abans, escolta’l') : why ? h('a', { href: '#add-form', onclick: e => { e.preventDefault(); $('add-form')?.scrollIntoView({ block: 'start' }); } }, why) : n ? `${num(n - left.length)} de ${num(n)} ${n === 1 ? 'punt escoltat' : 'punts escoltats'}` : 'Res per escoltar abans'), next ? go : null);
  };
  const tenth = s => `${clock(s)},${Math.floor(Math.max(0, s) * 10 + 1e-6) % 10}`;
  const tune = () => {
    const l = bench.list, p = l[bench.sel], many = l.length > 1, { w, bad, mute } = points(), { listen, left } = listening();
    const nudge = [[-.01, '−10'], [-.001, '−1'], [.001, '+1'], [.01, '+10']].map(([v, t]) => h('button', { 'data-k': 'n' + v, 'aria-label': `Mou ${t} ms`, onclick: () => bench.shift(v) }, t));
    const way = p.off ? `Firmament fa sonar el so nou més ${p.off < 0 ? 'aviat' : 'tard'}.` : 'El so nou no es mou.', easy = d.mount && w.length && !bad.length;
    const todo = listen.length ? [h('h2', 'Per escoltar'), h('p.muted', 'Primer el més dubtós. Clica un punt per escoltar-lo.'), h('ul.moments.hear', listen.map(x => h('li' + (heard.has(x.k) ? '.heard' : x.hot ? '.hot' : ''), h('button', { 'data-k': 'h' + x.k, onclick: () => hear(x) }, h('span', tenth(x.from)), h('span', x.t, heard.has(x.k) ? [' ', state('ok', ''), h('span.sr', 'Escoltat')] : null), h('span.v', x.v)))))] : null;
    /** One cut, told in plain words. */
    const gap = l.length === 2 ? l[1].off - l[0].off : 0, cutText = easy && Math.abs(gap) > .05 ? `Cap al ${clock(l[0].T1)}, a l’altre fitxer ${gap > 0 ? `li falten ${num(gap, 1)} s. Firmament hi deixa silenci i la resta torna a quadrar.` : `li sobren ${num(-gap, 1)} s. Firmament els treu i la resta torna a quadrar.`}` : null;
    const tools = h('div.verbs.tools', h('button.quiet', { 'data-k': 'cut', onclick: () => bench.cutHere() }, 'Talla al cursor'), bench.moved ? h('button.quiet', { 'data-k': 'reset', onclick: () => { hit = null; bench.restore(); } }, 'Torna al que s’ha mesurat') : null);
    /** When it already fits, the tools to move it wait folded: nobody needs them to go on. */
    const byHand = (fold, x) => fold ? [h('details.byhand', { open: !!el.querySelector('details.byhand')?.open }, h('summary', 'Ajusta-ho a mà'), x)] : x;
    return [
      d.plan.measured || d.plan.edited ? h('p.lead', w.length ? state(bad.length ? 'warn' : 'ok', `${bad.length ? `${num(w.length - bad.length)} de ${num(w.length)} punts comparats quadren.` : `Quadra als ${num(w.length)} punts comparats.`}${mute > 0 ? ` En ${num(mute)} ${mute === 1 ? 'altre' : 'altres'} no hi ha prou so per saber-ho.` : ''}`) : state('idle', 'Ajustat a mà.')) : h('p.note', 'No s’han trobat prou sons en comú per mesurar-ho. Busca un cop o una porta que se senti als dos, posa-hi el cursor i arrossega la banda taronja.'),
      d.plan.inverted ? h('p.muted.small', 'El so nou té la polaritat invertida. No se sent, i s’ha tingut en compte per comparar-lo.') : null,
      d.mount && w.length && !bad.length ? h('p.muted.small', left.length ? `Ja està llest. Si en vols estar segur, escolta ${left.length > 1 ? 'els talls' : 'el tall'} de sota.` : 'Ja està llest.') : null,
      cutText && h('p.note', cutText),
      h('div.offset', many ? h('p.muted', `Tros ${p.i + 1} de ${l.length}, de ${tenth(p.T0)} a ${tenth(p.T1)}`) : null, h('b', ms(p.off, easy ? 0 : 1)), h('p.muted', way)),
      ...byHand(easy, [h('div.row', h('div.seg.push', { role: 'group', 'aria-label': 'Mou el so nou, en mil·lisegons' }, nudge), h('span.muted', 'ms'), h('button.quiet', { 'data-k': 'undo', disabled: !bench.undo.length, title: 'Tecla Z', onclick: () => bench.back() }, 'Desfés'), h('button.btn', { 'data-k': 'fit', disabled: sent, onclick: () => fit(), title: 'Tecla F' }, 'Ajusta’l al cursor')),
      many ? h('label.flag', h('input', { type: 'checkbox', checked: bench.all, 'data-k': 'all', onchange: e => { bench.all = e.target.checked; } }), ' Mou tots els trossos alhora') : null, result(),
      easy ? tools : null]), failed() ? todo : null,
      many ? [h('h2', 'Trossos'), h('p.muted', 'Els dos fitxers no tenen el mateix muntatge. Cada tros va amb el seu decalatge.'), h('ol.pieces', l.map(q => h('li', { 'aria-current': q.i === p.i ? 'true' : null }, h('button', { 'data-k': 'p' + q.i, onclick: () => bench.go(q.T0 + .01, 20) }, h('span.i', String(q.i + 1)), h('span', `${tenth(q.T0)} a ${tenth(q.T1)}`), h('span.v', ms(q.off, easy ? 0 : 1))), q.i ? h('button.quiet.small', { 'data-k': 'j' + q.i, onclick: () => bench.join(q.i - 1) }, 'Treu el tall') : h('span'))))] : null,
      failed() ? null : todo,
      easy ? null : tools,
      d.mount ? null : addForm(), bar(listen, left)];
  };
  /** A long stretch that nobody has compared, on the clock of the finished file. */
  const blind = () => d.verify?.ok && d.verify.blind ? h('p.note.warn', `Entre ${clock(d.verify.blind[0])} i ${clock(d.verify.blind[1])} no hi ha prou so en comú per comprovar-ho. Escolta’n algun tros.`) : null;
  const busy = () => h('div.live', h('p.big', d.pct != null ? pct(d.pct) : 'En marxa'), h('div.track', h('i', h('b', { style: { width: (d.pct ?? 0) * 100 + '%' } }))), h('p', d.stage ?? 'Començant'), h('p.muted.small', 'Pots tancar aquesta pàgina: la feina continua.'));
  const draw = () => {
    if (d.mount) dispatchEvent(new CustomEvent('up', { detail: `#/pistes/${E(d.mount)}` }));
    const act = document.activeElement, k = el.contains(act) ? act.dataset.k : null, pos = act?.selectionStart, head = [h('h1', d.mount ? 'Com quadra' : d.name), h('p.muted', h('b', d.dub.label), ` a sobre de ${d.ref.label}`), d.mount ? h('p.muted.small.path', d.dub.file) : null], again = t => h('button.btn' + (t ? '.main' : ''), { onclick: e => start({ action: 'measure' }, e.target) }, t || 'Torna a mesurar');
    const out = bench && d.verify && !d.verify.ok && d.verify.rev === d.rev ? points().bad.length : 0;
    const err = d.error && !d.runId ? h('p.note.bad', out ? `Encara no s’ha afegit: a la pista ja feta, ${out > 1 ? `${num(out)} punts no quadren` : 'un punt no quadra'}. ${out > 1 ? 'Escolta’ls' : 'Escolta’l'} i decideix.` : d.error, out ? [' ', h('button.quiet', { 'data-k': 'first', onclick: () => hear(listening().listen[0]) }, `Escolta ${clock(listening().listen[0].from)}`)] : null) : null;
    el.replaceChildren(...[head, d.runId ? busy() : d.step === 'done' ? [h('div.verdict.publish', state('ok', 'Afegit'), h('p.path', d.output), h('p.muted', d.verify?.ok ? 'És a sortida, amb la sincronització comprovada.' : 'És a sortida. La comprovació havia trobat punts que no quadren i vas decidir afegir-lo igualment.'), blind()), h('details', { open: !!el.querySelector('details.re')?.open, class: 're' }, h('summary', 'Corregeix-lo i fes-ne un altre'), bench ? tune() : null)] : bench ? [err, tune()] : [err ?? h('p.muted', 'Encara no s’han comparat.'), h('div.actions', again('Compara-les'))]].flat(9).filter(Boolean));
    if (k) { const n = [...el.querySelectorAll('[data-k]')].find(x => x.dataset.k === k); n?.focus({ preventScroll: true }); if (pos != null && n?.setSelectionRange) n.setSelectionRange(pos, pos); }
  };
  await load(); return [el];
}
