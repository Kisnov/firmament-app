// Run with: node --test tests/web/*.mjs
import test from 'node:test';
import assert from 'node:assert/strict';

globalThis.window = {}; globalThis.document = { getElementById: () => null, createElement: () => ({}), addEventListener() {} };
const { news, halted } = await import('../../web/js/avis.js');
const title = { id: 'a/b', name: 'Prova', step: 'crf', verdict: { state: 'pending' } };
/** What is told when a run of this tool is over. */
const over = (tool, state) => {
  const snap = (active, items = []) => ({ titles: [title], active, queue: { items } });
  news(snap([]), []); news(snap([{ titleId: title.id, tool, runId: 'r1' }]), []);
  return news(snap([], state ? [{ runId: 'r1', state }] : []), []).map(p => [p.text, p.href]);
};

test('each kind of work leads to its page', () => {
  assert.deepEqual(over('tracks'), [['Ha acabat la feina de pistes.', '#/pistes/a%2Fb']]);
  assert.deepEqual(over('audio'), [['Ha acabat la feina d’àudio.', '#/audio/a%2Fb']]);
  assert.deepEqual(over('calibrate', 'done'), [['Ha acabat.', '#/t/a%2Fb']]);
});
test('a run stopped by hand is not told as finished', () => {
  assert.deepEqual(over('encode', 'stopped'), [['S’ha aturat a mà.', '#/t/a%2Fb']]);
  const at = (active, state) => news({ titles: [title], active, queue: { items: [{ runId: 'r1', state }] } }, []).map(p => p.text);
  at([{ titleId: title.id, tool: 'encode', runId: 'r1' }], 'running'); // the queue notices it a few seconds later
  assert.deepEqual(at([], 'running'), []); assert.deepEqual(at([], 'running'), []); assert.deepEqual(at([], 'stopped'), ['S’ha aturat a mà.']);
  halted.add('r1'); assert.deepEqual(over('encode'), []); assert.deepEqual(over('encode'), [['Ha acabat.', '#/t/a%2Fb']]);
});
