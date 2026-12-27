from pathlib import Path
import subprocess
import sys
import unittest

from server import pair
from server.reader import Reader
from tests.support import temporary
from tools import programs

try:
    import numpy as np
except ImportError:
    np = None
FFMPEG = programs.find("ffmpeg")


@unittest.skipUnless(np, "NumPy is not installed")
class WindowsTests(unittest.TestCase):
    def picture(self, *marks):
        out = np.zeros((1080, 1920), np.float32)
        for x, y, much in marks:
            out[y:y + 360, x:x + 640] += much
        return out

    def test_each_crf_shows_where_it_loses_most(self):
        a, b = self.picture((0, 0, 9), (1280, 704, 5)), self.picture((0, 0, 4), (1280, 704, 7))
        found = pair.windows(self.picture(), [a, b])
        self.assertEqual([(x, y) for x, y, _ in found], [(0, 0), (1280, 704)])
        self.assertEqual([[round(v) for v in lost] for *_, lost in found], [[9, 4], [5, 7]])

    def test_nearly_the_same_place_is_one(self):
        found = pair.windows(self.picture(), [self.picture((320, 320, 5)), self.picture((384, 320, 5))])
        self.assertEqual(len(found), 1)
        self.assertTrue(320 <= found[0][0] <= 384)


@unittest.skipUnless(np and FFMPEG, "FFmpeg or NumPy is not installed")
class PairTests(unittest.TestCase):
    def setUp(self):
        self.job = self.enterContext(temporary()) / "jobs/Foscor"
        (self.job / "samples").mkdir(parents=True)

    def make(self, name, crf, crop="", tags=""):
        subprocess.run([FFMPEG, "-v", "error", "-f", "lavfi", "-i", "testsrc2=s=1280x720:r=24:d=4", "-vf", f"{crop}format=yuv420p10le",
                        "-c:v", "libx265", "-preset", "ultrafast", "-crf", str(crf), "-x265-params", "log-level=none" + tags, str(self.job / "samples" / name)], check=True)

    def run_(self):
        return subprocess.run([sys.executable, "-B", str(Path(pair.__file__)), str(self.job), "20", "40", "--profile", "film", "--crop", "1280:640:0:40"],
                              cwd=Path(__file__).parents[1] / "tools", capture_output=True, text=True, encoding="utf-8", errors="replace")

    def test_the_same_place_of_the_three(self):
        self.make("src_60.mkv", 5)
        done = self.run_()
        self.assertEqual(done.returncode, 1)
        self.assertIn("no sample was encoded with both", done.stderr)
        for crf in (20, 40):  # tagged, as calibrate.py does; the source is not
            self.make(f"enc_60_film_crf{crf}.mkv", crf, "crop=1280:640:0:40,setparams=colorspace=bt709:color_primaries=bt709:color_trc=bt709,", ":colorprim=bt709:transfer=bt709:colormatrix=bt709")
        done = self.run_()
        self.assertEqual(done.returncode, 0, done.stderr)
        items = Reader(self.job.parents[1], None, None).crop_items(self.job, self.job / "crops/crops_pair_crf20_crf40.txt")
        self.assertGreaterEqual(len(items), 4)
        for item in items:
            self.assertLess(*item["each"])  # the higher CRF loses more
            self.assertEqual(item["minute"], 1)
        for png in (self.job / "crops").glob("*.png"):
            raw = subprocess.run([FFMPEG, "-v", "error", "-i", str(png), "-f", "rawvideo", "-pix_fmt", "gray", "-"], capture_output=True, check=True).stdout
            source, low, high = np.split(np.frombuffer(raw, np.uint8).reshape(360, 1920).astype(int), 3, axis=1)
            self.assertLess(abs(source - low).mean(), abs(source - high).mean())
            self.assertLess(abs(source - low).mean(), 8)  # the same frame and place: another one differs far more
