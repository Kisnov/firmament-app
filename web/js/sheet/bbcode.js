// BBCode: the text of a description with its marks told apart, and roughly as a page shows it. Only the marks that a description uses.
import { h } from '../ui.js';

const MARK = /\[(\/?)([a-z]+)(?:=([^\]\n]*))?\]|\[\*\]/gi, KNOWN = new Set(['b', 'i', 'u', 'center', 'size', 'code', 'list', 'url', 'img', 'quote', 'comparison']), GAP = /(\{FALTA:[^}]*\})/;

/** Text and {tag, value, kids}. What is not a mark, or is never closed, stays as it was written. */
export function tree(text) {
  const root = { kids: [] }, open = [root], top = () => open.at(-1); let at = 0;
  const say = s => { if (s) top().kids.push(s); };
  /** Leaves the innermost ones without closing them: their mark goes back to being text. */
  const drop = () => { const n = open.pop(); if (n.tag === '*') return; const k = top().kids; k.splice(k.indexOf(n), 1, n.raw, ...n.kids.flatMap(x => x.tag === '*' ? [x.raw, ...x.kids] : [x])); };
  const enter = (tag, raw, value) => { const n = { tag, raw, value, kids: [] }; top().kids.push(n); open.push(n); };
  for (const m of text.matchAll(MARK)) {
    if (m.index < at) continue;
    const tag = m[2]?.toLowerCase() ?? '*'; say(text.slice(at, m.index)); at = m.index + m[0].length;
    if (tag === '*') { const i = open.findLastIndex(n => n.tag === 'list'); if (i < 0) say(m[0]); else { while (open.length > i + 1) drop(); enter('*', m[0]); } }
    else if (!KNOWN.has(tag)) say(m[0]);
    else if (m[1]) { const i = open.findLastIndex(n => n.tag === tag); if (i < 0) say(m[0]); else { while (open.length > i + 1) drop(); open.pop(); } }
    else if (tag === 'code') { const end = text.toLowerCase().indexOf('[/code]', at); if (end < 0) say(m[0]); else { top().kids.push({ tag, kids: [text.slice(at, end)] }); at = end + 7; } }
    else enter(tag, m[0], m[3]);
  }
  say(text.slice(at)); while (open.length > 1) drop();
  return root.kids;
}

const gaps = s => s.split(GAP).map((x, i) => i % 2 ? h('mark', x) : x);
/** The same characters, with the marks quieter and what is missing lit. */
export const marked = text => { const out = []; let at = 0; for (const m of text.matchAll(MARK)) { out.push(...gaps(text.slice(at, m.index)), h('s', m[0])); at = m.index + m[0].length; } return [...out, ...gaps(text.slice(at)), '\u200b']; };

const trim = kids => kids.map((k, i) => typeof k !== 'string' ? k : (i ? k : k.replace(/^\n/, ''))).map((k, i, l) => typeof k === 'string' && i === l.length - 1 ? k.trimEnd() : k);
const BLOCKS = new Set(['center', 'code', 'list', 'quote', 'comparison']);
function draw(kids) {
  return kids.flatMap((k, i) => {
    if (typeof k === 'string') return gaps(BLOCKS.has(kids[i - 1]?.tag) ? k.replace(/^\n/, '') : k);
    const inside = () => draw(trim(k.kids)), text = () => k.kids.filter(x => typeof x === 'string').join('');
    switch (k.tag) {
      case 'size': return h('span', { style: { 'font-size': `${Math.min(40, Math.max(8, +k.value || 14))}px` } }, draw(k.kids));
      case 'center': return h('div.mid', inside());
      case 'code': return h('pre', gaps(k.kids[0].trim()));
      case 'list': return h('ul', k.kids.filter(x => x.tag === '*').map(x => h('li', draw(trim(x.kids)))));
      case 'quote': return h('blockquote', inside());
      case 'url': return h('u', draw(k.kids));
      case 'img': return h('u', 'Imatge');
      case 'comparison': { const sides = (k.value ?? '').split(',').map(s => s.trim()), urls = text().match(/[^\s,]+/g) ?? [], rows = Math.ceil(urls.length / sides.length);
        return h('div.versus', Array.from({ length: rows }, (_, r) => sides.map((s, c) => h('div', h('b', s), h('span', urls[r * sides.length + c]?.split(/[?#]/)[0].split('/').pop() ?? 'Falta'))))); }
      default: return h(k.tag, draw(k.kids));
    }
  });
}
export const preview = text => draw(tree(text.trim()));
