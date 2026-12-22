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
        self.addCleanup(child.wait, 30)
        return child, self.job / "lab_runs" / (rid+".log")

    def finish(self, run, code=0):
        child, log = run
        self.assertEqual(child.wait(30), code, log.read_text("utf8"))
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

    def test_resume_and_paths(self):
        for name in ("..", "a/b", "NUL", "a:b", "a.", "Balena"):
            with self.assertRaises(Error):
                self.app.post(["audio"], dict(self.body, name=name))
        with self.assertRaises(Error):
            self.app.post(["audio"], dict(self.body, name="Alt", dub=dict(sourceId="../x", tid=1)))
        foreign = self.job / "audio_sync/dub.s16"
        foreign.write_bytes(b"untouched")
        child, log = self.start(dict(action="measure", requestId="foreign"))
        self.assertEqual(child.wait(30), 1, log.read_text("utf8"))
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
