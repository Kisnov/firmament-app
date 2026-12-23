// Desktop notices, off until the person turns them on. This page sends them: it has to be open, though it can be behind others.
import { h, notice, store, VERDICT } from './ui.js';

const can = 'Notification' in window, granted = () => can && Notification.permission === 'granted', on = () => granted() && store.get('avisos') === '1';
const show = (title, body, tag, href) => {
  try { const n = new Notification(title, { body, tag: 'firmament-' + tag, lang: 'ca' }); n.onclick = () => { window.focus(); if (href) location.hash = href; n.close(); }; } catch { /* a phone: only a service worker may */ }
};
let before = null;
/** The runs stopped from this page: whoever stopped one knows that it is over. */
export const halted = new Set();
const WORK = { audio: ['Ha acabat la feina d’àudio.', 'audio'], tracks: ['Ha acabat la feina de pistes.', 'pistes'] };
/** What happened since the last look: what went wrong, and the runs that are over, with what they ask for now. */
export function news(s, todo) {
  const bad = todo.filter(p => p.kind === 'bad'), was = before, rows = new Map(); before = { running: new Map(s.active.map(a => [a.titleId, a])), bad: new Set(bad.map(p => p.key)) }; if (!was) return [];
  for (const p of bad) if (!was.bad.has(p.key)) rows.set(p.t.id, p);
  for (const [id, { tool, runId }] of was.running) {
    const t = s.titles.find(x => x.id === id); if (!t || rows.has(id) || before.running.has(id)) continue;
    if (halted.delete(runId)) continue;
    const [text, page] = WORK[tool] ?? ['Ha acabat.', 't'], href = `#/${page}/${encodeURIComponent(id)}`;
    const item = runId && s.queue.items.find(i => i.runId === runId);
    if (item?.state === 'running') { before.running.set(id, was.running.get(id)); continue; } // the queue says how it ended a few seconds later
    if (item?.state === 'stopped') { rows.set(id, { t, text: 'S’ha aturat a mà.', href }); continue; }
    if (WORK[tool]) { rows.set(id, { t, text, href }); continue; }
    rows.set(id, todo.find(p => p.t.id === id) ?? { t, text: t.step === 'done' ? `Ha acabat. ${VERDICT[t.verdict.state][1]}.` : text, href });
  }
  return [...rows.values()];
}
/** Nothing is said to who is already looking at the page. */
export function tell(s, todo) { const rows = news(s, todo); if (on() && (document.hidden || !document.hasFocus())) for (const p of rows) show(p.t.name, p.text, p.t.id, p.href); }

/** The offer goes near what is running; once it is taken, it goes to the end of the page. */
export function bell(app, end) {
  if (!can || on() !== !!end) return null;
  const turn = async () => {
    if (on()) store.set('avisos', '0');
    else if (await Notification.requestPermission() === 'granted') { store.set('avisos', '1'); show('Firmament', 'Els avisos arribaran així.', 'prova'); }
    else notice('El navegador no deixa que aquesta pàgina enviï avisos. Es canvia a la icona del costat de l’adreça.', 12000);
    app.render();
  };
  return h('p.muted.small.bell', h('button.quiet.small', { 'data-k': 'bell', onclick: turn }, on() ? 'Treu els avisos a l’escriptori' : 'Avisa’m a l’escriptori'), on() ? ' N’arriba un quan una feina acaba, falla o et necessita, si aquesta pàgina és oberta.' : ' quan una feina acabi, falli o et necessiti.');
}
