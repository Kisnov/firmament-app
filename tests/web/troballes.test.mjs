import test from 'node:test';
import assert from 'node:assert/strict';

globalThis.window ??= globalThis; globalThis.Node ??= class {}; globalThis.document ??= { getElementById: () => null, createElement: () => ({}), addEventListener() {} }; globalThis.matchMedia ??= () => ({ matches: false, addEventListener() {} });
const { propose, jumps, carried, amount, silent, saved, recoded, exact, objects } = await import('../../web/js/sheet/nou.js');

test('an audio track is never forced: the form has no box to see it or take it off', () => {
  const [audio, subs] = propose([{ tid: 1, type: 'audio', codec: 'AC-3', language: 'spa', forced: true }, { tid: 2, type: 'subtitles', codec: 'SubRip/SRT', language: 'spa', forced: true }]);
  assert.equal(audio.forced, false); assert.equal(subs.forced, true); assert.equal(subs.default, true);
  const args = ['--no-video', '--audio-tracks', '1', '--no-subtitles', '--forced-display-flag', '1:1'];
  assert.equal(saved({ mkvmerge_source_args: args, mkvmerge_extra: ['--track-order', '0:0,1:1'] }, [{ tid: 1, type: 'audio', language: 'spa', forced: true }])[0].forced, false);
});

test('a track for the deaf is known by its name in other languages', () => {
  const t = name => propose([{ tid: 1, type: 'subtitles', codec: 'SubRip/SRT', language: 'eng', name }])[0].hi;
  assert.ok(t('Inglés [Para sordos]')); assert.ok(t('English SDH')); assert.ok(!t('Inglés [Completos]'));
});

test('an analysis from before says nothing of jumps', () => assert.deepEqual(jumps('== Grain PSNR', false), []));
test('jumps of a film, by what is lost', () => {
  const none = jumps('== Jumps: reading the whole file\r\n  source | no jumps\r\n'); assert.equal(none[0].kind, 'ok');
  const f = jumps('== Jumps: reading\n  source | jump at 140.474 of 0.876 s | picture | audio 1,2 of 2\n  source | jump at 200.000 of 0.500 s | picture | audio none of 2\n  source | jump at 9.000 of 2.000 s | no picture | audio 2 of 2\n');
  assert.deepEqual(f.map(x => x.kind), ['warn', 'warn', 'warn']); assert.match(f[0].when, /^Són 0,9\u00a0s al 2:20\.$/); assert.match(f[1].v, /encalla/); assert.match(f[2].v, /so es talla/);
});
test('a jump that only some sound tracks have is not said to be in all of them', () => {
  const f = n => jumps(`== Jumps: x\n  source | jump at 20 of 0.9 s | picture | audio ${n} of 3\n`, false)[0].what;
  assert.match(f('1,2,3'), /alhora/); assert.match(f('2'), /no totes/);
});
test('jumps of a series say the episode', () => {
  const f = jumps('== Jumps: x\n  S01E04 | jump at 140.4 of 0.9 s | picture | audio 1 of 1\n  S01E05 | no jumps\n  S01E16 | jump at 237 of 0.5 s | picture | audio 1 of 1\n  S01E16 | jump at 407 of 0.6 s | picture | audio 1 of 1\n  S01E17 | jumps not known: x\n', true);
  assert.match(f[0].when, /^E04: .* al 2:20\. E16: .* al 3:57 i .* al 6:47\.$/); assert.match(f[1].v, /E17/);
});
test('what the files say by themselves', () => {
  assert.deepEqual(carried([{ plus: false, chapters: 0 }], false), []); assert.match(carried([{ plus: true, dovi: true }], false)[0].what, /Dolby Vision/);
  assert.match(carried([{ eps: ['S01E01', 'S01E02'], bare: ['S01E02'] }], true)[0].v, /E02/); assert.match(carried([{ eps: ['S01E01'], bare: ['S01E01'] }], true)[0].v, /Cap/);
});
test('an episode where every track is empty is said once', () => {
  const t = (empty, forced) => ({ type: 'subtitles', lines: [3, 9], empty, forced }), tracks = [t(['S01E01', 'S01E02']), t(['S01E01']), t([], true)];
  assert.deepEqual(silent(tracks), ['S01E01']); assert.match(carried([{ eps: ['S01E01', 'S01E02'], tracks }], true)[0].v, /^L’E01 no en té cap/); assert.deepEqual(silent([]), []);
});
test('how much a subtitle holds', () => {
  const t = { type: 'subtitles', codec: 'SubRip/SRT', events: 1789 }; assert.equal(amount(t), '1.789 subtítols'); assert.equal(amount({ ...t, events: 1 }), '1 subtítol');
  assert.equal(amount({ ...t, codec: 'HDMV PGS', events: 4 }), '≈ 2 subtítols, en imatges'); assert.equal(amount({ ...t, lines: [214, 254] }), '214 a 254 per episodi'); assert.equal(amount({ ...t, events: null }), null); assert.equal(amount({ ...t, events: 0 }), 'Buida'); assert.equal(amount({ ...t, lines: [13, 13], empty: ['S01E03'] }), '13 subtítols per episodi');
});

test('a track that goes to FLAC is read back from what was saved', () => {
  const audio = (tid, profile = 'DTS-HD MA') => ({ tid, type: 'audio', codec: 'DTS-HD Master Audio', profile, channels: 6, language: 'jpn' }), tracks = [{ tid: 0, type: 'video' }, audio(1), audio(2, 'DTS-HD MA + DTS:X'), audio(3)];
  const flags = (tid, name, on) => ['--language', `${tid}:cat`, '--track-name', `${tid}:${name}`, '--default-track-flag', `${tid}:${on}`];
  const config = { mkvmerge_source_args: ['--no-video', '--audio-tracks', '2', '--no-subtitles', ...flags(2, 'B', 0)], mkvmerge_extra: [...flags(0, 'C', 1), 'C:/x/audio/audio_3.flac.mka', ...flags(0, 'A', 0), 'C:/x/audio/audio_1.flac.mka', '--track-order', '0:0,2:0,1:2,3:0'] };
  assert.deepEqual(saved(config, tracks).map(t => [t.tid, t.name, t.keep, t.flac, t.default, t.language]), [[3, 'C', true, true, true, 'cat'], [2, 'B', true, false, false, 'cat'], [1, 'A', true, true, false, 'cat']]);
  assert.deepEqual(saved({ mkvmerge_source_args: ['--no-video', '--no-audio', '--no-subtitles'], mkvmerge_extra: [...flags(0, 'A', 1), 'x/audio/audio_1.flac.mka', '--track-order', '0:0,2:0'] }, tracks).map(t => [t.tid, t.keep]), [[1, true], [2, false], [3, false]]);
  assert.equal(propose(tracks)[0].flac, undefined);
  assert.equal(recoded('Japonès DTS-HD MA 5.1', true), 'Japonès FLAC 5.1');
  assert.deepEqual(tracks.slice(1).map(t => [exact(t), objects(t)]), [[true, false], [false, true], [true, false]]);
});
