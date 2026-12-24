import test from 'node:test';
import assert from 'node:assert/strict';

globalThis.window ??= globalThis; globalThis.Node ??= class {}; globalThis.document ??= { getElementById: () => null, createElement: () => ({}), addEventListener() {} }; globalThis.matchMedia ??= () => ({ matches: false, addEventListener() {} });
const { verdict, length, pattern, shift } = await import('../../web/js/sheet/escena.js');

test('pieces that overlap are counted once', () => assert.equal(length([{ from: 60, to: 120 }, { from: 0, to: 30 }, { from: 100, to: 130 }]), 100));

test('what could not be compared is never called good', () => {
  const said = x => { const v = verdict(x); return [v.kind, v.text.replace(/\u00a0/g, ' '), v.more.replace(/\u00a0/g, ' ')]; };
  assert.deepEqual(said({ pieces: [{ from: 0, to: 1560 }], known: 9000, total: 9600 }).slice(0, 2), ['warn', 'Possible àudio d’una altra escena, uns 26 minuts']);
  const half = said({ pieces: [], known: 61, total: 100 }); assert.equal(half[0], 'info'); assert.match(half[1], /61 % comparat/); assert.match(half[2], /^Un 39 % no s’ha pogut comparar/);
  assert.deepEqual(said({ pieces: [], known: 5, total: 100 }).slice(0, 2), ['info', 'No s’ha pogut comparar']);
  assert.equal(said({ pieces: [], known: 0, total: 0 })[1], 'No s’ha pogut comparar');
  assert.equal(said({ pieces: [], known: 100, total: 100 })[0], 'info');
});

test('what the pieces have in common', () => {
  const of = (...offs) => pattern(offs.map(off => ({ off })));
  assert.match(of(398, 254, 841, -9121), /^El desfasament va de \+4:14 a \+14:01\./);      // one from the credits does not count
  assert.match(of(-60, -60, -61), /^Tots es desplacen igual, −1:00/);
  assert.equal(of(60, 70), null); assert.equal(of(60, -70, 80), null); assert.equal(shift(-3725), '−1:02:05');
});

test('a piece from far away is told apart, and counts only if it is all there is', () => {
  const near = { from: 0, to: 600, off: 300 }, far = { from: 9000, to: 9060, off: -9000 }, said = (...pieces) => verdict({ pieces, known: 1, total: 1 }).text;
  assert.equal(said(near, far), `${said(near)}, i un de molt lluny`); assert.match(said(far), /un minut$/);
});
