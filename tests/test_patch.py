from unittest.mock import Mock, patch as mock
import unittest

from server import scenes, sources
from server.app import App
from server.base import Error, ident, read, write
from server.nas import Nas
from server.patch import as_bla, clash, headers, plan
from server.reader import progress
from tests.support import temporary

# Three groups as they are stored; 3, 4 and 8, 9 are shown before the key frame that is stored before them.
STORED = [(t, t in (0, 5, 10)) for t in (0, 2, 1, 5, 3, 4, 7, 6, 10, 8, 9, 11)]


def shape(*ranges):
    """[(new?, frames)] of a plan, after checking that every frame is in it once."""
    pieces = plan(STORED, [dict(zip(("from", "to", "crf"), r)) for r in ranges])
    seen, rows = [], []
    for p in pieces:
        frames = (range(p["first"], p["last"]) if p["kind"] == "new"
                  else [t for t, _ in STORED[p["start"]:p["end"]] if p["after"] is None or t >= p["after"]])
        seen += frames
        rows.append((p["crf"], p["first"], p["last"] - 1) if p["kind"] == "new" else (None, min(frames), max(frames)))
        if p["kind"] == "copy":
            assert p["count"] == len(frames)
    assert sorted(seen) == list(range(len(STORED))), seen
    return rows


class PlanTests(unittest.TestCase):
    def test_a_piece_takes_the_frames_shown_before_its_key_frame(self):
        self.assertEqual(shape((6, 6, 16)), [(None, 0, 2), (16, 3, 9), (None, 10, 11)])

    def test_only_the_frames_before_a_key_frame(self):
        self.assertEqual(shape((3, 4, 16)), [(None, 0, 2), (16, 3, 4), (None, 5, 11)])

    def test_first_last_and_whole(self):
        self.assertEqual(shape((0, 0, 16)), [(16, 0, 4), (None, 5, 11)])
        self.assertEqual(shape((11, 11, 16)), [(None, 0, 7), (16, 8, 11)])
        self.assertEqual(shape((0, 11, 16)), [(16, 0, 11)])

    def test_ranges_that_touch_are_one_at_the_better_quality(self):
        self.assertEqual(shape((10, 10, 14), (6, 6, 16)), [(None, 0, 2), (14, 3, 11)])

    def test_a_key_frame_never_follows_a_frame_with_its_number(self):
        # Frames 3-9 made new are numbered 0-6: a key frame with number 4 would be lost by FFmpeg.
        # So the end of the piece is made apart, numbered 0-3. That is no way out of number 0: the piece grows.
        numbers = lambda n: lambda i: {3: 90, 8: n}[i]
        made = lambda n: [(p["first"], p["last"]) for p in plan(STORED, [{"from": 6, "to": 6, "crf": 16}], numbers(n)) if p["kind"] == "new"]
        self.assertEqual([made(n) for n in (None, 0, 4, 6, 7, 200)], [[(3, 10)], [(3, 12)], [(3, 6), (6, 10)], [(3, 4), (4, 10)], [(3, 10)], [(3, 10)]])
        self.assertFalse(clash(100, 30))  # so far back, it is no longer kept
        self.assertTrue(clash(100, 60))

    def test_refuses_what_it_cannot_cut(self):
        for stored, r in ((STORED, (0, 12)), (STORED, (-1, 2)), (STORED, (4, 3)), ([(0, False), (1, True)], (0, 0)), ([(0, True), (0, False)], (0, 0)), ([], (0, 0))):
            with self.subTest(r=r), self.assertRaises(ValueError):
                plan(stored, [dict(zip(("from", "to"), r), crf=16)])


class BytesTests(unittest.TestCase):
    def test_only_the_type_of_the_key_slices_changes(self):
        nal = lambda kind, body: (len(body) + 2).to_bytes(4, "big") + bytes([kind << 1, 1]) + body
        body = bytes([21 << 1, 7, 9])  # looks like a header, but it is picture
        self.assertEqual(as_bla(nal(39, body) + nal(21, body) + nal(21, body)), nal(39, body) + nal(18, body) + nal(18, body))
        with self.assertRaises(ValueError):
            as_bla(nal(21, body) + b"\0\0\0\x09aaa")

    def test_headers_leave_out_the_sei(self):
        def record(*arrays):
            return (b"\1" + bytes(20) + b"\xff" + bytes([len(arrays)])
                    + b"".join(bytes([k | 0x80]) + b"\0\1" + len(d).to_bytes(2, "big") + d for k, d in arrays))
        one, other = (record((32, b"vps"), (33, b"sps"), (34, b"pps"), (39, sei)) for sei in (b"crf=20", b"crf=16.0"))
        self.assertEqual(headers(one), [b"vps", b"sps", b"pps"])
        self.assertEqual(headers(one), headers(other))
        self.assertEqual(headers(b"\x81av1"), b"\x81av1")


class TitleTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(temporary())
        self.launch = Mock(side_effect=AssertionError)
        self.app = App(self.root, self.root / "state", self.launch)
        self.addCleanup(self.app.sky.pool.shutdown)
        self.source, self.output = self.root / "entrada/Far.mkv", self.root / "sortida/Far.x265.mkv"
        write(self.source, b"source")
        write(self.output, b"encode")
        self.job = self.finished(self.root / "jobs/Far")
        self.body = dict(requestId="one", crf=17, ranges=[{"from": 50, "to": 60}, {"from": 5, "to": 9}])

    def finished(self, job):
        write(job / "job.json", dict(source=str(self.source), output=str(self.output), profile="film", crf=20, fps=24.0))
        write(job / "encode_state.json", dict(total_frames=100))
        write(job / "verify_result.json", dict(alignment_bad=0))
        return job

    def post(self, body, job=None):
        return self.app.post(["titles", ident(job or self.job), "patch"], body)

    def test_it_is_a_new_title_and_the_old_one_stays(self):
        before = {p: p.read_bytes() for p in self.job.rglob("*") if p.is_file()}
        made = self.post(self.body)
        self.assertEqual(self.post(self.body), made)  # the same request twice is one
        new = self.root / "jobs/Far (retoc 1)"
        self.assertEqual([made["id"]], [i["titleId"] for i in self.app.queue.view()["items"]])
        self.assertEqual(made["id"], ident(new))
        config = read(new / "job.json")
        self.assertEqual(config["output"], (self.root / "sortida/Far.x265 (retoc 1).mkv").as_posix())
        self.assertEqual(config["patch"]["ranges"], [{"from": 5, "to": 9, "crf": 17}, {"from": 50, "to": 60, "crf": 17}])
        self.assertEqual(before, {p: p.read_bytes() for p in before})
        self.assertEqual(self.output.read_bytes(), b"encode")
        self.post(dict(self.body, requestId="two"))
        self.assertTrue((self.root / "jobs/Far (retoc 2)").is_dir())
        t = next(t for t in self.app.reader.snapshot()["titles"] if t["id"] == made["id"])
        self.assertEqual(t["patch"], dict(titleId=ident(self.job), ep=None, name="Far", scenes=2, crf=17))
        self.assertEqual(t["step"], "encode")

    def test_an_episode(self):
        series = self.root / "jobs/Sèrie"
        write(series / "series.json", {})
        ep = self.finished(series / "episodes/S01E02")
        new = scenes.create(self.root, series, dict(self.body, ep="S01E02"))
        self.assertEqual(new.name, "Sèrie S01E02 (retoc 1)")
        self.assertEqual(read(new / "job.json")["patch"]["job"], ep.as_posix())
        self.assertEqual(scenes.about(read(new / "job.json"), self.root)["ep"], "S01E02")
        for bad in ("..", "S01E03", 2):
            with self.assertRaises(Error):
                scenes.create(self.root, series, dict(self.body, ep=bad))

    def test_refusals_leave_nothing_behind(self):
        bad = [dict(crf=0), dict(crf=52), dict(crf=True), dict(crf="17"), dict(ranges=[]), dict(ranges=[{"from": 0, "to": 100}]), dict(ranges=[{"from": 9, "to": 5}]),
               dict(ranges=[{"from": 0.0, "to": 5}]), dict(ranges=[{"from": 0, "to": 5, "crf": 3}]), dict(ranges=[{"from": 0, "to": 1}] * 41),
               dict(requestId="a/b"), dict(requestId=None), dict(args="-y")]
        for change in bad:
            with self.subTest(change=change), self.assertRaises(Error):
                self.post({**self.body, **change})
        for file, data in (("verify_result.json", dict(alignment_bad=1)), ("encode_state.json", {})):
            old = read(self.job / file)
            write(self.job / file, data)
            with self.subTest(file=file), self.assertRaises(Error):
                self.post(self.body)
            write(self.job / file, old)
        with mock("server.scenes.shutil.disk_usage", return_value=Mock(free=17)), self.assertRaises(Error):
            self.post(self.body)
        self.output.unlink()
        with self.assertRaises(Error):
            self.post(self.body)
        self.assertEqual([p.name for p in (self.root / "jobs").iterdir()], ["Far"])

    def test_what_a_patch_can_run(self):
        new = scenes.create(self.root, self.job, self.body)
        self.assertEqual(self.app.runs.command(new, "patch", {}), ("patch", [str(new)]))
        for action, options in (("encode", {}), ("calibrate", {}), ("analyze", {}), ("crops", {"crf": 20})):
            with self.subTest(action=action), self.assertRaises(Error):
                self.app.runs.command(new, action, options)
        with self.assertRaises(Error):
            self.app.runs.command(self.job, "patch", {})
        config = read(new / "job.json")
        write(new / "job.json", dict(config, patch=dict(config["patch"], job=str(self.root.parent))))
        with self.assertRaisesRegex(Error, "fora"):
            self.app.runs.command(new, "patch", {})
        write(new / "job.json", config)
        out = self.root / "sortida/Far.x265 (retoc 1).mkv"
        write(out, b"another")
        with self.assertRaises(Error):
            self.app.runs.command(new, "patch", {})
        write(new / "encode_state.json", {})  # it is its own: only what comes after the encode is left
        self.app.runs.command(new, "patch", {})

    def test_the_source_and_the_nas_belong_to_the_first(self):
        new = scenes.create(self.root, self.job, self.body)
        self.assertEqual(sources.sources(self.root)[0]["titleId"], ident(self.job))
        nas = Mock(root=self.root)
        nas.origin.return_value = "film"
        self.assertTrue(Nas.came(nas, self.job.name))
        self.assertFalse(Nas.came(nas, new.name))

    def test_progress_counts_only_the_new_frames(self):
        write(self.job / "encode.log", "[10:00:00] Source Far.mkv: 24.000 fps, patch of Far.x265.mkv\n"
              "[10:00:00] Patch: 30 of 100 frames are encoded again, 70 are copied, 4 pieces\n"
              "[10:00:01] Chunk 1/4: frames 0-9, encoded again at CRF 17\n[10:00:02] Chunk 2/4: 40 frames copied\n"
              "[10:00:03] Chunk 3/4: frames 50-69, encoded again at CRF 17\n".encode())
        write(self.job / "chunks/progress.txt", b"frame=5\nfps=5\n")
        p = progress(self.job)
        self.assertEqual((p["frame"], p["frames"], p["total"], p["pct"], p["eta"]), (5, 20, 30, .5, 3))


if __name__ == "__main__":
    unittest.main()
