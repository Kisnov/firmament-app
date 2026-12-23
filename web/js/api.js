// Everything that talks to the server. Routes and shapes: docs/api.md
const V = '/api/v1';
export class ApiError extends Error { constructor(m, code, status) { super(m); this.code = code; this.status = status; } }
async function call(path, opt) {
  let r; try { r = await fetch(V + path, opt); } catch { throw new ApiError('Firmament no respon.', 'offline', 0); }
  if (r.status === 304) return null;
  if (!r.ok) { const e = (await r.json().catch(() => ({}))).error ?? {}; throw new ApiError(e.message ?? `El servidor ha respost ${r.status}.`, e.code, r.status); }
  return r;
}
export const get = async p => (await call(p)).json();
export const post = async (p, body = {}) => (await call(p, { method: 'POST', headers: { 'Content-Type': 'application/json', 'X-Lab': '1' }, body: JSON.stringify(body) })).json();
export const id = encodeURIComponent;
export const run = (titleId, action, options = {}) => post(`/titles/${id(titleId)}/runs`, { requestId: crypto.randomUUID(), action, options });
export const stars = async url => new Uint8Array(await (await fetch(url).then(r => { if (!r.ok) throw new ApiError('No s\u2019han pogut llegir les estrelles.', 'sky', r.status); return r; })).arrayBuffer());

/** Polls the snapshot: 2 s while something runs, 15 s otherwise. Unchanged answers cost nothing. */
export function watch(onData, onDown) {
  let tag = null, timer, turn = Promise.resolve();
  const tick = () => { clearTimeout(timer); return turn = turn.then(read); };        // one at a time; await it for data newer than now
  const read = async () => {
    let wait = watch.active ? 2000 : 15000, data;
    try {
      const r = await call('/snapshot', tag ? { headers: { 'If-None-Match': tag } } : undefined);
      if (r) { tag = r.headers.get('ETag'); const d = await r.json(); watch.active = d.active.length > 0 || d.sky.ready < d.sky.total || !!d.nas.copy || d.nas.state === 'checking' || d.queue.items.some(i => i.state === 'waiting' && !d.queue.paused); wait = watch.active ? 2000 : 15000; data = d; } else data = null;
    } catch (e) { wait = 4000; try { onDown(e); } catch (x) { console.error(x); } }
    if (data !== undefined) try { onData(data); } catch (e) { console.error(e); }          // a fault while drawing is not the server's
    clearTimeout(timer); timer = setTimeout(tick, document.hidden ? Math.max(wait, 15000) : wait);
  };
  document.addEventListener('visibilitychange', () => { if (!document.hidden) tick(); });
  tick(); return tick;
}
