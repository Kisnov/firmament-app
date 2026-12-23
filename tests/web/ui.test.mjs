// Run with: node --test tests/web/*.mjs
import test from 'node:test';
import assert from 'node:assert/strict';

class Node { constructor() { this.kids = []; this.attrs = {}; } append(...k) { this.kids.push(...k); } replaceChildren(...k) { this.kids = k; } setAttribute(k, v) { this.attrs[k] = v; } addEventListener() {} get textContent() { return this.kids.map(k => k.textContent ?? k).join(''); } }
const bar = new Node(); globalThis.Node = Node; globalThis.document = { getElementById: () => bar, createElement: () => new Node(), hidden: false, addEventListener() {} };
const { notice, lasting, matches, clock, span, weakest } = await import('../../web/js/ui.js'), { watch } = await import('../../web/js/api.js');
const wait = ms => new Promise(r => setTimeout(r, ms));

test('a passing notice gives way to what is still true', async () => {
  lasting('down', 'No respon'); assert.equal(bar.textContent, 'No respon');
  notice('Fet', 20); assert.equal(bar.textContent, 'Fet');
  await wait(50); assert.equal(bar.textContent, 'No respon'); assert.equal(bar.hidden, false);
  lasting('down', null); assert.equal(bar.hidden, true);
});
test('a fault while drawing is not told as a server that is down, and polling goes on', async t => {
  t.mock.method(console, 'error', () => {}); let seen = 0, down = 0;
  globalThis.fetch = async () => ({ ok: true, status: 200, headers: { get: () => 'x' }, json: async () => ({ active: [], sky: { ready: 0, total: 0 }, nas: {}, queue: { items: [] } }) });
  t.mock.method(globalThis, 'setTimeout', () => 0);
  const poll = watch(() => { seen++; throw new Error('drawing'); }, () => down++); await poll(); await poll();
  assert.ok(seen >= 2); assert.equal(down, 0);
});
test('a fault while telling that the server is down does not end the polling', async t => {
  t.mock.method(console, 'error', () => {}); t.mock.method(globalThis, 'setTimeout', () => 0); globalThis.fetch = async () => { throw new Error('offline'); };
  let down = 0; const poll = watch(() => {}, () => { down++; throw new Error('drawing'); }); await poll(); await poll(); assert.ok(down >= 2);
});
test('a server that answers with an error says which', async t => {
  t.mock.method(globalThis, 'setTimeout', () => 0); globalThis.fetch = async () => ({ ok: false, status: 409, json: async () => ({ error: { message: 'Blocat', code: 409 } }) });
  const said = []; await watch(() => {}, e => said.push([e.status, e.message]))(); assert.deepEqual(said[0], [409, 'Blocat']);
});
test('names, times and the weakest', () => {
  assert.ok(matches('Òrbita de sal', 'orbita')); assert.equal(clock(3725), '1:02:05'); assert.equal(span(30), 'menys d’un minut');
  assert.equal(weakest([9, 8, 7, 6, 5, 4, 3, 2, 1], x => x).length, 3);
});
