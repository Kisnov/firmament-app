// Crops viewer. crops.py writes one PNG per frame: source | encode | difference x48, side by side. pair.py: source | one CRF | another CRF.
import { h, num, pct, clock, state } from '../ui.js';

const MODES = [['curtain', 'Cortina'], ['side', 'Costat a costat'], ['flip', 'Alterna'], ['diff', 'Diferència']];
const NAME = ['Font', 'Encode', 'Diferència ×48'];
const ALONE = { font: [0], a: [1], b: [2], side: [1, 2] };            // of two CRFs: the panels of each way to look
const dpr = () => devicePixelRatio || 1;
const part = m => pct(m / 1023, 2);                                  // of the whole range of a pixel
let mode = 'curtain';

/** The pictures that have to be seen with each of two CRFs before a yes: the four where that one differs most. */
export const worst = (items, k) => items.map((it, i) => [it.each?.[k] ?? it.m, i]).sort((a, b) => b[0] - a[0] || a[1] - b[1]).slice(0, 4).map(x => x[1]);

export class Crops {
  constructor(el, app) {
    this.el = el; this.app = app; this.z = 1; this.x = this.y = 0; this.cut = .5; this.flip = 0;
    new ResizeObserver(() => !el.hidden && this.fit()).observe(el); this.room = new ResizeObserver(() => this.w && this.place());
  }
  close() { this.el.hidden = true; this.el.replaceChildren(); this.set = this.shown = null; }

  /** job: what a yes means here, {label, done, no, yes()} or null when there is nothing left to confirm. Of two CRFs, {two: [{crf, size, ok, label, yes()}]}. */
  show(title, set, n, go, job) {
    this.items = set.items; this.n = Math.max(0, Math.min(n, set.items.length - 1)); this.go = go; this.job = job;
    const id = title.id + set.dir + set.ranking, url = this.items[this.n].url; if (this.set !== id) { this.set = id; this.viewed = new Set(); this.sides = [new Set(), new Set()]; this.two = job?.two; this.w = null; this.moved = false; this.shell(title, set); }
    const fresh = this.el.hidden; this.el.hidden = false; if (fresh || !this.ways().some(([k]) => k === mode)) { mode = this.ways()[0][0]; this.cut = .5; } if (fresh || this.shown !== url) { this.shown = url; this.item(); } else this.gate(); if (fresh) this.view.focus({ preventScroll: true });
  }
  /** [key, name] of each way to look, in the order of the keys 1 to 4. */
  ways() { return this.two ? [['a', `CRF ${this.two[0].crf}`], ['b', `CRF ${this.two[1].crf}`], ['font', 'Font'], ['side', 'Costat a costat']] : MODES; }
  names() { return this.two ? ['Font', ...this.two.map(x => `CRF ${x.crf}`)] : NAME; }
  shell(title, set) {
    const crf = /crf(\d+(?:\.\d+)?)/.exec(set.ranking)?.[1], ep = /episodes\/([^/]+)/.exec(set.dir)?.[1], top = Math.max(...this.items.map(i => i.m));
    this.modes = h('div.seg', { role: 'group', 'aria-label': 'Manera de comparar' }, this.ways().map(([k, t], i) => h('button', { 'data-m': k, title: `Tecla ${i + 1}`, onclick: () => mode === 'flip' && k === 'flip' ? this.swap() : this.setMode(k) }, t)));
    this.zooms = h('div.seg', { role: 'group', 'aria-label': 'Ampliació' }, [[1, '100 %'], [2, '200 %'], [0, 'Encaixa']].map(([k, t]) => h('button', { 'data-z': k, onclick: () => k ? this.zoomTo(k / dpr()) : this.fit(true) }, t)));
    this.view = h('div.view', { tabindex: 0, role: 'group', 'aria-label': 'Comparació. Fletxes per canviar de crop, més i menys per ampliar, Maj i fletxes per moure la imatge ampliada.' });
    this.info = h('p', { 'aria-live': 'polite' }); this.zoomText = h('p.muted.small'); this.link = h('p.small'); this.now = h('span.zoomed'); this.ep = ep; this.room.disconnect(); this.room.observe(this.view);
    this.strip = h('div.strip', this.items.map((it, i) => h('button', { onclick: () => this.go(i), 'aria-label': `Crop ${i + 1}, diferència ${part(it.m)}${it.level === 'dark' ? ', fosc' : ''}` }, h('div', { style: { 'background-image': `url("${it.url}")`, 'background-position': '50% 50%' } }), h('i', { style: { width: it.m / top * 100 + '%' } }), h('span', h('b', i + 1), it.level === 'dark' ? h('em', 'fosc') : null, part(it.m)))));
    this.end = h('div.end'); this.hint = h('p.hint', { hidden: true }, this.two ? `Espai o clic: canvia entre CRF ${this.two[0].crf} i CRF ${this.two[1].crf}` : 'Espai o clic: canvia entre font i encode');
    const arrow = (d, t, path) => h('button.arrow.' + (d < 0 ? 'prev' : 'next'), { 'aria-label': t, title: t, onclick: () => this.turn(d) }, h('svg', { viewBox: '0 0 16 16', 'aria-hidden': 'true' }, h('path', { d: path, fill: 'none', stroke: 'currentColor', 'stroke-width': 2, 'stroke-linecap': 'round', 'stroke-linejoin': 'round' })));
    this.arrows = [arrow(-1, 'Crop anterior', 'M10 3L5 8l5 5'), arrow(1, 'Crop següent', 'M6 3l5 5-5 5')];
    this.el.replaceChildren(
      h('header', h('h2', title.name, h('small', this.two ? this.two.map(x => `CRF ${x.crf}${x.size ? `, ${x.size}` : ''}`).join(' · ') : ep ? `${ep}, encode sencer` : crf ? `Mostres amb CRF ${crf.replace('.', ',')}` : 'Encode sencer')), this.modes, h('div.zoom', this.now, this.zooms), h('button.btn', { 'aria-label': 'Com es comparen', title: 'Com es comparen (?)', onclick: () => this.app.help() }, '?'), h('button.btn', { onclick: () => this.app.up() }, 'Tanca')),
      h('div.frame', this.view, this.arrows, this.hint), h('footer', h('div.about', this.info, this.link, this.zoomText), h('div.reel', this.strip), this.end));
    this.strip.onscroll = () => this.edges(); this.strip.addEventListener('wheel', e => { if (!e.deltaX && !e.shiftKey) { e.preventDefault(); this.strip.scrollLeft += e.deltaY; } }, { passive: false });
    this.bind(); this.gate();
  }
  swap() { if (this.two) return this.setMode(mode === 'a' ? 'b' : 'a'); this.flip ^= 1; this.build(); }
  /** The strip fades on the side where there is more to see. */
  edges() { const s = this.strip, r = s.parentNode; r.classList.toggle('less', s.scrollLeft > 4); r.classList.toggle('more', s.scrollLeft + s.clientWidth < s.scrollWidth - 4); }
  turn(d) { const n = this.n + d; if (n >= 0 && n < this.items.length) this.go(n); }
  item() {
    const it = this.items[this.n]; this.flip = 0;
    const href = it.minute != null && this.app.watch(this.ep, it.minute * 60);
    this.info.replaceChildren(h('b', { title: 'Comencen pel que difereix més' }, `Crop ${this.n + 1} de ${this.items.length}`), h('span', `${it.each && this.two ? `Diferència amb la font: ${this.two.map((x, i) => `${part(it.each[i])} amb CRF ${x.crf}`).join(' i ')}` : `Diferència mitjana: ${part(it.m)}`}${it.level === 'dark' ? ', zona fosca' : ''}`));
    this.link.replaceChildren(...(it.minute == null ? [] : [Number.isInteger(it.minute) ? `Minut ${it.minute}. ` : `Moment ${clock(it.minute * 60)}. `, href ? h('a.quiet', { href }, 'Mira’l en moviment') : ''].filter(Boolean)));
    [...this.strip.children].forEach((b, i) => { b.setAttribute('aria-current', String(i === this.n)); if (i === this.n) { const s = this.strip, x = b.offsetLeft - s.firstChild.offsetLeft; s.scrollLeft = Math.min(x, Math.max(s.scrollLeft, x + b.offsetWidth - s.clientWidth)); } });      // not scrollIntoView: it would move the page too
    const img = new Image(), want = it.url; img.src = want;
    img.onload = () => { if (this.items[this.n].url !== want) return; const first = this.w !== img.naturalWidth / 3; this.w = img.naturalWidth / 3; this.h = img.naturalHeight; this.src = want; this.viewed.add(this.n); this.build(); this.gate(); if (first || !this.moved) this.whole(); };
    img.onerror = () => this.view.replaceChildren(h('p', { style: { padding: '24px' } }, 'No s’ha pogut obrir aquest crop. Potser la carpeta s’ha reciclat.'));
    const nx = this.items[this.n + 1]; if (nx) new Image().src = nx.url;
    this.arrows[0].hidden = !this.n; this.arrows[1].hidden = this.n === this.items.length - 1; this.edges();
  }
  /** Looking is the gate, so it counts pictures really shown: the four that differ most. */
  gate() {
    if (this.job?.two) return this.gateTwo();
    const had = [...this.end.querySelectorAll('button')].indexOf(document.activeElement), once = f => async () => { if (this.busy) return; this.busy = true; try { await f(); } finally { this.busy = false; } };      // a second click must not answer twice
    const need = Math.min(4, this.items.length), left = Array.from({ length: need }, (_, i) => i).filter(i => !this.viewed.has(i)), j = this.job;
    [...this.strip.children].forEach((b, i) => { b.classList.toggle('viewed', this.viewed.has(i)); b.classList.toggle('need', !!j?.yes && i < need && !this.viewed.has(i)); });
    this.end.replaceChildren(...(!j ? [h('p.small', state('ok', 'Ja els vas donar per bons.'))] : j.note ? [h('p.small', j.no ? state('ok', j.note) : j.note), j.no ? h('button.btn', { onclick: once(j.no) }, 'Ara hi veig pèrdua') : null].filter(Boolean) : [
      h('div.answers', h('button.btn' + (left.length ? '' : '.main'), { disabled: left.length > 0, onclick: once(j.yes) }, j.label), j.lost ? h('p.small.state-lost', 'Hi vas veure pèrdua.') : h('button.btn', { onclick: once(j.no) }, 'Hi veig pèrdua')),
      h('p.muted.small', left.length ? `Mira primer els marcats: ${num(need - left.length)} de ${num(need)} vistos.` : 'Ja has vist els que més difereixen.')]));
    if (had >= 0) { const b = this.end.querySelectorAll('button')[had]; (b && !b.disabled ? b : this.view).focus({ preventScroll: true }); }
  }
  /** One yes for each CRF, and each one waits for its own pictures: what was seen of one says nothing of the other. */
  gateTwo() {
    const need = Math.min(4, this.items.length), had = [...this.end.querySelectorAll('button')].indexOf(document.activeElement), left = this.sides.map((s, k) => worst(this.items, k).filter(i => !s.has(i))), two = this.job.two, open = two.some(x => x.yes), on = { a: 0, b: 1 }[mode];
    const once = f => async () => { if (this.busy) return; this.busy = true; try { await f(); } finally { this.busy = false; } };
    [...this.strip.children].forEach((b, i) => { const both = this.sides.every(s => s.has(i)); b.classList.toggle('viewed', both); b.classList.toggle('need', open && left.some((l, k) => two[k].yes && l.includes(i))); });
    this.end.replaceChildren(h('div.answers', two.map((x, i) => x.ok ? h('p.small', state('ok', `CRF ${x.crf} aprovat`)) : x.yes ? h('button.btn' + (!left[i].length && on === i ? '.main' : ''), { disabled: left[i].length > 0, onclick: once(x.yes) }, x.label) : null)),
      h('p.muted.small', !open ? this.job.note ?? 'La tria del CRF ja està feta.' : two.some((x, i) => x.yes && left[i].length) ? `Mira els marcats amb cada CRF. Vistos: ${two.map((x, i) => x.yes && `CRF ${x.crf}, ${num(need - left[i].length)} de ${num(need)}`).filter(Boolean).join('; ')}.` : 'Ja has vist els que més difereixen.'));
    if (had >= 0) { const b = this.end.querySelectorAll('button')[had]; (b && !b.disabled ? b : this.view).focus({ preventScroll: true }); }
  }
  setMode(m) {                                        // same spot of the picture, same zoom: only the way to compare changes
    const [W, H] = this.area(), u = (W / 2 - this.x) / this.z, v = (H / 2 - this.y) / this.z; mode = m; const [w2, h2] = this.area(); this.x = w2 / 2 - u * this.z; this.y = h2 / 2 - v * this.z; this.build();
  }
  panels() { return this.two ? ALONE[mode] : mode === 'side' ? [0, 1] : mode === 'diff' ? [2] : mode === 'flip' ? [this.flip] : [0, 1]; }
  build() {
    if (!this.src) return;
    if (this.two && this.src === this.items[this.n].url) { for (const k of this.panels()) if (k) this.sides[k - 1].add(this.n); this.gate(); }      // seen with this CRF, and only with it
    if (this.two) {                                    // the numbers of the strip are of the CRF on screen; beside each other or with the source, the highest
      const k = { a: 0, b: 1 }[mode], of = it => it.each?.[k] ?? it.m, top = Math.max(...this.items.map(it => it.m));
      [...this.strip.children].forEach((b, i) => { const v = of(this.items[i]); b.querySelector('i').style.width = v / top * 100 + '%'; b.querySelector('span').lastChild.textContent = part(v); b.setAttribute('aria-label', `Crop ${i + 1}, diferència ${part(v)}${k == null ? '' : ` amb CRF ${this.two[k].crf}`}${this.items[i].level === 'dark' ? ', fosc' : ''}`); });
    }
    const names = this.names();
    for (const b of this.modes.children) b.setAttribute('aria-pressed', String(b.dataset.m === mode));
    this.panes = this.panels().map((k, i) => {
      const img = h('img', { src: this.src, alt: names[k], draggable: false }), box = h('div', { style: { position: 'absolute', overflow: 'hidden' } }, img);
      return { k, img, box, el: h('div.pane' + (i ? '.b' : ''), box, h('span', names[k])) };
    });
    this.curtain = mode === 'curtain' ? h('div.curtain', { role: 'slider', tabindex: 0, 'aria-label': 'Cortina entre font i encode', 'aria-valuemin': 0, 'aria-valuemax': 100 }) : null;
    this.view.replaceChildren(...this.panes.map(p => p.el), ...(this.curtain ? [this.curtain] : [])); this.hint.hidden = this.two ? mode === 'side' : mode !== 'flip';
    this.place();
  }
  area() { const w = this.view.clientWidth, hh = this.view.clientHeight; return mode === 'side' ? (w > hh ? [w / 2, hh] : [w, hh / 2]) : [w, hh]; }
  centre(z) { const [W, H] = this.area(); this.z = z; this.x = (W - this.w * z) / 2; this.y = (H - this.h * z) / 2; }
  /** Opens at whole screen pixels per picture pixel: anything between invents or hides grain. */
  whole() { const [W, H] = this.area(); this.centre(Math.max(1, Math.min(2, Math.floor(Math.min(W / this.w, H / this.h) * dpr()))) / dpr()); this.moved = this.fitted = false; this.place(); }
  fit(reset) { if (!this.w) return; if (!reset) return this.moved ? this.place() : this.whole(); const [W, H] = this.area(); this.centre(Math.min(W / this.w, H / this.h)); this.moved = this.fitted = true; this.place(); }
  zoomTo(z, cx, cy) {
    const [W, H] = this.area(); cx ??= W / 2; cy ??= H / 2; z = Math.min(16, Math.max(.2, z));
    this.x = cx - (cx - this.x) * z / this.z; this.y = cy - (cy - this.y) * z / this.z; this.z = z; this.moved = true; this.fitted = false; this.place();
  }
  /** What is seen of the picture in one pane: left, top, right, bottom. */
  seen() { const [W, H] = this.area(); return [Math.max(0, this.x), Math.max(0, this.y), Math.min(W, this.x + this.w * this.z), Math.min(H, this.y + this.h * this.z)]; }
  inside() { const [W, H] = this.area(); return this.x >= -1 && this.y >= -1 && this.x + this.w * this.z <= W + 1 && this.y + this.h * this.z <= H + 1; }
  cutAt(clientX) { const [l, , r] = this.seen(); this.cut = Math.min(1, Math.max(0, (clientX - this.view.getBoundingClientRect().left - l) / (r - l || 1))); this.place(); }
  place() {
    if (!this.panes) return; const [W, H] = this.area(), VW = this.view.clientWidth, tall = mode === 'side' && VW <= this.view.clientHeight, [l, t, r, b] = this.seen(), bar = l + this.cut * (r - l);
    this.panes.forEach((p, i) => {
      Object.assign(p.el.style, mode === 'side' ? { left: tall ? 0 : i * W + 'px', top: tall ? i * H + 'px' : 0, width: W + 'px', height: H + 'px', right: 'auto', bottom: 'auto' } : { clipPath: mode === 'curtain' && i ? `inset(0 0 0 ${bar}px)` : '' });
      Object.assign(p.el.lastChild.style, { top: (t >= 40 ? t - 34 : t + 8) + 'px', ...(mode === 'curtain' && i ? { left: 'auto', right: W - r + (t >= 40 ? 0 : 8) + 'px' } : { left: l + (t >= 40 ? 0 : 8) + 'px', right: 'auto' }) });      // over the picture's corner, outside it when there is room
      Object.assign(p.box.style, { left: this.x + 'px', top: this.y + 'px', width: this.w * this.z + 'px', height: this.h * this.z + 'px' });
      Object.assign(p.img.style, { left: -p.k * this.w * this.z + 'px', width: this.w * 3 * this.z + 'px', imageRendering: this.z * dpr() >= 2 || Number.isInteger(this.z * dpr()) ? 'pixelated' : 'auto' });
    });
    if (this.curtain) { Object.assign(this.curtain.style, { left: bar + 'px', top: t + 'px', height: Math.max(0, b - t) + 'px' }); this.curtain.classList.toggle('low', H - b >= 44); this.curtain.setAttribute('aria-valuenow', Math.round(this.cut * 100)); }
    const px = this.z * dpr(); const how = this.inside() ? mode === 'curtain' ? 'Arrossega la barra o clica on la vols.' : '' : mode === 'curtain' ? 'Arrossega la imatge per moure-la, i la barra per la rodona groga.' : 'Arrossega la imatge per moure-la.';
    this.zoomText.textContent = [Number.isInteger(px) ? '' : 'Imatge reescalada per la pantalla.', how].filter(Boolean).join(' ');
    for (const b of this.zooms.children) b.setAttribute('aria-pressed', String(+b.dataset.z ? !this.fitted && +b.dataset.z === px : !!this.fitted));
    this.now.textContent = !this.fitted && (px === 1 || px === 2) ? '' : `${num(px * 100)} %`;
    const off = (free, w = 46) => Math.max(12, free - w - 18) + 'px'; this.arrows[0].style.left = off(mode === 'side' ? 0 : l); this.arrows[1].style.right = off(mode === 'side' ? 0 : W - r);      // beside the picture, not at the edge of the window
  }
  bind() {
    const v = this.view, pts = new Map(); let mover = null, moved = 0;
    const at = e => { const r = v.getBoundingClientRect(), [W, H] = this.area(); return [(e.clientX - r.left) % (W || 1), (e.clientY - r.top) % (H || 1)]; };
    v.addEventListener('pointerdown', e => { v.setPointerCapture(e.pointerId); pts.set(e.pointerId, [e.clientX, e.clientY]); moved = pts.size > 1 ? 99 : 0; mover = e.target === this.curtain || (mode === 'curtain' && this.inside()) ? 'cut' : 'pan'; });      // nothing to pan when it all fits: anywhere moves the bar
    v.addEventListener('pointermove', e => {
      const p = pts.get(e.pointerId); if (!p) return; moved += Math.abs(e.clientX - p[0]) + Math.abs(e.clientY - p[1]);
      if (mover === 'cut' && pts.size < 2) return this.cutAt(e.clientX);
      if (pts.size === 2) {
        const o = [...pts].find(([k]) => k !== e.pointerId)[1], d0 = Math.hypot(p[0] - o[0], p[1] - o[1]), d1 = Math.hypot(e.clientX - o[0], e.clientY - o[1]);
        this.zoomTo(this.z * d1 / (d0 || 1), ...at(e));
      } else { this.x += e.clientX - p[0]; this.y += e.clientY - p[1]; this.moved = true; this.place(); }
      pts.set(e.pointerId, [e.clientX, e.clientY]);
    });
    for (const t of ['pointerup', 'pointercancel']) v.addEventListener(t, e => { if (pts.size > 1) mover = 'pan'; if (pts.delete(e.pointerId) && t === 'pointerup' && moved < 4 && !pts.size) { if (mode === 'flip' || this.two && mode !== 'side') this.swap(); else if (mode === 'curtain') this.cutAt(e.clientX); } });
    v.addEventListener('wheel', e => { e.preventDefault(); this.zoomTo(this.z * Math.exp(-e.deltaY * .0016), ...at(e)); }, { passive: false });
    v.addEventListener('dblclick', () => (this.two ? mode === 'side' : mode !== 'flip') && this.fit(true));
  }
  key(e) {
    const pan = e.shiftKey && e.target !== this.curtain && !this.inside() && { ArrowLeft: [80, 0], ArrowRight: [-80, 0], ArrowUp: [0, 80], ArrowDown: [0, -80] }[e.key], step = e.target === this.curtain && (e.key === 'ArrowLeft' ? -.02 : e.key === 'ArrowRight' ? .02 : 0) * (e.shiftKey ? 5 : 1);
    if (step) { this.cut = Math.min(1, Math.max(0, this.cut + step)); this.place(); }
    else if (pan) { this.x += pan[0]; this.y += pan[1]; this.moved = true; this.place(); }
    else if (e.key === '+' || e.key === '-') this.zoomTo(this.z * (e.key === '+' ? 1.25 : .8));
    else if (e.key === 'ArrowRight' || e.key === 'j') this.turn(1);
    else if (e.key === 'ArrowLeft' || e.key === 'k') this.turn(-1);
    else if (e.key >= '1' && e.key <= '4') this.setMode(this.ways()[e.key - 1][0]);
    else if (e.key === ' ' && !e.target.closest?.('.end, button:focus-visible')) mode === 'flip' || this.two ? this.swap() : this.setMode('flip');
    else if (e.key === '0') this.fit(true);
    else return false;
    e.preventDefault(); return true;
  }
}
