// What is written on the sky: galaxy names, episode marks, the axes of Carta, the picked scene and the star under the pointer.
import { CEL, CARTA, TARGET, angle, thread, hash } from './sky/layout.js';
import { h, num, clock, big, weakest } from './ui.js';

const INK = '#e6eaf5', MUTED = '#a3afd0', GOLD = '#f2d479', LINE = '#33457c', WARM = '#ffb45c', ODD = '#f59ad6';
let K = 1; const din = px => `400 ${px * K}px Bahnschrift,"Segoe UI",sans-serif`, read = px => `${px * K}px "Segoe UI Variable Text","Segoe UI",sans-serif`;
/** Minutes into a film, so that they never look like the number of a scene. */
const mark = s => s < 3600 ? `${Math.round(s / 60)} min` : `${Math.floor(s / 3600)} h${s % 3600 ? ' ' + String(Math.round(s % 3600 / 60)).padStart(2, '0') : ''}`;
/** Whether two segments cross. */
const cut = (a, b, c, d) => { const s = (p, q, r) => (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0]); return s(a, b, c) * s(a, b, d) < 0 && s(c, d, a) * s(c, d, b) < 0; };
const hit = (a, b) => Math.max(0, Math.min(a[2], b[2]) - Math.max(a[0], b[0])) * Math.max(0, Math.min(a[3], b[3]) - Math.max(a[1], b[1]));

export class Marks {
  constructor(canvas, names, sky, pick) { this.cv = canvas; this.names = names; this.sky = sky; this.pick = pick; this.hover = null; this.worst = null; this.crops = []; this.tri = []; this.btn = new Map(); this.line = new Map(); this.facts = new Map(); this.notes = []; this.eps = []; }
  sync() {                                           // one real button per galaxy: reachable without the canvas
    const seen = new Set();
    for (const g of this.sky.galaxies) {
      seen.add(g.titleId); const n = g.items.reduce((a, i) => a + (i.ghost ? 0 : i.live ? i.done ?? 0 : i.frames), 0), live = g.items.some(i => i.live);
      if (!this.btn.has(g.titleId)) { const b = h('button', { onclick: () => this.pick(g.titleId) }); this.btn.set(g.titleId, b); this.names.append(b); }
      const b = this.btn.get(g.titleId), wait = this.line.get(g.titleId), fact = this.facts.get(g.titleId), key = g.name + n + live + wait + fact; if (b.dataset.k !== key) { b.dataset.k = key; b.title = g.name; b.replaceChildren(h('span', g.name), h('small', g.ghost ? wait ?? 'Sense estrelles encara' : live && g.items.length === 1 ? 'S’està encodant' : `${fact ?? ''}${live ? '. S’hi encoda més' : ''}${wait ? `. ${wait}` : ''}`)); }
    }
    for (const [k, b] of this.btn) if (!seen.has(k)) { b.remove(); this.btn.delete(k); }
  }
  draw(m) {
    const s = this.sky, c = s.cam, cv = this.cv, d = s.dpr, x = cv.getContext('2d');
    if (cv.width !== s.cv.width || cv.height !== s.cv.height) { cv.width = s.cv.width; cv.height = s.cv.height; }
    x.setTransform(d, 0, 0, d, 0, 0); x.clearRect(0, 0, c.w, c.h); K = big(); this.tri = []; x.font = read(13); x.textBaseline = 'middle';
    const moving = s.morph > 0 && s.morph < 1, cel = s.morph === 0;
    this.label(m, cel && !s.focus); if (cel && !s.focus && !s.dimmed && c.w > 900 && this.notes.length) this.turns(x, m); this.explain(x, m, cel && !s.focus && !s.dimmed && c.w > 900 && !document.body.classList.contains('far'));
    if (cel) this.ahead(x, m);
    if (!moving) cel ? this.rings(x, m) : this.axes(x, m);
    if (moving) return;
    if (s.pick) this.scene(x, m, s.pick, cel);
    if (this.hover) { const p = c.project(s.pos(this.hover.item, this.hover.frame), m); if (p) this.ring(x, p, 10); }
  }
  ring(x, p, r) { x.strokeStyle = GOLD; x.lineWidth = 1.5; x.beginPath(); x.arc(p[0], p[1], r, 0, 7); x.stroke(); }

  /** Names go under the lowest star of their galaxy, or above it when that spot belongs to a neighbour. */
  label(m, on) {
    const s = this.sky, c = s.cam, right = c.w - c.insetR, taken = [], discs = new Map();
    if (on) for (const g of s.galaxies) {
      const p1 = Math.min(TARGET, ...g.items.map(i => Math.max((i.p1 ?? TARGET) - 20, i.min ?? i.p1 ?? TARGET))), q = Array.from({ length: 16 }, (_, i) => c.project([g.x + Math.cos(i * Math.PI / 8) * (g.radius + .6), 0, g.z + Math.sin(i * Math.PI / 8) * (g.radius + .6)], m)).filter(Boolean);
      const low = c.project([g.x, (p1 - TARGET) * CEL.lift, g.z + g.radius], m); if (q.length < 16) continue;
      const top = c.project([g.x, (100 - TARGET) * CEL.lift, g.z - g.radius - CEL.spread], m); discs.set(g, [Math.min(...q.map(p => p[0])), Math.min(...q.map(p => p[1]), top?.[1] ?? 1e4), Math.max(...q.map(p => p[0])), Math.max(...q.map(p => p[1]), low?.[1] ?? 0)]);
    }
    this.taken = taken; this.discs = discs;
    for (const g of s.galaxies) {
      const b = this.btn.get(g.titleId), D = discs.get(g); if (!b) continue;
      b.style.visibility = D ? 'visible' : 'hidden'; if (!D) continue;
      const w = b.offsetWidth, hh = b.offsetHeight, cx = Math.max(w / 2 + 8, Math.min(right - w / 2 - 8, (D[0] + D[2]) / 2));
      const spots = [D[3] + 4, D[1] - hh - 4, D[3] + 4 + hh, D[1] - 2 * hh - 4].map((y, i) => {
        const r = [cx - w / 2, y, cx + w / 2, y + hh]; let cost = i * 60 + (y < (c.w <= 900 ? 34 : 50) || y + hh > c.h - c.insetB + (c.w <= 900 ? 40 : 24) ? 4000 : 0);
        for (const t of taken) cost += hit(r, t) * 20; for (const [o, e] of discs) if (o !== g) cost += hit(r, [e[0] + (e[2] - e[0]) * .1, e[1] + (e[3] - e[1]) * .1, e[2] - (e[2] - e[0]) * .1, e[3] - (e[3] - e[1]) * .1]);
        return { r, y, cost };
      }).sort((p, q) => p.cost - q.cost)[0];
      taken.push(spots.r); b.style.transform = `translate(${Math.round(cx)}px, ${Math.round(spots.y)}px) translateX(-50%)`;
    }
  }
  /** Which episode is which: the first, the last and the one a note speaks of, with its whole turn traced. */
  turns(x, m) {
    x.font = din(13); x.textAlign = 'center'; x.textBaseline = 'middle'; this.eps = [];
    for (const g of this.sky.galaxies) {
      if (g.ghost) continue; const told = this.notes.map(n => n.turn && this.sky.items.get(n.item)).find(i => i?.g === g);
      if (told) { x.beginPath(); let on = false; for (let i = 0; i <= 160; i++) { const f = told.frames * (g.series ? i / 160 : Math.min(1, (told.span - 1.6 + i / 160) / told.span)), p = this.sky.cam.project(thread(g, told, f), m); if (p) { on ? x.lineTo(p[0], p[1]) : x.moveTo(p[0], p[1]); on = true; } } x.lineJoin = 'round'; x.strokeStyle = '#060a18b0'; x.lineWidth = 4 * K; x.stroke(); x.strokeStyle = INK; x.lineWidth = 1.5 * K; x.stroke(); }
      if (!g.series || g.items.length < 3) continue;
      for (const it of new Set([g.items[0], told, g.items.at(-1)])) { const p = it?.ep && this.sky.cam.project(thread(g, it, 0), m); if (!p) continue; const t = it.ep.replace(/^S\d+(?=E)/, ''), w = x.measureText(t).width / 2 + 5 * K; x.fillStyle = '#060a18d9'; x.fillRect(p[0] - w, p[1] - 9 * K, w * 2, 18 * K); this.eps.push([p[0] - w, p[1] - 9 * K, p[0] + w, p[1] + 9 * K]); x.fillStyle = INK; x.fillText(t, p[0], p[1] + K); }
    }
    x.textBaseline = 'alphabetic';
  }
  /** Notes that say what the drawing means, each tied to the stars it speaks of: {el, item, frames: any of these}. They go where they cover least. */
  explain(x, m, on) {
    const s = this.sky, c = s.cam, right = c.w - c.insetR - 12, taken = [...this.taken], lines = [], cross = ([p, q], t, pad = 5) => { for (let k = 0; k <= 40; k++) { const X = p[0] + (q[0] - p[0]) * k / 40, Y = p[1] + (q[1] - p[1]) * k / 40; if (X > t[0] - pad && X < t[2] + pad && Y > t[1] - pad && Y < t[3] + pad) return true; } return false; };
    for (const n of this.notes) {
      const it = on && s.items.get(n.item), at = it?.g ? n.frames.map(f => c.project(s.pos(it, f), m)).filter(Boolean) : []; n.el.style.visibility = at.length ? 'visible' : 'hidden'; if (!at.length) continue; if (n.lowest) { const y = Math.max(...at.map(q => q[1])) - 60 * K; at.splice(0, at.length, ...at.filter(q => q[1] > y)); }      // one of those that hang furthest, that nothing hides
      const w = n.el.offsetWidth, hh = n.el.offsetHeight, own = this.discs.get(it.g); let best = null;
      for (const [q, p] of at.entries()) for (const d of [70, 120, 190, 270, 360]) for (let i = 0; i < 12; i++) {
        const a = i * Math.PI / 6, X = p[0] + Math.cos(a) * d * K, Y = p[1] + Math.sin(a) * d * K, r = [Math.cos(a) > .3 ? X : Math.cos(a) < -.3 ? X - w : X - w / 2, Math.sin(a) > .3 ? Y : Math.sin(a) < -.3 ? Y - hh : Y - hh / 2]; r.push(r[0] + w, r[1] + hh);
        if (r[0] < 16 || r[1] < 64 || r[2] > right || r[3] > c.h - 96) continue;
        let cost = d * 12 + (n.spot === `${q}|${d}|${i}` ? -400 : 0); for (const t of taken) cost += hit([r[0] - 10, r[1] - 10, r[2] + 10, r[3] + 10], t) * 30; for (const [g, e] of this.discs) cost += hit(r, e) * (e === own ? .8 : 1.2);
        const end = [Math.max(r[0], Math.min(r[2], p[0])), Math.max(r[1], Math.min(r[3], p[1]))]; if ([...this.discs.values()].some(e => hit(r, e) > w * hh * .2) || taken.some(t => cross([p, end], t) || hit(r, t)) || lines.some(l => cross(l, r) || cut(...l, p, end))) continue; cost += this.eps.filter(t => cross([p, end], t, 0)).length * 1500;      // no line through a box, no box on another or on the drawing
        if (!best || cost < best.cost) best = { cost, r, p, end, spot: `${q}|${d}|${i}` };
      }
      if (!best) { n.el.style.visibility = 'hidden'; continue; } n.spot = best.spot; const { r, p, end } = best; taken.push(r); lines.push([p, end]); n.el.style.transform = `translate(${Math.round(r[0])}px, ${Math.round(r[1])}px)`;
      x.strokeStyle = x.fillStyle = n.el.tagName === 'A' ? GOLD : INK; x.lineWidth = 1.25 * K; x.beginPath(); x.moveTo(p[0], p[1]); x.lineTo(end[0], end[1]); x.stroke(); x.beginPath(); x.arc(p[0], p[1], 4 * K, 0, 7); x.fill();
    }
  }
  /** The path that stars will take: what is left of a running encode, or a whole film that waits. */
  ahead(x, m) {
    const s = this.sky;
    for (const it of s.items.values()) {
      if (!(it.live || it.ghost) || (s.focus && it.g !== s.focus.g)) continue;
      if (it.turns?.length) { this.season(x, m, it); continue; }
      x.strokeStyle = '#5a6da8'; x.globalAlpha = s.dimmed ? .5 : it.ghost ? .8 : .55; x.lineWidth = 1; x.setLineDash([2, 5]); x.beginPath(); const step = it.frames / it.span / 90;
      for (let f = it.done ?? 0, on = false; f <= it.frames; f += step) { const p = s.cam.project(thread(it.g, it, f), m); if (p) { on ? x.lineTo(p[0], p[1]) : x.moveTo(p[0], p[1]); on = true; } }
      x.stroke(); x.setLineDash([]); x.globalAlpha = 1;
      if (it.flow) this.flow(x, m, it);
      const p = it.done && s.cam.project(thread(it.g, it, it.done), m); if (p) this.ring(x, p, 7);
    }
  }
  /** A film with no star yet: dust where its source is heavier, minute by minute, and the minutes that were measured. */
  flow(x, m, it) {
    const s = this.sky, { kbps, step, picks } = it.flow, top = Math.max(...kbps), F = 24 * step, warm = new Set(picks.map(p => Math.floor(p.t / step)));
    if (it.dustOf !== it.flow) {
      it.dustOf = it.flow; const many = kbps.map((v, i) => { const q = thread(it.g, it, Math.min(it.frames, (i + .5) * F)); return v / top * Math.hypot(q[0] - it.g.x, q[2] - it.g.z) / it.g.radius * 26000 / kbps.length; }); it.dust = kbps.map((v, i) => Array.from({ length: Math.round(many[i]) }, (_, k) => {
        const u = (k + hash(i * 211 + k) / 2 ** 32) / many[i], n = hash(i * 997 + k * 13 + 5) / 2 ** 32 * 2 - 1, q = thread(it.g, it, Math.min(it.frames, (i + u) * F)), d = [q[0] - it.g.x, q[2] - it.g.z], l = Math.hypot(...d) || 1, r = 1 + n * Math.abs(n) * (.12 + .38 * v / top) / l;
        return [it.g.x + d[0] * r, 0, it.g.z + d[1] * r];
      }));
    }
    x.globalCompositeOperation = 'lighter';
    it.dust.forEach((l, i) => { const hot = warm.has(i), w = (hot ? 1.9 : 1.3) * K; x.fillStyle = hot ? GOLD : '#a9bdf5'; l.forEach((q, k) => { const p = s.cam.project(q, m); if (p) { x.globalAlpha = hot ? .95 : [.4, .65, .95][k % 3]; x.fillRect(p[0], p[1], w, w); } }); });
    x.globalAlpha = 1; x.globalCompositeOperation = 'source-over';
  }
  /** A series with no star yet: a turn per episode, a point per minute, gas where its frames will be, and a hole where an episode is missing. */
  season(x, m, it) {
    const s = this.sky, n = it.turns.length, where = (i, u) => thread(it.g, it, (i + u * .96) / n * it.frames), at = (i, u) => s.cam.project(where(i, u), m), lit = new Set(it.lit);
    const tone = t => t.kind === 'sample' ? GOLD : t.odd ? ODD : null, G = Math.min(420, Math.round(9000 / n)), mixed = new Set(it.turns.map(t => t.ep.split('E')[0])).size > 1;
    if (it.gas?.length !== n * G * 3) {                                // the same scatter its frames will have, once
      it.gas = new Float32Array(n * G * 3); const noise = k => { const h = hash(k ^ it.seed) / 2 ** 32 * 2 - 1; return h * Math.abs(h); };
      for (let i = 0, o = 0; i < n; i++) for (let k = 0; k < G; k++, o += 3) { const q = where(i, (k + hash(i * G + k) / 2 ** 32) / G), d = [q[0] - it.g.x, q[2] - it.g.z], l = Math.hypot(...d) || 1, r = 1 + noise(i * G + k + 7) * .85 / l; it.gas.set([it.g.x + d[0] * r, noise(i * G + k + 99) * .5, it.g.z + d[1] * r], o); }
    }
    const c = s.cam.project([it.g.x, 0, it.g.z], m), e = s.cam.project([it.g.x + it.g.radius, 0, it.g.z], m), R = c && e ? Math.hypot(e[0] - c[0], e[1] - c[1]) : 0;
    x.globalCompositeOperation = 'lighter';                          // light, not ink: what overlaps shines more
    if (R > 1) { const g = x.createRadialGradient(0, 0, 0, 0, 0, R); g.addColorStop(0, '#a9bdf54d'); g.addColorStop(.22, '#6d86d62b'); g.addColorStop(1, '#4a60ad00'); x.save(); x.translate(c[0], c[1]); x.scale(1, .66); x.fillStyle = g; x.beginPath(); x.arc(0, 0, R, 0, 7); x.fill(); x.restore(); }
    it.turns.forEach((t, i) => {
      const many = Math.max(1, Math.min(240, t.minutes)), hot = tone(t), on = lit.has(t.ep), gap = t.kind === 'gap', dim = lit.size && !on ? .45 : 1; x.strokeStyle = gap ? WARM : hot ?? (on ? INK : '#6d80bd'); x.beginPath();
      for (let k = 0, pen = false; k <= 90; k++) { const p = at(i, k / 90); if (p) { pen ? x.lineTo(p[0], p[1]) : x.moveTo(p[0], p[1]); pen = true; } }
      if (gap) { x.setLineDash([2 * K, 7 * K]); x.lineWidth = K; x.globalAlpha = .55 * dim; x.stroke(); return x.setLineDash([]); }
      for (const [w, a] of hot || on ? [[1, .75], [4, .22], [9, .1]] : [[1, .2], [5, .06]]) { x.lineWidth = w * K; x.globalAlpha = a * dim; x.stroke(); }
      x.fillStyle = hot ?? '#a9bdf5';
      for (let b = 0; b < 3; b++) { x.globalAlpha = [.16, .3, .5][b] * dim; for (let k = b; k < G; k += 3) { const o = (i * G + k) * 3, p = s.cam.project([it.gas[o], it.gas[o + 1], it.gas[o + 2]], m); if (p) x.fillRect(p[0], p[1], 1.1 * K, 1.1 * K); } }
      x.fillStyle = hot ?? '#dbe4ff'; x.globalAlpha = .95 * dim;
      for (let k = 0; k < many; k++) { const p = at(i, k / many); if (p) { x.beginPath(); x.arc(p[0], p[1], (k ? 1.25 : 2.8) * K, 0, 7); x.fill(); if (!k) { x.globalAlpha = .16; x.beginPath(); x.arc(p[0], p[1], 8 * K, 0, 7); x.fill(); x.globalAlpha = .95 * dim; } } }
    });
    x.globalAlpha = 1; x.globalCompositeOperation = 'source-over'; if (s.focus?.g !== it.g || s.pick) return;
    // the names, in the dark lane before each start; what is not like the rest always has one, on the other side if there is no room
    x.textAlign = 'center'; x.font = din(14); const done = [], rank = (t, i) => lit.has(t.ep) ? 6 : t.kind === 'sample' ? 5 : t.kind === 'gap' || t.odd ? 4 : i === n - 1 ? 3 : n <= 12 || (i + 1) % 10 === 0 ? 2 : (i + 1) % 5 === 0 ? 1 : 0;
    for (const [t, i, r] of it.turns.map((t, i) => [t, i, rank(t, i)]).sort((a, b) => b[2] - a[2])) {
      const free = u => { const p = at(i, u); return p && !done.some(q => Math.hypot(q[0] - p[0], (q[1] - p[1]) * 1.4) < 32 * K) ? p : null; }, p = r && (free(-.02) ?? (r > 3 && (free(.5) ?? free(.75) ?? free(.25)))); if (!p) continue;
      done.push(p); this.chip(x, mixed ? t.ep : t.ep.replace(/^S\d+(?=E)/, ''), p[0], p[1], t.kind === 'sample' ? GOLD : t.odd ? ODD : t.kind === 'gap' ? WARM : INK);
    }
    x.font = read(13);
  }
  rings(x, m) {
    const s = this.sky, f = s.focus; if (!f || s.pick || f.g.items[0].turns || document.body.classList.contains('far')) return;
    this.plane(x, m, f.item ?? f.g.items.at(-1)); if (!f.g.series) return this.film(x, m, f.item ?? f.g.items[0]); if (f.item) this.weak(x, m, f.item, []);
    const g = f.g, n = g.items.length, done = []; x.textAlign = 'center'; x.font = din(14);
    const no = it => +(/E(\d+)/.exec(it.ep)?.[1] ?? it.row + 1), low = new Set(weakest(g.items, i => i.p1)), rank = it => it === f.item ? 5 : low.has(it) ? 4 : it.row === n - 1 ? 3 : no(it) % 10 === 0 ? 2 : no(it) % 5 === 0 ? 1 : 0, order = [...g.items].sort((a, b) => rank(b) - rank(a));
    for (const it of order) {                        // in the dark lane between the end and the start of each episode; never two too close
      const mine = f.item === it; if (!mine && (f.item || (it.row < 2 && !low.has(it)) || (n > 12 && !rank(it)))) continue;
      const t = it.turn - .014, a = angle(Math.max(.02, t)), r = CEL.r0 + t, p = s.cam.project([g.x + Math.cos(a) * r, 0, g.z + Math.sin(a) * r], m); if (!p || done.some(q => Math.hypot(q[0] - p[0], q[1] - p[1]) < 34)) continue;
      done.push(p); this.chip(x, it.ep.replace(/^S\d+/, ''), p[0], p[1], mine ? GOLD : low.has(it) ? WARM : INK);
    }
    x.font = read(13);
  }
  /** A film is one long thread: the hour at every turn, and its weakest scenes where they hang. */
  film(x, m, it) {
    const s = this.sky, g = it.g, done = []; x.textAlign = 'center'; x.font = din(14); if (!it.fps) return;
    const phone = innerWidth <= 900, hang = this.worst?.sky === it.id ? this.worst.list.slice(0, phone ? 4 : 8).flatMap(w => { const P = s.pos(it, w.frame), p = s.cam.project(P, m), top = s.cam.project([P[0], 0, P[2]], m); return p && top ? Array.from({ length: 13 }, (_, i) => [top[0] + (p[0] - top[0]) * i / 12, top[1] + (p[1] + 18 * K - top[1]) * i / 12]) : []; }) : [];
    const clear = q => !hang.some(k => Math.abs(k[0] - q[0]) < 40 * K && Math.abs(k[1] - q[1]) < 16 * K) && !done.some(k => Math.abs(k[0] - q[0]) < 56 * K && Math.abs(k[1] - q[1]) < 20 * K);
    for (let t = Math.floor(it.span); t >= 1; t--) {
      const a = angle(t), r = CEL.r0 + t, p = s.cam.project([g.x + Math.cos(a) * r, 0, g.z + Math.sin(a) * r], m); if ((phone && t % 2) || !p || t * CEL.filmTurn * it.fps > it.frames) continue;
      const at = [0, 34, -34, 62, -62].map(k => [p[0] + k * K, p[1]]).find(clear); if (!at) continue; done.push(at);
      if (at[0] !== p[0]) { x.strokeStyle = x.fillStyle = INK; x.lineWidth = 1; x.beginPath(); const half = x.measureText(mark(t * CEL.filmTurn)).width / 2 + 6 * K; x.moveTo(p[0], p[1]); x.lineTo(at[0] + (at[0] < p[0] ? half : -half), at[1]); x.stroke(); x.beginPath(); x.arc(p[0], p[1], 2, 0, 7); x.fill(); }
      this.chip(x, mark(t * CEL.filmTurn), at[0], at[1], INK);
    }
    this.weak(x, m, it, done.map(p => [p[0] - 24 * K, p[1] - 9 * K, p[0] + 24 * K, p[1] + 9 * K]));
    x.font = read(13);
  }
  weak(x, m, it, done) {
    const s = this.sky, out = [], stems = [], tags = []; if (this.worst?.sky !== it.id) return out; x.textAlign = 'center'; x.font = din(13);
    const phone = innerWidth <= 900; this.worst.list.slice(0, phone ? 4 : 8).forEach((w, i) => {
      const P = s.pos(it, w.frame), p = s.cam.project(P, m), top = s.cam.project([P[0], 0, P[2]], m); if (!p || !top) return;
      // the number moves aside before it covers another one: its line says which star it is
      const at = [[0, 18], [20, 14], [-20, 14], [24, -4], [-24, -4], [0, 40], [30, 32], [-30, 32]].map(([a, b]) => [p[0] + a * K, p[1] + b * K]).find(q => ![...done, ...out].some(r => hit([q[0] - 11 * K, q[1] - 11 * K, q[0] + 11 * K, q[1] + 11 * K], r))); if (!at) return;
      const free = !phone && !stems.some(q => Math.abs(q[0] - p[0]) < 24 * K && q[1] < p[1] && top[1] < q[2]); x.beginPath(); if (free) { stems.push([p[0], top[1], p[1]]); x.moveTo(top[0] - 4, top[1]); x.lineTo(top[0] + 4, top[1]); } if (phone) x.moveTo(p[0], p[1]); else { x.moveTo(top[0], top[1]); x.lineTo(p[0], p[1]); } x.lineTo(at[0], at[1]); x.strokeStyle = '#060a18c0'; x.lineWidth = 3.5; x.stroke(); x.strokeStyle = GOLD; x.lineWidth = free ? 1.25 : .75; x.stroke(); x.beginPath(); x.arc(p[0], p[1], 3, 0, 7); x.fillStyle = GOLD; x.fill(); tags.push([String(i + 1), at[0], at[1], GOLD]); out.push([at[0] - 11 * K, at[1] - 11 * K, at[0] + 11 * K, at[1] + 11 * K]);
    });
    for (const t of tags) this.chip(x, ...t);
    return out;
  }
  /** The plane of VMAF 95, where a perfect encode would lie: what hangs under it is loss. */
  plane(x, m, it) {
    const s = this.sky, c = s.cam, g = it.g; if (g.items.every(i => (i.p1 ?? 100) > TARGET)) return; const r = CEL.r0 + it.turn + it.span + .5, q = Array.from({ length: 97 }, (_, i) => s.cam.project([g.x + Math.cos(i * Math.PI / 48) * r, 0, g.z + Math.sin(i * Math.PI / 48) * r], m)); if (q.some(p => !p)) return;
    x.strokeStyle = '#7388c8'; x.globalAlpha = .6; x.lineWidth = 1; x.setLineDash([3, 5]); x.beginPath(); q.forEach((p, i) => i ? x.lineTo(p[0], p[1]) : x.moveTo(p[0], p[1])); x.stroke(); x.setLineDash([]); x.globalAlpha = 1;
    if (innerWidth <= 900) return; const p = q[11], t = 'pla de VMAF 95'; x.font = read(13); x.textAlign = 'left'; this.text(x, t, Math.min(p[0] + 8, c.w - c.insetR - x.measureText(t).width - 10), p[1] + 14 * K, MUTED);
  }
  cropAt(px, py) { return this.tri.find(t => Math.abs(t.x - px) < 10 && Math.abs(t.y - py) < 12); }
  chip(x, t, px, py, col) { const w = x.measureText(t).width + 12 * K; x.fillStyle = '#060a18e0'; x.beginPath(); x.roundRect(px - w / 2, py - 10 * K, w, 20 * K, 10 * K); x.fill(); x.fillStyle = col; x.fillText(t, px, py + .5); }

  /** The picked moment: a thread along its scene, a stem to the plane of VMAF 95 and what it says. */
  scene(x, m, k, cel) {
    const s = this.sky, c = s.cam, it = k.item, star = s.star(it, k.frame), P = s.pos(it, k.frame), p = c.project(P, m); if (!p) return;
    const plane = cel ? c.project([P[0], 0, P[2]], m) : null;
    if (cel && k.from >= 0 && k.to > k.from) {
      x.strokeStyle = GOLD; x.globalAlpha = .7; x.lineWidth = 1.25; x.beginPath();
      for (let i = 0; i <= 48; i++) { const q = c.project(thread(it.g, it, k.from + (k.to - k.from) * i / 48), m); if (q) i ? x.lineTo(q[0], q[1]) : x.moveTo(q[0], q[1]); }
      x.stroke(); x.globalAlpha = 1;
    }
    if (plane) { x.strokeStyle = GOLD; x.setLineDash([2, 4]); x.beginPath(); x.moveTo(p[0], p[1] - 12); x.lineTo(plane[0], plane[1]); x.stroke(); x.setLineDash([]); }
    this.ring(x, p, 12);
    const big = star?.vmaf == null ? 'Sense mesurar' : `VMAF ${num(star.vmaf, 1)}`, small = `${it.fps ? clock(k.frame / it.fps) : 'frame ' + num(k.frame)}${k.to > k.from && it.fps ? `, escena de ${num((k.to - k.from + 1) / it.fps, 1)} s` : ''}`;
    x.font = din(19); const w0 = x.measureText(big).width; x.font = read(13); const w = Math.max(w0, x.measureText(small).width) + 24;
    const left = p[0] + 46 + w > c.w - c.insetR - 12, bx = left ? Math.max(12, p[0] - 34 - w) : p[0] + 34, by = c.w <= 900 ? 60 : Math.max(60, p[1] - 84);
    x.strokeStyle = GOLD; x.lineWidth = 1; x.beginPath(); x.moveTo(p[0] + (left ? -9 : 9), p[1] - 9); x.lineTo(left ? bx + w : bx, by + 50); x.stroke();
    x.fillStyle = '#0a1126f0'; x.strokeStyle = '#5a6da8'; x.beginPath(); x.roundRect(bx, by, w, 50, 4); x.fill(); x.stroke();
    x.textAlign = 'left'; x.fillStyle = INK; x.font = din(19); x.fillText(big, bx + 12, by + 17); x.font = read(13); x.fillStyle = MUTED; x.fillText(small, bx + 12, by + 36);
  }

  axes(x, m) {
    const s = this.sky, f = s.focus; if (!f) return;
    const c = s.cam, P = (a, b) => c.project([a, b, 0], m), floor = s.floor(), one = s.single(f.item ?? f.g.items[0]), n = f.g.items.length, G = s.grid(f.item ?? f.g.items[0]), low = new Set(weakest(f.g.items, i => i.p1));
    for (const it of f.item ? [f.item] : f.g.items) {
      const [l, b, H] = s.strip(it), y = v => b + (v - floor) / (100 - floor) * H, R = l + CARTA.w;
      const line = (v, col, dash) => { const p = P(l, y(v)), q = P(R, y(v)); if (!p || !q) return null; x.strokeStyle = col; x.lineWidth = 1; x.setLineDash(dash); x.beginPath(); x.moveTo(p[0], Math.round(p[1]) + .5); x.lineTo(q[0], Math.round(q[1]) + .5); x.stroke(); x.setLineDash([]); return p; };
      const times = gap => { if (!it.fps) return; const secs = it.frames / it.fps, [l0, b0] = s.strip(f.item ?? f.g.items[0]), step = [10, 30, 60, 120, 300, 600, 1200, 1800].find(k => { const a = P(l0, b0), q = P(l0 + k / secs * CARTA.w, b0); return a && q && q[0] - a[0] > gap * (one ? 1 : 1.15); }) ?? 3600; x.textAlign = 'center'; for (let t = 0; t < secs; t += step) { const p = P(l + t / secs * CARTA.w, b); if (p) this.text(x, clock(t), p[0], p[1] + 16, MUTED); } };
      if (one) {
        x.textAlign = 'right';
        for (let v = floor; v <= 100; v += 5) { const p = line(v, v === 95 ? '#e6eaf5aa' : LINE, v === 95 ? [5, 4] : []); if (p) this.text(x, v === 95 ? 'objectiu 95' : String(v), Math.max(p[0] - 8, v === 95 ? 84 : 30), p[1], v === 95 ? INK : MUTED); }
        const head = P(l, y(100)); if (head) { x.textAlign = 'left'; this.text(x, 'VMAF de cada frame', head[0], head[1] - 16 * K, MUTED); }
        times(74); this.trend(x, it, P, l, y);
        for (const t of this.crops) { const p = it.fps && P(l + t * 60 * it.fps / it.frames * CARTA.w, b); if (p) { this.tri.push({ x: p[0], y: p[1] + 32, minute: t }); x.fillStyle = GOLD; x.beginPath(); x.moveTo(p[0], p[1] + 28); x.lineTo(p[0] - 4.5, p[1] + 36); x.lineTo(p[0] + 4.5, p[1] + 36); x.fill(); } }
        if (this.crops.length) { const p = P(l, b); if (p) { x.textAlign = 'right'; this.text(x, 'crops', Math.max(p[0] - 8, 44), p[1] + 32, GOLD); } }
        if (!s.pick) (this.worst?.sky === it.id ? this.worst.list : []).forEach((w, i) => { const p = P(l + w.frame / it.frames * CARTA.w, y(Math.max(floor, w.vmaf))); if (!p) return; x.textAlign = 'center'; x.font = din(12); this.chip(x, String(i + 1), p[0], p[1] + 14, GOLD); x.font = read(13); });
      } else {
        const col = it.row % G.cols, last = it.row + G.cols >= n; line(floor, LINE, []); line(95, '#e6eaf580', [3, 4]); this.under(x, it, floor, u => P(l + u * CARTA.w, b));
        const poor = low.has(it); if (!col) { x.textAlign = 'right'; const gap = P(l, y(95))?.[1] - P(l, y(100))?.[1]; for (const v of gap > 15 ? [floor, 95, 100] : [floor, 95]) { const p = P(l, y(v)); if (p && p[0] > 34) this.text(x, String(v), p[0] - 7, p[1], MUTED); } }
        const p = P(l, b + H), q = P(R, b + H); if (p) { x.font = din(14); x.textAlign = 'left'; this.text(x, it.ep?.replace(/^S0?1(?=E)/, '') ?? f.g.name, p[0], p[1] - 10, INK); x.font = read(13); }
        if (q && it.hmean != null && q[0] - p[0] > 130) {        // worst 1 % on the right, the mean before it: two numbers, two inks
          const t = (q[0] - p[0] > 190 ? 'pitjor 1 % ' : '') + num(it.p1, 1); x.textAlign = 'right'; this.text(x, t, q[0], q[1] - 10, poor ? '#ffb45c' : MUTED);
          const w = x.measureText(t).width; x.font = din(14); this.text(x, num(it.hmean, 1), q[0] - w - 14, q[1] - 10, INK); x.font = read(13);
        }
        if (last) times(90);
      }
    }
  }
  /** Frames below the floor of a small chart: a red tick under it, so that a very bad scene does not look like a so-so one. */
  under(x, it, floor, P) {
    if (!it.vm) return; const N = 140; if (it.sunk?.floor !== floor) { const on = new Set(); for (let i = 0; i < it.count; i++) if (it.vm[i] < floor * 600) on.add(Math.floor(i / it.count * N)); it.sunk = { floor, on }; }
    x.fillStyle = '#ff7d61'; for (const i of it.sunk.on) { const p = P((i + .5) / N); if (p) x.fillRect(p[0] - 1, p[1] + 2, 2, 5); }
  }
  /** Thousands of frames share a column: the median and the worst 1 % of each stretch say what is typical there. */
  trend(x, it, P, l, y) {
    if (!it.vm) return; const N = Math.min(110, Math.floor(it.count / 48)); if (N < 8) return;
    // the middle one is eased a little; the worst 1 % is left as it is, so no dip is lost
    const soft = l => l.map((t, i) => t && [(t[0] * 2 + (l[i - 1] ?? t)[0] + (l[i + 1] ?? t)[0]) / 4, t[1]]);
    it.trend ??= soft(Array.from({ length: N }, (_, i) => { const v = it.vm.slice(Math.floor(i * it.count / N), Math.floor((i + 1) * it.count / N)).filter(k => k !== 65535).sort(); return v.length ? [v[v.length >> 1] / 600, v[Math.floor(v.length * .01)] / 600] : null; }));
    const floor = this.sky.floor(), draw = (k, col, w) => { x.beginPath(); let on = false, end; it.trend.forEach((t, i) => { const p = t && P(l + (i + .5) / N * CARTA.w, y(Math.max(floor, t[k]))); if (!p) return void (on = false); on ? x.lineTo(p[0], p[1]) : x.moveTo(p[0], p[1]); on = true; end = p; }); x.lineJoin = 'round'; x.strokeStyle = '#060a18b0'; x.lineWidth = w + 2.5; x.stroke(); x.strokeStyle = col; x.lineWidth = w; x.stroke(); return end; };
    const a = draw(1, '#ffd9a8', 1.25), b = draw(0, INK, 2); x.textAlign = 'left';
    if (b) this.text(x, 'mediana', b[0] + 8, b[1], INK); if (a) ['pitjor 1 %', 'de cada tram'].forEach((t, i) => this.text(x, t, a[0] + 8, Math.max(a[1], (b?.[1] ?? 0) + 18) + 16 * i, '#ffc887'));
  }
  text(x, t, px, py, col) { x.lineWidth = 4; x.strokeStyle = '#060a18'; x.lineJoin = 'round'; x.strokeText(t, px, py); x.fillStyle = col; x.fillText(t, px, py); }
}
