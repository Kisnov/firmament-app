// Which crops there are to look at, and in what order.

/** The ranking of a whole encode: neither calibration samples nor chosen moments. */
export const isFinal = c => c.ranking === 'crops' && /^(crops$|episodes\/)/.test(c.dir);
/** The two CRFs of a comparison on the same pictures, the lower first, or null. */
export const pairOf = c => { const m = /^crops_pair_crf([\d.]+)_crf([\d.]+)$/.exec(c.ranking); return m && c.dir === 'crops' ? [+m[1], +m[2]] : null; };
/** Where the comparison of these two CRFs is in the list, or -1. */
export const pairSet = (d, a, b) => { const [x, y] = [a, b].sort((p, q) => p - q); return d.crops.findIndex(c => c.items.length && pairOf(c)?.join() === `${x},${y}`); };
/** Where the crops of an episode are in the list of a series, or -1. */
export const epSet = (d, ep) => d?.crops.findIndex(c => c.dir.split('/').includes(ep) && isFinal(c)) ?? -1;
/** The episodes whose crops nobody has looked at, from the most different to the least: [{ep, i, worst}]. */
export const unseen = (t, d) => (t.episodes ?? []).filter(e => ['done', 'low'].includes(e.state) && e.cropsDone && !e.cropsSeen && !e.cropsBad).map(e => ({ ep: e.ep, i: epSet(d, e.ep) })).filter(x => x.i >= 0)
  .map(x => ({ ...x, worst: Math.max(...d.crops[x.i].items.map(c => c.m)) })).sort((a, b) => b.worst - a.worst);
