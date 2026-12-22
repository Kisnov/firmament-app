// Where a star goes. The same formulas live in shaders.js (GPU) and here (picking, labels): change both together.
export const TARGET = 95;
export const CEL = { r0: 0.9, lift: 0.34, spread: 1.9, base: 0.5, gap: 0.03, filmTurn: 900, twist: 1.55 };
export const CARTA = { w: 60, gap: 8, none: .5 };

export function hash(n) {                     // uint32 -> uint32
  n = Math.imul(n ^ (n >>> 16), 0x45d9f3b); n = Math.imul(n ^ (n >>> 16), 0x45d9f3b);
  return (n ^ (n >>> 16)) >>> 0;
}
// Squared: a dense thread with a thin halo around it.
export const tri = h => ((h & 0xffff) + (h >>> 16)) / 65535 - 1;

/** Galaxies on one plane: the biggest in the middle, the rest packed around it. Entries keep the order they come in. */
export function build(entries) {
  const byTitle = new Map();
  for (const e of entries) (byTitle.get(e.titleId) ?? byTitle.set(e.titleId, []).get(e.titleId)).push(e);
  const galaxies = [...byTitle].map(([titleId, list]) => {
    const series = list.length > 1 || !!list[0].ep;
    list.sort((a, b) => (a.ep ?? '').localeCompare(b.ep ?? '', 'en', { numeric: true }));
    let turn = 0;
    const items = list.map((e, i) => {
      const span = series ? 1 - CEL.gap : Math.max(1, e.frames / (e.fps || 24) / CEL.filmTurn);        // a short clip still closes its turn
      const it = { ...e, turn, span, row: i, seed: hash(i * 7919 + e.frames) };
      turn += series ? 1 : span;
      return it;
    });
    return { titleId, name: list[0].title, ghost: list.every(e => e.ghost), series, items, turns: turn, radius: CEL.r0 + turn, x: 0, z: 0 };
  }).sort((a, b) => a.ghost - b.ghost || b.radius - a.radius || a.name.localeCompare(b.name));
  const placed = [];
  for (const g of galaxies) {
    let best = Infinity;
    if (placed.length) for (let k = 0; k < 72; k++) for (let d = g.radius; d < 400; d += 1.5) {
      const x = Math.cos(k / 72 * Math.PI * 2 - .5) * d, z = Math.sin(k / 72 * Math.PI * 2 - .5) * d;
      if (!placed.every(p => Math.hypot(p.x - x, p.z - z) > (p.radius + g.radius) * 1.04 + 8)) continue;
      const all = [...placed, { x, z, radius: g.radius }], ext = c => Math.max(...all.map(p => p[c] + p.radius)) - Math.min(...all.map(p => p[c] - p.radius));
      const cost = Math.max(ext('x') / 1.15, ext('z')) + d * .15;     // the free part of the screen, seen at an angle
      if (cost < best) { best = cost; g.x = x; g.z = z; }
      break;
    }
    placed.push(g);
  }
  return galaxies;
}

/** One turn per episode, wound like a galaxy: what repeats at the same minute of every episode becomes a spiral arm. */
export const angle = t => t * Math.PI * 2 - Math.PI / 2 + CEL.twist * Math.log(CEL.r0 + t);

export function celPos(g, it, frame, vmaf, motion) {
  const t = it.turn + frame / it.frames * it.span, a = angle(t), n = tri(hash(frame ^ it.seed));
  const r = CEL.r0 + t + n * Math.abs(n) * (CEL.base + CEL.spread * motion);
  return [g.x + Math.cos(a) * r, vmaf == null ? 0 : (Math.max(vmaf, 40) - TARGET) * CEL.lift, g.z + Math.sin(a) * r];
}

/** The middle of the thread at a frame, without the scatter. */
export function thread(g, it, frame) { const t = it.turn + frame / it.frames * it.span, a = angle(t), r = CEL.r0 + t; return [g.x + Math.cos(a) * r, 0, g.z + Math.sin(a) * r]; }

/** Carta: x = time, y = VMAF. One strip per episode in the grid that fills the free area best; a strip on its own is taller. */
export function grid(n, aspect) {
  if (n === 1) return { cols: 1, rows: 1, row: Math.min(44, Math.max(18, CARTA.w / aspect * .92)), fill: 1 };
  let best; for (let cols = 1; cols <= n; cols++) { const rows = Math.ceil(n / cols), row = Math.min(27, cols * (CARTA.w + CARTA.gap) / aspect / rows), cost = Math.abs(Math.log(row / 19)); if (!best || cost < best.cost) best = { cols, rows, row, fill: .62, cost }; }
  return best;
}
export function strip(it, G) {                      // left, bottom, height
  const H = G.row * G.fill, col = it.row % G.cols, row = Math.floor(it.row / G.cols);
  if (G.rows * G.cols === 1) return [-CARTA.w / 2, -H / 2, H];
  return [(col - G.cols / 2) * (CARTA.w + CARTA.gap) + CARTA.gap / 2, (G.rows / 2 - row - 1) * G.row + G.row * .12, H];
}
export const cartaPos = (st, u, vmaf, floor) => [st[0] + u * CARTA.w, st[1] + (vmaf == null ? -CARTA.none : Math.max(0, (vmaf - floor) / (100 - floor)) * st[2]), 0];
export const ease = x => x <= 0 ? 0 : x >= 1 ? 1 : x * x * x * (x * (x * 6 - 15) + 10);
export const morphOf = (m, u) => ease(m * 1.5 - 0.5 * u);     // the start of an episode leaves first
