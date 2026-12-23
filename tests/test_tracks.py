import struct
import subprocess
import unittest

from server import audio, demo, sources, tracks
from server.app import App
from server.audiojob import FFMPEG
from server.base import Error, digest, read
from server.tracksjob import lines, packets, pictures, place, retime, shifted
from tests.support import temporary

MORE = dict(k=1, pieces=[dict(a0=0, a1=10, off=1), dict(a0=10, a1=30, off=4)])   # the picture has 3 s more at 10
LESS = dict(k=1, pieces=[dict(a0=0, a1=10, off=0), dict(a0=15, a1=30, off=-5)])  # the other file has 5 s more at 10


def srt(rows):
    def clock(t):
        ms = round(t * 1000)
        return f"{ms // 3600000:02}:{ms // 60000 % 60:02}:{ms // 1000 % 60:02},{ms % 1000:03}"
    return "\n".join(f"{n}\n{clock(a)} --> {clock(b)}\n{text}\n" for n, (a, b, text) in enumerate(rows, 1))


def sup(times):
    """A picture subtitle: a small square at each time of the even ones, nothing from each time of the odd ones."""
    out = b""
    for n, t in enumerate(times):
        def segment(kind, data):
            return b"PG" + struct.pack(">IIBH", round(t * 90000), 0, kind, len(data)) + data
        shown = n % 2 == 0
        out += segment(0x16, struct.pack(">HHBHBBBB", 320, 180, 0x10, n, 0x80 if shown else 0, 0, 0, int(shown))
                       + (struct.pack(">HBBHH", 0, 0, 0, 10, 10) if shown else b""))
        out += segment(0x17, struct.pack(">BBHHHH", 1, 0, 10, 10, 8, 2))
        if shown:
            out += segment(0x14, bytes([0, 0, 1, 235, 128, 128, 255]))
            rle = bytes([1] * 8 + [0, 0]) * 2
            out += segment(0x15, struct.pack(">HBB", 0, 0, 0xC0) + (len(rle) + 4).to_bytes(3) + struct.pack(">HH", 8, 2) + rle)
        out += segment(0x80, b"")
    return out


class ClockTests(unittest.TestCase):
    def test_place(self):
        self.assertEqual([place(MORE, t) for t in (0, 9, 10, 20, 40)], [1, 10, 14, 24, 44])
        self.assertEqual([place(LESS, t) for t in (9, 10, 12, 15, 20)], [9, 10, 10, 10, 15])

    def test_the_filter_says_the_same(self):
        for plan in (MORE, LESS, dict(MORE, k=1.04)):
            for t in (0, 9000, 10000, 12000, 15000, 20000):
                said = eval(shifted("PTS", plan), dict(PTS=t, min=min, gte=lambda a, b: a >= b, lt=lambda a, b: a < b))
                self.assertAlmostEqual(said, place(plan, t / 1000) * 1000, places=3)

    def test_lines(self):
        self.assertEqual(lines([(9, 2, 5), (12, 2, 5)], MORE), {0: (10, 2), 1: (16, 2)})  # no longer than it was
        self.assertEqual(lines([(9, 2, 5), (11, 2, 5), (14, 2, 5)], LESS), {0: (9, 1), 2: (10, 1)})
        self.assertEqual(lines([(0, 1, 5), (1, 3, 5)], dict(k=1, pieces=[dict(a0=0, a1=9, off=-2)])), {1: (0, 2)})

    def test_pictures(self):
        self.assertEqual(pictures([(9, 0, 900), (11, 0, 30), (12, 0, 900)], MORE), {0: (10, None), 1: (12, None), 2: (16, None)})
        self.assertEqual(pictures([(9, 0, 900), (11, 0, 30), (12, 0, 900), (16, 0, 30)], LESS), {0: (9, None), 2: (10, None), 3: (11, None)})

    def test_each_track_begins_and_ends_at_its_own_moment(self):
        info = dict(origin=.5, duration=40)
        self.assertEqual([(p["a0"], p["a1"]) for p in tracks.track_plan(LESS, info)["pieces"]], [(.5, 10), (15, 40.5)])
        self.assertEqual([p["off"] for p in tracks.track_plan(LESS, dict(origin=0, duration=8))["pieces"]], [0])


class TracksTests(unittest.TestCase):
    LINES = [(5, 7, "Bon dia, Núria"), (39.5, 41.5, "Això travessa el tall"), (60, 62, "Adéu")]

    def setUp(self):
        self.root = self.enterContext(temporary())
        self.entry, self.out = self.root / "entrada", self.root / "sortida"
        self.entry.mkdir()
        self.out.mkdir()
        self.app = App(self.root, self.root / "state")
        self.addCleanup(self.app.sky.pool.shutdown)
        demo.audio_files(self.entry, 80, .137)
        ref, dub = sorted(self.entry.iterdir(), key=lambda p: "CA" in p.name)
        (self.root / "a.srt").write_text(srt(self.LINES), "utf8")
        (self.root / "a.sup").write_bytes(sup([10, 12, 40, 42, 70, 72]))
        self.dub = self.entry / "doblatge.mkv"
        self.run_([sources.MKVMERGE, "-q", "-o", self.dub, dub, "--sub-charset", "0:UTF-8", self.root / "a.srt", self.root / "a.sup"])
        self.ref = self.entry / "remux.mkv"
        self.run_([sources.MKVMERGE, "-q", "-o", self.ref, "--track-name", "1:Japanese Stereo", ref, "--language", "0:eng", "--track-name", "0:sub", self.root / "a.srt"])
        self.originals = {p: digest(p) for p in self.entry.iterdir()}

    def run_(self, args):
        subprocess.run(args, check=True)

    def source(self, path):
        return next(s["id"] for s in self.app.get(["tracks", "sources"], {}) if s["name"] == path.name)

    def begin(self, path):
        return self.app.get(["tracks", self.app.post(["tracks"], dict(sourceId=self.source(path)))["id"]], {})

    def do(self, d, action, **body):
        return self.app.post(["tracks", d["id"], action], dict(body, rev=d["rev"]))

    def save(self, d, change, output="final.mkv"):
        rows = [{k: t[k] for k in ("file", "tid", "keep", "reencode", "name", "language", *tracks.MARKS)} for t in d["tracks"]]
        return self.do(d, "save", tracks=change(rows) or rows, output=output)

    def finish(self, route, body, code=0):
        rid = self.app.post([*route, "runs"], body)["runId"]
        child = self.app.runs.children[rid]
        self.addCleanup(child.wait, 300)
        job = self.app.job(route[1])
        self.assertEqual(child.wait(300), code, (job / "lab_runs" / (rid + ".log")).read_text("utf8"))
        return self.app.get(route, {})

    def make(self, d, code=0, **more):
        return self.finish(["tracks", d["id"]], dict(requestId=d["rev"][:20] + str(len(more)), action="create", rev=d["rev"], **more), code)

    def test_repair(self):
        d = self.begin(self.ref)
        self.assertEqual([t["keep"] for t in d["tracks"]], [True, True])

        def change(rows):
            rows[0].update(name="日本語 FLAC 1.0", language="jpn", default=True, original=True)
            rows[1].update(name="English SDH (SRT)", hi=True)
        with self.assertRaises(Error):
            self.save(d, lambda rows: rows[:1])
        with self.assertRaises(Error):
            self.save(d, change, "../fora.mkv")
        d = self.save(d, change)
        with self.assertRaises(Error):  # nobody has doubted of it yet
            self.make(d, accept=True)
        d = self.make(d)
        self.assertEqual(d["made"], "final.mkv")
        _, sound, text = sources.probe(self.out / "final.mkv")["tracks"]
        self.assertEqual((sound["name"], sound["language"], sound["original"]), ("日本語 FLAC 1.0", "jpn", True))
        self.assertEqual((text["name"], text["hi"], text["default"]), ("English SDH (SRT)", True, d["tracks"][1]["default"]))
        with self.assertRaises(Error):  # never over a file
            self.app.post(["tracks", d["id"], "runs"], dict(requestId="again", action="create", rev=d["rev"]))
        d = self.save(d, lambda rows: rows[1].update(keep=False), "sense.mkv")
        self.assertIsNone(d["made"])
        self.make(d)
        self.assertEqual([t["type"] for t in sources.probe(self.out / "sense.mkv")["tracks"]], ["video", "audio"])
        self.assertEqual(self.originals, {p: digest(p) for p in self.entry.iterdir()})
        self.assertFalse(self.app.snapshot()["alerts"])

    def test_the_best_of_each(self):
        d = self.do(self.begin(self.ref), "files", add=self.source(self.dub))
        other = d["files"][0]["id"]

        def change(rows):
            rows[:] = [rows[2], rows[0], rows[3], rows[1], rows[4]]
            for t, name in zip(rows, ("Català FLAC 1.0", "日本語 FLAC 1.0", "Català Complets (SRT)", "English Full (SRT)", "Català Complets (PGS)")):
                t.update(keep=True, name=name, default=name.startswith("Català FLAC"), language=dict(C="cat", E="eng").get(name[0], "jpn"))
        d = self.save(d, change)
        with self.assertRaisesRegex(Error, "com quadra"):
            self.make(d)
        d = self.do(d, "compare", file=other, tid=1, ref=d["reference"])
        work = ["audio", d["compare"]]
        self.assertEqual(self.app.get(work, {})["mount"], d["id"])
        self.finish(work, dict(requestId="measure", action="measure"))
        d = self.app.get(["tracks", d["id"]], {})
        sync = d["files"][0]["sync"]
        self.assertTrue(sync["ready"] and sync["measured"])
        self.assertAlmostEqual(sync["offs"][1] - sync["offs"][0], 2.4, delta=.001)
        self.assertEqual(d["tracks"][0]["method"], "flac")
        d = self.make(d)
        self.assertTrue(all(c["ok"] for c in d["checked"]) and d["checked"])
        out = self.out / d["made"]
        found = sources.probe(out)["tracks"]
        for now, t in zip(found[1:], d["tracks"], strict=True):
            self.assertTrue(sources.same_name(now["name"], t["name"]), (now["name"], t["name"]))
        self.assertEqual([t["default"] for t in found[1:3]], [True, False])
        text = packets(out, 3)
        for (t, length, *_), want in zip(text, [(4.863, 2), (39.363, 2), (62.263, 2)], strict=True):
            self.assertAlmostEqual(t, want[0], delta=.002)
            self.assertAlmostEqual(length, want[1], delta=.002)
        cut = sync["cuts"][0]
        want = [t + (sync["offs"][0] if t < cut else sync["offs"][1]) for t in (10, 12, 40, 42, 70, 72)]
        if 40 < cut < 42:  # what clears the screen after a cut does not wait for it
            want[3] = want[2] + 2
        for (t, *_), w in zip(packets(out, 5), want, strict=True):
            self.assertAlmostEqual(t, w, delta=.002)
        self.assertEqual(self.originals, {p: digest(p) for p in self.entry.iterdir()})
        d = self.do(d, "files", remove=other)
        self.assertEqual((len(d["tracks"]), d["files"]), (2, []))

    def test_by_hand_and_a_loose_subtitle(self):
        loose = self.entry / "solt.srt"
        loose.write_bytes(srt(self.LINES).encode("cp1252"))
        silent = self.entry / "silenci.flac"
        self.run_([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono", "-t", "70", silent])
        d = self.do(self.begin(self.ref), "files", add=self.source(loose))
        d = self.do(d, "files", file=d["files"][0]["id"], ms=-250)
        d = self.save(d, lambda rows: rows[2].update(keep=True, language="cat", name="Català Complets (SRT)"))
        d = self.make(d)
        out = self.out / d["made"]
        self.assertAlmostEqual(packets(out, 3)[0][0], 4.75, delta=.001)
        text = subprocess.run([FFMPEG, "-v", "error", "-i", out, "-map", "0:3", "-f", "srt", "-"], capture_output=True).stdout.decode("utf8")
        self.assertIn("Núria", text)

        d = self.do(d, "files", add=self.source(silent))
        d = self.do(d, "files", file=d["files"][1]["id"], ms=0)
        d = self.save(d, lambda rows: rows[3].update(keep=True, language="cat", name="Mut"), "mut.mkv")
        d = self.make(d, 1)
        self.assertEqual([c["name"] for c in d["doubt"]], ["Mut"])
        self.assertFalse((self.out / "mut.mkv").exists())
        d = self.make(d, accept=True)
        self.assertEqual(d["made"], "mut.mkv")
        silent.write_bytes(b"another")
        with self.assertRaisesRegex(Error, "ha canviat"):
            self.app.post(["tracks", d["id"], "runs"], dict(requestId="changed", action="create", rev=d["rev"]))

    def test_styled_subtitles_bring_their_letters(self):
        script = self.root / "a.ass"
        script.write_text("[Script Info]\nScriptType: v4.00+\n\n[V4+ Styles]\nFormat: Name, Fontname, Fontsize\nStyle: Default,Lletra,20\n\n[Events]\n"
                          "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
                          "Dialogue: 0,0:00:05.00,0:00:07.00,Default,,0,0,0,,{\\b1}Hola\nDialogue: 0,0:00:12.00,0:00:14.00,Default,,0,0,0,,Fora\n"
                          "Dialogue: 0,0:00:20.00,0:00:22.00,Default,,0,0,0,,Adéu\n", "utf8")
        (self.root / "lletra.ttf").write_bytes(b"not a real font")
        styled = self.entry / "estil.mkv"
        self.run_([sources.MKVMERGE, "-q", "-o", styled, "--language", "0:cat", script, "--attachment-mime-type", "font/ttf", "--attach-file", self.root / "lletra.ttf"])
        d = self.do(self.begin(self.ref), "files", add=self.source(styled))
        d = self.do(d, "files", file=d["files"][0]["id"], ms=500)
        d = self.make(self.save(d, lambda rows: rows[2].update(keep=True, default=False, name="Català Complets (ASS)")))
        out = self.out / d["made"]
        self.assertEqual([p[0] for p in packets(out, 3)], [5.5, 12.5, 20.5])
        self.assertEqual([a["file_name"] for a in sources._inspect(sources.MKVMERGE, "-J", str(out))["attachments"]], ["lletra.ttf"])
        moved = retime(styled, [dict(tid=0, name="ASS")], LESS, self.root, 0)  # with a cut: the line inside it goes
        self.assertEqual([p[0] for p in packets(moved, 0)], [5, 15])

    def test_subtitles_that_did_not_arrive(self):
        disc = self.entry / "disc.m2ts"  # mkvmerge takes these pictures out of it empty
        self.run_([FFMPEG, "-v", "error", "-nostdin", "-i", self.dub, "-map", "0:a", "-map", "0:s:1", "-c:a", "ac3", "-c:s", "copy", disc])
        d = self.do(self.begin(self.ref), "files", add=self.source(disc))
        d = self.do(d, "files", file=d["files"][0]["id"], ms=0)
        n = next(i for i, t in enumerate(d["tracks"]) if t["file"] != d["tracks"][0]["file"] and t["type"] == "subtitles")
        d = self.make(self.save(d, lambda rows: rows[n].update(keep=True, language="cat", name="Català Complets (PGS)")), 1)
        self.assertIsNone(d["made"])
        self.assertFalse((self.out / "final.mkv").exists())
