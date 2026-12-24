// Which crops there are to look at, and in what order.

/** The ranking of a whole encode: neither calibration samples nor chosen moments. */
export const isFinal = c => c.ranking === 'crops' && /^(crops$|episodes\/)/.test(c.dir);
/** Where the crops of an episode are in the list of a series, or -1. */
export const epSet = (d, ep) => d?.crops.findIndex(c => c.dir.split('/').includes(ep) && isFinal(c)) ?? -1;
/** The episodes whose crops nobody has looked at, from the most different to the least: [{ep, i, worst}]. */
export const unseen = (t, d) => (t.episodes ?? []).filter(e => ['done', 'low'].includes(e.state) && e.cropsDone && !e.cropsSeen && !e.cropsBad).map(e => ({ ep: e.ep, i: epSet(d, e.ep) })).filter(x => x.i >= 0)
  .map(x => ({ ...x, worst: Math.max(...d.crops[x.i].items.map(c => c.m)) })).sort((a, b) => b.worst - a.worst);
