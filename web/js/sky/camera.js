// Orbit camera over the galactic plane, with eased flights and a shifted centre so the sheet never covers the subject.
import { ease } from './layout.js';
const TAN = Math.tan(17 * Math.PI / 180);          // half of a 34 degree vertical field of view
const sub = (a, b) => [a[0] - b[0], a[1] - b[1], a[2] - b[2]];
const cross = (a, b) => [a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0]];
const dot = (a, b) => a[0] * b[0] + a[1] * b[1] + a[2] * b[2];
const norm = a => { const l = Math.hypot(...a) || 1; return a.map(v => v / l); };

export class Camera {
  constructor() { this.at = [0, 0, 0]; this.dist = 160; this.yaw = 0; this.pitch = 0.9; this.w = this.h = 1; this.insetR = this.insetB = this.insetL = this.insetT = 0; this.fly = null; }
  get pose() { return { at: [...this.at], dist: this.dist, yaw: this.yaw, pitch: this.pitch }; }

  basis() {
    const cp = Math.cos(this.pitch), dir = [Math.sin(this.yaw) * cp, Math.sin(this.pitch), Math.cos(this.yaw) * cp];
    const eye = this.at.map((v, i) => v + dir[i] * this.dist), fwd = dir.map(v => -v);
    const right = norm(cross(fwd, Math.abs(cp) < 1e-3 ? [-Math.sin(this.yaw), 0, -Math.cos(this.yaw)] : [0, 1, 0]));
    return { eye, fwd, right, up: cross(right, fwd) };
  }
  /** clip x = 2 * offset: moves the centre of projection to the middle of the area the sheet leaves free */
  shift() { return [(this.insetL - this.insetR) / this.w, (this.insetB - this.insetT) / this.h]; }

  matrix() {                                        // column major view-projection
    const { eye, fwd, right, up } = this.basis(), asp = this.w / this.h, [sx, sy] = this.shift();
    const n = Math.max(0.05, this.dist * 0.01), f = this.dist + 2000, a = 1 / (TAN * asp), b = 1 / TAN, c = (f + n) / (f - n), d = -2 * f * n / (f - n);
    const row = (v, t) => [...v, t], R = row(right, -dot(right, eye)), U = row(up, -dot(up, eye)), F = row(fwd, -dot(fwd, eye));
    const m = new Float32Array(16);
    for (let i = 0; i < 4; i++) {
      m[i * 4] = a * R[i] + sx * F[i]; m[i * 4 + 1] = b * U[i] + sy * F[i];
      m[i * 4 + 2] = c * F[i] + (i === 3 ? d : 0); m[i * 4 + 3] = F[i];
    }
    return m;
  }
  project(p, m = this.matrix()) {
    const w = m[3] * p[0] + m[7] * p[1] + m[11] * p[2] + m[15];
    if (w <= 0) return null;
    return [((m[0] * p[0] + m[4] * p[1] + m[8] * p[2] + m[12]) / w * .5 + .5) * this.w, (.5 - (m[1] * p[0] + m[5] * p[1] + m[9] * p[2] + m[13]) / w * .5) * this.h, w];
  }
  ray(x, y) {
    const { eye, fwd, right, up } = this.basis(), [sx, sy] = this.shift();
    const nx = (x / this.w * 2 - 1 - sx) * TAN * this.w / this.h, ny = (1 - y / this.h * 2 - sy) * TAN;
    return { eye, dir: norm(fwd.map((v, i) => v + right[i] * nx + up[i] * ny)) };
  }
  /** Where the pointer meets the plane y = level (cel) or z = 0 (carta). */
  hit(x, y, carta, level = 0) {
    const { eye, dir } = this.ray(x, y), k = carta ? 2 : 1;
    if (Math.abs(dir[k]) < 1e-5) return null;
    const t = (level - eye[k]) / dir[k];
    return t > 0 ? eye.map((v, i) => v + dir[i] * t) : null;
  }
  pxPerUnit() { return this.h / (2 * TAN); }       // at distance 1

  /** Distance that fits a box of w x h world units in the free area. */
  fit(w, h, pad = 1.12) {
    const fw = Math.max(80, this.w - this.insetR - this.insetL), fh = Math.max(80, this.h - this.insetB - this.insetT);
    return Math.max(w * pad * this.h / fw, h * pad * this.h / fh) / (2 * TAN);
  }
  /** Pose that frames a set of points for a given angle, whatever the perspective does to them. */
  frame(points, yaw, pitch, pad = 1.08) {
    const keep = this.pose, fw = this.w - this.insetR - this.insetL, fh = this.h - this.insetB - this.insetT;
    Object.assign(this, { at: [0, 1, 2].map(i => (Math.min(...points.map(p => p[i])) + Math.max(...points.map(p => p[i]))) / 2), yaw, pitch, dist: 400 });
    for (let i = 0; i < 12; i++) {
      const q = points.map(p => this.project(p)).filter(Boolean), xs = q.map(p => p[0]), ys = q.map(p => p[1]);
      const x0 = Math.min(...xs), x1 = Math.max(...xs), y0 = Math.min(...ys), y1 = Math.max(...ys);
      const a = this.hit((x0 + x1) / 2, (y0 + y1) / 2), c = this.hit(this.insetL + fw / 2, this.insetT + fh / 2);
      if (a && c) { this.at[0] += a[0] - c[0]; this.at[2] += a[2] - c[2]; }
      this.dist *= Math.max((x1 - x0) / fw, (y1 - y0) / fh) * pad;
    }
    const out = this.pose; Object.assign(this, keep); return out;
  }
  to(pose, ms) {
    let dy = (pose.yaw - this.yaw) % (Math.PI * 2);
    if (Math.abs(dy) > Math.PI) dy -= Math.sign(dy) * Math.PI * 2;
    this.fly = { a: this.pose, b: { ...pose, yaw: this.yaw + dy }, t0: performance.now(), ms };
    if (!ms) this.step(Infinity);
  }
  step(now) {
    if (!this.fly) return false;
    const { a, b, t0, ms } = this.fly, k = ms && now !== Infinity ? ease((now - t0) / ms) : 1, mix = (p, q) => p + (q - p) * k;
    const far = Math.hypot(...sub(a.at, b.at)), hump = 1 + Math.sin(Math.PI * k) * Math.min(.9, far / (a.dist + b.dist));
    this.at = a.at.map((v, i) => mix(v, b.at[i])); this.dist = Math.exp(mix(Math.log(a.dist), Math.log(b.dist))) * hump;
    this.yaw = mix(a.yaw, b.yaw); this.pitch = mix(a.pitch, b.pitch);
    if (k >= 1) { Object.assign(this, { ...b, at: [...b.at] }); this.fly = null; }
    return true;
  }
}
