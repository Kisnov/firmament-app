import assert from 'node:assert/strict';
import test from 'node:test';
import { unseen } from '../../web/js/sheet/mirar.js';

test('the crops of a series are looked at from the most different episode to the least', () => {
  const ep = (ep, more) => ({ ep, state: 'done', cropsDone: true, cropsSeen: false, cropsBad: false, ...more }), set = (ep, ...m) => ({ dir: `episodes/${ep}/crops`, ranking: 'crops', items: m.map(m => ({ m })) });
  const t = { episodes: [ep('E01'), ep('E02'), ep('E03', { cropsSeen: true }), ep('E04', { cropsDone: false }), ep('E05', { state: 'low' }), ep('E06', { cropsBad: true })] };
  const d = { crops: [set('E01', 2, 1), set('E02', 5), set('E03', 9), set('E05', 3, 7), set('E06', 9)] };
  assert.deepEqual(unseen(t, d).map(x => [x.ep, x.i]), [['E05', 3], ['E02', 1], ['E01', 0]]);
  assert.deepEqual(unseen(t, null), []);
});
