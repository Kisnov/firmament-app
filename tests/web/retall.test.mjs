// Run with: node --test tests/web/*.mjs
import test from 'node:test';
import assert from 'node:assert/strict';

globalThis.window = {}; globalThis.document = { getElementById: () => null, createElement: () => ({}), addEventListener() {} };
const { boxes, effect, lost } = await import('../../web/js/sheet/retall.js');
const log = s => `== Video: hevc 3840x2160\n== Crop per point: {${s}}\n  -> crop NOT consistent`;
const brief = s => boxes(log(s), 3840, 2160).map(b => [b.crop, b.at, b.cuts, b.bars, b.every, b.none]);

test('a film with two formats: the common one first, then the one that holds both, then none', () => {
  assert.deepEqual(brief("'3840:1600:0:280': 4, '3840:2160:0:0': 2"), [['3840:1600:0:280', 4, 2, 0, false, false], ['3840:2160:0:0', 2, 0, 4, true, true]]);
  assert.deepEqual(brief("'3840:1600:0:280': 4, '2880:2076:480:42': 2"), [['3840:1600:0:280', 4, 2, 0, false, false], ['2880:2076:480:42', 2, 4, 0, false, false], ['3840:2076:0:42', 0, 0, 6, true, false], ['3840:2160:0:0', 0, 0, 6, false, true]]);
});
test('the same crop everywhere, and a report that does not say', () => {
  const [one, none, ...more] = boxes(log("'3840:1600:0:280': 6"), 3840, 2160);
  assert.deepEqual([one.every, none.none, more.length], [false, true, 0]);
  assert.equal(effect(one), 'Trobat a tots 6 moments. No talla imatge enlloc.');
  assert.equal(effect(none), 'No talla imatge enlloc. Deixa vores negres a 6 moments.');
  assert.deepEqual(boxes('', 3840, 2160), []); assert.deepEqual(boxes(log(''), 3840, 2160), []);
});
test('one point is said in singular', () => {
  const [, small] = boxes(log("'1920:1080:0:0': 5, '1920:800:0:140': 1"), 1920, 1080);
  assert.equal(effect(small), 'Trobat a 1 de 6 moments. Talla imatge a 5 moments: fins a 140 px a dalt i 140 px a baix.');
  assert.match(effect(boxes(log("'1920:800:0:140': 5, '1920:1080:0:0': 1"), 1920, 1080)[0]), /Talla imatge a 1 moment: fins a 140 px a dalt i 140 px a baix\./);
});
test('a picture loses something when what is outside the crop is not black', () => {
  const w = 32, h = 18, paint = (top, v = 200) => { const d = new Uint8ClampedArray(w * h * 4); for (let y = top; y < h - top; y++) for (let x = 0; x < w; x++) d.fill(v, (y * w + x) * 4, (y * w + x) * 4 + 3); return d; };
  const crop = { x: 0, y: 5 / 18, w: 1, h: 8 / 18 }, whole = { x: 0, y: 0, w: 1, h: 1 };
  assert.equal(lost(paint(5), w, h, crop), false); assert.equal(lost(paint(4), w, h, crop), false);     // a soft edge
  assert.equal(lost(paint(0), w, h, crop), true); assert.equal(lost(paint(0), w, h, whole), false);
  assert.equal(lost(paint(0, 6), w, h, crop), false); assert.equal(lost(paint(0), w, h, { x: .25, y: 0, w: .5, h: 1 }), true);
});
