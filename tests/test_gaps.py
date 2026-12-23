from contextlib import redirect_stdout
import io
from pathlib import Path
import subprocess
import sys
import unittest

from server import gaps, sources, subs
from tests.support import temporary
from tools import programs

FFMPEG = programs.find("ffmpeg")


class JumpTests(unittest.TestCase):
    def test_frames_out_of_order_are_no_jump(self):
        times = [0, .12, .04, .08, .16, .28, .2, .24]
        self.assertEqual(gaps.jumps(times, .04), [])
        (at, long), = gaps.jumps(times + [1.28, 1.32], .04)
        self.assertAlmostEqual(at, .32)
        self.assertAlmostEqual(long, .96)

    def test_a_slow_picture_is_no_jump(self):
        self.assertEqual(gaps.jumps([0, .2, .4, .8, 1], .2), [])

    def test_what_jumps_at_once_is_one(self):
        found = gaps.together([(140.5, .9), (300, .5)], {1: [(140.4, .95)], 2: [(140.4, .95), (700, 2)]})
        self.assertEqual(found, [(140.5, .9, True, [1, 2]), (300, .5, True, []), (700, 2, False, [2])])


class LineTests(unittest.TestCase):
    def test_lines(self):
        rows = subs.lines("WEBVTT\n\n00:02.333 --> 00:04.041\n<i>Hola</i> &amp; adéu\n- Què?\n\n1:00:05.000 --> 1:00:06.000\n[soroll]\n\n1:00:07.000 --> 1:00:08.000\n<b></b>\n")
        self.assertEqual(rows, [(2.333, "Hola & adéu\n- Què?"), (3605, "[soroll]")])

    def test_spread(self):
        self.assertEqual(subs.spread([1, 2, 3]), [1, 2, 3])
        rows = [(i, "text") for i in range(100)]
        some = subs.spread(rows)
        self.assertEqual((len(some), some[0], some[-1]), (subs.SHOWN, rows[0], rows[-1]))
        rows[40] = (40, "[soroll]")
        some = subs.spread(rows)
        self.assertEqual((len(some), some), (subs.SHOWN, sorted(some)))
        self.assertIn(rows[40], some)
        for i in (41, 42, 43, 60):
            rows[i] = (i, "- Què?\nJOAN: No.")
        some = subs.spread(rows)
        self.assertEqual((len(set(some)), sum(bool(subs.NOISE.search(text)) for _, text in some)), (subs.SHOWN, 3))


@unittest.skipUnless(FFMPEG and programs.find("mkvmerge"), "FFmpeg and MKVToolNix")
class FileTests(unittest.TestCase):
    def setUp(self):
        self.root = self.enterContext(temporary())

    def make(self, name, picture="0", sound="0", rate=24):
        srt, path = self.root / "a.srt", self.root / name
        srt.write_text("".join(f"{i}\n00:00:{i:02},000 --> 00:00:{i:02},500\n{'[TRUC]' if i % 2 else 'Línia'} {i}\n\n" for i in range(1, 13)), "utf-8")
        whole = self.root / "whole.mkv"
        run = lambda *args: subprocess.run([FFMPEG, "-v", "error", "-y", *map(str, args)], check=True)
        run("-f", "lavfi", "-i", f"testsrc2=s=320x180:r={rate}:d=14", "-f", "lavfi", "-i", "sine=d=14", "-f", "lavfi", "-i", "sine=f=900:d=14", "-i", srt,
            "-map", 0, "-map", 1, "-map", 2, "-map", 3, "-c:v", "libx264", "-preset", "ultrafast", "-bf", 2, "-c:a:0", "ac3", "-c:a:1", "flac", "-c:s", "srt", whole)
        run("-i", whole, "-map", 0, "-c", "copy", "-bsf:v", f"noise=drop='{picture}'", "-bsf:a", f"noise=drop='{sound}'", path)
        return path

    def said(self, path):
        sys.path.insert(0, str(Path(gaps.__file__).resolve().parents[1] / "tools"))
        self.addCleanup(sys.path.pop, 0)
        import common
        out = io.StringIO()
        with redirect_stdout(out):
            gaps.report(common, "S01E01", str(path))
        return out.getvalue()

    def test_a_whole_file(self):
        self.assertEqual(self.said(self.make("bo.mkv")), "  S01E01 | no jumps\n")

    def test_a_lacking_piece(self):
        lack = "between(pts*tb,5,5.9)"
        text = self.said(self.make("salt.mkv", lack, lack))
        self.assertRegex(text, r"^  S01E01 \| jump at (4\.9|5\.0)\d+ of 0\.9\d+ s \| picture \| audio 1,2 of 2\n$")
        self.assertRegex(self.said(self.make("imatge.mkv", lack)), r"\| picture \| audio none of 2\n$")
        self.assertRegex(self.said(self.make("so.mkv", sound=lack)), r"\| no picture \| audio 1,2 of 2\n$")

    def test_a_file_that_cannot_be_read(self):
        path = self.root / "dolent.mkv"
        path.write_bytes(b"res")
        self.assertIn("  S01E01 | jumps not known: ", self.said(path))

    def test_what_a_text_track_says(self):
        path = self.make("text.mkv")
        found = subs._tracks(str(path), 1)
        self.assertEqual(list(found), [3])
        (at, text), *rest = found[3]
        self.assertEqual((len(rest), text), (11, "[TRUC] 1"))
        self.assertAlmostEqual(at, 1, delta=.01)  # some versions of FFmpeg say 1.006
        meta = sources.probe(path)
        self.assertEqual((meta["plus"], meta["chapters"]), (False, 0))
        self.assertFalse(sources.hdr10plus(path, 14))
        self.assertIsNone(sources.hdr10plus(self.root / "cap.mkv", 14))
