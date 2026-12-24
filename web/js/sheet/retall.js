// Retall: six moments of the source with the crops that the analysis found drawn on them, to pick one with a click.
import { h, num, clock, dialog, state, words } from '../ui.js';

const V = '/api/v1', AT = [.1, .25, .4, .55, .7, .85];                     // where analyze.py looks, as in server/look.py
const parse = c => { const m = /^(\d+):(\d+):(\d+):(\d+)$/.exec(c.trim()); return m && { w: +m[1], h: +m[2], x: +m[3], y: +m[4] }; };
const holds = (a, b) => a.x <= b.x && a.y <= b.y && a.x + a.w >= b.x + b.w && a.y + a.h >= b.y + b.h;

/** Every crop worth choosing from: those of the report, the one that holds them all, and none.
    `at` = moments where it was found, `cuts` = where it would take picture away, and `off` = how much at most, `bars` = where it would leave black. */
export function boxes(text, W, H) {
  const found = [...(/^== Crop per point: \{(.*)\}/m.exec(text)?.[1] ?? '').matchAll(/'([\d:]+)': (\d+)/g)].map(m => ({ crop: m[1], at: +m[2], ...parse(m[1]) }));
  if (!found.length) return [];
  const x = Math.min(...found.map(b => b.x)), y = Math.min(...found.map(b => b.y)), w = Math.max(...found.map(b => b.x + b.w)) - x, high = Math.max(...found.map(b => b.y + b.h)) - y;
  const every = `${w}:${high}:${x}:${y}`, none = `${W}:${H}:0:0`, list = found.sort((a, b) => b.at - a.at || b.w * b.h - a.w * a.h);
  for (const crop of [every, none]) if (!list.some(b => b.crop === crop)) list.push({ crop, at: 0, ...parse(crop) });
  const sum = f => found.reduce((n, b) => n + (f(b) ? b.at : 0), 0), total = sum(() => true);
  return list.map(b => ({ ...b, total, every: b.crop === every && found.filter(f => f.at).length > 1, none: b.crop === none, cuts: sum(f => !holds(b, f)), off: { 'a dalt': b.y - y, 'a baix': y + high - b.y - b.h, 'a l’esquerra': b.x - x, 'a la dreta': x + w - b.x - b.w }, bars: sum(f => f.crop !== b.crop && holds(b, f)) }));
}

const points = n => n === 1 ? '1 moment' : `${num(n)} moments`, gone = b => words(Object.entries(b.off).filter(([, n]) => n > 0).map(([side, n]) => `${num(n)} px ${side}`));
/** What a crop does, in words, as far as the analysis can tell. */
export function effect(b) {
  return [b.at ? b.at === b.total ? `Trobat a tots ${points(b.total)}.` : `Trobat a ${num(b.at)} de ${points(b.total)}.` : null, b.cuts ? `Talla imatge a ${points(b.cuts)}: fins a ${gone(b)}.` : 'No talla imatge enlloc.', b.bars ? `Deixa vores negres a ${points(b.bars)}.` : null].filter(Boolean).join(' ');
}

/** Whether there is picture outside a crop: a line, across or down, lighter than what the analysis takes for black (24 of 255, that is 9 on a screen).
    `data`: RGBA of the whole picture at w x h; the crop, in shares of it. The two lines beside its edge do not count: they mix both sides. */
export function lost(data, w, h, c) {
  const x0 = Math.round(c.x * w), x1 = Math.round((c.x + c.w) * w), y0 = Math.round(c.y * h), y1 = Math.round((c.y + c.h) * h);
  const mean = (n, at) => { let s = 0; for (let k = 0; k < n; k++) { const i = at(k) * 4; s += .2126 * data[i] + .7152 * data[i + 1] + .0722 * data[i + 2]; } return s / n; };
  for (let y = 0; y < h; y++) if ((y < y0 - 2 || y >= y1 + 2) && mean(w, k => y * w + k) > 10) return true;
  for (let x = 0; x < w; x++) if ((x < x0 - 2 || x >= x1 + 2) && mean(h, k => k * w + x) > 10) return true;
  return false;
}

/** url: of the pictures, all but which one. meta: the probe of the source. `input` holds the crop, also when it is typed. */
export function retall(url, meta, list, input, onpick) {
  const { width: W, height: H } = meta, pc = (v, of) => `${v / of * 100}%`, place = b => ({ left: pc(b.x, W), top: pc(b.y, H), width: pc(b.w, W), height: pc(b.h, H) });
  const drawn = new Set(), all = s => [...drawn].flatMap(el => [...el.querySelectorAll(s)]); let hover = null;       // the page, and the window with one picture
  const draw = () => {
    const now = input.value.trim(), typed = parse(now), on = hover ?? (typed && typed.x + typed.w <= W && typed.y + typed.h <= H ? typed : null);
    for (const r of all('.choice input')) r.checked = r.value === now;
    for (const l of all('.lines')) l.replaceChildren(on ? h('b', { style: place(on) }) : '', ...list.filter(b => b.at && (!on || b.crop !== `${on.w}:${on.h}:${on.x}:${on.y}`)).map(b => h('i', { style: place(b) })));
    const share = on && { x: on.x / W, y: on.y / H, w: on.w / W, h: on.h / H };
    for (const el of all('.with-loss')) el.replaceChildren(share && el.shot.data && lost(el.shot.data, 320, 180, share) ? state('warn', 'S’hi perd imatge') : '');
  };
  const radios = name => h('div', { role: 'radiogroup', 'aria-label': 'Retall' }, list.map(b => { const point = on => () => { hover = on ? b : null; draw(); };
    return h('label.choice', { onpointerenter: point(true), onpointerleave: point(false) }, h('input', { type: 'radio', name, value: b.crop, onchange: () => { input.value = b.crop; draw(); onpick(); } }),
      h('span', `${b.none ? 'Sense retall' : `${b.w}×${b.h}`}${b.every ? ', els inclou tots' : ''}`, h('small', effect(b)))); }));
  const when = n => clock(meta.duration * AT[n]), shot = (n, next) => { const src = `${V}${url}&n=${n}`, el = h('span.shot', { style: { 'aspect-ratio': `${W} / ${H}` } }, h('img', { src: next ? null : src, alt: '', onload: e => { const c = Object.assign(document.createElement('canvas'), { width: 320, height: 180 }).getContext('2d'); c.drawImage(e.target, 0, 0, 320, 180); el.data = c.getImageData(0, 0, 320, 180).data; draw(); next?.(); }, onerror: () => { el.replaceChildren(h('span.small', 'No s’ha pogut llegir aquesta imatge.')); next?.(); } }), h('span.lines', { 'aria-hidden': 'true' })); el.load = () => { el.querySelector('img').src = src; }; return el; };
  const loss = el => Object.assign(h('span.with-loss.small'), { shot: el });
  /** One picture as big as it goes, where an edge can be judged, and the same choice beside it. */
  const big = n => {
    const hold = h('div'), where = h('span', { role: 'status', class: 'at' }), go = k => { n = (n + k + AT.length) % AT.length; const el = shot(n); hold.replaceChildren(el); where.replaceChildren(`Al voltant de ${when(n)}, ${n + 1} de ${AT.length}`, loss(el)); draw(); };
    const turn = e => { const k = { ArrowLeft: -1, ArrowRight: 1 }[e.key]; if (k && e.target.type !== 'radio') { e.preventDefault(); go(k); } };
    const body = h('div.closer', { onkeydown: turn }, hold, h('div.actions', h('button.btn', { type: 'button', onclick: () => go(-1) }, 'Anterior'), h('button.btn', { type: 'button', onclick: () => go(1) }, 'Següent'), where), radios('crop-big'));
    drawn.add(body); const box = dialog('Retall sobre la font', h('button.btn.shut', { type: 'button', onkeydown: turn, onclick: () => box.close() }, 'Tanca'), body);
    box.addEventListener('close', () => { drawn.delete(body); hover = null; draw(); }, { once: true }); go(0);
  };
  const show = () => {
    const shots = AT.map((_, n) => shot(n, () => shots[n + 1]?.load()));       // one after another: each one of a 4K source takes a few seconds, and the page asks for other things too
    const el = h('div.see', h('p.muted.small', `Les línies discontínues són els retalls que ha trobat l’anàlisi. La contínua groga, el triat, i el que queda fora es perd. Clica una imatge per veure-la gran.${meta.hdr ? ' La font és HDR, passada a color normal: les vores fosques s’hi poden veure diferents.' : ''}`), radios('crop'),
      h('div.glances', AT.map((_, n) => h('button.glance', { type: 'button', onclick: () => big(n) }, shots[n], h('span.sr', 'La font al voltant de '), h('span.small.muted', when(n)), loss(shots[n]), h('span.sr', '. Mira-la gran')))),
      h('p.muted.small', 'En una escena fosca l’anàlisi pot prendre una ombra per una vora. I si la pel·lícula canvia de format a mig camí, pot no sortir en cap d’aquestes sis. Els recomptes miren 20 segons a partir de cada imatge i hi compten el retall més gran: si el format canvia just llavors, no quadren amb el que hi veus.'));
    drawn.add(el); draw(); shots[0].load(); return el;
  };
  return { show, draw, first: () => all('.choice input')[0] };
}
