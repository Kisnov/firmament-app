import importlib.util
import time
import unittest
from unittest.mock import Mock, patch

from server import elsewhere, sound
from server.base import Error, write
from server.runs import Runs
from server.reader import Reader
from tests.support import temporary


class PiecesTests(unittest.TestCase):
    def test_one_window_alone_says_nothing(self):
        here, none = lambda t: (t, "here", 0, .8), lambda t: (t, None, 0, 0)
        other = lambda t, off, corr=.8: (t, "other", off, corr)
        found, marks, known, total = elsewhere.pieces([here(0), here(10), other(20, 300), none(30), here(40)])
        self.assertEqual((found, marks, known, total), ([], "hh--h", 50, 60))
        found, marks, known, total = elsewhere.pieces([here(0), other(10, 300), other(20, 300.01), none(30), other(40, 300), other(50, -70), none(60), none(70)])
        self.assertEqual([(p["from"], p["to"], p["off"]) for p in found], [(10, 60, 300)])
        self.assertEqual((marks, known, total), ("heeee---", 60, 90))
        self.assertEqual(elsewhere.pieces([other(0, 300, .5), other(10, 300, .4)])[0], [])  # a theme that comes back
        self.assertEqual(elsewhere.pieces([]), ([], "", 0, 0))
        found = elsewhere.pieces([other(0, 300), other(10, 300), other(20, 400), other(30, 400), other(40, 300), other(50, 300)])[0]
        self.assertEqual([(p["from"], p["to"], p["off"]) for p in found], [(0, 30, 300), (30, 50, 400), (50, 70, 300)])


@unittest.skipUnless(importlib.util.find_spec("numpy"), "NumPy is optional")
class WindowsTests(unittest.TestCase):
    def setUp(self):
        import numpy as np
        self.np, self.random = np, np.random.default_rng(1)
        self.film = self.random.normal(size=600 * elsewhere.RATE)

    def compare(self, x):
        found, _, known, total = elsewhere.pieces(elsewhere.windows(self.np, elsewhere.Original(self.np, self.film), x))
        return found, known, total

    def voice(self, level):
        return self.random.normal(size=len(self.film)) * level

    def test_another_scene(self):
        x = self.film + self.voice(.8)
        rate = elsewhere.RATE
        x[100 * rate:160 * rate] = self.film[400 * rate:460 * rate]
        found, known, total = self.compare(x)
        self.assertEqual([(p["from"], p["to"], p["off"]) for p in found], [(100, 160, 300)])
        self.assertGreater(known, 580)
        self.assertEqual(total, 600)

    def test_what_is_right_is_not_told(self):
        rate = elsewhere.RATE
        late = self.np.concatenate([self.np.zeros(rate // 2), self.film[:-rate // 2]])  # half a second late: a small delay
        for name, x in dict(same=self.film + self.voice(1), inverted=-self.film, late=late).items():
            with self.subTest(name):
                found, known, total = self.compare(x)
                self.assertEqual((found, total), ([], 600))
                self.assertGreater(known, 570)

    def test_what_cannot_be_compared_is_said(self):
        for name, x in dict(other=self.voice(1), silence=self.film * 0).items():
            with self.subTest(name):
                self.assertEqual(self.compare(x), ([], 0, 600))


class SoundTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(temporary())
        self.film = self.root / "entrada/film.mkv"
        write(self.film, b"film")
        self.job = self.root / "jobs/film"
        write(self.job / "job.json", dict(source=str(self.film), output=str(self.root / "sortida/film.mkv")))
        tracks = [dict(tid=0, type="video"), *(dict(tid=i, type="audio") for i in (1, 2, 3)), dict(tid=4, type="subtitles")]
        self.enterContext(patch("server.sound.probe", return_value=dict(tracks=tracks)))
        self.enterContext(patch("server.sound.find_spec"))

    def test_only_audio_tracks(self):
        self.assertEqual(sound.command(self.root, self.job, dict(ref=3, tids=[1, 2])), [str(self.job), "3", "1", "2"])
        for bad in (dict(ref=3, tids=[]), dict(ref=3, tids=[3]), dict(ref=3, tids=[4]), dict(ref=0, tids=[1]), dict(ref=True, tids=[2]), dict(ref=3, tids="1"), dict(tids=[1])):
            with self.subTest(bad), self.assertRaises(Error):
                sound.command(self.root, self.job, bad)
        write(self.job / "series.json", {})
        with self.assertRaises(Error):
            sound.command(self.root, self.job, dict(ref=3, tids=[1]))

    def test_a_comparison_of_another_file_is_not_shown(self):
        self.assertIsNone(sound.about(self.root, self.job))
        stat = self.film.stat()
        write(self.job / "elsewhere.json", dict(stamp=[stat.st_size, stat.st_mtime_ns], ref=3, tracks=[]))
        self.assertEqual(sound.about(self.root, self.job), dict(ref=3, tracks=[]))
        write(self.film, b"another film")
        self.assertIsNone(sound.about(self.root, self.job))

    def test_what_a_stopped_run_decoded_goes_away(self):
        write(self.job / "elsewhere_12/2.front", b"sound")
        write(self.job / "elsewhere_of_mine/2.front", b"sound")
        write(self.job / "elsewhere.json", {})
        write(self.job / "elsewhere_13/a note.txt", b"mine")
        elsewhere.clear(self.job)
        self.assertTrue((self.job / "elsewhere_13/a note.txt").exists())
        self.assertFalse((self.job / "elsewhere_12").exists())
        self.assertTrue((self.job / "elsewhere_of_mine/2.front").exists() and (self.job / "elsewhere.json").exists())

    def test_what_is_found_so_far(self):
        self.assertIsNone(sound.so_far(self.job))
        write(self.job / "elsewhere_1/now.json", dict(ref=3, tracks=[dict(tid=1)]))
        self.assertEqual(sound.so_far(self.job)["tracks"], [dict(tid=1)])

    def test_a_piece_to_listen_to(self):
        with patch("server.sound.gentle", return_value=Mock(stdout=b"RIFF" * 1000)) as run:
            self.assertEqual(sound.piece(self.root, self.job, 2, 1050)[:4], b"RIFF")
            args = run.call_args.args[0]
            self.assertEqual((args[args.index("-ss") + 1], args[args.index("-map") + 1]), ("1050", "0:2"))
            with self.assertRaises(Error):
                sound.piece(self.root, self.job, 4, 0)
            run.return_value.stdout = b""
            with self.assertRaises(Error):
                sound.piece(self.root, self.job, 2, 99999)

    def test_the_decisions_do_not_wait_for_it(self):
        runs = Runs(self.root, self.root / "state")
        record = dict(id="a", tool="elsewhere", log="lab_runs/a.log", start=time.time(), code=None, running=True, unknown=False, owned=True)
        write(self.job / "lab_runs/a.log", b"Reading the audio\n== 0.100\nComparing track 2 (2/3)\n== 0.250\n")
        with patch.object(Runs, "records", return_value=[record]):
            runs.busy(self.job, beside=("elsewhere",))
            with self.assertRaises(Error):
                runs.busy(self.job)
            title = Reader(self.root, runs, Mock()).snapshot()
        self.assertEqual((title["active"][0]["stage"], title["active"][0]["pct"]), ("elsewhere", .25))
        self.assertEqual((title["active"][0]["done"], title["active"][0]["expected"]), (1, 3))
        self.assertEqual(title["titles"][0]["step"], "decisions")


if __name__ == "__main__":
    unittest.main()
