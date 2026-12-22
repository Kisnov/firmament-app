// Retoc: encode again only some scenes of a finished encode. The rest is copied as it is, into a new file.
import { h, num, clock, heat, dialog, notice } from '../ui.js';
import { post, id } from '../api.js';

const LEAST = 1, MOST = 51;
/** «1:02:03», «62:03» or «62:03,5» in seconds, or null. */
export const seconds = text => { const m = /^\s*(?:(\d+):)?(?:(\d+):)?(\d+(?:[.,]\d+)?)\s*$/.exec(text); if (!m) return null; const [, a, b, s] = m, v = +s.replace(',', '.'); return b != null ? +a * 3600 + +b * 60 + v : +(a ?? 0) * 60 + v; };

/** scenes: the weak ones already listed ({frame, from, to, t, vmaf}). one: the frame of the only one to tick, or null for all. */
export function retoc({ title: t, detail: d, ep, app }, scenes, one = null) {
  const e = app.measured(ep ? ep.sky : t.sky), fps = e?.fps ?? d?.fps, base = t.patch?.crf ?? t.crf, key = crypto.randomUUID();
  const ticks = scenes.map(m => h('input', { type: 'checkbox', checked: one == null || m.frame === one, onchange: () => mark() }));
  const crf = h('input', { type: 'number', min: LEAST, max: MOST, step: 'any', value: String(Math.max(LEAST, (base ?? 20) - 3)), required: true, oninput: () => mark() });
  const from = h('input', { type: 'text', placeholder: '12:30', autocomplete: 'off', oninput: () => mark() }), to = h('input', { type: 'text', placeholder: '12:45', autocomplete: 'off', oninput: () => mark() });
  const go = h('button.btn.main', { type: 'submit' }), why = h('p.small', { role: 'status' });
  /** What is asked now, or the reason why it cannot be. */
  const wanted = () => {
    const ranges = scenes.filter((m, i) => ticks[i].checked).map(m => ({ from: m.from, to: m.to })), a = seconds(from.value), b = seconds(to.value), hand = from.value.trim() || to.value.trim();
    if (!crf.value || +crf.value < LEAST || +crf.value > MOST) return { error: `El CRF ha de ser entre ${LEAST} i ${MOST}.` };
    if (hand) {
      if (a == null || b == null) return { error: 'Escriu l’inici i el final com ara 12:30 o 1:02:30.' };
      if (b <= a) return { error: 'El final ha de ser després de l’inici.' };
      if (e && b * fps > e.frames) return { error: `El vídeo dura ${clock(e.frames / fps)}.` };
      const first = Math.round(a * fps); ranges.push({ from: first, to: Math.max(first, Math.round(b * fps) - 1) });
    }
    return ranges.length ? { ranges } : { error: scenes.length ? 'Tria una escena o escriu un tros.' : 'Escriu l’inici i el final del tros.' };
  };
  const mark = () => {
    const w = wanted(), n = w.ranges?.length; go.disabled = !n; go.textContent = n > 1 ? `Refés ${num(n)} trossos` : 'Refés el tros';
    why.textContent = w.error ?? (base != null && +crf.value >= base ? `L’encode ja és a CRF ${num(base, base % 1 ? 1 : 0)}: per guanyar qualitat cal un número més baix.` : '');
  };
  const send = async ev => {
    ev.preventDefault(); const w = wanted(); if (!w.ranges) return; go.disabled = true;
    try {
      const r = await post(`/titles/${id(t.id)}/patch`, { requestId: key, crf: +crf.value, ranges: w.ranges, ...(ep ? { ep: ep.ep } : {}) });
      box.close(); notice('Retoc a la cua. Surt com un títol nou.'); await app.refresh(); location.hash = '#/t/' + id(r.id);
    } catch (x) { why.textContent = x.message; go.disabled = false; }
  };
  const box = dialog('Refés només uns trossos', h('form.retoc', { onsubmit: send },
    h('p', 'Només es torna a encodar el que triïs, amb uns segons de marge fins al tall més proper. La resta es copia tal com està. Surt un fitxer nou i l’actual no es toca.'),
    scenes.length ? h('fieldset', h('legend', 'Escenes fluixes'), h('div.list', scenes.map((m, i) => h('label.flag', ticks[i], h('span', m.t == null ? `Frame ${num(m.frame)}` : clock(m.t)), h('b', { style: { color: heat(m.vmaf) } }, num(m.vmaf, 1)))))) : null,
    fps ? h('fieldset', h('legend', scenes.length ? 'I un altre tros, si vols' : 'Quin tros'), h('div.span', h('label', 'De', from), h('label', 'A', to))) : null,
    h('label.crf', h('span', 'CRF dels trossos', base != null ? h('small', `la resta és a ${num(base, base % 1 ? 1 : 0)}`) : null), crf),
    why, h('div.actions', go, h('button.btn', { type: 'button', onclick: () => box.close() }, 'Deixa-ho com està'))));
  mark();
}
