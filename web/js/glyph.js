// A title's own mark: its galaxy, seen from above, drawn with its real stars. Small enough for a list.
import { CEL, angle } from './sky/layout.js';
import { h } from './ui.js';
const made = new Map();
/** How far a run is: a spiral of as many stars as fit, each one the same share of its frames, lit when done. `hole` leaves room for a number. */
export function spiral(done, px, n = 260, hole = 0) {
  const cv = h('canvas.glyph.spiral', { 'aria-hidden': 'true' }), S = cv.width = cv.height = px * 2, x = cv.getContext('2d'); cv.style.width = cv.style.height = px + 'px';
  for (let i = 0; i < n; i++) { const u = Math.sqrt(hole * hole + (1 - hole * hole) * (i + 4) / (n + 4)), a = hole ? (u - hole) / (1 - hole) * Math.PI * 9 : u * Math.PI * 7, k = (Math.imul(i + 1, 2654435761) >>> 0) / 2 ** 32, j = (Math.imul(i + 7, 1597334677) >>> 0) / 2 ** 31 - 1, w = hole ? j * Math.abs(j) * .045 : 0, r = (u * .95 + w) * S * .47, on = i < done * n; x.fillStyle = on ? i > done * n - 2 ? '#f2d479' : '#bfd6ff' : '#4a5d9a'; x.beginPath(); x.arc(S / 2 + Math.cos(a) * r, S / 2 + Math.sin(a) * r, hole ? (on ? .75 + 1.5 * k ** 8 : .7) * 2 * px / 200 : S * (on ? .015 : .01), 0, 7); x.fill(); }
  return cv;
}
const COL = [[85, '255,85,72'], [90, '255,160,74'], [95, '240,220,192'], [101, '146,178,255']];

/** `stage` = [steps done, steps in all]: what a title without stars shows instead. */
export function glyph(sky, titleId, px = 46, stage) {
  const g = sky?.galaxies.find(x => x.titleId === titleId), key = g && `${px}|${g.items.map(i => i.url + (i.live ? Math.round((i.done ?? 0) / i.frames * 60) : +!!i.raw)).join()}`;
  const old = made.get(titleId); if (key && old?.key === key) { const c = h('canvas.glyph', { 'aria-hidden': 'true' }); c.width = c.height = old.cv.width; c.getContext('2d').drawImage(old.cv, 0, 0); c.style.width = c.style.height = px + 'px'; return c; }
  const cv = h('canvas.glyph', { 'aria-hidden': 'true' }), S = px * 2, x = cv.getContext('2d'); cv.width = cv.height = S; cv.style.width = cv.style.height = px + 'px';
  if (!g || g.ghost) {                                                 // no star yet: an empty orbit, or how far along its steps it is
    x.lineWidth = stage ? S * .055 : 2; const n = stage?.[1] ?? 0, R = S * .43, a = i => i / n * Math.PI * 2 - Math.PI / 2;
    if (!n) { x.strokeStyle = '#5a6da8'; x.setLineDash([3, 6]); x.beginPath(); x.arc(S / 2, S / 2, S * .3, 0, 7); x.stroke(); }
    for (let i = 0; i < n; i++) { x.strokeStyle = i < stage[0] ? '#bfd6ff' : i === stage[0] ? '#f2d479' : '#33457c'; x.beginPath(); x.arc(S / 2, S / 2, R, a(i) + .11, a(i + 1) - .11); x.stroke(); }
    if (n) { x.fillStyle = '#e6eaf5'; x.font = `600 ${S * .3}px "Segoe UI",sans-serif`; x.textAlign = 'center'; x.textBaseline = 'middle'; x.fillText(`${stage[0]}/${n}`, S / 2, S / 2 + 1); }      // a number, so that it never looks like something loading
    return cv;
  }
  const total = g.items.reduce((a, i) => a + i.frames, 0), k = S * .47 / g.radius, N = 3600;
  for (const it of g.items) {
    if (!it.raw) continue; const step = Math.max(1, total / N), last = it.live ? it.done ?? 0 : it.frames;
    for (let f = 0; f < last; f += step * (.4 + 1.2 * Math.random())) {
      const i = Math.floor(f), v = it.live ? null : it.vm[i] === 65535 ? null : it.vm[i] / 600, t = it.turn + i / it.frames * it.span, a = angle(t), r = CEL.r0 + t, near = Math.min(1, .3 + r / g.radius);
      x.fillStyle = `rgba(${v == null ? '165,165,168' : COL.find(c => v < c[0])[1]},${.8 * near})`; x.fillRect(S / 2 + Math.cos(a) * r * k - .8, S / 2 + Math.sin(a) * r * k - .8, 1.7, 1.7);
    }
  }
  if (g.items.every(i => i.raw)) made.set(titleId, { key, cv }); return made.get(titleId)?.cv === cv ? glyph(sky, titleId, px) : cv;
}
