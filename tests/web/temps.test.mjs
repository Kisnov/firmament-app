import assert from 'node:assert/strict';
import test from 'node:test';
import { apart, partner, step } from '../../web/js/sheet/temps.js';

test('the subtitle to compare with: whole, of the same language, with more lines', () => {
  const t = (id, language, events, forced = false) => ({ id, language, events, forced }), ours = [t(1, 'spa', 20, true), t(2, 'eng', 900), t(3, 'spa', 700), t(4, 'jpn', 950)];
  assert.equal(partner(ours, { language: 'spa' }).id, 3);
  assert.equal(partner(ours, { language: 'und' }).id, 4);
  assert.equal(partner(ours.slice(0, 1), { language: 'eng' }).id, 1);
});

test('what is said of a shift and of two lines', () => {
  assert.match(step(-5280), /^5,28 s més aviat$/);
  assert.equal(apart(.2), 'Comencen alhora');
  assert.equal(apart(-1.6), 'Comença 1,6 s abans');
  assert.equal(apart(null), 'Cap línia a prop');
});
