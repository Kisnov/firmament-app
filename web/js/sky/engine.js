// WebGL2 sky: one point per encoded frame. Draws only when something changed; the GPU is shared with encodes.
import { build, celPos, cartaPos, morphOf, angle, strip, grid, CEL, CARTA, TARGET } from './layout.js';
import { Camera } from './camera.js';
import * as S from './shaders.js';

const still = matchMedia('(prefers-reduced-motion: reduce)');
const lerp = (a, b, k) => a + (b - a) * k;

export class Sky {
  constructor(canvas, on = {}) {
    this.cv = canvas; this.on = on; this.cam = new Camera();
    this.galaxies = []; this.items = new Map(); this.dirty = true; this.morph = 0; this.morphTo = 0;
    this.focus = null; this.pick = null; this.budget = 1; this.quality = 1; this.slow = 0; this.dimmed = false;
    const gl = this.gl = canvas.getContext('webgl2', { antialias: false, alpha: false, depth: false, powerPreference: 'high-performance' });
    if (!gl) throw new Error('webgl2');
    canvas.addEventListener('webglcontextlost', e => { e.preventDefault(); this.lost = true; on.lost?.(); });
    canvas.addEventListener('webglcontextrestored', () => { this.lost = false; this.init(); for (const it of this.items.values()) if (it.raw) this.upload(it); on.restored?.(); });
    this.init();
    new ResizeObserver(() => this.resize()).observe(canvas);
    this.resize();
    document.addEventListener('visibilitychange', () => { this.touch(); });
  }

  init() {
    const gl = this.gl;
    this.hdr = !!gl.getExtension('EXT_color_buffer_float') || !!gl.getExtension('EXT_color_buffer_half_float');
    const prog = (vs, fs) => {
      const p = gl.createProgram();
      for (const [t, src] of [[gl.VERTEX_SHADER, vs], [gl.FRAGMENT_SHADER, fs]]) {
        const s = gl.createShader(t); gl.shaderSource(s, src); gl.compileShader(s);
        if (!gl.getShaderParameter(s, gl.COMPILE_STATUS) && !gl.isContextLost()) throw new Error(gl.getShaderInfoLog(s));
        gl.attachShader(p, s);
      }
      gl.linkProgram(p);
      const u = {}; for (let i = 0; i < gl.getProgramParameter(p, gl.ACTIVE_UNIFORMS); i++) { const n = gl.getActiveUniform(p, i).name; u[n] = gl.getUniformLocation(p, n); }
      return { p, u };
    };
    this.pStar = prog(S.starVS, S.starFS); this.pDown = prog(S.quadVS, S.downFS); this.pUp = prog(S.quadVS, S.upFS); this.pTone = prog(S.quadVS, S.toneFS);
    this.empty = gl.createVertexArray(); this.chain = this.old = null;
  }

  resize() {
    const dpr = Math.min(devicePixelRatio || 1, 2), w = this.cv.clientWidth, h = this.cv.clientHeight;
    if (!w || !h) return;
    this.dpr = dpr; this.cam.w = w; this.cam.h = h;
    this.cv.width = Math.round(w * dpr); this.cv.height = Math.round(h * dpr); this.chain = null; this.touch(); this.on.resize?.();
  }
  targets() {
    const gl = this.gl, W = Math.round(this.cv.width * this.quality), H = Math.round(this.cv.height * this.quality);
    if (this.chain && this.chain[0].w === W && this.chain[0].h === H) return this.chain;
    for (const c of this.old ?? []) { gl.deleteTexture(c.t); gl.deleteFramebuffer(c.f); }
    const out = [];
    for (let i = 0; i <= 5; i++) {
      const w = Math.max(2, W >> i), h = Math.max(2, H >> i), t = gl.createTexture(), f = gl.createFramebuffer();
      gl.bindTexture(gl.TEXTURE_2D, t); gl.texStorage2D(gl.TEXTURE_2D, 1, this.hdr ? gl.RGBA16F : gl.RGBA8, w, h);
      for (const [k, v] of [[gl.TEXTURE_MIN_FILTER, gl.LINEAR], [gl.TEXTURE_MAG_FILTER, gl.LINEAR], [gl.TEXTURE_WRAP_S, gl.CLAMP_TO_EDGE], [gl.TEXTURE_WRAP_T, gl.CLAMP_TO_EDGE]]) gl.texParameteri(gl.TEXTURE_2D, k, v);
      gl.bindFramebuffer(gl.FRAMEBUFFER, f); gl.framebufferTexture2D(gl.FRAMEBUFFER, gl.COLOR_ATTACHMENT0, gl.TEXTURE_2D, t, 0);
      out.push({ t, f, w, h });
    }
    return this.chain = this.old = out;
  }

  // ---- data ----
  /** entries: contract /sky entries, plus live ones ({live:true}). Keeps what is already loaded. */
  setEntries(entries) {
    const before = this.items;
    this.galaxies = build(entries); this.items = new Map();
    for (const g of this.galaxies) for (const it of g.items) {
      const o = before.get(it.id);
      if (o && o.url === it.url && o.frames === it.frames) Object.assign(it, { raw: o.raw, vao: o.vao, bufs: o.bufs, count: o.count, bad: o.bad, fade: o.fade, vm: o.vm });
      it.fade ??= 0; it.g = g; this.items.set(it.id, it);
    }
    for (const [id, o] of before) if (!this.items.get(id)?.vao && o.vao) this.free(o);
    this.touch();
  }
  free(o) { this.gl.deleteVertexArray(o.vao); o.bufs.forEach(b => this.gl.deleteBuffer(b)); o.vao = null; }

  /** raw: Uint8Array, 4 bytes per frame (see docs/api.md) */
  setStars(id, raw) {
    const it = this.items.get(id); if (!it) return;
    if (it.vao) this.free(it);
    it.raw = raw; it.view = null; this.upload(it); this.touch();
  }
  /** An encode in progress: its frames so far, in order and without a colour, because nothing has measured them yet. */
  setLive(id, done) {
    const it = this.items.get(id); if (!it || it.done === done) return; it.done = done;
    if (!it.raw) { const raw = new Uint8Array(it.frames * 4); for (let i = 0; i < raw.length; i += 4) raw.set([255, 255, 26, 150], i); this.setStars(id, raw); }
    this.touch();
  }
  upload(it) {
    const gl = this.gl, n = it.raw.length >> 2, v = new Uint16Array(n), src = new Uint32Array(it.raw.buffer, it.raw.byteOffset, n);
    // stars under 95 first, then the rest, both scattered: any prefix is a fair picture and never loses a bad frame
    const order = new Uint32Array(n), data = new Uint32Array(n);
    let step = Math.floor(n * 0.618) | 1; const gcd = (a, b) => b ? gcd(b, a % b) : a; while (n && gcd(step, n) !== 1) step += 2;
    let lo = 0; for (let i = 0; i < n; i++) { v[i] = src[i] & 65535; if (v[i] < TARGET * 600) lo++; }
    it.bad = lo; let a = 0, b = lo; if (it.live) step = 1;
    for (let i = 0, k = 0; i < n; i++, k = (k + step) % n) order[src[k] % 65536 < TARGET * 600 ? a++ : b++] = k;
    for (let i = 0; i < n; i++) data[i] = src[order[i]];
    it.vao = gl.createVertexArray(); it.bufs = [gl.createBuffer(), gl.createBuffer()]; it.count = n; it.vm = v;
    gl.bindVertexArray(it.vao);
    gl.bindBuffer(gl.ARRAY_BUFFER, it.bufs[0]); gl.bufferData(gl.ARRAY_BUFFER, order, gl.STATIC_DRAW); gl.enableVertexAttribArray(0); gl.vertexAttribIPointer(0, 1, gl.UNSIGNED_INT, 0, 0);
    gl.bindBuffer(gl.ARRAY_BUFFER, it.bufs[1]); gl.bufferData(gl.ARRAY_BUFFER, data, gl.STATIC_DRAW); gl.enableVertexAttribArray(1); gl.vertexAttribIPointer(1, 4, gl.UNSIGNED_BYTE, 0, 0);
    gl.bindVertexArray(null);
  }
  star(it, frame) {
    if (!it.raw || frame < 0 || frame >= (it.live ? it.done : it.count)) return null;
    const v = it.raw[frame * 4] | it.raw[frame * 4 + 1] << 8;
    return { vmaf: v === 65535 ? null : v / 600, motion: it.raw[frame * 4 + 2] / 255, detail: it.raw[frame * 4 + 3] / 255 };
  }
  pos(it, frame) {
    const s = this.star(it, frame) ?? { vmaf: null, motion: 0 }, m = morphOf(this.morph, frame / it.frames);
    const a = celPos(it.g, it, frame, s.vmaf, s.motion); if (m <= 0) return a;
    const b = cartaPos(this.strip(it), frame / it.frames, s.vmaf, this.floor());
    return a.map((x, i) => lerp(x, b[i], m));
  }

  // ---- view ----
  single(it) { return !!this.focus && (this.focus.item === it || (it.g === this.focus.g && it.g.items.length === 1)); }
  aspect() { const c = this.cam; return Math.max(80, c.w - c.insetR) / Math.max(80, c.h - c.insetB - 60); }
  grid(it) { const n = this.single(it) ? 1 : it.g.items.length, a = this.aspect(), k = n + '|' + a; return this.gk === k ? this.gv : (this.gk = k, this.gv = grid(n, a)); }
  strip(it) { return strip(it, this.grid(it)); }
  /** Of one encode, its lowest frame. Of many, what their weak scenes reach: one stray frame must not flatten them all. */
  floor() { const its = this.focus?.item ? [this.focus.item] : this.focus?.g.items ?? []; if (its.length > 1) return Math.max(0, Math.min(85, Math.floor((Math.min(...its.map(i => i.p1 ?? 100)) - 2) / 5) * 5)); return Math.max(0, Math.min(80, Math.floor(Math.min(...its.map(i => i.min ?? 100)) / 5) * 5)); }
  ms(ms) { return still.matches ? 0 : ms; }

  /** Where the camera looks: null = whole sky, {titleId, id?, frame?}. */
  look(sel, ms = 1400) {
    if (this.eased && performance.now() - this.eased > 30000) { this.quality = this.budget = 1; this.eased = 0; }      // what slowed it down may be over: try whole again
    const g = sel && this.galaxies.find(x => x.titleId === sel.titleId), item = g && sel.id ? this.items.get(sel.id) : g?.items.length === 1 ? g.items[0] : null;
    this.focus = g ? { g, item } : null; this.pick = item && sel.frame != null ? { item, frame: sel.frame, from: sel.from ?? -1, to: sel.to ?? -1 } : null;
    const c = this.cam, T = this.ms(ms);
    if (this.morphTo) {
      const f = this.focus ?? (this.galaxies[0] && (this.focus = { g: this.galaxies[0], item: null }));
      if (!f) return this.touch();
      const one = f.item || f.g.items.length === 1, G = this.grid(f.item ?? f.g.items[0]), [gw, gh] = one ? [CARTA.w, G.row * G.fill] : [G.cols * (CARTA.w + CARTA.gap), G.rows * G.row];
      const at = [0, 0, 0]; let w = gw * (one ? 1.16 : 1.04), h = gh * (one ? 1.12 : 1.02);
      if (this.pick) { const u = sel.frame / item.frames; at.splice(0, 2, ...cartaPos(this.strip(item), u, this.star(item, sel.frame)?.vmaf, this.floor())); at[1] += 1.5; w = 9; h = 0; }
      const dist = c.fit(w, h, 1.06); if (!this.pick) at[1] += (one ? 10 : 24) * dist / c.pxPerUnit();        // the title bar is above
      c.to({ at, dist, yaw: 0, pitch: 0 }, T);
    } else if (!g) {
      if (!this.galaxies.length) return this.touch();
      c.to(c.frame(this.galaxies.flatMap(q => this.rim(q, q.radius)), 0, .86, 1.13), T);
    } else if (this.pick) { const p = this.pos(item, sel.frame); c.to({ at: [p[0], p[1] * .6, p[2]], dist: 30, yaw: this.radial(item, sel.frame), pitch: .55 }, T); }
    else c.to(c.frame(this.rim(g, item ? CEL.r0 + item.turn + item.span + .9 : g.radius, ((item ?? g.items[0]).hmean ?? TARGET) - TARGET), 0, .78, 1.1), T);
    this.touch();
  }
  rim(g, r, up = 0) { return Array.from({ length: 24 }, (_, i) => [g.x + Math.cos(i * Math.PI / 12) * r, up * CEL.lift, g.z + Math.sin(i * Math.PI / 12) * r]); }
  radial(it, frame) { return Math.PI / 2 - angle(it.turn + frame / it.frames * it.span); }
  carta(on) { this.morphTo = on ? 1 : 0; if (still.matches) this.morph = this.morphTo; this.touch(); }
  /** Something changed: draw. Frames are asked for one by one, and none while the sky is still. */
  touch() { this.dirty = true; this.wake(); }
  wake() { this.raf ??= requestAnimationFrame(t => { this.raf = null; this.frame(t); }); }
  inset(right, bottom, left = 0, top = 0) { if (this.cam.insetT !== top || this.cam.insetR !== right || this.cam.insetB !== bottom || this.cam.insetL !== left) { this.cam.insetR = right; this.cam.insetL = left; this.cam.insetB = bottom; this.cam.insetT = top; this.touch(); } }

  /** Nearest star to a point of the screen, from the layout formula (no GPU readback). */
  hitTest(x, y, radius = 14) {
    const c = this.cam, carta = this.morph > .5; if (this.morph > 0 && this.morph < 1) return null;
    const m = c.matrix(); let best = null, bd = radius * radius;
    const scan = (it, f0, span) => {
      if (!it?.raw) return; const last = (it.live ? it.done : it.count) - 1;
      const step = Math.max(1, Math.floor(span / 1500));
      for (let f = Math.max(0, Math.round(f0 - span)); f <= Math.min(last, f0 + span); f += step) {
        const q = c.project(this.pos(it, f), m); if (!q) continue;
        const st = it.vm[f] < 54000 ? .5 : 1, d = ((q[0] - x) ** 2 + (q[1] - y) ** 2) * st;     // bad frames are easier to catch
        if (d < bd) { bd = d; best = { item: it, frame: f }; }
      }
    };
    if (carta) {
      const g = this.focus?.g, p = c.hit(x, y, true); if (!g || !p) return null;
      const it = this.focus.item ?? g.items.find(i => { const s = this.strip(i); return p[0] >= s[0] - 1 && p[0] <= s[0] + CARTA.w + 1 && Math.abs(p[1] - s[1] - s[2] / 2) < s[2] * .75; });
      const f = it && (p[0] - this.strip(it)[0]) / CARTA.w * it.frames;
      if (it) scan(it, f, it.frames / CARTA.w * radius * c.dist / c.pxPerUnit() + 2);
    } else for (const v of [99.5, 97, 95, 92, 88, 84, 79, 73]) for (const g of this.galaxies) {     // a star hangs at the height of its VMAF
      const p = c.hit(x, y, false, (v - TARGET) * CEL.lift); if (!p) continue;
      const dx = p[0] - g.x, dz = p[2] - g.z, r = Math.hypot(dx, dz); if (r > g.radius + 1.5) continue;
      let fr = (Math.atan2(dz, dx) + Math.PI / 2 - CEL.twist * Math.log(Math.max(.5, r))) / (Math.PI * 2); fr -= Math.floor(fr);
      const near = Math.round(r - CEL.r0 - fr), wide = radius * c.dist / c.pxPerUnit();
      for (let k = near - 1; k <= near + 1; k++) {
        const t = k + fr, it = (this.focus?.item && this.focus.g === g && g.items.length > 1 ? [this.focus.item] : g.items).find(i => t >= i.turn - .02 && t <= i.turn + i.span + .02); if (!it) continue;
        scan(it, (t - it.turn) / it.span * it.frames, Math.max(3, wide * 2.5 / (Math.PI * 2 * Math.max(1, r)) / it.span * it.frames));
      }
    }
    return best && { ...best, ...this.star(best.item, best.frame), t: best.item.fps ? best.frame / best.item.fps : null, screen: c.project(this.pos(best.item, best.frame), m) };
  }

  // ---- drawing ----
  frame(now) {
    if (document.hidden || this.lost || !this.chainOk()) return;
    const dt = Math.min(50, now - (this.last ?? now)); this.last = now;
    if (this.cam.step(now)) this.dirty = true;
    if (this.morph !== this.morphTo) { const d = dt / 1700 * Math.sign(this.morphTo - this.morph); this.morph = Math.min(1, Math.max(0, this.morph + d)); this.dirty = true; }
    for (const it of this.items.values()) {
      const goal = !it.vao ? 0 : this.shown(it), k = still.matches ? 1 : 1 - Math.exp(-dt / 260);
      if (Math.abs(goal - it.fade) > .002) { it.fade = lerp(it.fade, goal, k); this.dirty = true; } else it.fade = goal;
    }
    if (!this.dirty) { this.run = 0; this.last = null; return; }
    this.dirty = false; this.draw(); this.on.draw?.(this.cam.matrix());
    this.governor(dt); this.wake();
  }
  chainOk() { return this.cv.width > 0; }
  shown(it) {
    const f = this.focus; if (!f) return 1;
    if (this.morphTo) return f.item ? +(it === f.item) : +(it.g === f.g);
    return f.item && it.g === f.g && f.g.items.length > 1 ? (it === f.item ? 1 : .1) : +(it.g === f.g);
  }
  /** Sustained slow frames: fewer pixels, then fewer good stars. Bad frames are never dropped. */
  governor(dt) {
    this.run = (this.run ?? 0) + 1; if (this.run < 6) return;
    this.slow = this.slow * .92 + dt * .08;
    if (this.slow > 27) { if (this.quality > .7) { this.quality = .7; this.chain = null; } else if (this.budget > .25) this.budget *= .75; this.slow = 16; this.eased = performance.now(); this.dirty = true; }
  }

  draw() {
    const gl = this.gl, ch = this.targets(), c = this.cam, m = c.matrix(), s = this.pStar, q = this.quality;
    gl.bindFramebuffer(gl.FRAMEBUFFER, ch[0].f); gl.viewport(0, 0, ch[0].w, ch[0].h); gl.clearColor(0, 0, 0, 1); gl.clear(gl.COLOR_BUFFER_BIT);
    gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE); gl.useProgram(s.p); gl.uniformMatrix4fv(s.u.uVP, false, m);
    const floor = this.floor(), ppu = c.pxPerUnit(), expo = .9 * Math.min(1.6, Math.max(1, (190 / c.dist) ** .4));
    for (const it of this.items.values()) {
      if (!it.vao || it.fade < .003) continue;
      const one = this.single(it), rest = Math.round((it.count - it.bad) * this.budget);
      gl.uniform2f(s.u.uGal, it.g.x, it.g.z); gl.uniform3f(s.u.uIt, it.turn, it.span, it.frames); gl.uniform1ui(s.u.uSeed, it.seed);
      gl.uniform3fv(s.u.uStrip, this.strip(it)); gl.uniform2f(s.u.uCarta, floor, this.morph);
      gl.uniform4f(s.u.uLook, ppu, lerp(expo, one ? 1.5 : 1.1, this.morph), it.fade, this.dimmed ? .35 : 1);
      gl.uniform3f(s.u.uLod, this.budget < 1 ? 1 / this.budget : 1, this.dpr * q, it.g.radius * .7);
      const p = this.pick?.item === it ? this.pick : null; gl.uniform3f(s.u.uPick, p ? p.frame : it.live ? it.done - 1 : -1, p?.from ?? -1, p?.to ?? -1);
      gl.bindVertexArray(it.vao); gl.drawArrays(gl.POINTS, 0, it.live ? it.done : it.bad + rest);
    }
    gl.disable(gl.BLEND); gl.bindVertexArray(this.empty); gl.activeTexture(gl.TEXTURE0);
    const pass = (pr, from, to, blend) => {
      gl.useProgram(pr.p); gl.bindFramebuffer(gl.FRAMEBUFFER, to?.f ?? null); gl.viewport(0, 0, to?.w ?? this.cv.width, to?.h ?? this.cv.height);
      gl.bindTexture(gl.TEXTURE_2D, from.t); if (pr.u.h) gl.uniform2f(pr.u.h, .5 / from.w, .5 / from.h);
      if (blend) { gl.enable(gl.BLEND); gl.blendFunc(gl.ONE, gl.ONE); } gl.drawArrays(gl.TRIANGLES, 0, 3); gl.disable(gl.BLEND);
    };
    for (let i = 0; i < 5; i++) pass(this.pDown, ch[i], ch[i + 1]);
    for (let i = 5; i > 1; i--) pass(this.pUp, ch[i], ch[i - 1], true);
    gl.useProgram(this.pTone.p); gl.uniform1i(this.pTone.u.t, 0); gl.uniform1i(this.pTone.u.b, 1); gl.uniform2f(this.pTone.u.k, .02, 3.6);
    gl.activeTexture(gl.TEXTURE1); gl.bindTexture(gl.TEXTURE_2D, ch[1].t); gl.activeTexture(gl.TEXTURE0);
    pass(this.pTone, ch[0], null); gl.bindVertexArray(null);
  }
}
