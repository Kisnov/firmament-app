import assert from 'node:assert/strict';
import test from 'node:test';
import { worst } from '../../web/js/sheet/crops.js';

test('each of two CRFs asks for the pictures where it differs most itself', () => {
  const items = [[9, 1], [8, 7], [7, 6], [6, 2], [5, 5], [1, 4]].map(each => ({ m: Math.max(...each), each }));
  assert.deepEqual(worst(items, 0), [0, 1, 2, 3]);
  assert.deepEqual(worst(items, 1), [1, 2, 4, 5]);
  assert.deepEqual(worst([{ m: 1 }, { m: 3 }], 0), [1, 0]);
});
