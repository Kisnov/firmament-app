import test from 'node:test';
import assert from 'node:assert/strict';

globalThis.Node = class {}; globalThis.document = { getElementById: () => null, createElement: () => ({}), addEventListener() {} };
const { tree } = await import('../../web/js/sheet/bbcode.js');
const plain = kids => kids.map(k => typeof k === 'string' ? k : [k.tag, ...(k.value === undefined ? [] : [k.value]), plain(k.kids)]);

test('marks become a tree', () => {
  assert.deepEqual(plain(tree('[center][b][size=22]A[/size][/b][/center]\nB')), [['center', [['b', [['size', '22', ['A']]]]]], '\nB']);
  assert.deepEqual(plain(tree('[list]\n[*]One [b]x[/b]\n[*]Two\n[/list]')), [['list', ['\n', ['*', ['One ', ['b', ['x']], '\n']], ['*', ['Two\n']]]]]);
});
test('what is not a mark stays as written', () => {
  assert.deepEqual(plain(tree('[Group] a [b]c [*]d [/i]')), ['[Group]', ' a ', '[b]', 'c ', '[*]', 'd ', '[/i]']);
  assert.deepEqual(plain(tree('[code][b]x[/b][/code] [code]')), [['code', ['[b]x[/b]']], ' ', '[code]']);
  assert.deepEqual(plain(tree('[b][i]x[/b]')), [['b', ['[i]', 'x']]]);
  assert.deepEqual(plain(tree('[list][*]a [b]b[/b][*]c')), ['[list]', '[*]', 'a ', ['b', ['b']], '[*]', 'c']);  // half written
});
