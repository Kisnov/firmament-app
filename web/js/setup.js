// First start: asks for the working folder and the programs. Routes: docs/api.md, "First start"
import { get, post } from './api.js';
const $ = id => document.getElementById(id), folder = $('folder');
let last, busy = false, failed = '';

const el = (tag, props = {}, ...kids) => { const e = Object.assign(document.createElement(tag), props); e.append(...kids); return e; };
function row(p, s) {
  const what = el('div', { className: 'what' }, el('span', { className: 'name', textContent: p.name }), el('span', { className: 'muted small', textContent: p.use }));
  if (p.ok) return el('li', {}, what, el('span', { className: 'state', textContent: '✓ Instal·lat' }));
  const page = el('a', { href: p.page, target: '_blank', rel: 'noreferrer', textContent: 'La seva pàgina', className: 'quiet' });
  if (s.installing === p.id) return el('li', {}, what, el('span', { className: 'muted', textContent: s.folder[0] !== '/' && p.needed ? 'Instal·lant. Segueix-ho a l’altra finestra.' : 'Baixant.' }));
  if (p.command) return el('li', {}, what, el('span', { className: 'muted small', textContent: 'Escriu-ho en un terminal:' }), el('code', { textContent: p.command }));
  if (!p.install) return el('li', {}, what, page);
  const b = el('button', { type: 'button', className: 'btn', textContent: 'Instal·la', disabled: !!s.installing, ariaLabel: `Instal·la ${p.name}` });
  b.onclick = async () => { failed = ''; b.disabled = true; try { await post('/setup/install', { id: p.id }); } catch (e) { failed = e.message; } read(); };
  return el('li', {}, what, page, b);
}
function draw(s) {
  const text = JSON.stringify([s, failed, busy]);
  if (text === last) return;                                   // do not take the focus away for nothing
  if (!last) folder.value = s.folder;
  last = text;
  if (s.open) { $('lead').textContent = 'Els programes que fa servir Firmament.'; $('place').hidden = true; $('go').textContent = 'Torna al cel'; }
  $('programs').replaceChildren(...s.programs.map(p => row(p, s)));
  const left = s.programs.filter(p => p.needed && !p.ok).map(p => p.name);
  $('go').disabled = busy || (!s.open && left.length > 0);
  $('why').textContent = left.length ? `Falta ${left.join(' i ')}.` : '';
  $('error').textContent = failed || s.error || ''; $('error').hidden = !(failed || s.error);
}
let now;
async function read() { try { draw(now = await get('/setup')); } catch (e) { if (!now) { failed = e.message; } } }
$('form').onsubmit = async ev => {
  ev.preventDefault(); if ($('go').disabled) return;
  if (now.open) { location.href = '/'; return; }
  busy = true; failed = ''; draw(now);
  try { await post('/setup', { folder: folder.value }); location.reload(); } catch (e) { busy = false; failed = e.message; draw(now); }
};
await read(); setInterval(read, 2500);
