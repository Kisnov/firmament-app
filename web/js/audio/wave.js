// Peaks and samples of both tracks, read in pieces and kept while they are near. Shapes: docs/api.md, "Audio workshop".
export const RATE = 24000;
const TILE = 4096, TOP = 8, CHUNK = 10 * RATE;

/** The peaks of one side. columns() always answers with the best it has: a coarser level stands in until the exact one arrives. */
export class Wave {
  constructor(base, side, info, onload) { Object.assign(this, { base, side, info, onload, tiles: new Map(), pcm: new Map() }); }
  tile(level, n, ask) {
    const key = level + '/' + n, had = this.tiles.get(key);
    if (had !== undefined) { if (had) { this.tiles.delete(key); this.tiles.set(key, had); } return had; }
    if (!ask) return null;
    this.tiles.set(key, null);
    fetch(`${this.base}/wave/${this.side}/${level}/${n}?v=${this.info.v}`).then(r => { if (!r.ok) throw 0; return r.arrayBuffer(); })
      .then(b => { this.tiles.set(key, new Int16Array(b)); if (this.tiles.size > 400) for (const k of this.tiles.keys()) { if (!k.startsWith(TOP + '/')) { this.tiles.delete(k); if (this.tiles.size < 320) break; } } this.onload(); })
      .catch(() => setTimeout(() => this.tiles.delete(key), 3000));
    return null;
  }
  /** Lowest and highest sample from a to b (sample numbers), or null outside the track. */
  peak(level, a, b, ask, out) {
    const n = this.info.samples; if (b <= 0 || a >= n) return false; a = Math.max(0, a); b = Math.min(n, Math.max(b, a + 1e-6));
    for (let L = level; L <= TOP; L++) {
      const s = 4 ** L, i1 = Math.max(Math.floor(a / s), Math.ceil(b / s) - 1); let lo = 32767, hi = -32768, ok = true;
      for (let i = Math.floor(a / s); i <= i1; i++) { const t = this.tile(L, i >> 12, ask); if (!t) { ok = false; break; } const j = (i & (TILE - 1)) * 2; if (t[j] < lo) lo = t[j]; if (t[j + 1] > hi) hi = t[j + 1]; }
      if (ok) { out[0] = lo; out[1] = hi; return true; }
    }
    return false;
  }
  /** Ten seconds of sound, ready to play. */
  chunk(ctx, i) {
    if (this.pcm.has(i)) return this.pcm.get(i); if (i * CHUNK >= this.info.samples || i < 0) return Promise.resolve(null);
    const p = fetch(`${this.base}/pcm/${this.side}?from=${i * CHUNK}&n=${CHUNK}`).then(r => { if (!r.ok) throw new Error('No s’ha pogut llegir el so.'); return r.arrayBuffer(); }).then(b => {
      const x = new Int16Array(b); if (!x.length) return null; const buf = ctx.createBuffer(1, x.length, RATE), d = buf.getChannelData(0); for (let k = 0; k < x.length; k++) d[k] = x[k] / 32768; return buf;
    });
    p.catch(() => this.pcm.delete(i)); this.pcm.set(i, p); if (this.pcm.size > 24) this.pcm.delete(this.pcm.keys().next().value); return p;
  }
}

/** Where each piece of the new track falls. t = its own clock, T = the clock of the file it joins: T = k * t + off. */
export function pieces({ k, offs, cuts }, dub) {
  const end = dub.origin + dub.samples / RATE; let a0 = dub.origin;
  return offs.map((off, i) => { if (i) a0 = cuts[i - 1] + Math.max(0, offs[i - 1] - off) / k; const a1 = i < cuts.length ? cuts[i] : end, p = { i, off, a0, a1, T0: k * a0 + off, T1: k * a1 + off }; return p; });
}

const AHEAD = 6;
/** Plays both tracks on one clock. Panned apart, a delay is heard as an echo between the ears. */
export class Player {
  constructor(ref, dub, plan) { Object.assign(this, { ref, dub, plan, mode: 'both', on: false, live: new Set() }); }
  setup() {
    if (this.ctx) return; const c = this.ctx = new AudioContext(); this.out = {};
    for (const s of ['ref', 'dub']) { const g = c.createGain(), p = c.createStereoPanner(); g.connect(p); p.connect(c.destination); this.out[s] = { g, p }; } this.setMode(this.mode);
  }
  setMode(m) {
    this.mode = m; if (!this.ctx) return; const now = this.ctx.currentTime, set = (s, gain, pan) => { this.out[s].g.gain.setTargetAtTime(gain, now, .01); this.out[s].p.pan.setTargetAtTime(pan, now, .01); };
    set('ref', m === 'dub' ? 0 : m === 'both' ? .7 : 1, m === 'ears' ? -1 : 0); set('dub', m === 'ref' ? 0 : m === 'both' ? .7 : 1, m === 'ears' ? 1 : 0);
  }
  get at() { return this.on ? Math.max(this.from, this.from + this.ctx.currentTime - this.t0 - (this.ctx.outputLatency || 0)) : this.from; }
  async play(T) {
    this.setup(); this.stop(); this.on = true; this.from = T; this.t0 = Infinity; const turn = this.turn = {}; await this.ctx.resume();
    this.next = T; try { await this.fill(turn, true); } catch (e) { if (this.turn === turn) this.stop(); throw e; }
  }
  async fill(turn, first) {
    const a = this.next, b = Math.min(a + 5, this.end); if (a >= b) return; this.next = b; const jobs = [], k = this.plan().k;
    const want = (w, s, from, to, T, rate) => {              // samples from..to of one side start at T
      for (let i = Math.floor(from / CHUNK); i * CHUNK < to; i++) { const x0 = Math.max(from, i * CHUNK), x1 = Math.min(to, (i + 1) * CHUNK); if (x1 > x0) jobs.push(w.chunk(this.ctx, i).then(buf => buf && { buf, s, rate, T: T + (x0 - from) / RATE / rate, off: (x0 - i * CHUNK) / RATE, len: (x1 - x0) / RATE })); }
    };
    const o = this.ref.info.origin; want(this.ref, 'ref', Math.max(0, (a - o) * RATE), (b - o) * RATE, Math.max(a, o), 1);
    for (const p of pieces(this.plan(), this.dub.info)) { const x = Math.max(a, p.T0), y = Math.min(b, p.T1); if (y > x) want(this.dub, 'dub', ((x - p.off) / k - this.dub.info.origin) * RATE, ((y - p.off) / k - this.dub.info.origin) * RATE, x, 1 / k); }
    const got = await Promise.all(jobs); if (this.turn !== turn) return;
    if (first) this.t0 = this.ctx.currentTime + .06;
    for (const g of got) if (g) { const n = this.ctx.createBufferSource(); n.buffer = g.buf; n.playbackRate.value = g.rate; n.connect(this.out[g.s].g); const when = this.t0 + g.T - this.from, late = Math.max(0, this.ctx.currentTime - when); if (late < g.len) n.start(when + late, g.off + late * g.rate, g.len - late * g.rate); this.live.add(n); n.onended = () => this.live.delete(n); }
  }
  /** Called every frame while it plays. */
  tick() { if (this.on && this.t0 !== Infinity && !this.busy && this.next - this.at < AHEAD && this.next < this.end) { this.busy = true; const turn = this.turn; this.fill(turn).catch(() => this.turn === turn && this.stop()).finally(() => { this.busy = false; }); } if (this.on && this.at >= this.end) this.stop(); }
  get end() { return this.ref.info.origin + this.ref.info.samples / RATE; }
  stop() { if (this.on && this.t0 !== Infinity) this.from = Math.min(this.at, this.end); this.on = false; this.turn = null; for (const n of this.live) { n.onended = null; try { n.stop(); } catch { /* never started */ } } this.live.clear(); }
}
