import sys
from unittest.mock import Mock, patch as mock
import unittest

from server import patch, scenes, sources
from server.app import App
from server.base import Error, ident, read, write
from server.nas import Nas
from tests.support import temporary
from tests.test_patch import STORED

with mock.dict(sys.modules, patch=patch):  # trim.py runs as a script, beside patch.py
    from server.trim import chapters, expression, moved, pictures, plan, sound, uneven


def shape(*keep, number=lambda packet: None):
    """[(new?, first, last)] of a plan, after checking that it holds the frames asked for, in order, and each at its new time."""
    rows, seen = [], []
    for p in plan(STORED, keep, 20, number):
        frames = (list(range(p["first"], p["last"])) if p["kind"] == "new"
                  else sorted(t for t, _ in STORED[p["start"]:p["end"]] if p["after"] is None or t >= p["after"]))
        assert [round(t + p["shift"]) for t in frames] == list(range(len(seen), len(seen) + len(frames)))
        seen += frames
        rows.append((p["kind"] == "new", frames[0], frames[-1]))
    assert seen == [n for a, b in keep for n in range(a, b + 1)], seen
    return rows


class PlanTests(unittest.TestCase):
    def test_only_the_frames_beside_a_cut_are_new(self):
        self.assertEqual(shape((1, 10)), [(True, 1, 4), (False, 5, 7), (True, 8, 10)])

    def test_the_start_and_the_end_of_the_film_are_copied(self):
        self.assertEqual(shape((0, 2), (6, 11)), [(False, 0, 2), (True, 6, 9), (False, 10, 11)])

    def test_a_part_without_a_key_frame_is_all_new(self):
        self.assertEqual(shape((6, 7)), [(True, 6, 7)])

    def test_two_copies_never_touch(self):
        kinds = [new for new, *_ in shape((0, 2), (5, 7), (10, 11))]
        self.assertFalse(any(not a and not b for a, b in zip(kinds, kinds[1:])), kinds)

    def test_a_key_frame_never_follows_a_frame_with_its_number(self):
        numbers = lambda n: lambda i: {3: n}.get(i, 200)
        self.assertEqual(shape((3, 9), number=numbers(0)), [(True, 3, 9)])
        self.assertEqual(shape((3, 9), number=numbers(1))[:3], [(True, 3, 3), (True, 4, 4), (False, 5, 7)])
        self.assertEqual(shape((3, 9), number=numbers(9))[:2], [(True, 3, 4), (False, 5, 7)])

    def test_refuses_what_it_cannot_cut(self):
        for keep in ([(0, 12)], [(-1, 3)], [(4, 3)], [(5, 8), (0, 2)], [(0, 5), (5, 8)]):
            with self.subTest(keep=keep), self.assertRaises(ValueError):
                plan(STORED, keep, 20)


class TimeTests(unittest.TestCase):
    SPANS = [(0, 10), (20, 30)]

    def test_moved_takes_out_what_is_not_kept(self):
        self.assertEqual([moved(t, self.SPANS) for t in (0, 9, 10, 15, 20, 25, 40)], [0, 9, 10, 10, 10, 15, 20])
        self.assertEqual(expression("PTS", self.SPANS, 1), "clip(PTS,0,10)-0+clip(PTS,20,30)-20")

    def test_sound_never_drifts(self):
        packets = [(i * .032, .032, True) for i in range(2000)]
        spans = [(i * 3.0, i * 3.0 + 1.01) for i in range(20)]
        parts, start = sound(packets, spans), 0
        self.assertEqual(len(parts), len(spans))
        for (a, b), (first, last, shift) in zip(spans, parts):
            self.assertLess(abs(packets[first][0] + shift - start - (packets[first][0] - a)), .0161)
            start += b - a
        ends = [(packets[y][0] + .032 + s, packets[x][0] + t) for (_, y, s), (x, _, t) in zip(parts, parts[1:])]
        self.assertTrue(all(b >= a - 1e-6 for a, b in ends))  # no packet over another

    def test_sound_that_can_only_begin_now_and_then_waits(self):
        packets = [(i * .01, .01, i % 10 == 0) for i in range(300)]
        self.assertEqual([(a, b, round(s, 3)) for a, b, s in sound(packets, [(1.05, 2)], True)], [(110, 199, -1.05)])

    def test_picture_subtitles_bring_what_was_on_screen(self):
        self.assertEqual(pictures([1, 3, 12, 14, 22, 28], self.SPANS), [(0, 1), (3, 5)])
        self.assertEqual(pictures([], self.SPANS), [])

    def test_chapters(self):
        atom = lambda t, name: (f"<ChapterAtom><ChapterTimeStart>00:00:{t:02}.000000000</ChapterTimeStart><ChapterTimeEnd>00:00:59.0</ChapterTimeEnd>"
                                f"<ChapterDisplay><ChapterString>{name}</ChapterString></ChapterDisplay></ChapterAtom>")
        xml = "<Chapters><EditionEntry>" + "".join(atom(t, n) for t, n in ((0, "A"), (12, "gone"), (15, "B"), (25, "C"), (30, "end"))) + "</EditionEntry></Chapters>"
        out = chapters(xml, self.SPANS)
        self.assertTrue(out.startswith("<?xml"))
        self.assertEqual([x.split("<")[0] for x in out.split("<ChapterString>")[1:]], ["A", "B", "C"])
        self.assertEqual([x.split("<")[0] for x in out.split("<ChapterTimeStart>")[1:]], ["00:00:00.000000000", "00:00:10.000000000", "00:00:15.000000000"])
        self.assertNotIn("ChapterTimeEnd", out)
        self.assertIsNone(chapters("<Chapters><EditionEntry>" + atom(12, "gone") + atom(15, "B") + "</EditionEntry></Chapters>", [(0, 10)]))


class TitleTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(temporary())
        self.app = App(self.root, self.root / "state", Mock(side_effect=AssertionError))
        self.addCleanup(self.app.sky.pool.shutdown)
        self.source, self.output, self.job = self.root / "entrada/Far.mkv", self.root / "sortida/Far.x265.mkv", self.root / "jobs/Far"
        write(self.source, b"source")
        write(self.output, b"encode")
        write(self.job / "job.json", dict(source=str(self.source), output=str(self.output), profile="film", crf=20, fps=24.0))
        write(self.job / "encode_state.json", dict(total_frames=100))
        write(self.job / "verify_result.json", dict(alignment_bad=0))
        self.stream = dict(start_time="0", r_frame_rate="24/1", avg_frame_rate="24/1")
        self.enterContext(mock("server.scenes._video", side_effect=lambda *_: (self.stream, [])))
        self.body = dict(requestId="one", keep=[{"from": 50, "to": 99}, {"from": 0, "to": 19}])

    def post(self, body, job=None):
        return self.app.post(["titles", ident(job or self.job), "trim"], body)

    def title(self, key):
        return next(t for t in self.app.reader.snapshot()["titles"] if t["id"] == key)

    def test_it_is_a_new_title_and_the_old_one_stays(self):
        made = self.post(self.body)
        self.assertEqual(self.post(self.body), made)
        new = self.root / "jobs/Far (tall 1)"
        config = read(new / "job.json")
        self.assertEqual(config["trim"]["keep"], [[0, 19], [50, 99]])
        self.assertEqual(config["output"], (self.root / "sortida/Far.x265 (tall 1).mkv").as_posix())
        self.assertEqual((self.output.read_bytes(), read(self.job / "job.json").get("trim")), (b"encode", None))
        self.assertEqual([i["action"] for i in self.app.queue.view()["items"]], ["trim"])
        t = self.title(made["id"])
        self.assertEqual(t["trim"], dict(titleId=ident(self.job), ep=None, name="Far", parts=2, frames=70))
        self.assertEqual((t["step"], t["verdict"]["state"]), ("encode", "pending"))
        write(self.root / "sortida/Far.x265 (tall 1).mkv", b"cut")
        write(new / "encode_state.json", dict(total_frames=70))
        for bad, step, state in ((1, "encode", "reject"), (0, "done", "publish")):
            write(new / "verify_result.json", dict(alignment_bad=bad))
            self.app.reader.__dict__.get("cache", {}).clear()
            t = self.title(made["id"])
            self.assertEqual((t["step"], t["verdict"]["state"]), (step, state))
        with self.assertRaises(Error):  # a cut is made from the whole encode
            self.post(dict(self.body, requestId="two", keep=[{"from": 0, "to": 30}]), new)

    def test_a_variable_frame_rate_is_refused(self):
        self.stream["avg_frame_rate"] = "2160/100"
        with self.assertRaisesRegex(Error, "frames per segon"):
            self.post(self.body)
        self.assertEqual([p.name for p in (self.root / "jobs").iterdir()], ["Far"])
        even = [.5 + round(n / 24, 3) for n in range(500)]
        self.assertFalse(uneven(even, 1 / 24))
        self.assertTrue(uneven([*even, even[-1] + 2 / 24], 1 / 24))

    def test_refusals_leave_nothing_behind(self):
        row = lambda a, b: {"from": a, "to": b}
        for change in (dict(keep=[]), dict(keep=[row(0, 99)]), dict(keep=[row(0, 100)]), dict(keep=[row(0, 10)]), dict(keep=[row(0, 30), row(31, 60)]),
                       dict(keep=[row(0, 30), row(20, 60)]), dict(keep=[[0, 30]]), dict(crf=20), dict(requestId=None)):
            with self.subTest(change=change), self.assertRaises(Error):
                self.post({**self.body, **change})
        self.assertEqual([p.name for p in (self.root / "jobs").iterdir()], ["Far"])

    def test_what_it_can_run_and_whose_the_source_is(self):
        new = scenes.create_trim(self.root, self.job, self.body)
        self.assertEqual(self.app.runs.command(new, "trim", {}), ("trim", [str(new)]))
        for job, action in ((new, "encode"), (new, "patch"), (new, "verify"), (new, "crops"), (self.job, "trim")):
            with self.subTest(action=action), self.assertRaises(Error):
                self.app.runs.command(job, action, {})
        self.assertEqual(sources.sources(self.root)[0]["titleId"], ident(self.job))
        nas = Mock(root=self.root)
        nas.origin.return_value = "film"
        self.assertFalse(Nas.came(nas, new.name))

    def test_what_the_page_reads(self):
        stream = dict(start_time="0.5", r_frame_rate="24/1", color_transfer="bt709")
        with mock("server.scenes._video", return_value=(stream, [dict(start_time="0.0", tags=dict(title="U")), dict(start_time="2.5"), dict(start_time="90.0")])):
            self.assertEqual(self.app.get(["titles", ident(self.job), "film"], {}),
                             dict(frames=100, fps=24.0, chapters=[dict(frame=0, name="U"), dict(frame=48, name=None)]))
            with mock("server.scenes.subprocess.run", return_value=Mock(stdout=b"\xff\xd8picture")) as run:
                self.assertEqual(self.app.get(["titles", ident(self.job), "frame"], dict(n=["48"])), b"\xff\xd8picture")
                args = run.call_args[0][0]
                self.assertEqual(args[args.index("-ss") + 1], f"{.5 + 47.5 / 24:.4f}")
                for n in ("100", "-1", "x"):
                    with self.subTest(n=n), self.assertRaises(Error):
                        self.app.get(["titles", ident(self.job), "frame"], dict(n=[n]))


if __name__ == "__main__":
    unittest.main()
