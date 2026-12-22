// Talla: take parts out of a finished encode. What stays goes, as it is, into a new file.
import { h, num, clock, dialog, notice } from '../ui.js';
import { get, post, id } from '../api.js';
import { seconds } from './retoc.js';

const SHORT = 12;                                                            // frames of the shortest part, as the server asks
const at = s => `${clock(s)},${Math.floor(s % 1 * 10 + 1e-6)}`;              // with tenths: a cut is not found by the second

export async function talla({ title: t, ep, app }) {
  const q = ep ? `ep=${id(ep.ep)}` : '', key = crypto.randomUUID();
  let film; try { film = await get(`/titles/${id(t.id)}/film?${q}`); } catch (x) { return notice(x.message); }
  const { frames, fps, chapters } = film, last = frames - 1, time = n => at(n / fps);
  let now = 0, open = null, out = [], wait, shown = -1;                      // open: where the part being marked begins. out: [first, last] taken out, in order
  /** What stays: the holes between what is taken out. */
  const kept = () => { const k = []; let a = 0; for (const [x, y] of out) { if (x > a) k.push({ from: a, to: x - 1 }); a = y + 1; } if (a <= last) k.push({ from: a, to: last }); return k; };
  const take = (a, b) => {                                                   // parts that touch are one
    [a, b] = [Math.min(a, b), Math.max(a, b)]; const free = out.filter(([x, y]) => { if (y < a - 1 || x > b + 1) return true; a = Math.min(a, x); b = Math.max(b, y); return false; });
    out = [...free, [a, b]].sort((x, y) => x[0] - y[0]); open = null; draw();
  };

  const img = h('img', { alt: '', width: 960, height: 540 }), slow = h('p.muted.small', { hidden: true }, 'Llegint la imatge.'), pic = h('div.pic', img, slow);
  const look = () => { clearTimeout(wait); if (shown === now) return; wait = setTimeout(async () => {
    const n = now, next = new Image(); slow.hidden = false; next.src = `/api/v1/titles/${id(t.id)}/frame?n=${n}${q && '&' + q}`;
    try { await next.decode(); if (n === now) { img.src = next.src; img.alt = `Imatge a ${time(n)}`; shown = n; slow.hidden = true; } } catch { if (n === now) slow.textContent = 'No s’ha pogut llegir aquesta imatge.'; }
  }, 140); };
  const bar = h('input', { type: 'range', min: 0, max: last, step: 1, value: 0, 'aria-label': 'Moment del vídeo', oninput: () => move(+bar.value) }), marks = h('div.marks', { 'aria-hidden': 'true' });
  const place = h('input', { type: 'text', 'aria-label': 'Ves al minut', autocomplete: 'off', onchange: () => { const s = seconds(place.value); s == null ? place.setAttribute('aria-invalid', 'true') : move(Math.round(s * fps)); }, onkeydown: e => { if (e.key === 'Enter') { e.preventDefault(); place.dispatchEvent(new Event('change')); } } });
  const move = n => { now = Math.max(0, Math.min(last, n)); bar.value = now; bar.setAttribute('aria-valuetext', time(now)); place.value = time(now); place.removeAttribute('aria-invalid'); look(); draw(); };
  const jump = (text, name, d) => h('button.btn', { type: 'button', 'aria-label': name, title: name, onclick: () => move(now + d) }, text), S = Math.round(fps);
  const chap = chapters.length > 1 ? h('select', { 'aria-label': 'Ves a un capítol', onchange: () => { if (chap.value !== '') move(+chap.value); chap.value = ''; } }, h('option', { value: '' }, 'Capítols'), chapters.map((c, i) => h('option', { value: c.frame }, `${clock(c.frame / fps)}  ${c.name || `Capítol ${i + 1}`}`))) : null;

  const mark = h('button.btn', { type: 'button', onclick: () => { if (open == null) { open = now; draw(); } else take(open, now); } }), drop = h('button.quiet', { type: 'button', onclick: () => { open = null; draw(); mark.focus(); } }, 'Deixa-ho');
  const before = h('button.btn', { type: 'button', onclick: () => take(0, now - 1) }, 'Treu tot el d’abans'), after = h('button.btn', { type: 'button', onclick: () => take(now + 1, last) }, 'Treu tot el de després');
  const list = h('ul.list.outs'), sum = h('p', { role: 'status' }), why = h('p.small.why', { role: 'alert' }), go = h('button.btn.main', { type: 'button', onclick: () => send() }, 'Fes el fitxer tallat');
  const draw = () => {
    const pc = n => n / frames * 100 + '%', live = open == null ? [] : [[Math.min(open, now), Math.max(open, now)]], k = kept(), left = k.reduce((s, r) => s + r.to - r.from + 1, 0), tiny = k.find(r => r.to - r.from + 1 < SHORT);
    marks.replaceChildren(...chapters.map(c => h('i.chap', { style: { left: pc(c.frame) } })), ...out.map(([a, b]) => h('i.out', { style: { left: pc(a), width: pc(b - a + 1) } })), ...live.map(([a, b]) => h('i.out.live', { style: { left: pc(a), width: pc(b - a + 1) } })));
    mark.textContent = open == null ? 'Comença a treure des d’aquí' : `Treu des de ${time(open)} fins aquí`; mark.classList.toggle('on', open != null); drop.hidden = open == null; before.hidden = after.hidden = open != null; before.disabled = now === 0; after.disabled = now === last;
    list.replaceChildren(...out.map(([a, b], i) => h('li', h('button.quiet', { type: 'button', title: 'Mira on comença', onclick: () => move(a) }, `De ${time(a)} a ${time(b + 1)}`), h('span.muted.small', `${num((b - a + 1) / fps, 1)} s fora`), h('button.quiet.small', { type: 'button', 'aria-label': `Torna a posar de ${time(a)} a ${time(b + 1)}`, onclick: () => { out.splice(i, 1); draw(); mark.focus(); } }, 'Torna-ho a posar'))));
    sum.textContent = !out.length ? 'Encara no has tret res.' : !left ? 'No en queda res.' : `Quedaran ${at(left / fps)} de ${at(frames / fps)}${k.length > 1 ? `, en ${num(k.length)} parts seguides` : ''}.`;
    why.textContent = open != null ? 'Ves on s’ha d’acabar el tros i prem el botó un altre cop.' : tiny ? `Al voltant de ${time(tiny.from)} en queda menys de mig segon. Treu-ho també o deixa’n més.` : '';
    go.disabled = !out.length || !left || !!tiny || open != null;
  };
  const send = async () => {
    go.disabled = true;
    try { const r = await post(`/titles/${id(t.id)}/trim`, { requestId: key, keep: kept(), ...(ep ? { ep: ep.ep } : {}) }); box.close(); notice('Tall a la cua. Surt com un títol nou.'); await app.refresh(); location.hash = '#/t/' + id(r.id); }
    catch (x) { why.textContent = x.message; go.disabled = false; }
  };
  const box = dialog('Talla', h('div.talla',
    h('p', 'Treu els trossos que no vols. L’àudio, els subtítols i els capítols es tallen igual. Surt un fitxer nou i l’actual no es toca.'),
    pic, h('div.filmbar', bar, marks),
    h('div.steps', jump('−10 s', '10 segons enrere', -10 * S), jump('−1 s', '1 segon enrere', -S), jump('−1', 'Un frame enrere', -1), place, jump('+1', 'Un frame endavant', 1), jump('+1 s', '1 segon endavant', S), jump('+10 s', '10 segons endavant', 10 * S), chap),
    h('div.actions', mark, drop, before, after), list, sum, why,
    h('div.actions', go, h('button.btn', { type: 'button', onclick: () => box.close() }, 'Deixa-ho com està'))));
  move(0); bar.focus();
}
