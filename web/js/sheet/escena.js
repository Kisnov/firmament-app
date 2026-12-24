// Does an audio track sound like another scene? Asked for with a button, compared with the original one, and listened to by a person.
import { h, num, pct, clock, span, state, notice } from '../ui.js';
import { get, post, run, id } from '../api.js';

const HEARD = 20, FEW = 6, FAR = 1800;                                     // seconds of a clip (server/sound.py); rows shown at first; farther than this is drawn at the edge
const about = s => { const m = Math.round(s / 60); return m < 1 ? 'menys d’un minut' : m === 1 ? 'un minut' : `uns ${num(m)} minuts`; };
/** How long the pieces of a track are, those that overlap counted once. */
export const length = pieces => { let end = 0, sum = 0; for (const p of [...pieces].sort((a, b) => a.from - b.from)) { sum += Math.max(0, p.to - Math.max(end, p.from)); end = Math.max(end, p.to); } return sum; };
/** «a l’1:00», «a l’11:20», «al 7:28». */
const at = s => /^(1|11):/.test(clock(s)) ? `a l’${clock(s)}` : `al ${clock(s)}`;
export const shift = off => `${off < 0 ? '−' : '+'}${clock(Math.abs(Math.round(off)))}`;
/** What is said of a track: never that it is right, only what was compared. */
export function verdict({ pieces, known, total }) {
  const share = total ? Math.min(1, known / total) : 0, rest = share > .99 ? '' : `Un ${pct(1 - share)} no s’ha pogut comparar.`, near = pieces.filter(p => Math.abs(p.off) <= FAR), l = near.length ? near : pieces;
  if (pieces.length) return { kind: 'warn', text: `Possible àudio d’una altra escena, ${about(length(l))}${l.length > 1 ? ` en ${num(l.length)} trossos` : ''}${l.length < pieces.length ? `, i ${pieces.length - l.length === 1 ? 'un' : num(pieces.length - l.length)} de molt lluny` : ''}`, more: rest };
  if (share < .1) return { kind: 'info', text: 'No s’ha pogut comparar', more: 'Gairebé tot és diàleg o silenci, o és una mescla molt diferent. Escolta-la tu.' };
  return { kind: 'info', text: `Cap tros d’una altra escena en el ${pct(share)} comparat`, more: rest };
}
/** What the pieces have in common, if they are enough to tell. */
export function pattern(pieces) {
  const near = pieces.map(p => p.off).filter(o => Math.abs(o) <= FAR); if (near.length < 3) return null;
  const [lo, hi] = [Math.min(...near), Math.max(...near)]; if (lo < 0 && hi > 0) return null;
  return hi - lo < 2 ? `Tots es desplacen igual, ${shift(near[0])}.` : `El desfasament va de ${shift(Math.abs(lo) < Math.abs(hi) ? lo : hi)} a ${shift(Math.abs(lo) < Math.abs(hi) ? hi : lo)}. Podria ser un doblatge fet per a un altre muntatge.`;
}

/** The film from left to right, a dot for each moment: on the line, the sound is in its place; the farther from it, the farther the scene it comes from. */
function drift(x, pick, W) {
  const far = x.pieces.some(p => p.off < -FAR), H = far ? 236 : 210, L = 76, near = x.pieces.map(p => p.off).filter(o => Math.abs(o) <= FAR), top = Math.max(0, ...near), low0 = Math.min(0, ...near), unit = [1, 2, 5, 10, 20, 60, 120, 300, 600, 900].find(s => (top - low0) / s <= 4) ?? 900, up = Math.ceil(top / unit) * unit, down = Math.floor(low0 / unit) * unit, room = (up - down || FAR) * .34,
    hi = x.pieces.some(p => p.off > FAR) ? up + room : up, lo = x.pieces.some(p => p.off < -FAR) ? down - room : down, Y = o => 30 + (hi - Math.max(lo, Math.min(hi, o))) / (hi - lo || 1) * (H - 60), X = t => L + t / x.total * (W - L - 4);
  const flat = !x.pieces.length, base = flat ? 16 : Y(0), n = Math.round((W - L) / 4.4), dots = Array.from({ length: n }, (_, i) => { const t = (i + .5) / n * x.total, m = x.marks[Math.min(x.marks.length - 1, Math.floor(t / x.step))]; if (t > x.marks.length * x.step && !x.pieces.some(q => t <= q.to)) return { t }; const near = x.total / n / 2, p = x.pieces.find(q => q.from <= t && t <= q.to) ?? x.pieces.find(q => q.from < t + near && q.to > t - near); return { t, p, m: p ? 'e' : m === 'h' ? 'h' : 'u' }; });
  const step = [60, 120, 300, 600, 1800, 3600, 7200].find(s => x.total / s * 74 < W - L) ?? 7200, ticks = []; for (let t = 0; (x.total - t) / x.total * (W - L) > (x.total > 3600 ? 84 : 52); t += step) ticks.push(t); ticks.push(x.total);
  const low = flat ? 34 : H - 18, guides = []; for (let o = down; o <= up; o += unit) if (o) guides.push(o);
  const out = [-1, 1].filter(s => x.pieces.some(p => p.off * s > FAR)).flatMap(s => { const y = Y(s * 9e9), cut = (y + Y(s < 0 ? down : up)) / 2; return [h('path.break', { d: `M${L - 4} ${cut + 3}l8 -6m-4 9l8 -6` }), h('line.far', { x1: L, x2: W, y1: cut, y2: cut }), h('text', { x: 0, y: y + 4 }, 'Molt lluny'),
    x.pieces.filter(p => p.off * s > FAR).map(p => { const at = X((p.from + p.to) / 2), end = at > W / 2; return h('text', { x: at + (end ? -12 : 12), y: y + 4, 'text-anchor': end ? 'end' : 'start' }, shift(p.off)); })]; });
  return h('svg.drift', { viewBox: `0 0 ${W} ${flat ? 52 : H}`, style: { height: `${flat ? 52 : H}px` }, 'aria-hidden': 'true' },
    flat ? null : h('text', { x: 0, y: 9 }, 'Desfasament: + vol dir que a l’original sona més tard'),
    h('line', { x1: L, x2: W, y1: base, y2: base }), h('text', { x: 0, y: base + 4 }, 'Al seu lloc'),
    flat ? null : guides.flatMap(o => [h('line.guide', { x1: L, x2: W, y1: Y(o), y2: Y(o) }), h('text', { x: 0, y: Y(o) + 4 }, shift(o))]), out,
    ticks.map((t, i) => h('text', { x: X(t), y: low + 14, 'text-anchor': i === ticks.length - 1 ? 'end' : 'middle' }, clock(t))),
    [...x.marks.matchAll(/-+/g)].filter(m => !x.pieces.some(p => p.from <= m.index * x.step && (m.index + m[0].length) * x.step <= p.to)).map(m => { const a = X(m.index * x.step), w = Math.max(3, X((m.index + m[0].length) * x.step) - a); return h('rect.u', { x: a, y: base - 6, width: w, height: 12 }); }),
    x.pieces.map((p, i) => h('line.span', { 'data-p': i, x1: X(p.from), x2: X(p.to), y1: Y(p.off), y2: Y(p.off) })),
    dots.filter(d => d.m && d.m !== 'u').map(d => h('circle', { class: d.m, cx: X(d.t), cy: d.p ? Y(d.p.off) : base, r: d.p ? 2.5 : 1.6, 'data-p': d.p ? x.pieces.indexOf(d.p) : null })),
    x.pieces.map((p, i) => h('rect.hit', { 'data-p': i, x: X(p.from) - 3, y: 18, width: X(p.to) - X(p.from) + 6, height: low - 20, onclick: () => pick?.(i) }, h('title', `${clock(p.from)} a ${clock(p.to)}`))));
}

export function scene(t, tracks, app, redraw) {
  const box = h('section.scene'), player = new Audio(), out = h('div'), note = h('p.small.miss'), which = h('div.which-one', { hidden: true }), again = h('div'), said = h('p', { role: 'status' }), live = h('div'), rest = h('p.small.muted'), of = () => app.snap.active.find(a => a.titleId === t.id && a.stage === 'elsewhere');
  let on = null, open = null, frame = 0, was = false, result = null;
  const name = tid => tracks.find(x => x.tid === tid)?.name || `pista ${tid}`, mine = () => tracks.filter(x => x.type === 'audio' && x.keep && !x.commentary);
  const quiet = () => { player.pause(); cancelAnimationFrame(frame); on?.stop(); on = null; }, close = () => { quiet(); open?.shut(); open = null; };
  player.onended = quiet; player.onerror = () => { if (on) { quiet(); notice('No s’ha pogut llegir aquest tros de so.'); } };
  const follow = () => { on?.at(player.currentTime / HEARD); frame = requestAnimationFrame(follow); };
  /** Twenty seconds of a track, drawn and listened to. */
  const lane = (tid, at, text, what, cls) => {
    let url = `/api/v1/titles/${id(t.id)}/sound?tid=${tid}&ms=${Math.max(0, Math.round(at * 1000))}`, wave = h('div.wave', h('span.small.muted', 'Llegint…')), head = h('i'); const gone = new AbortController();
    const b = h('button.btn', { type: 'button', 'aria-pressed': 'false', 'aria-label': `${text}: ${what}`, onclick: () => on?.b === b ? quiet() : play(0) }, text);
    const play = from => {
      quiet(); on = { b, stop: () => { b.setAttribute('aria-pressed', 'false'); el.classList.remove('on'); }, at: x => { head.style.left = `${Math.min(1, x) * 100}%`; const now = Math.round(Math.min(1, x) * HEARD); wave.setAttribute('aria-valuenow', now); wave.setAttribute('aria-valuetext', `${now} de ${HEARD} segons`); } };
      b.setAttribute('aria-pressed', 'true'); el.classList.add('on'); if (player.of !== url) { player.src = player.of = url; } player.currentTime = from * HEARD; player.play().catch(() => {}); follow();
    };
    const el = h(`div.lane.${cls}`, b, wave);
    fetch(url, { signal: gone.signal }).then(r => r.ok ? r.arrayBuffer() : Promise.reject()).then(x => { if (gone.signal.aborted) throw 0; url = URL.createObjectURL(new Blob([x], { type: 'audio/wav' })); return new OfflineAudioContext(1, 1, 8000).decodeAudioData(x); }).then(x => {
      const n = 240, d = x.getChannelData(0), size = Math.floor(d.length / n), loud = Array.from({ length: n }, (_, i) => { let m = 0; for (let j = i * size; j < (i + 1) * size; j++) m = Math.max(m, Math.abs(d[j])); return m; }), max = Math.max(...loud, .001), tall = v => Math.max(.5, (v / max) ** .7 * 19);
      wave.replaceChildren(h('svg', { viewBox: `0 0 ${n * 3} 40`, preserveAspectRatio: 'none', 'aria-hidden': 'true' }, h('path', { d: loud.map((v, i) => { const y = tall(v); return `${i ? 'L' : 'M'}${i * 3 + 1.5} ${20 - y}`; }).join('') + loud.map((_, i) => { const j = n - 1 - i; return `L${j * 3 + 1.5} ${20 + tall(loud[j])}`; }).join('') + 'Z' }), h('path.star', { d: loud.map((v, i) => { const y = tall(v); return y < 5 || v < (loud[i - 1] ?? 0) || v < (loud[i + 1] ?? 0) ? '' : `M${i * 3 + 1.5} ${20 - y}h0M${i * 3 + 1.5} ${20 + y}h0`; }).join('') })), head);
      wave.tabIndex = 0; for (const [k, v] of Object.entries({ role: 'slider', 'aria-label': `Moment de ${text}`, 'aria-valuemin': 0, 'aria-valuemax': HEARD, 'aria-valuenow': 0, 'aria-valuetext': `0 de ${HEARD} segons` })) wave.setAttribute(k, v);
      wave.onkeydown = e => { const d = { ArrowLeft: -2, ArrowRight: 2 }[e.key]; if (!d) return; e.preventDefault(); const now = Math.max(0, Math.min(HEARD - 1, (on?.b === b ? player.currentTime : 0) + d)); play(now / HEARD); };
      wave.onclick = e => { const r = wave.getBoundingClientRect(); play((e.clientX - r.left) / r.width); };
    }).catch(() => wave.replaceChildren(h('span.small.miss', 'No s’ha pogut llegir aquest tros de so.')));
    return Object.assign(el, { play, free: () => { gone.abort(); if (url.startsWith('blob:')) URL.revokeObjectURL(url); } });
  };
  /** One piece: what sounds there, and opened, the track over the two places of the original. All is said of the moment that is listened to. */
  const row = (x, p, i, map) => {
    const from = Math.round(Math.max(p.from, (p.from + p.to - HEARD) / 2)), here = at(from), there = at(Math.round(from + p.off)), when = `${clock(p.from)} a ${clock(p.to)}`, told = `${here[0].toUpperCase()}${here.slice(1)} hi sona el que a l’original és ${there}`;
    const b = h('button.btn', { type: 'button', 'aria-expanded': 'false', 'aria-label': `Escolta-ho: ${when}. ${told}`, onclick: () => {
      if (open?.li === li) return close(); close();
      const dots = map.querySelectorAll(`[data-p="${i}"]`), lanes = h('div.lanes', h('p.small', `${told}. Fixa’t en la música i els efectes, no en les veus. Si les dues primeres s’assemblen i la tercera no, la pista porta el so d’una altra escena.`), h('p.ruler', { 'aria-hidden': 'true' }, h('span', '0 s'), h('span', '5'), h('span', '10'), h('span', '15'), h('span', '20 s')), lane(x.tid, from, `Aquesta pista ${here}`, name(x.tid), 'odd'), lane(result.ref, from + p.off, `L’original ${there}`, 'el que hi sona', 'org'), lane(result.ref, from, `L’original ${here}`, 'el que hi hauria de sonar', 'org'));
      open = { li, shut: () => { for (const l of lanes.querySelectorAll('.lane')) l.free(); lanes.remove(); li.classList.remove('on'); b.setAttribute('aria-expanded', 'false'); b.textContent = 'Escolta-ho'; b.setAttribute('aria-label', `Escolta-ho: ${when}. ${told}`); for (const d of dots) d.classList.remove('on'); } };
      li.append(lanes); li.classList.add('on'); b.setAttribute('aria-expanded', 'true'); b.textContent = 'Tanca'; b.setAttribute('aria-label', `Tanca: ${when}`); for (const d of dots) d.classList.add('on'); lanes.querySelector('.lane').play(0);
    } }, 'Escolta-ho'), li = h('li', { hidden: i >= FEW && Math.abs(p.off) <= FAR }, h('time', when), h('b', shift(p.off)), h('span', clock(from)), h('span', clock(Math.round(from + p.off))), b);
    return li;
  };
  const track = x => {
    const v = verdict(x), rows = h('ul.bits'), all = h('button.btn.more', { type: 'button', onclick: () => { const next = lines.find(li => li.hidden); unfold(); next.querySelector('button').focus({ preventScroll: true }); } }, `Mostra’n ${num(x.pieces.filter((p, i) => i >= FEW && Math.abs(p.off) <= FAR).length)} més`);
    const map = h('div'), unfold = () => { for (const li of lines) li.hidden = false; more.remove(); }, pick = i => { unfold(); const li = lines[i]; li.scrollIntoView({ block: 'nearest' }); if (open?.li !== li) li.querySelector('button').click(); };
    new ResizeObserver(() => { const w = map.clientWidth; if (w && w !== map.w) { map.w = w; map.replaceChildren(drift(x, pick, w)); } }).observe(map);
    const lines = x.pieces.map((p, i) => row(x, p, i, map)), gap = lines.findIndex(li => li.hidden), more = h('li.more', all); rows.append(h('li.head', { 'aria-hidden': 'true' }, h('span', 'Tros'), h('span', 'Desfasament'), h('span', 'En aquesta pista'), h('span', 'A l’original')), ...lines); const away = x.pieces.findIndex(p => Math.abs(p.off) > FAR); if (away >= 0 && pattern(x.pieces)) lines[away].before(h('li.sub.small.muted', 'Molt lluny: pot ser música que es repeteix')); if (gap >= 0) rows.insertBefore(more, lines[gap]); const why = pattern(x.pieces);
    return h('section', { 'data-tid': x.tid }, h('h4', name(x.tid)), h('div.found.' + v.kind, state(v.kind, v.text)), why ? h('p.small', why) : null, v.more ? h('p.small.muted', v.more) : null, map, x.pieces.length ? rows : null, 
      x.pieces.length ? h('p.small.muted', { style: { 'margin-top': '10px' } }, 'Escolta-ho abans de decidir. Si es confirma, pots deixar de conservar la pista: Firmament no la traurà pel seu compte. ', h('button.quiet', { type: 'button', onclick: () => { const el = document.querySelector(`[data-k="${x.tid}:keep"]`); el?.scrollIntoView({ block: 'center' }); el?.focus({ preventScroll: true }); } }, 'Ves a la pista')) : null);
  };
  const show = r => {
    close(); result = r; for (const x of tracks) { const f = r?.tracks.find(y => y.tid === x.tid && y.pieces.length); x.warned = f ? { text: verdict(f).text.split(' en ')[0], show: () => out.querySelector(`[data-tid="${x.tid}"]`).scrollIntoView({ block: 'start' }) } : null; }
    r ? box.append(again) : box.insertBefore(again, said); again.append(start);
    out.replaceChildren(...!r ? [] : [h('p.small.muted', `Comparat amb «${name(r.ref)}».`), h('p.small.key', h('span', 'Al seu lloc'), h('span.e', 'D’una altra escena'), h('span.u', 'Sense poder comparar: silenci, o gairebé només diàleg')), ...r.tracks.map(track)]); redraw(); changed();
  };
  const start = h('button.btn', { type: 'button', onclick: async () => {
    const [ref, tids] = asked(); start.disabled = true;
    try { await run(t.id, 'elsewhere', { ref, tids }); was = true; show(null); said.textContent = 'Començant…'; await app.refresh(); } catch (x) { said.replaceChildren(state('bad', x.message)); }
    changed(); tick();
  } });
  const asked = () => { const l = mine(), ref = l.find(x => x.original) ?? tracks.find(x => x.type === 'audio' && x.original && !x.commentary); return [ref?.tid, l.filter(x => x !== ref).map(x => x.tid)]; };
  /** What is missing to compare, or that the tracks are not those that were compared. */
  const changed = () => {
    const [ref, tids] = asked(); start.disabled = ref == null || !tids.length; start.textContent = result ? 'Compara-ho de nou' : 'Compara els àudios'; start.className = result ? 'btn again' : 'btn'; start.hidden = !!of() || ref == null && !result;
    which.hidden = ref != null; which.replaceChildren(...ref != null ? [] : [h('span', result ? 'Per tornar a comparar, marca quina és l’original:' : 'Cap pista no està marcada com a original, i la font no ho diu. Tria la de la llengua del rodatge i podràs comparar. Quedarà marcada també a la taula i al fitxer.'), ...tracks.filter(x => x.type === 'audio' && !x.commentary).map(x => h('button.btn', { type: 'button', 'aria-label': `Marca com a original: ${name(x.tid)}`, onclick: () => { document.querySelector(`[data-k="${x.tid}:original"]`)?.click(); start.focus({ preventScroll: true }); } }, `Marca ${name(x.tid)}`))]);
    note.textContent = ref == null ? result ? `Resultat d’abans, fet amb «${name(result.ref)}» com a original.` : '' : !tids.length ? 'No conserves cap altra pista per comparar.' : result && (result.ref !== ref || tids.some(x => !result.tracks.some(y => y.tid === x))) ? `Has canviat les pistes des d’aquesta comparació, feta amb «${name(result.ref)}» com a original.` : '';
  };
  const stop = h('button.btn', { type: 'button', onclick: async () => { const a = of(); if (a) try { await post(`/runs/${id(a.runId)}/stop`); } catch (x) { notice(x.message); } } }, 'Atura-ho'), bar = h('b'), track_ = h('div.track', { role: 'progressbar', 'aria-label': 'Comparació dels àudios', 'aria-valuemin': 0, 'aria-valuemax': 100 }, bar);
  const load = async () => show(await get(`/titles/${id(t.id)}/elsewhere`).catch(() => null));
  const say = text => { if (said.textContent !== text) said.textContent = text; };
  /** The page of a form is not drawn again by itself: this part looks after its own run. */
  let timer, seen = false; const tick = async () => {
    clearTimeout(timer); const a = of(); start.hidden = !!a || !start.textContent || !which.hidden && !result; stop.hidden = track_.hidden = rest.hidden = !a;
    if (a) {
      const sofar = a.expected ? await get(`/titles/${id(t.id)}/elsewhere?now=1`).catch(() => null) : null, part = sofar?.tracks.at(-1);
      was = true; const p = a.pct ?? 0, left = p > .1 ? (app.snap.now - a.since) * (1 / p - 1) : null; const step = Math.max(0, Math.min(1, a.expected ? (p * 2 - 1) * a.expected - a.done : p * 2)); bar.style.width = `${step * 100}%`; track_.setAttribute('aria-valuenow', Math.round(step * 100));   // half of the time is reading, the other half comparing
      say(`${a.expected ? `Comparant ${part ? name(part.tid) : 'les pistes'}${a.expected > 1 ? ` (${a.done + 1} de ${a.expected})` : ''}` : 'Llegint l’àudio de la font'}.`);
      if (part) { const w = live.clientWidth || 600; live.replaceChildren(drift(part, null, w)); }
      rest.textContent = `${pct(step)}${left == null ? '' : `. Temps restant de tot: ${span(left)}`}. Pots continuar amb les decisions mentrestant.`;
    } else if (was) { was = false; live.replaceChildren(); const d = await get(`/titles/${id(t.id)}`).catch(() => null), r = d?.runs.find(x => x.tool === 'elsewhere'); await load(); said.replaceChildren(r?.stopped ? 'Aturat.' : r?.code === 0 ? '' : state('bad', 'No s’ha pogut comparar. El motiu és als registres del títol.')); }
    if (seen && !box.isConnected) return close(); seen ||= box.isConnected; timer = setTimeout(tick, 2000);
  };
  box.append(h('h3', 'Els àudios sonen al seu lloc?'), h('p.muted', 'Compara amb l’original cada pista que conserves i busca trossos on soni una altra escena. No detecta desfasaments petits de sincronia. Triga uns minuts per pista.'), again, said, track_, rest, live, stop, note, which, out);
  again.append(start); start.disabled = true; load(); tick(); return Object.assign(box, { changed });
}
