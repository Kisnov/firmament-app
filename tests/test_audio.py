import subprocess
import unittest

from server import audio, demo, sources
from server.app import App
from server.audiojob import FFMPEG, tool
from server.base import Error, digest, write
from tests.support import temporary


class AudioTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(temporary())
        self.entry = self.root / "entrada"
        self.entry.mkdir()
        self.out = self.root / "sortida"
        self.out.mkdir()
        self.app = App(self.root, self.root / "state")
        self.addCleanup(self.app.sky.pool.shutdown)
        demo.audio_files(self.entry, 80, .137)
        ref, dub = self.app.get(["audio", "sources"], {})
        self.body = dict(name="Balena", ref=dict(sourceId=ref["id"], tid=1), dub=dict(sourceId=dub["id"], tid=1))
        self.job = self.root / "jobs/Balena"
        self.route = ["audio", self.app.post(["audio"], self.body)["id"]]
        self.add = dict(action="add", requestId="add", output="final.mkv",
                        track=dict(name="Català", language="cat", default=True))

    def start(self, body):
        result = self.app.post(self.route+["runs"], body)
        self.assertEqual(self.app.post(self.route+["runs"], body), result)
        rid = result["runId"]
        child = self.app.runs.children[rid]
        self.addCleanup(child.wait, 300)
        return child, self.job / "lab_runs" / (rid+".log")

    def finish(self, run, code=0):
        child, log = run
        self.assertEqual(child.wait(300), code, log.read_text("utf8"))
        self.app.until = 0
        return self.app.get(self.route, {})

    def test_workshop(self):
        originals = {p: digest(p) for p in self.entry.iterdir()}
        run = self.start(dict(action="measure", requestId="measure"))
        snap = self.app.snapshot()
        self.assertEqual(snap["active"][0]["tool"], "audio")
        self.assertEqual(snap["titles"][0]["kind"], "other")
        self.assertFalse(snap["alerts"])
        with self.assertRaises(Error):
            self.app.post(self.route+["runs"], dict(action="measure", requestId="busy"))
        data = self.finish(run)
        plan = data["plan"]
        self.assertEqual(data["step"], "align")
        self.assertAlmostEqual(plan["offs"][0], -.137, delta=.0002)
        self.assertAlmostEqual(plan["offs"][1], 2.263, delta=.0002)
        self.assertAlmostEqual(plan["cuts"][0], 40.137, delta=1)
        query = dict(t=["10"], win=["6"], span=["1"], off=["0"])
        result = self.app.get(self.route+["match"], query)
        self.assertAlmostEqual(result["off"], -.137, delta=.0002)
        self.assertTrue(result["clear"])
        self.assertLessEqual(len(result["curve"]), 400)
        for k, v in (("t", "nan"), ("win", "31"), ("span", "10.1"), ("off", "inf")):
            with self.assertRaises(Error):
                self.app.get(self.route+["match"], {**query, k: [v]})
        np = audio.numpy()
        pcm = self.app.get(self.route+["pcm", "ref"], {"from": ["0"], "n": ["1048576"]})
        for level in range(5):
            tile = self.app.get(self.route+["wave", "ref", str(level), "0"], {"v": [data["ref"]["v"]]})
            x = np.frombuffer(pcm, "<i2")[:4096*4**level].reshape(4096, -1)
            self.assertEqual(tile, np.column_stack((x.min(1), x.max(1))).tobytes())
        edit = self.route+["plan"]
        change = dict(rev=data["rev"], offs=[0, -.5], cuts=[30])
        edited = self.app.post(edit, change)
        work = audio.Work(self.job)
        self.assertEqual(work.plan(edited["rev"])["pieces"][1]["a0"], 30.5)
        with self.assertRaises(Error):
            self.app.post(edit, change)
        data = self.app.post(edit, dict(rev=edited["rev"], reset=True))
        self.assertEqual(data["plan"], plan)
        self.add["rev"] = data["rev"]
        for options in (dict(rev="bad"), dict(accept=True), dict(output="../x"), dict(output="x:stream"),
                        dict(output="CON"), dict(output="D:/test")):
            with self.assertRaises(Error):
                self.app.post(self.route+["runs"], {**self.add, **options})
        result = self.finish(self.start(self.add))
        self.assertEqual(result["step"], "done")
        self.assertTrue(result["verify"]["ok"])
        dest = self.out / result["output"]
        tracks = sources.probe(dest)["tracks"]
        self.assertEqual([t["language"] for t in tracks[1:]], ["cat", "jpn"])
        self.assertTrue(tracks[1]["default"])
        self.assertFalse(tracks[2]["default"])
        check = tool(self.root, "verify", dest, tracks[1]["tid"], min(originals), 1,
                     self.root / "check", "--step", 5, "--win", 8)
        self.assertEqual(check.returncode, 0, check.stdout)
        before = digest(dest)
        with self.assertRaises(Error):
            self.app.post(self.route+["runs"], dict(self.add, requestId="again"))
        self.assertEqual(before, digest(dest))
        self.assertEqual(originals, {p: digest(p) for p in self.entry.iterdir()})

    def test_manual(self):
        silent = self.out / "silenci.m4a"
        subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "anullsrc=r=24000:cl=mono",
                        "-t", "70", "-c:a", "aac", silent], check=True)
        source = next(s for s in self.app.get(["audio", "sources"], {}) if s["place"] == "sortida")
        spec = dict(sourceId=source["id"], tid=0)
        self.job = self.root / "jobs/Manual"
        write(self.job / "job.json", {"profile": "film"})
        self.route[1] = self.app.post(["audio"], dict(self.body, name="Manual", dub=spec))["id"]
        result = self.finish(self.start(dict(action="measure", requestId="manual")))
        self.assertIsNone(result["plan"]["measured"])
        self.assertEqual(result["plan"]["offs"], [0])
        self.assertEqual(result["dub"]["codec"], "aac")
        changed = self.app.post(self.route+["plan"], dict(rev=result["rev"], offs=[0, .1], cuts=[20]))
        self.assertEqual(changed["plan"]["method"], "reencode")
        with self.assertRaises(Error):
            self.app.post(self.route+["runs"], dict(self.add, rev=changed["rev"]))
        reset = self.app.post(self.route+["plan"], dict(rev=changed["rev"], reset=True))
        self.add["rev"] = reset["rev"]
        failed = self.finish(self.start(self.add), 1)
        self.assertFalse(failed["verify"]["ok"])
        self.assertFalse((self.out / self.add["output"]).exists())
        with self.assertRaises(Error):
            self.app.post(self.route+["runs"], dict(self.add, rev=changed["rev"], accept=True, requestId="old"))
        accepted = self.finish(self.start(dict(self.add, accept=True, requestId="listen")))
        self.assertEqual(accepted["step"], "done")
        self.assertFalse(accepted["verify"]["ok"])

    def work(self, name, ref, dub):
        """A work on two files of entrada/, measured."""
        ids = {s["name"]: s["id"] for s in self.app.get(["audio", "sources"], {})}
        tids = [next(t["tid"] for t in sources.probe(p)["tracks"] if t["type"] == "audio") for p in (ref, dub)]
        body = dict(name=name, ref=dict(sourceId=ids[ref.name], tid=tids[0]), dub=dict(sourceId=ids[dub.name], tid=tids[1]))
        self.job = self.root / "jobs" / name
        self.route = ["audio", self.app.post(["audio"], body)["id"]]
        return self.finish(self.start(dict(action="measure", requestId=name)))

    def make(self, *args):
        subprocess.run([FFMPEG, "-v", "error", "-nostdin", *args], check=True)

    def files(self):
        return sorted(self.entry.iterdir(), key=lambda p: "CA" in p.name)

    def test_a_wrong_sync_is_not_said_to_be_right(self):
        data = self.finish(self.start(dict(action="measure", requestId="measure")))
        first, second = data["plan"]["offs"]
        cut = data["plan"]["cuts"][0]
        for n, plan in enumerate((dict(offs=[first], cuts=[]), dict(offs=[first, second], cuts=[cut + 8]), dict(offs=[first, second], cuts=[cut - 8]))):
            data = self.app.post(self.route+["plan"], dict(plan, rev=data["rev"]))
            failed = self.finish(self.start(dict(self.add, rev=data["rev"], requestId=str(n))), 1)
            self.assertFalse(failed["verify"]["ok"], plan)
        self.assertFalse((self.out / self.add["output"]).exists())

    def test_a_ref_that_mkvmerge_moves(self):
        ref, dub = self.files()
        ts = self.entry / "ref.ts"  # its first moment is 1.4 s, and in an MKV it becomes 0
        self.make("-i", ref, "-c:v", "copy", "-c:a", "ac3", ts)
        data = self.work("De TS", ts, dub)
        done = self.finish(self.start(dict(self.add, rev=data["rev"])))
        self.assertTrue(done["verify"]["ok"])
        out = self.out / done["output"]
        check = tool(self.root, "verify", out, 1, out, 2, self.root / "check", "--step", 5, "--win", 8, "--tol", 2)
        self.assertEqual(check.returncode, 0, check.stdout)

    def test_a_hole_in_the_ref(self):
        ref, dub = self.files()
        torn = self.entry / "forat.mkv"
        self.make("-i", ref, "-c", "copy", "-bsf:a", "noise=drop='between(pts*tb,20,22)'", torn)
        data = self.work("Forat", torn, dub)
        self.assertEqual(len(data["plan"]["offs"]), 2)  # only the cut that the dub has
        self.assertAlmostEqual(data["plan"]["offs"][0], -.137, delta=.001)
        self.assertAlmostEqual(data["plan"]["offs"][1], 2.263, delta=.001)

    def test_opposite_polarity_and_dts(self):
        ref, dub = self.files()
        dts = self.entry / "dts.mka"
        self.make("-i", dub, "-map", "0:a", "-af", "volume=-1,aresample=48000", "-ac", "2", "-c:a", "dca", "-strict", "-2", "-b:a", "768k", dts)
        data = self.work("DTS", ref, dts)
        self.assertTrue(data["plan"]["inverted"] and data["plan"]["formatChange"])
        self.assertAlmostEqual(data["plan"]["offs"][1], 2.263, delta=.02)
        done = self.finish(self.start(dict(self.add, rev=data["rev"], reencode=True)))
        self.assertTrue(done["verify"]["ok"])
        self.assertEqual(sources.probe(self.out / done["output"])["tracks"][1]["codec"], "E-AC-3")

    def test_resume_and_paths(self):
        for name in ("..", "a/b", "NUL", "a:b", "a.", "Balena"):
            with self.assertRaises(Error):
                self.app.post(["audio"], dict(self.body, name=name))
        with self.assertRaises(Error):
            self.app.post(["audio"], dict(self.body, name="Alt", dub=dict(sourceId="../x", tid=1)))
        foreign = self.job / "audio_sync/dub.s16"
        foreign.write_bytes(b"untouched")
        child, log = self.start(dict(action="measure", requestId="foreign"))
        self.assertEqual(child.wait(300), 1, log.read_text("utf8"))
        self.assertEqual(foreign.read_bytes(), b"untouched")
        before = audio.stamp(self.job / "audio_sync/ref.s16")
        foreign.rename(foreign.with_suffix(".bak"))
        self.finish(self.start(dict(action="measure", requestId="retry")))
        self.assertEqual(before, audio.stamp(self.job / "audio_sync/ref.s16"))
        with self.assertRaises(Error):
            self.app.get(self.route+["pcm", "../ref"], {})

    def test_stop(self):
        child, _ = self.start(dict(action="measure", requestId="stop"))
        rid = self.app.get(self.route, {})["runId"]
        self.app.post(["runs", rid, "stop"], {})
        self.assertNotEqual(child.wait(10), 0)
        self.assertIsNone(self.app.get(self.route, {})["runId"])
        self.assertTrue(self.app.runs.records(self.job)[0]["stopped"])
