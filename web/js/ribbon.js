// The VMAF of a whole film in one strip: its frames as stars, that hang lower where more is lost.
import { heat, clock } from './ui.js';
import { get, id } from './api.js';

/** A scene is weak when a frame of it goes under this: where loss may be seen. 95 is the aim for a whole encode, and good ones go under it all the time. */
export const WEAK = 90;
export const weakOf = async sky => (await get(`/sky/${id(sky)}/worst?n=5000`)).filter(m => m.t != null && m.vmaf < WEAK).sort((a, b) => a.t - b.t);

/** VMAF of the weakest frame between two moments, or null. `raw` is the sky's file as 16-bit words. */
export function low(raw, fps, a, b) {
  const n = raw.length >> 1, from = Math.floor(a * fps); let worst = 65535;
  for (let i = from; i < Math.min(n, Math.max(from + 1, b * fps)); i++) worst = Math.min(worst, raw[i * 2]);
  return worst === 65535 ? null : worst / 600;
}
/** Draws it on a canvas, as in the sky: a point per frame, that hangs lower the more it loses. The upper half is 100 to WEAK, where almost every frame is; the lower one, WEAK to FLOOR. {bins: the weakest of each column, at: how far down a VMAF is}, in screen pixels. */
const FLOOR = 70;
export function ribbon(c, raw, fps, D, weak = [], axis = 0) {
  const d = devicePixelRatio, W = c.width = Math.round(c.clientWidth * d), H = c.height = Math.round(c.clientHeight * d), g = c.getContext('2d'); if (!raw) return null;
  const big = c.clientWidth > 500, n = raw.length >> 1, X = i => i / fps / D * W, at = v => (4 * d + (v >= WEAK ? Math.max(0, 100 - v) / (100 - WEAK) : 1 + Math.min(1, (WEAK - v) / (WEAK - FLOOR))) / 2 * (H - (axis + 9) * d)), dot = (x, y, r) => { g.beginPath(); g.arc(x, y, r * d, 0, 7); g.fill(); };
  if (axis) { g.fillStyle = '#7388c855'; for (const v of [95, WEAK, 80]) { g.globalAlpha = v === WEAK ? 1 : .6; g.fillRect(0, Math.round(at(v)), W, 1); } g.globalAlpha = 1; }
  // the points of a whole film would cover each other: of the good ones, as many as can be told apart
  const every = Math.max(1, Math.round(n / (W / d * (big ? 14 : 9))));
  for (let i = 0; i < n; i++) { const q = raw[i * 2]; if (q === 65535) continue; const v = q / 600; if (v >= WEAK && i % every) continue; g.globalAlpha = v < 95 ? .85 : .5; g.fillStyle = heat(v); g.fillRect(X(i) - .6 * d, at(v) - .6 * d, 1.3 * d, 1.3 * d); }
  for (const m of weak) { const x = m.t / D * W, y = at(m.vmaf), k = g.createLinearGradient(0, 0, 0, y); g.globalAlpha = 1; k.addColorStop(0, '#0000'); k.addColorStop(1, heat(m.vmaf)); g.fillStyle = k; g.fillRect(x - .75 * d, 0, 1.5 * d, y); g.fillStyle = heat(m.vmaf); g.globalAlpha = .22; dot(x, y, big ? 7 : 4.5); g.globalAlpha = 1; dot(x, y, big ? 3 : 2.2); }
  if (axis) { const step = [60, 120, 300, 600, 900, 1800].find(k => k / D * W > 70 * d) ?? 3600; g.fillStyle = '#a3afd0'; g.font = `${12 * d}px "Segoe UI",sans-serif`; g.textAlign = 'center'; for (let t = step; t < D - step * .4; t += step) { const x = t / D * W; g.globalAlpha = .5; g.fillRect(x, H - 16 * d, d, 4 * d); g.globalAlpha = 1; g.fillText(clock(t), x, H - 2 * d); } }
  return { bins: Array.from({ length: W }, (_, x) => low(raw, fps, x / W * D, (x + 1) / W * D)), at: v => at(v) / d };
}
/** The weak moment under a pointer, that is easier to hit than its width. */
export const near = (weak, D, w, x) => weak?.filter(m => Math.abs(m.t / D * w - x) < 7).sort((a, b) => Math.abs(a.t / D * w - x) - Math.abs(b.t / D * w - x))[0];
export const words16 = raw => new Uint16Array(raw.buffer, raw.byteOffset, raw.length >> 1);
