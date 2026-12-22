// Calibration: worst deciding sample against size, one line per parameter set. And the bitrate curve with its samples.
import { h, num, pct, clock, heat } from '../ui.js';
export const DARK = 'fosca';
const COL = ['#7ea4ff', '#ffb45c', '#8fd6b4', '#ff8fb0'];      // fixed order: a set keeps its colour

/** [{set, crf, size, worst, p1, dark, ssimu2, full}] from calibrate_results rows + scenes roles */
export function points(cal) {
  const role = new Map((cal.scenes?.picks ?? []).map(p => [Math.floor(p.t / 60), p.role])), by = new Map();
  for (const r of cal.results ?? []) { const k = r.set + '|' + r.crf; if (!by.has(k)) by.set(k, []); by.get(k).push(r); }
  const want = role.size ? [...role.keys()] : [...new Set((cal.results ?? []).map(r => r.minute))];     // every sample or it proves nothing
  const min = (a, f) => { const v = a.map(f).filter(x => x != null); return v.length ? Math.min(...v) : null; };
  return [...by.values()].map(rs => {
    const isDark = r => role.get(r.minute) === DARK, key = rs.filter(r => !isDark(r)), use = key.length ? key : rs, dark = rs.filter(isDark);
    return { cost: rs.every(r => r.seconds) && cal.scenes?.seconds ? rs.reduce((a, r) => a + r.seconds, 0) / rs.length / cal.scenes.seconds : null, set: rs[0].set, crf: rs[0].crf, size: rs.reduce((a, r) => a + r.size, 0) / rs.length, worst: min(use, r => r.hmean), p1: min(use, r => r.p1),
      dark: min(dark, r => r.hmean), ssimu2: min(use, r => r.ssimu2), full: want.every(m => rs.some(r => r.minute === m)) };
  }).sort((a, b) => a.set.localeCompare(b.set) || a.crf - b.crf);
}

export function calibration(pts, { chosen, onpick, target = 95, W = 400, H = 250 } = {}) {
  const sets = [...new Set(pts.map(p => p.set))], L = 34, R = 14, T = 26, B = 26, solo = sets.length === 1;
  const xs = pts.map(p => p.size), ys = [...pts.map(p => p.worst), ...pts.map(p => p.dark).filter(v => v != null), target];
  const x0 = Math.min(...xs) * .9, x1 = Math.max(...xs) * 1.09, y0 = Math.floor(Math.min(...ys) - .4), y1 = Math.min(100, Math.ceil(Math.max(...ys) + .4));
  const X = v => L + (Math.log(v) - Math.log(x0)) / (Math.log(x1) - Math.log(x0) || 1) * (W - L - R), Y = v => T + (y1 - v) / (y1 - y0 || 1) * (H - T - B);
  const step = Math.max(1, Math.ceil((y1 - y0) / 6)), yt = [];
  for (let v = y0; v <= y1; v += step) yt.push(v);
  // the sizes that were measured are the ticks that matter; round ones when there are too many
  let xt = [...new Set(pts.map(p => p.size))].sort((a, b) => a - b); if (xt.some((v, i) => i && X(v) - X(xt[i - 1]) < 44)) xt = [];
  if (!xt.length)
  for (const v of [.02, .03, .05, .07, .1, .15, .2, .3, .4, .5, .7, 1, 1.5]) if (v >= x0 && v <= x1 && (!xt.length || X(v) - X(xt.at(-1)) > 46)) xt.push(v);
  // one set: every measure is a star, in the colour its frames have in the sky. Several: the colour says which set.
  const point = (q, col) => {
    const on = chosen === q, act = onpick && (() => onpick(q)), c = solo ? heat(q.worst) : col;
    return h('g.pt', { tabindex: onpick ? 0 : null, role: onpick ? 'button' : 'img', 'aria-label': `${q.set}, CRF ${q.crf}: VMAF ${num(q.worst, 2)}, ${pct(q.size, 1)} de la font`,
      onclick: () => act?.(), onkeydown: e => { if (act && (e.key === 'Enter' || e.key === ' ')) { e.preventDefault(); act(); } } },
      h('circle', { cx: X(q.size), cy: Y(q.worst), r: on ? 24 : 16, fill: c, opacity: on ? .2 : .13 }),
      on ? h('circle', { cx: X(q.size), cy: Y(q.worst), r: 12, fill: 'none', stroke: '#f2d479', 'stroke-width': 2 }) : null,
      h('text.crf', { x: X(q.size) - (on ? 14 : 9), y: Y(q.worst) - (on ? 14 : 10), 'text-anchor': 'end' }, String(q.crf).replace('.', ',')),
      h('circle.core', { cx: X(q.size), cy: Y(q.worst), r: on ? 6.5 : 5, fill: c }));
  };
  // the goal says its name where no point nor its number is
  const free = [[L + 6, 17, 'start'], [W - R - 6, 17, 'end'], [L + 6, -8, 'start'], [W - R - 6, -8, 'end']], hits = ([x, dy, a]) => { const l = a === 'start' ? x : x - 72, t = Y(target) + dy - 13; return pts.some(q => [[q.worst, 36, 32], [q.dark, 6, 6]].some(([v, w, u]) => v != null && X(q.size) + 10 > l && X(q.size) - w < l + 72 && Y(v) + 8 > t && Y(v) - u < t + 17)); };
  /** The dark line says its name past its last point, when there is room: the caption says it too. */
  const under = e => X(e.size) + 122 < W ? h('text', { x: X(e.size) + 10, y: Y(e.dark) + 4 }, 'fosca, no decideix') : null;
  const [gx, gy, ga] = free.find(f => !hits(f)) ?? free[0];
  const line = (p, f) => p.map(q => `${X(q.size).toFixed(1)},${Y(f(q)).toFixed(1)}`).join(' '), id = 'u' + Math.round(W) + Math.round(H);
  return h('figure', h('svg.chart', { viewBox: `0 0 ${W} ${H}`, role: 'group', 'aria-label': 'Pitjor mostra segons la mida. Les mateixes dades són a la taula.' },
    h('defs', h('linearGradient', { id, x1: 0, x2: 0, y1: 0, y2: 1 }, h('stop', { offset: 0, 'stop-color': '#ff7d61', 'stop-opacity': .06 }), h('stop', { offset: 1, 'stop-color': '#ff7d61', 'stop-opacity': .22 }))),
    h('rect', { x: L, y: Y(target), width: W - L - R, height: Math.max(0, Y(y0) - Y(target)), fill: `url(#${id})` }),
    yt.map(v => [h('line.axis', { x1: L, x2: W - R, y1: Y(v), y2: Y(v) }), h('text', { x: L - 8, y: Y(v) + 4, 'text-anchor': 'end' }, v)]),
    xt.map(v => [h('line.tick', { x1: X(v), x2: X(v), y1: H - B, y2: H - B + 5 }), h('text', { x: X(v), y: H - 5, 'text-anchor': 'middle' }, pct(v))]), h('text', { x: L, y: 12 }, pts.some(p => p.dark != null) ? 'VMAF de la pitjor mostra que decideix' : 'VMAF de la pitjor mostra'), h('text', { x: W - R, y: H - B - 8, 'text-anchor': 'end' }, 'mida respecte de la font'),
    h('line.goal', { x1: L, x2: W - R, y1: Y(target), y2: Y(target) }), h('text.strong', { x: gx, y: Y(target) + gy, 'text-anchor': ga }, `objectiu ${target}`),
    sets.map((s, i) => {
      const p = pts.filter(q => q.set === s).sort((a, b) => a.size - b.size), dk = p.filter(q => q.dark != null), e = dk.at(-1);
      return [dk.length ? [h('polyline', { points: line(dk, q => q.dark), fill: 'none', stroke: solo ? '#8b9ac8' : COL[i % 4], 'stroke-width': 1.25, 'stroke-dasharray': '2 4' }), dk.map(q => h('circle', { cx: X(q.size), cy: Y(q.dark), r: 3.5, fill: '#0a1126', stroke: solo ? '#8b9ac8' : COL[i % 4], 'stroke-width': 1.5 }, h('title', `Mostra fosca, CRF ${q.crf}: ${num(q.dark, 2)}`))), under(e)] : null, h('polyline', { points: line(p, q => q.worst), fill: 'none', stroke: solo ? '#6f86c9' : COL[i % 4], 'stroke-width': 2, 'stroke-dasharray': i > 3 ? '6 4' : null }), p.map(q => point(q, COL[i % 4]))];
    })),
    h('figcaption.muted.small', ['El número de cada punt és el CRF; com més a la dreta, més pesa.', pts.some(p => p.dark != null) ? ' La mostra fosca, amb punts, no decideix.' : '', ' La mida va en escala logarítmica.']),
    sets.length > 1 ? h('p.key', sets.map((s, i) => h('span', h('i', { style: { background: COL[i % 4] } }), s))) : null);
}

/** The bitrate of the source, on the same margins as the chart above it, with the samples that were taken. */
export function scenes(sc, W = 400) {
  const L = 34, R = 14, T = 38, H = 84, w = W - L - R, n = sc.kbps.length, mx = Math.max(...sc.kbps), X = t => L + t / sc.duration * w, Y = v => T + H - v / mx * H, wide = s => s.length * 7;
  const line = sc.kbps.map((v, i) => `${(L + (i + .5) * w / n).toFixed(1)},${Y(v).toFixed(1)}`), last = Y(sc.kbps.at(-1)).toFixed(1), gap = [60, 120, 300, 600, 900, 1200, 1800, 3600].find(s => s / sc.duration * w > 74) ?? 7200;
  let end = -1e3, row = 0; const labels = [...sc.picks].sort((a, b) => a.t - b.t).map(p => { const t = `${p.role} ${clock(p.t)}`, half = wide(t) / 2, x = Math.min(W - R - half, Math.max(L + half, X(p.t + sc.seconds / 2))); row = x - half < end + 10 ? 1 - row : 0; end = Math.max(end, x + half); return { t, x, y: row ? 14 : 30 }; });
  return h('figure.source', h('svg.chart', { viewBox: `0 0 ${W} ${T + H + 24}`, role: 'img', 'aria-label': 'Bitrate de la font al llarg del temps, amb les mostres triades' },
    h('polygon', { points: `${L},${T + H} ${L},${Y(sc.kbps[0]).toFixed(1)} ${line.join(' ')} ${W - R},${last} ${W - R},${T + H}`, fill: '#26366e' }), h('polyline', { points: line.join(' '), fill: 'none', stroke: '#7ea4ff', 'stroke-width': 1.25 }),
    h('line.tick', { x1: L, x2: W - R, y1: T + H, y2: T + H }), h('text', { x: L - 8, y: T + 5, 'text-anchor': 'end' }, num(mx / 1000)), h('text', { x: L - 8, y: T + H + 4, 'text-anchor': 'end' }, 0),
    Array.from({ length: Math.floor(sc.duration / gap) + 1 }, (_, i) => h('text', { x: X(i * gap), y: T + H + 19, 'text-anchor': X(i * gap) > W - R - 24 ? 'end' : i ? 'middle' : 'start' }, clock(i * gap))),
    [...sc.picks].sort((a, b) => a.t - b.t).map((p, i) => [h('rect', { x: X(p.t), y: T - 4, width: Math.max(3, sc.seconds / sc.duration * w), height: H + 4, fill: '#f2d479', opacity: .45 }), h('text.strong', { x: labels[i].x, y: labels[i].y, 'text-anchor': 'middle' }, labels[i].t)])),
    h('figcaption.muted.small', 'Bitrate de la font, en Mb/s, i les mostres amb què s’ha calibrat.'));
}
