import test from 'node:test';
import assert from 'node:assert/strict';

globalThis.Node = class {}; globalThis.document = { getElementById: () => null, createElement: () => ({}), addEventListener() {} };
const { withBlock, linksOf } = await import('../../web/js/sheet/imatges.js');
const block = (n, note = '') => `[b][size=16]Font $& ${n}[/size][/b]\n${note}[comparison=Font, Encode]\nhttps://e.example/${n}a.png https://e.example/${n}b.png\n[/comparison]`;

test('the comparison goes at the end, and then in its own place', () => {
  const once = withBlock('Text\n[b][size=16]Notes[/size][/b]\n[list]\n[/list]\n', block(1, 'Imatges HDR.\n')); assert.ok(once.endsWith(`[/list]\n\n${block(1, 'Imatges HDR.\n')}\n`));
  const twice = withBlock(once + 'Final\n', block(2)); assert.equal(twice, `Text\n[b][size=16]Notes[/size][/b]\n[list]\n[/list]\n\n${block(2)}\nFinal\n`);
  assert.equal(linksOf(twice), 'https://e.example/2a.png\nhttps://e.example/2b.png'); assert.equal(linksOf('Text'), '');
});
