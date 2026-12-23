// The two tracks over one another, on the clock of the file you have. Where both sound at once it is quiet, pale dust; what only one of them has keeps its colour.
import { h, num, clock, big } from '../ui.js';
import { Wave, Player, pieces, RATE } from './wave.js';

const REF = [88, 146, 255], DUB = [255, 158, 56], BOTH = '#c3cfe8', still = matchMedia('(prefers-reduced-motion: reduce)');
let Z = 1, RULER = 26, LANE = 26, LOW = 46;                        // drawn sizes: see fitScreen()
const font = px => `${px * Z}px "Segoe UI Variable Text", "Segoe UI", sans-serif`, small = () => innerWidth <= 900, rgba = (c, a) => `rgba(${c},${a})`, clamp = (v, a, b) => Math.min(b, Math.max(a, v));
const STEPS = [.001, .002, .005, .01, .02, .05, .1, .2, .5, 1, 2, 5, 10, 30, 60, 120, 300, 600, 1200, 1800, 3600];
export const ms = (s, d = 1) => `${s < 0 ? '−' : s > 0 ? '+' : ''}${num(Math.abs(s) * 1000, d)} ms`;
const stamp = (t, step) => clock(t + 1e-6) + (step < 1 ? ',' + String(Math.floor((t + 1e-6) % 1 * 1000)).padStart(3, '0').slice(0, step < .01 ? 3 : step < .1 ? 2 : 1) : '');

export class Bench {
  /** on: {change(plan), cursor(), fail(text)} */
  constructor(el, on) { this.el = el; this.on = on; this.sep = 0; this.gain = 1; }
  open(d) {
    const base = `/api/v1/audio/${encodeURIComponent(d.id)}`, tag = d.ref.v + d.dub.v;
    if (this.tag !== tag) {
      this.close(); this.tag = tag; this.ref = new Wave(base, 'ref', d.ref, () => this.touch(true)); this.dub = new Wave(base, 'dub', d.dub, () => this.touch(true));
      this.o = d.ref.origin; this.end = this.o + d.ref.samples / RATE; this.player = new Player(this.ref, this.dub, () => this.plan); this.cursor = this.o; this.a = this.o; this.b = this.end; this.sel = 0; this.all = false; this.undo = [];
      this.shell(d);
    }
    this.left = d.verify?.rev === d.rev && !d.verify.ok; this.tol = d.verify?.tol; this.measured = d.plan.measured; this.windows = this.left ? d.verify.windows : d.plan.windows; this.mk = d.plan.measured?.k ?? d.plan.k; this.notes = d.plan.notes;
    if (!this.held) this.plan = { k: d.plan.k, offs: [...d.plan.offs], cuts: [...d.plan.cuts] };
    this.sel = Math.min(this.sel, this.plan.offs.length - 1); this.el.hidden = false; this.touch(true);
  }
  close() { this.player?.stop(); this.player?.ctx?.close(); this.tag = this.player = null; this.el.hidden = true; cancelAnimationFrame(this.raf); this.raf = 0; this.ro?.disconnect(); }
  shell(d) {
    const cv = (c, label) => h('canvas.' + c, { role: 'img', tabindex: 0, 'aria-label': label });
    this.mini = cv('mini', 'Tota la durada. Clica per anar a un punt.'); this.big = cv('big', 'Les dues ones. Espai per escoltar, fletxes per moure el cursor, coma i punt per moure el so nou.');
    const seg = (label, opts, now, set) => { const g = h('div.seg', { role: 'group', 'aria-label': label }, opts.map(([k, t, title]) => h('button', { title, 'aria-pressed': String(k === now), onclick: () => { [...g.children].forEach((b, i) => b.setAttribute('aria-pressed', String(opts[i][0] === k))); set(k); } }, t))); return g; };
    this.playB = h('button.btn.play', { onclick: () => this.toggle() }); this.clock = h('p.now'); this.face();
    const dot = (c, t, title) => h('span', { title }, h('i', { style: { background: c } }), h('span', t)); this.dubKey = dot(rgba(DUB, 1), `El so nou: ${d.dub.label}`, d.dub.file); this.bothKey = dot(BOTH, 'Igual de forts'); this.cap = h('p.cap.muted'); this.name = d.dub.label; this.lined = null;
    this.el.replaceChildren(
      h('div.keyline', dot(rgba(REF, 1), `El teu fitxer: ${d.ref.label}`, d.ref.file), this.dubKey, this.bothKey),
      this.mini, h('div.capline', this.cap, h('button.quiet.how', { onclick: () => this.on.help() }, 'Com es llegeix')), this.big,
      h('div.deck', this.playB, this.clock,
        h('div.seg.push.zoomer', { role: 'group', 'aria-label': 'Ampliació' }, h('button', { 'aria-label': 'Allunya', title: 'Allunya (−)', onclick: () => this.zoom(2) }, '−'), h('button', { 'aria-label': 'Apropa', title: 'Apropa (+)', onclick: () => this.zoom(.5) }, '+'), h('button', { title: 'Tota la durada (0)', onclick: () => this.see(this.o, this.end) }, 'Tot')),
        h('span.muted.lab', 'Sents'), seg('Què se sent', [['both', 'Junts'], ['ears', 'Un a cada orella', 'El teu fitxer a l’esquerra, el so nou a la dreta. Un decalatge se sent com un eco.'], ['ref', 'El teu'], ['dub', 'El nou']], 'both', m => this.player.setMode(m)),
        h('span.muted.lab', 'Veus'), seg('Com es veuen', [['over', 'Superposades'], ['apart', 'Separades']], d.mount ? 'apart' : 'over', m => { this.want = m === 'apart' ? 1 : 0; this.touch(); })));
    this.want = this.sep = d.mount ? 1 : 0; this.ro = new ResizeObserver(() => this.touch(true)); this.ro.observe(this.big); this.bind();
  }
  face() { this.playB.replaceChildren(h('svg', { viewBox: '0 0 16 16', 'aria-hidden': 'true' }, h('path', { d: this.player?.on ? 'M4 2.5h3v11H4zM9 2.5h3v11H9z' : 'M4 2v12l9.5-6z', fill: 'currentColor' })), this.player?.on ? 'Atura' : 'Escolta'); }

  // ---- plan ----
  get list() { return pieces(this.plan, this.dub.info); }
  piece(T = this.cursor) { const l = this.list; return l.findLast(p => T >= p.T0) ?? l[0]; }
  /** How far a point may be and still count as in sync: 5 ms, plus the slow creep of a speed left alone on purpose. */
  get slack() { return this.left && this.tol ? this.tol / 1000 : .005 + Math.max(...this.list.map(p => Math.abs(this.mk - this.plan.k) * (p.a1 - p.a0) / 2)); }
  /** Measured points against the plan. A window that starts just before a cut may have matched the piece after it. */
  get points() {
    const l = this.list, k = this.plan.k; return this.windows.filter(w => w.good).map(w => { if (this.left) { const p = l.findLast(q => w.t >= q.a0) ?? l[0]; return { d: w.off, T: k * w.t + p.off }; } const off = w.off + (this.mk - k) * w.t, own = l.findLast(q => w.t >= q.a0) ?? l[0], near = l.filter(q => q === own || (q.i === own.i + 1 && q.a0 - w.t < 20)), p = near.reduce((a, q) => Math.abs(off - q.off) < Math.abs(off - a.off) ? q : a); return { d: off - p.off, T: k * Math.max(w.t, p.a0) + p.off }; }).filter(w => Math.abs(w.d) < 10);      // farther is the same music heard again elsewhere
  }
  edit(f, quiet) {
    if (!quiet) this.undo.push(JSON.stringify(this.plan)); f(this.plan); this.held = true; this.mark = null; this.touch(true); this.on.cursor();
    if (this.player.on) { clearTimeout(this.rePlay); this.rePlay = setTimeout(() => this.player?.on && this.listen(this.player.at), 120); }
    clearTimeout(this.saving); if (!quiet || quiet === 'end') this.saving = setTimeout(() => this.on.change(this.plan), 500);
  }
  shift(d, quiet) { this.edit(p => { p.offs = p.offs.map((o, i) => this.all || i === this.sel ? o + d : o); }, quiet); }
  /** Longest wait a piece would build up if its speed were left alone, in seconds each way. */
  get creep() { return Math.max(...this.list.map(p => Math.abs(this.plan.k - 1) * (p.a1 - p.a0) / 2)); }
  level() { const l = this.list; this.edit(x => { x.offs = l.map(p => p.off + (x.k - 1) * (p.a0 + p.a1) / 2); x.k = 1; }); }
  /** Back to what was measured, as one more edit: it can be undone like the others. */
  restore() { const m = this.measured; this.edit(p => Object.assign(p, { k: m.k, offs: [...m.offs], cuts: [...m.cuts] })); this.sel = this.piece().i; this.on.cursor(); }
  get moved() { const m = this.measured, p = this.plan; return !!m && (p.k !== m.k || p.offs.length !== m.offs.length || p.offs.some((o, i) => Math.abs(o - m.offs[i]) > 1e-6) || p.cuts.some((c, i) => Math.abs(c - m.cuts[i]) > 1e-6)); }
  back() { const s = this.undo.pop(); if (s) this.edit(p => Object.assign(p, JSON.parse(s)), 'end'); }
  cutHere() { const p = this.piece(), t = (this.cursor - p.off) / this.plan.k; if (t <= p.a0 + .05 || t >= p.a1 - .05) return this.on.fail('El cursor és massa a prop d’un extrem per tallar-hi.'); this.edit(x => { x.cuts.splice(p.i, 0, t); x.offs.splice(p.i + 1, 0, p.off); }); this.sel = p.i + 1; this.on.cursor(); }
  join(i) { this.edit(x => { x.cuts.splice(i, 1); x.offs.splice(i + 1, 1); }); this.sel = Math.min(this.sel, i); this.on.cursor(); }
  /** The offset that best matches the sound around the cursor, by the server. */
  async match(span = 1) {
    const p = this.piece(), k = this.plan.k, win = clamp((this.b - this.a) / 3, 3, 12), lim = this.dub.info.origin + this.dub.info.samples / RATE - win, t = clamp((this.cursor - p.off) / k - win / 2, Math.min(p.a0, lim), Math.min(Math.max(p.a0, p.a1 - win), lim));
    const r = await fetch(`${this.ref.base}/match?t=${t}&win=${win}&off=${p.off}&span=${span}`), j = await r.json(); if (!r.ok) throw new Error(j.error?.message ?? 'No s’ha pogut comparar.');
    return { ...j, was: p.off, i: p.i, span };
  }

  // ---- view ----
  get top() { return RULER + (this.plan.cuts.length ? LANE : 0); }       // the cuts have a lane of their own
  see(a, b) {
    const min = .012, full = this.end - this.o; let w = clamp(b - a, min, full); const c = (a + b) / 2; a = clamp(c - w / 2, this.o, this.end - w); b = a + w;
    if (still.matches || this.dragging) { this.a = a; this.b = b; this.fly = null; } else this.fly = { a0: this.a, b0: this.b, a, b, t: performance.now() }; this.touch();
  }
  zoom(f, T = this.inView(this.cursor) ? this.cursor : (this.a + this.b) / 2, now) { const v = this.fly && !now ? this.fly : this, a = T - (T - v.a) * f, b = T + (v.b - T) * f; if (now) { const w = clamp(b - a, .012, this.end - this.o); this.fly = null; this.a = clamp(T - (T - this.a) / (this.b - this.a) * w, this.o, this.end - w); this.b = this.a + w; this.touch(); } else this.see(a, b); }
  /** Too far out to move the sound by hand: a pixel would be a jump that anybody hears. */
  get coarse() { return (this.b - this.a) / this.W > .05; }
  inView(T) { return T >= this.a && T <= this.b; }
  go(T, w) { this.cursor = clamp(T, this.o, this.end); this.sel = this.piece().i; const x = Math.min(w ?? this.b - this.a, this.end - this.o); if (w || !this.inView(T)) this.see(T - x / 2, T + x / 2); if (this.player.on) this.listen(this.cursor); this.touch(); this.on.cursor(); }
  async listen(T) { try { await this.player.play(T); } catch (e) { this.on.fail(e.message); } this.face(); this.touch(); }
  toggle() { if (this.player.on) { this.player.stop(); this.cursor = this.player.from; this.face(); this.touch(); this.on.cursor(); } else { if (!this.inView(this.cursor)) this.cursor = this.a; this.listen(this.cursor >= this.end - .05 ? this.o : this.cursor); } }
  key(e) {
    const k = e.key, side = { ArrowLeft: -1, ArrowRight: 1 }[k], nudge = { ',': -.001, '.': .001, ';': -.01, ':': .01 }[k];
    if (k === ' ') { if (e.target.closest?.('summary,input')) return; this.toggle(); }      // Enter presses a button, space always plays
    else if (side) this.go(this.cursor + side * (this.b - this.a) * (e.shiftKey ? .1 : .01)); else if (nudge) this.shift(nudge);
    else if (k === '+' || k === '=') this.zoom(.5); else if (k === '-') this.zoom(2); else if (k === '0') this.see(this.o, this.end);
    else if (k === 'z' || k === 'Z') this.back(); else if (k === 'f' || k === 'F') this.on.fit(); else if (k === 's' || k === 'S') this.el.querySelector(`[aria-label="Com es veuen"] button[aria-pressed=false]`).click();
    else return false; e.preventDefault();
  }
  bind() {
    const T = e => this.a + e.offsetX / this.W * (this.b - this.a), cv = this.big, pts = new Map(); let d = null;
    const what = e => { if (e.offsetY > RULER - 4 && e.offsetY < this.top + 8) for (const p of this.list.slice(0, -1)) if (Math.abs((p.T1 - this.a) / (this.b - this.a) * this.W - e.offsetX) < (this.coarse ? 24 : 9)) return this.coarse ? { pan: true, near: p.T1 } : { cut: p.i }; const band = e.offsetY > this.H - LOW; return !this.coarse && (e.altKey || band || (this.sep > .5 && e.offsetY > this.H / 2)) ? { dub: true } : { pan: true, band }; };
    const drop = w => { this.dragging = this.grip = false; if (w.moved >= 4 && !w.pan) { this.undo.push(w.plan); this.edit(() => {}, 'end'); } };
    cv.onpointerdown = e => { if (e.button) return; cv.setPointerCapture(e.pointerId); pts.set(e.pointerId, e.offsetX); if (pts.size > 1) { if (d) drop(d); d = null; return; } d = { ...what(e), x: e.offsetX, moved: 0, plan: JSON.stringify(this.plan) }; if (d.dub) { this.sel = this.piece(T(e)).i; this.on.cursor(); } this.fly = null; };
    cv.onpointermove = e => {
      if (pts.size === 2 && pts.has(e.pointerId)) {                    // two fingers: closer or farther, around the middle of both
        const o = [...pts].find(([k]) => k !== e.pointerId)[1], was = Math.abs(pts.get(e.pointerId) - o), now = Math.abs(e.offsetX - o); pts.set(e.pointerId, e.offsetX);
        return this.zoom(clamp((was || 1) / (now || 1), .5, 2), this.a + (e.offsetX + o) / 2 / this.W * (this.b - this.a), true);
      }
      if (!d) { const w = what(e); cv.style.cursor = w.near ? 'zoom-in' : w.pan ? 'text' : 'ew-resize'; this.over = w.dub; return this.touch(); }
      const dx = e.offsetX - d.x, dt = dx / this.W * (this.b - this.a); d.moved += Math.abs(dx); if (d.moved < 4) return; d.x = e.offsetX; this.dragging = true;
      if (d.pan) { cv.style.cursor = 'grabbing'; const w = this.b - this.a; this.a = clamp(this.a - dt, this.o, this.end - w); this.b = this.a + w; this.touch(); }
      else if (d.dub) { this.grip = true; this.shift(dt, 'drag'); }
      else this.edit(p => { const l = this.list, i = d.cut; p.cuts[i] = clamp(p.cuts[i] + dt / p.k, l[i].a0 + .05, (i + 1 < p.cuts.length ? p.cuts[i + 1] : l[i + 1].a1) - Math.max(0, p.offs[i] - p.offs[i + 1]) / p.k - .05); }, 'drag');
    };
    const end = e => { pts.delete(e.pointerId); if (!d) return; const w = d; d = null; drop(w); if (w.moved < 4 && e.type === 'pointerup') w.near ? this.go(w.near, 20) : this.go(T(e), w.band && this.coarse ? 20 : undefined); this.touch(); };
    cv.onpointerup = end; cv.onpointercancel = end; cv.onpointerleave = () => { this.over = false; this.touch(); };
    cv.addEventListener('wheel', e => { e.preventDefault(); const w = this.b - this.a, side = e.shiftKey ? e.deltaY : Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : 0; if (side) { this.fly = null; this.a = clamp(this.a + side / 900 * w, this.o, this.end - w); this.b = this.a + w; this.touch(); } else this.zoom(Math.exp(e.deltaY * .0016), T(e), true); }, { passive: false });
    const m = this.mini, to = e => { const x = this.o + e.offsetX / m.clientWidth * (this.end - this.o), w = Math.min(this.b - this.a, 60); this.fly = null; this.cursor = clamp(x, this.o, this.end); this.sel = this.piece().i; this.a = clamp(x - w / 2, this.o, this.end - w); this.b = this.a + w; this.touch(); this.on.cursor(); };
    m.onpointerdown = e => { m.setPointerCapture(e.pointerId); to(e); }; m.onpointermove = e => e.buttons && to(e); m.onpointerup = () => { if (this.player.on) this.listen(this.cursor); };
  }

  // ---- drawing ----
  fitScreen() { Z = big(); const s = small(); RULER = (s ? 22 : 26) * Z; LANE = 26 * Z; LOW = (s ? 24 : 46) * Z; }
  /** How much the new track is raised to be drawn as loud as the other: one number for the whole length, from where both sound. */
  get even() {
    const a = this.ref.tile(8, 0, true), b = this.dub.tile(8, 0, true); if (!a || !b) return 1; if (this.eq?.a === a && this.eq.b === b) return this.eq.v;
    const S = 4 ** 8 / RATE, l = this.list, r = []; for (let i = 0; i * 2 + 1 < a.length; i++) {
      const T = this.o + (i + .5) * S, p = l.find(q => T >= q.T0 && T < q.T1), j = p && Math.floor(((T - p.off) / this.plan.k - this.dub.info.origin) / S); if (!(j >= 0) || j * 2 + 1 >= b.length) continue;
      const x = Math.max(-a[i * 2], a[i * 2 + 1]), y = Math.max(-b[j * 2], b[j * 2 + 1]); if (x > 200 && y > 200) r.push(x / y);
    }
    const v = r.length ? clamp(r.sort((x, y) => x - y)[r.length >> 1], .05, 20) : 1, db = 20 * Math.log10(v); this.eq = { a, b, v };
    this.dubKey.lastChild.textContent = `El so nou: ${this.name}${Math.abs(db) >= .5 ? `, dibuixat a ${db < 0 ? '−' : '+'}${num(Math.abs(db), 1)} dB` : ''}`; return v;
  }
  touch(mini) { if (mini) this.stale = true; if (!this.raf && this.tag) this.raf = requestAnimationFrame(t => { this.raf = 0; if (this.tag && !this.el.hidden) this.frame(t); }); }
  frame(now) {
    let more = false; this.fitScreen();
    if (this.fly) { const f = this.fly, u = clamp((now - f.t) / 280, 0, 1), e = 1 - (1 - u) ** 3, w0 = f.b0 - f.a0, w1 = f.b - f.a, w = w0 * (w1 / w0) ** e, c0 = f.a0 + w0 / 2, c1 = f.b - w1 / 2, s = Math.abs(w1 / w0 - 1) < 1e-3 ? e : (w0 - w) / (w0 - w1), c = c0 + (c1 - c0) * s; this.a = c - w / 2; this.b = c + w / 2; if (u >= 1) { this.a = f.a; this.b = f.b; this.fly = null; } else more = true; }
    if (this.sep !== this.want) { this.sep = still.matches ? this.want : this.sep + Math.sign(this.want - this.sep) * Math.min(.09, Math.abs(this.want - this.sep)); more = true; }
    if (this.player.on) { this.player.tick(); this.cursor = this.player.at; const w = this.b - this.a; if (this.cursor > this.a + w * .92 && !this.dragging && this.cursor < this.b) { this.a = clamp(this.cursor - w * .08, this.o, this.end - w); this.b = this.a + w; } if (!this.player.on) this.face(); const i = this.piece().i; if (i !== this.sel) { this.sel = i; this.on.cursor(); } more = true; }
    const g = this.fit2d(this.big); this.W = this.big.clientWidth; this.H = this.big.clientHeight; if (this.W > 10) more = this.draw(g) || more; if (this.stale) { this.overview(); this.stale = false; } this.pins();
    this.clock.textContent = stamp(this.cursor, .001); if (more) this.touch();
  }
  fit2d(cv) { const r = devicePixelRatio || 1, w = Math.round(cv.clientWidth * r), hh = Math.round(cv.clientHeight * r); if (cv.width !== w || cv.height !== hh) { cv.width = w; cv.height = hh; } const g = cv.getContext('2d'); g.setTransform(r, 0, 0, r, 0, 0); g.clearRect(0, 0, w, hh); return g; }
  /** One side between two moments, added to a path. map: moment on the screen clock -> sample number. */
  trace(path, w, map, a, b, x0, perPx, mid, amp, ask) {
    const r = devicePixelRatio || 1, spp = perPx * RATE / r, L = clamp(Math.floor(Math.log(spp) / Math.log(4) + .3), 0, 8), out = [0, 0], from = Math.floor((a - x0) / perPx * r), to = Math.ceil((b - x0) / perPx * r), up = [], down = [], line = spp < 3; let top = 0;
    const flush = () => {
      if (!up.length) return; up.forEach(([x, y], i) => i ? path.lineTo(x, y) : path.moveTo(x, y));
      if (!line) { for (let i = down.length - 1; i >= 0; i--) path.lineTo(down[i][0], down[i][1]); path.closePath(); } up.length = down.length = 0;
    };
    if (spp < 1) { const s0 = Math.max(0, Math.floor(map(Math.max(a, x0)))), s1 = Math.min(w.info.samples - 1, Math.ceil(map(b))), t0 = map(x0), per = map(x0 + perPx) - t0; for (let s = s0; s <= s1; s++) if (w.peak(0, s, s + 1, ask, out)) { top = Math.max(top, Math.abs(out[0])); up.push([(s - t0) / per, mid - out[0] / 32768 * amp]); } flush(); return { top, line }; }
    for (let i = from; i < to; i++) {
      const T = x0 + i / r * perPx; if (!w.peak(L, map(Math.max(a, T)), map(Math.min(b, T + perPx / r)), ask, out)) { flush(); continue; }
      top = Math.max(top, Math.abs(out[0]), Math.abs(out[1])); const x = i / r, hi = mid - out[1] / 32768 * amp, lo = mid - out[0] / 32768 * amp, thin = lo - hi < 1.2 ? (1.2 - lo + hi) / 2 : 0; if (line) up.push([x, (hi + lo) / 2]); else { up.push([x, hi - thin]); down.push([x, lo + thin]); }
    }
    flush(); return { top, line };
  }
  /** What only one side has shines in its colour. What both have is dim, with a pale rim where they part. */
  paint(g, ref, dub, line, mR, mD, amp) {
    const each = [[ref, REF, mR], [dub, DUB, mD]];
    if (line) { g.save(); g.globalCompositeOperation = 'lighter'; g.lineWidth = 1.6; g.lineJoin = 'round'; for (const [p, c] of each) { g.strokeStyle = rgba(c, .95); g.stroke(p); } return g.restore(); }
    for (const [p, c] of each) { g.fillStyle = rgba(c, 1); g.fill(p); }
    const q = g.createLinearGradient(0, mR - amp, 0, mR + amp); [[0, '#f4f7ff'], [.3, '#c9d3ea'], [.5, '#8a96b4'], [.7, '#c9d3ea'], [1, '#f4f7ff']].forEach(s => q.addColorStop(...s));
    g.lineWidth = 1; g.strokeStyle = '#e6eeff70'; g.save(); g.clip(ref); g.fillStyle = q; g.fill(dub); g.stroke(dub); g.restore(); g.save(); g.clip(dub); g.stroke(ref); g.restore();
  }
  draw(g) {
    const TOP = this.top, { W, H, a, b, sep } = this, per = (b - a) / W, X = T => (T - a) / per, box = H - TOP - LOW, mid = TOP + box / 2, l = this.list, k = this.plan.k, both = box / 2 * .94, half = box / 4 * .92;
    const amp = both + (half - both) * sep, mR = mid - box / 4 * sep, mD = mid + box / 4 * sep, r0 = this.o, dO = this.dub.info.origin, even = this.even, coarse = this.coarse;
    // time
    const step = STEPS.find(s => s / per >= 86 * Z) ?? 3600, side = 58 * Z; g.font = font(13); g.textBaseline = 'middle';
    g.fillStyle = '#0a1126'; g.fillRect(0, 0, W, TOP); g.fillStyle = coarse ? '#0a1126' : this.over || this.grip ? '#202c52' : '#121d40'; g.fillRect(0, H - LOW, W, LOW);
    for (let i = Math.ceil(a / step); i * step <= b; i++) { const x = Math.round(X(i * step)) + .5; g.strokeStyle = '#202c52'; g.beginPath(); g.moveTo(x, TOP); g.lineTo(x, H - LOW); g.stroke(); if (x < side + 24 || Math.abs(x - X(this.cursor)) < 32 * Z) continue; g.fillStyle = '#a3afd0'; g.textAlign = x > W - 30 ? 'right' : 'center'; g.fillText(stamp(i * step, step), Math.min(x, W - 4), RULER / 2 + 2); }
    g.textAlign = 'left'; g.fillStyle = '#9dbdff'; g.fillText('El teu', 6, RULER / 2 + 2);
    for (const m of sep > .02 ? [mR, mD] : [mid]) { g.strokeStyle = '#33437a'; g.beginPath(); g.moveTo(0, m); g.lineTo(W, m); g.stroke(); }
    // light
    g.save(); g.beginPath(); g.rect(0, TOP, W, H - TOP - LOW); g.clip(); const pR = new Path2D(), pD = new Path2D();
    const { top: tR, line } = this.trace(pR, this.ref, T => (T - r0) * RATE, Math.max(a, r0), Math.min(b, this.end), a, per, mR, amp * this.gain, true); let tD = 0;
    for (const p of l) if (p.T1 > a && p.T0 < b) tD = Math.max(tD, this.trace(pD, this.dub, T => ((T - p.off) / k - dO) * RATE, Math.max(a, p.T0), Math.min(b, p.T1), a, per, mD, amp * this.gain * even, true).top * even);
    this.paint(g, pR, pD, line, mR, mD, amp); g.restore();
    if (line !== this.lined) { this.lined = line; this.bothKey.firstChild.style.background = line ? '#f1f5ff' : BOTH; this.bothKey.lastChild.textContent = line ? 'Coincideixen' : 'Igual de forts'; }
    // the orange ruler: the clock of the new track, and the handle that moves it
    for (const p of l) if (p.T1 > a && p.T0 < b) { const s0 = (Math.max(a, p.T0) - p.off) / k, s1 = (Math.min(b, p.T1) - p.off) / k; for (let i = Math.ceil(s0 / step); i * step <= s1; i++) { const x = X(k * i * step + p.off); g.strokeStyle = rgba(DUB, .45); g.beginPath(); g.moveTo(x, H - LOW); g.lineTo(x, H - LOW + 6); g.stroke(); if (x > side + 24 && x < W - 30) { g.fillStyle = '#ffc79a'; g.textAlign = 'center'; g.fillText(stamp(i * step, step), x, H - LOW + 15 * Z); } } }
    g.textAlign = 'left'; g.fillStyle = '#ffc79a'; g.fillText('Nou', 6, H - LOW + 15 * Z); g.textAlign = 'center'; g.fillStyle = coarse ? '#a3afd0' : '#ffc79a'; if (!small() || this.grip) g.fillText(this.grip ? ms(l[this.sel].off) : coarse ? 'Clica aquí per apropar-t’hi i poder moure el so nou' : '↔ Arrossega aquí per moure el so nou', W / 2, H - 13 * Z);
    // cursor: under the tags of the cuts, with its handle at the top of the ruler
    const cx = X(this.cursor); if (cx >= 0 && cx <= W) { g.fillStyle = '#f2d479'; g.fillRect(cx - .75, 4, 1.5, H - LOW - 4); g.beginPath(); g.moveTo(cx - 6, 0); g.lineTo(cx + 6, 0); g.lineTo(cx, 8); g.fill(); }
    // cuts: neighbours that would sit on one another share a tag
    const tags = [];
    for (const p of l.slice(0, -1)) { const n = l[p.i + 1], x = X(p.T1), y = X(n.T0); if (y < -40 || x > W + 40) continue;
      if (n.T0 - p.T1 > 1e-4) { g.fillStyle = '#f2d4790f'; g.fillRect(x, TOP, y - x, H - TOP - LOW); }
      const doubt = this.notes?.find(q => Math.abs(q.t - p.a1) < Math.max(.5, q.uncertainty)); if (doubt?.uncertainty > .05) { const u = doubt.uncertainty * k / per; if (u > 3) { g.fillStyle = '#d9c68a2e'; g.fillRect(x - u, TOP, u * 2, 5); } }
      g.strokeStyle = '#d9c68a'; g.setLineDash([4, 4]); for (const v of y - x > 2 ? [x, y] : [x]) { g.beginPath(); g.moveTo(v, RULER + 20 * Z); g.lineTo(v, H - LOW); g.stroke(); } g.setLineDash([]);
      const t = tags.at(-1); t && x - t.x1 < 58 * Z ? (t.x1 = x, t.to = p.i + 1) : tags.push({ x0: x, x1: x, from: p.i + 1, to: p.i + 1, gap: n.T0 - p.T1, doubt: doubt?.uncertainty }); }
    for (const t of tags) { const text = t.from === t.to ? `Tall ${t.from}${t.gap > 1e-3 && per < .1 ? `, al so nou li falten ${num(t.gap, 2)} s` : ''}${t.doubt > .05 && per < .1 ? `, dubte de ±${num(t.doubt, 1)} s` : ''}` : `Talls ${t.from}${t.to - t.from > 1 ? '–' : ' i '}${t.to}`, w = g.measureText(text).width + 18, x = clamp((t.x0 + t.x1) / 2, w / 2 + 1, W - w / 2 - 1); g.fillStyle = '#0a1126'; g.strokeStyle = '#d9c68a'; g.beginPath(); g.roundRect(x - w / 2, RULER + 1.5, w, 20 * Z, 10 * Z); g.fill(); g.stroke(); g.fillStyle = '#e8d9a6'; g.textAlign = 'center'; g.fillText(text, x, RULER + 12 * Z); }
    // how loud: two marks, 6 dB apart, that follow the zoom. On a plate, over the waves and the cuts
    const top6 = Math.floor(-20 * Math.log10(this.gain) / 6) * 6; g.font = font(12); g.textAlign = 'left'; let last = -99; for (const v of [top6, top6 - 6]) { const y = mR - amp * this.gain * 10 ** (v / 20); if (y < TOP + 8 || mR - y < 14 || y - last < 20 * Z) continue; last = y; g.strokeStyle = '#a3afd0'; g.lineWidth = 1; g.beginPath(); g.moveTo(0, Math.round(y) + .5); g.lineTo(7, Math.round(y) + .5); g.stroke(); const t = `${v ? '−' + -v : 0} dB`; g.fillStyle = '#0a1126'; g.beginPath(); g.roundRect(8, y - 9 * Z, g.measureText(t).width + 10, 18 * Z, 3); g.fill(); g.fillStyle = '#c3cdea'; g.fillText(t, 13, y); } g.font = font(13);
    // the loudest of what is on screen fills the height, with one scale for both. Eased, so panning over a shout does not jump
    const loud = Math.max(tR, tD); if (loud <= 40) return false; const want = clamp(32768 / loud, .2, 60), d = Math.log(want / this.gain); if (Math.abs(d) <= .015) return false;
    this.gain *= still.matches ? want / this.gain : Math.exp(d * .2); return true;
  }
  /** The whole length: both waves, and under them how far every measured point is from where the plan puts it. */
  overview() {
    const c = this.sheet ??= document.createElement('canvas'), m = this.mini, r = devicePixelRatio || 1; c.width = m.clientWidth * r; c.height = m.clientHeight * r; const g = c.getContext('2d'); g.scale(r, r);
    const W = m.clientWidth, H = m.clientHeight, w1 = this.waves = H - (small() ? 40 : 66 * Z), per = (this.end - this.o) / W, X = T => (T - this.o) / per, k = this.plan.k, l = this.list, mid = w1 / 2 + 2, amp = w1 / 2 - 2, dO = this.dub.info.origin;
    const loud = w => { const t = w.tile(8, 0, true); if (!t) return 1; let v = 1; for (let i = 0; i < t.length; i++) v = Math.max(v, Math.abs(t[i])); return clamp(32768 / v, 1, 60); };
    const pR = new Path2D(), pD = new Path2D(), even = this.even, both = Math.min(loud(this.ref), loud(this.dub) / even); this.trace(pR, this.ref, T => (T - this.o) * RATE, this.o, this.end, this.o, per, mid, amp * both, true);
    for (const p of l) this.trace(pD, this.dub, T => ((T - p.off) / k - dO) * RATE, Math.max(this.o, p.T0), Math.min(this.end, p.T1), this.o, per, mid, amp * both * even, true);
    this.paint(g, pR, pD, false, mid, mid, amp);
    for (const x of l.slice(0, -1).map(p => X(p.T1))) { g.strokeStyle = '#d9c68a88'; g.beginPath(); g.moveTo(x, 0); g.lineTo(x, w1); g.stroke(); }
    // the error lane: the band that counts as in sync, and a dot for every place compared
    const t0 = w1 + 8, t1 = H - 7, y0 = (t0 + t1) / 2, hh = (t1 - t0) / 2, slack = this.slack, Y = d => y0 - clamp(d / 40, -1, 1) * hh, band = Math.max(1, y0 - Y(slack * 1000)), pts = this.points, out = pts.filter(w => Math.abs(w.d) > slack);
    g.fillStyle = '#0a1126'; g.fillRect(0, w1 + 2, W, H - w1 - 2); g.fillStyle = '#22336b'; g.fillRect(0, y0 - band, W, band * 2);
    for (const v of [40, 0, -40]) { g.strokeStyle = v ? '#202c52' : '#4a5c96'; g.lineWidth = 1; g.beginPath(); g.moveTo(0, Math.round(Y(v)) + .5); g.lineTo(W, Math.round(Y(v)) + .5); g.stroke(); }
    for (const w of this.windows.filter(w => !w.good)) { g.strokeStyle = '#8494c4'; g.lineWidth = 1.2; g.beginPath(); g.arc(clamp(X(k * w.t + (l.findLast(q => w.t >= q.a0) ?? l[0]).off), 20 * Z, W - 5), y0, 3, 0, 7); g.stroke(); }     // too little sound to tell
    for (const w of pts) {
      const x = X(w.T), y = Y(w.d * 1000), bad = Math.abs(w.d) > slack; g.fillStyle = bad ? '#ff7d61' : '#dfe8ff'; g.beginPath();
      if (Math.abs(w.d) > .04) { const s = Math.sign(w.d); g.moveTo(x, y - s * 3); g.lineTo(x - 5, y + s * 5); g.lineTo(x + 5, y + s * 5); } else g.arc(x, y, bad ? 4 : 2.2, 0, 7); g.fill();      // off the lane: an arrow
    }
    g.font = font(12); g.textBaseline = 'middle'; g.textAlign = 'left'; const taken = [];
    for (const [v, t] of small() ? [[40, '+40'], [-40, '−40']] : [[40, '+40 ms'], [0, '0'], [-40, '−40 ms']]) { const w = g.measureText(t).width; g.fillStyle = '#0a1126'; g.fillRect(0, Y(v) - 7 * Z, w + 9, 14 * Z); g.fillStyle = '#a3afd0'; g.fillText(t, 4, Y(v)); }
    for (const w of out.sort((p, q) => Math.abs(q.d) - Math.abs(p.d)).slice(0, 6)) {
      const t = `${clock(w.T)}, ${ms(w.d, 0)}`, tw = g.measureText(t).width, x = X(w.T), left = x + 12 + tw > W, x0 = left ? x - 9 - tw : x + 9, y = clamp(Y(w.d * 1000) - Math.sign(w.d) * 13 * Z, t0 + 3, t1 - 3); if (taken.some(q => Math.abs(q[1] - y) < 14 && x0 < q[0] + q[2] + 8 && q[0] < x0 + tw + 8)) continue;
      taken.push([x0, y, tw]); g.fillStyle = '#0a1126e8'; g.fillRect(x0 - 3, y - 8 * Z, tw + 6, 16 * Z); g.fillStyle = '#ffb3a1'; g.fillText(t, x0, y);
    }
    this.cap.textContent = !this.windows.length ? 'Encara no hi ha cap punt comparat.' : small() ? `Error a cada punt. Dins la franja, de ±${num(slack * 1000)} ms, quadra.` : `Error de sincronia ${this.left ? 'de la pista ja feta, ' : ''}a cada punt comparat. Dins la franja, de ±${num(slack * 1000)} ms, compta com a quadrat.`;
  }
  pins() { const g = this.fit2d(this.mini), W = this.mini.clientWidth, H = this.mini.clientHeight, X = T => (T - this.o) / (this.end - this.o) * W; if (this.sheet?.width) g.drawImage(this.sheet, 0, 0, W, H); const x = X(this.a), y = X(this.b); g.fillStyle = '#060a18a6'; g.fillRect(0, 0, x, this.waves); g.fillRect(y, 0, W - y, this.waves); g.strokeStyle = '#a3afd0'; g.lineWidth = 1; g.strokeRect(x + .5, .5, Math.max(3, y - x - 1), this.waves - .5); g.fillStyle = '#f2d479'; g.fillRect(X(this.cursor) - .75, 0, 1.5, this.waves); }
}
